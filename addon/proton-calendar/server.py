"""proton-calendar Add-on Service: REST-API + bidirektionaler Sync mit Proton.

Läuft im Add-on-Container (host_network). Die HA-Custom-Integration
(``custom_components/proton_calendar``) spricht dieses REST-API an.

Lokaler Store: SQLite in /data (events + mappings). Sync-Loop (Default 1 h):
Remote (Proton, E2E-entschlüsselt) ↔ lokal via ``engine.plan_sync``
(Last-Write-Wins, Tombstones). Lokale Änderungen aus HA (POST/PUT/DELETE)
werden als dirty markiert und beim nächsten Sync zu Proton gespielt.

Auth: Bearer ``API_TOKEN`` auf allen /api/*-Endpunkten.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel

from proton_calendar_sync import engine
from proton_calendar_sync.client import ProtonCalendarClient, ProtonApiException
from proton_calendar_sync.models import LocalEvent, ProtonEvent, SyncMapping

log = logging.getLogger("proton-calendar")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

DATA_DIR = os.environ.get("DATA_DIR", "/data")
DB_PATH = os.path.join(DATA_DIR, "store.db")
SYNC_INTERVAL = int(os.environ.get("SYNC_INTERVAL_SECONDS", "3600"))
API_TOKEN = os.environ.get("API_TOKEN", "")

_store_lock = threading.Lock()
_auth_result = None
_cal_client: ProtonCalendarClient | None = None
_cookie_session = None
_stop = threading.Event()


# ---------- SQLite store ----------


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    with _db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                local_id TEXT PRIMARY KEY,
                calendar_id TEXT NOT NULL,
                uid TEXT UNIQUE,
                title TEXT, description TEXT, location TEXT,
                start_ms INTEGER, end_ms INTEGER, all_day INTEGER,
                recurrence_rule TEXT, exdates_ms TEXT, reminders TEXT,
                attendees TEXT, availability INTEGER,
                modified_ms INTEGER, dirty INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS mappings (
                proton_uid TEXT PRIMARY KEY,
                local_id TEXT NOT NULL,
                remote_modified_at_sync INTEGER,
                local_modified_at_sync INTEGER,
                proton_calendar_id TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS calendars (
                calendar_id TEXT PRIMARY KEY, name TEXT, color TEXT
            );
            """
        )


def row_to_local(row: sqlite3.Row) -> LocalEvent:
    return LocalEvent(
        local_id=row["local_id"],
        title=row["title"] or "",
        description=row["description"],
        location=row["location"],
        start_ms=row["start_ms"],
        end_ms=row["end_ms"],
        all_day=bool(row["all_day"]),
        recurrence_rule=row["recurrence_rule"],
        exdates_ms=json.loads(row["exdates_ms"] or "[]"),
        reminders_minutes=json.loads(row["reminders"] or "[]"),
        attendees=json.loads(row["attendees"] or "[]"),
        # Dirty-Semantik wie Android-App: dirty=1 → modified=0, sauber → -1
        modified_ms=0 if row["dirty"] else -1,
        availability=row["availability"] or 0,
    )


def local_to_row(e: LocalEvent, calendar_id: str, uid: str | None, dirty: int) -> tuple:
    return (
        e.local_id, calendar_id, uid, e.title, e.description, e.location,
        e.start_ms, e.end_ms, int(e.all_day), e.recurrence_rule,
        json.dumps(e.exdates_ms), json.dumps(e.reminders_minutes),
        json.dumps(e.attendees), e.availability, e.modified_ms, dirty,
    )


# ---------- Proton login + key chain ----------


def proton_login() -> None:
    global _auth_result, _cal_client, _cookie_session
    from proton_calendar_sync.cookie_auth import CookieSession
    from proton_calendar_sync import keychain

    cookies_json = os.environ.get("PROTON_COOKIES", "")
    mailbox_password = os.environ.get("MAILBOX_PASSWORD", "")

    if cookies_json:
        # Option B: Cookie-Auth (empfohlen, live-verifiziert)
        cookies = json.loads(cookies_json)
        _cookie_session = CookieSession(cookies, mailbox_password=mailbox_password)
        _cookie_session.refresh()  # Initiale Refresh
        log.info("Cookie-Auth ok, uid len=%d", len(_cookie_session.uid))

        # Key-Chain über Cookie-Session
        user = _cookie_session.get("core/v4/users")
        user_obj = user["User"]
        primary_key = next(
            (k for k in user_obj["Keys"] if k.get("Primary") == 1),
            user_obj["Keys"][0] if user_obj["Keys"] else None,
        )
        if not primary_key:
            raise RuntimeError("Kein User-Key gefunden")

        salts = _cookie_session.get("core/v4/keys/salts")["KeySalts"]
        salt = next(
            (s["KeySalt"] for s in salts if s["ID"] == primary_key["ID"]),
            salts[0]["KeySalt"] if salts else "",
        )
        if not salt:
            raise RuntimeError("Kein KeySalt gefunden")
        if not mailbox_password:
            raise RuntimeError("MAILBOX_PASSWORD benötigt für Key-Chain")

        mailbox_pass = keychain.derive_mailbox_password(mailbox_password, salt)

        addresses = _cookie_session.get("core/v4/addresses")["Addresses"]
        if not addresses:
            raise RuntimeError("Keine Addressen gefunden")
        addr = addresses[0]
        akey = next((k for k in addr["Keys"] if k.get("PrivateKey")), None)
        if not akey:
            raise RuntimeError("Kein Address-Key mit PrivateKey gefunden")

        addr_pass = keychain.unlock_address_passphrase(
            primary_key["PrivateKey"], akey["Token"], mailbox_pass
        )

        # Calendar-Client mit Cookie-Session initialisieren
        _cal_client = ProtonCalendarClient(
            access_token="",  # Cookie-Auth braucht keinen Bearer
            uid=_cookie_session.uid,
            account_email=addr["Email"],
        )
        _cal_client._cookie_session = _cookie_session
        _cal_client.set_address_key(akey["PrivateKey"], addr_pass)
        _auth_result = {"cookie_auth": True, "uid": _cookie_session.uid}
        log.info("Key-Chain ok, Address-Key importiert (Cookie-Auth)")
    else:
        # Option A: curl-cffi Login (live-verifiziert, CAPTCHA-Bypass via TLS-Impersonation)
        from proton_calendar_sync.login import login
        from proton_calendar_sync import keychain
        from proton_calendar_sync.cookie_auth import CookieSession

        username = os.environ["PROTON_USERNAME"]
        password = os.environ["PROTON_PASSWORD"]
        totp_seed = os.environ.get("TOTP_SEED", "")
        mailbox_password = os.environ.get("MAILBOX_PASSWORD", password)

        result = login(username=username, password=password, totp_seed=totp_seed)
        log.info("Login ok, %d scopes", len(result.scopes))

        # Cookie-Session aus Login-Resultieren
        _cookie_session = CookieSession(result.cookies, mailbox_password=mailbox_password)

        # Key-Chain (gleiche Logik wie Cookie-Auth-Zweig)
        user = _cookie_session.get("core/v4/users")
        user_obj = user["User"]
        primary_key = next(
            (k for k in user_obj["Keys"] if k.get("Primary") == 1),
            user_obj["Keys"][0] if user_obj["Keys"] else None,
        )
        if not primary_key:
            raise RuntimeError("Kein User-Key gefunden")

        salts = _cookie_session.get("core/v4/keys/salts")["KeySalts"]
        salt = next(
            (s["KeySalt"] for s in salts if s["ID"] == primary_key["ID"]),
            salts[0]["KeySalt"] if salts else "",
        )
        if not salt:
            raise RuntimeError("Kein KeySalt gefunden")

        mailbox_pass = keychain.derive_mailbox_password(mailbox_password, salt)

        addresses = _cookie_session.get("core/v4/addresses")["Addresses"]
        if not addresses:
            raise RuntimeError("Keine Addressen gefunden")
        addr = addresses[0]
        akey = next((k for k in addr["Keys"] if k.get("PrivateKey")), None)
        if not akey:
            raise RuntimeError("Kein Address-Key mit PrivateKey gefunden")

        addr_pass = keychain.unlock_address_passphrase(
            primary_key["PrivateKey"], akey["Token"], mailbox_pass
        )

        # Calendar-Client mit Cookie-Session initialisieren
        _cal_client = ProtonCalendarClient(
            access_token="",
            uid=result.uid,
            account_email=addr["Email"],
        )
        _cal_client._cookie_session = _cookie_session
        _cal_client.set_address_key(akey["PrivateKey"], addr_pass)
        _auth_result = {"curl_cffi_login": True, "uid": result.uid}
        log.info("Key-Chain ok, Address-Key importiert (curl-cffi Login)")


# ---------- Sync ----------


def sync_once() -> dict:
    """Ein Sync-Durchlauf: Proton → lokal + lokale Änderungen → Proton."""
    assert _cal_client is not None
    with _store_lock:
        with _db() as conn:
            remote_cals = _cal_client.list_calendars()
            for c in remote_cals:
                conn.execute(
                    "INSERT INTO calendars(calendar_id,name,color) VALUES(?,?,?) "
                    "ON CONFLICT(calendar_id) DO UPDATE SET name=excluded.name, color=excluded.color",
                    (c.id, c.name, c.color),
                )
            mappings = {
                r["proton_uid"]: SyncMapping(
                    proton_uid=r["proton_uid"], local_id=r["local_id"],
                    remote_modified_at_sync=r["remote_modified_at_sync"],
                    local_modified_at_sync=r["local_modified_at_sync"],
                    proton_calendar_id=r["proton_calendar_id"],
                )
                for r in conn.execute("SELECT * FROM mappings")
            }
            locals_ = [row_to_local(r) for r in conn.execute("SELECT * FROM events")]

        stats = {"remote_events": 0, "ops": 0}
        for cal in remote_cals:
            remote_events = _cal_client.list_events(cal.id)
            stats["remote_events"] += len(remote_events)
            plan = engine.plan_sync(remote_events, locals_, mappings)
            stats["ops"] += len(plan.operations)
            with _db() as conn:
                for op in plan.operations:
                    if isinstance(op, engine.CreateLocal):
                        lid = f"local-{op.event.uid}"
                        conn.execute(
                            # CHANGED: 16 placeholders — local_to_row already provides dirty (was 15? + literal 0)
                            "INSERT OR REPLACE INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            local_to_row(engine_event_to_local(op.event), cal.id, op.event.uid, 0),
                        )
                        conn.execute(
                            "INSERT OR REPLACE INTO mappings VALUES (?,?,?,?,?)",
                            (op.event.uid, lid, op.event.modified_ms, -1, cal.id),
                        )
                    elif isinstance(op, engine.UpdateLocal):
                        conn.execute(
                            "UPDATE events SET title=?,description=?,location=?,start_ms=?,end_ms=?,"
                            "all_day=?,recurrence_rule=?,exdates_ms=?,reminders=?,attendees=?,availability=?,dirty=0 "
                            "WHERE local_id=?",
                            (op.event.summary, op.event.description, op.event.location, op.event.start_ms,
                             op.event.end_ms, int(op.event.all_day), op.event.recurrence_rule,
                             json.dumps(op.event.exdates_ms), json.dumps(op.event.reminders_minutes),
                             json.dumps(op.event.attendees), op.event.availability, op.local_id),
                        )
                        conn.execute(
                            "UPDATE mappings SET remote_modified_at_sync=? WHERE proton_uid=?",
                            (op.event.modified_ms, op.event.uid),
                        )
                    elif isinstance(op, engine.DeleteLocal):
                        conn.execute("DELETE FROM events WHERE local_id=?", (op.local_id,))
                        conn.execute(
                            "DELETE FROM mappings WHERE local_id=?", (op.local_id,)
                        )
                    elif isinstance(op, engine.CreateRemote):
                        pe = engine_local_to_proton(op.event, cal.id)
                        try:
                            created = _cal_client.upsert_event(cal.id, pe)
                            conn.execute(
                                "UPDATE events SET uid=?, dirty=0 WHERE local_id=?",
                                (created.uid, op.event.local_id),
                            )
                            conn.execute(
                                "INSERT OR REPLACE INTO mappings VALUES (?,?,?,?,?)",
                                (created.uid, op.event.local_id, created.modified_ms, -1, cal.id),
                            )
                        except ProtonApiException as e:
                            log.warning("CreateRemote failed for %s: %s", op.event.local_id, e)
                    elif isinstance(op, engine.UpdateRemote):
                        pe = engine_local_to_proton(op.event, cal.id)
                        pe.server_id = _cal_client._id_by_uid.get(op.proton_uid, "")
                        try:
                            _cal_client.upsert_event(cal.id, pe)
                        except ProtonApiException as e:
                            log.warning("UpdateRemote failed for %s: %s", op.proton_uid, e)
                    elif isinstance(op, engine.DeleteRemote):
                        try:
                            _cal_client.delete_event(cal.id, op.proton_uid)
                            conn.execute("DELETE FROM mappings WHERE proton_uid=?", (op.proton_uid,))
                        except ProtonApiException as e:
                            log.warning("DeleteRemote failed for %s: %s", op.proton_uid, e)
            # nach dem Sync: alle sauberen lokalen Events auf localModifiedAtSync = -1
            with _db() as conn:
                conn.execute("UPDATE mappings SET local_modified_at_sync=-1 WHERE local_id IN (SELECT local_id FROM events WHERE dirty=0)")
        return stats


def engine_event_to_local(pe: ProtonEvent) -> LocalEvent:
    return LocalEvent(
        local_id=f"local-{pe.uid}", title=pe.summary, description=pe.description,
        location=pe.location, start_ms=pe.start_ms, end_ms=pe.end_ms,
        all_day=pe.all_day, recurrence_rule=pe.recurrence_rule,
        exdates_ms=pe.exdates_ms, reminders_minutes=pe.reminders_minutes,
        attendees=pe.attendees, modified_ms=pe.modified_ms, availability=pe.availability,
    )


def engine_local_to_proton(le: LocalEvent, calendar_id: str) -> ProtonEvent:
    return ProtonEvent(
        uid=le.local_id or "", calendar_id=calendar_id, summary=le.title,
        description=le.description, location=le.location, start_ms=le.start_ms,
        end_ms=le.end_ms, all_day=le.all_day, recurrence_rule=le.recurrence_rule,
        exdates_ms=le.exdates_ms, reminders_minutes=le.reminders_minutes,
        attendees=le.attendees, modified_ms=int(time.time() * 1000), availability=le.availability,
    )


def sync_loop() -> None:
    while not _stop.is_set():
        try:
            stats = sync_once()
            log.info("sync done: %s", stats)
        except Exception as e:
            log.exception("sync failed: %s", e)
        _stop.wait(SYNC_INTERVAL)


# ---------- REST API ----------


def check_auth(authorization: str = Header(default="")) -> None:
    if not API_TOKEN:
        return
    if authorization != f"Bearer {API_TOKEN}":
        raise HTTPException(status_code=401, detail="unauthorized")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    try:
        proton_login()
        t = threading.Thread(target=sync_loop, daemon=True)
        t.start()
    except Exception as e:
        log.error("startup failed: %s", e)
    yield
    _stop.set()


app = FastAPI(title="proton-calendar", lifespan=lifespan)


class EventIn(BaseModel):
    title: str
    description: str | None = None
    location: str | None = None
    start_ms: int
    end_ms: int
    all_day: bool = False
    recurrence_rule: str | None = None


@app.get("/api/health", dependencies=[Depends(check_auth)])
def health():
    return {"ok": True, "logged_in": _auth_result is not None}


@app.get("/api/calendars", dependencies=[Depends(check_auth)])
def get_calendars():
    with _db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM calendars")]


@app.get("/api/calendars/{calendar_id}/events", dependencies=[Depends(check_auth)])
def get_events(calendar_id: str, start_ms: int = Query(0), end_ms: int = Query(0)):
    with _db() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE calendar_id=?", (calendar_id,)
        ).fetchall()
    out = []
    for r in rows:
        e = row_to_local(r)
        if start_ms and e.end_ms < start_ms:
            continue
        if end_ms and e.start_ms > end_ms:
            continue
        out.append({
            "uid": r["uid"], "title": e.title, "description": e.description,
            "location": e.location, "start_ms": e.start_ms, "end_ms": e.end_ms,
            "all_day": e.all_day, "recurrence_rule": e.recurrence_rule,
        })
    return out


@app.post("/api/calendars/{calendar_id}/events", dependencies=[Depends(check_auth)])
def create_event(calendar_id: str, ev: EventIn):
    lid = f"ha-{int(time.time()*1000)}"
    with _db() as conn:
        conn.execute(
            "INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)",
            (lid, calendar_id, None, ev.title, ev.description, ev.location,
             ev.start_ms, ev.end_ms, int(ev.all_day), ev.recurrence_rule,
             "[]", "[]", "[]", 0, int(time.time() * 1000)),
        )
    return {"local_id": lid}


@app.delete("/api/events/{local_id}", dependencies=[Depends(check_auth)])
def delete_event(local_id: str):
    with _db() as conn:
        conn.execute("DELETE FROM events WHERE local_id=?", (local_id,))
        conn.execute("DELETE FROM mappings WHERE local_id=?", (local_id,))
    return {"deleted": local_id}


@app.post("/api/sync", dependencies=[Depends(check_auth)])
def trigger_sync():
    stats = sync_once()
    return stats


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("LISTEN_PORT", "8099"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")
