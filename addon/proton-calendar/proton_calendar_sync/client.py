"""Proton-API-Client — Port von ProtonAuthClient.kt + ProtonCalendarApiClient.kt.

Zwei Ebenen:
- ``ProtonAuthClient``: SRP-Login (/auth/v4/info → /auth/v4 → ggf. /auth/v4/2fa
  → /auth/v4/refresh), KeySalts, Adressen, User-Keys.
- ``ProtonCalendarClient``: calendar/v1 — Kalender, Events (E2E-Cards
  entschlüsseln), upsert (signieren + verschlüsseln), delete.

HTTP via httpx; Header wie die offizielle App (x-pm-appversion mit
registrierter Sektion, x-pm-uid, Bearer). 401 → einmaliger Refresh-Retry.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import struct
import time

import httpx

from proton_calendar_sync import auth as auth_logic
from proton_calendar_sync import crypto, ical
from proton_calendar_sync.models import ProtonCalendar, ProtonEvent
from proton_calendar_sync.srp import expand_hash  # noqa: F401  (Re-Export für Tests)

AUTH_BASE = "https://account.proton.me/api"
CAL_BASE = "https://calendar.proton.me/api"

# App-Sektionen: mit "other" wird frisches Login mit Abuse-Limit (2028)
# abgelehnt — registrierte Sektionen zuerst probieren (Kotlin: avChain).
# AKTUELL (verifiziert live, Dez 2026): Auth läuft über POST /auth/v4/sessions
# mit Sektion "web-account@<aktuelle account-Version>" (aus
# https://account.proton.me/assets/version.json). Der alte Endpunkt
# /auth/v4 antwortet Nicht-Browser-Clients nur noch mit 9001 (CAPTCHA).
AV_CHAIN = ["web-account@5.7.0", "web-account@5.0.444.1", "web-calendar@5.0.146.5", "web-calendar@5.0.444.1", "other"]
AV_AUTH = "web-account@5.7.0"
AV_CALENDAR = "web-calendar@5.0.146.5"

# User-Agent: Browser-UA der Web-App (die App-Sektion web-account erwartet den
# Browser-Fingerprint; die Android-App-UA mit web-calendar-Sektion führt zu
# 9001). UNSURE: exakter Chrome-Build — wird bei Bedarf angepasst.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
PM_LOCALE = "de"
ACCEPT = "application/vnd.protonmail.v1+json"
CONTENT_TYPE = "application/json;charset=utf-8"


class ProtonApiException(Exception):
    """Fehler der Proton-API (HTTP-Status + API-Code)."""

    def __init__(self, message: str, http_code: int = -1, api_code: int = -1):
        super().__init__(message)
        self.http_code = http_code
        self.api_code = api_code


def _b64e(b: bytes) -> str:
    return base64.standard_b64encode(b).decode("ascii")


def _b64d(s: str) -> bytes:
    return base64.standard_b64decode(s)


def totp_code(seed_base32: str, timestamp: int | None = None) -> str:
    """RFC 6238 TOTP (SHA1, 30 s, 6 Stellen) aus einem Base32-Seed."""
    key = base64.b32decode(seed_base32.strip().replace(" ", "").upper() + "=" * (-len(seed_base32.strip()) % 8))
    ts = int(timestamp if timestamp is not None else time.time()) // 30
    msg = struct.pack(">Q", ts)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{code % 1_000_000:06d}"


class ProtonAuthClient:
    """Auth-Flow gegen account.proton.me — Port von ProtonAuthClient.kt."""

    def __init__(self, client: httpx.Client | None = None):
        self._http = client or httpx.Client(timeout=60.0)

    def _headers(self, access_token: str | None, appversion: str, uid: str | None = None) -> dict:
        h = {
            "Content-Type": CONTENT_TYPE,
            "Accept": ACCEPT,
            "User-Agent": USER_AGENT,
            "x-pm-appversion": appversion,
            "x-pm-locale": PM_LOCALE,
        }
        if access_token:
            h["Authorization"] = f"Bearer {access_token}"
        if uid:
            h["x-pm-uid"] = uid
        return h

    def _post(self, path: str, body: dict, access_token: str | None = None, uid: str | None = None,
              appversion: str = "web-calendar@5.0.444.1") -> dict:
        resp = self._http.post(
            f"{AUTH_BASE}/{path}", json=body, headers=self._headers(access_token, appversion, uid)
        )
        if resp.status_code not in range(200, 300):
            raise ProtonApiException(
                f"POST {path} -> HTTP {resp.status_code}", resp.status_code
            )
        return resp.json()

    def _get(self, path: str, access_token: str, uid: str | None = None, appversion: str = "android-calendar@2.34.1") -> dict:
        resp = self._http.get(
            f"{AUTH_BASE}/{path}", headers=self._headers(access_token, appversion, uid)
        )
        if resp.status_code not in range(200, 300):
            raise ProtonApiException(
                f"GET {path} -> HTTP {resp.status_code}", resp.status_code
            )
        return resp.json()

    def auth_info(self, username: str) -> auth_logic.AuthInfo:
        """GET/POST /auth/v4/info → Modulus (clearsign → base64 payload), Salt, ServerEphemeral, SRPSession."""
        body = {
            "Username": username,
            "ClientAppVersion": "AndroidCalendarLocalSync 0.1.0",
            "ClientName": "ProtonCalendarLocalSync",
            "ClientPlatform": "android",
        }
        resp = self._post("/auth/v4/info", body, appversion="web-calendar@5.0.444.1")
        if resp.get("Code") != 1000:
            raise ProtonApiException(f"auth/info failed: {resp.get('Error')}", api_code=resp.get("Code", -1))
        return auth_logic.AuthInfo(
            modulus=_extract_clearsign_text(resp["Modulus"]),
            salt=resp["Salt"],
            server_ephemeral=resp["ServerEphemeral"],
            srp_session=resp["SRPSession"],
        )

    def login(self, username: str, password: str) -> tuple[str, object, str | None]:
        """Schritt 1: POST /auth/v4.

        Rückgabe: (status, payload, error) mit status in
        {"success", "twofactor_required", "failure"}.
        """
        from proton_calendar_sync import srp

        info = self.auth_info(username)
        proofs = srp.generate_proofs(
            username=username,
            password=password.encode("utf-8"),
            salt_b64=info.salt,
            modulus_b64=info.modulus,
            server_ephemeral_b64=info.server_ephemeral,
        )
        body = {
            "Username": username,
            "ClientEphemeral": _b64e(proofs.client_ephemeral),
            "ClientProof": _b64e(proofs.client_proof),
            "SRPSession": info.srp_session,
            "ClientName": "ProtonCalendarLocalSync",
            "ClientAppVersion": "AndroidCalendarLocalSync 0.1.0",
            "ClientPlatform": "android",
        }
        resp = self._post("/auth/v4/sessions", body, appversion=AV_AUTH)
        two_fa = resp.get("2FA") or {}
        status, result, message = auth_logic.classify_auth_response(
            api_code=resp.get("Code", -1),
            error=resp.get("Error", ""),
            two_fa_enabled=two_fa.get("Enabled", 0),
            access_token=resp.get("AccessToken") or None,
            refresh_token=resp.get("RefreshToken") or None,
            uid=resp.get("UID") or None,
            user_id=resp.get("UserID") or None,
            scope=resp.get("Scope", ""),
            server_proof_b64=resp.get("ServerProof") or None,
            expected_server_proof=proofs.expected_server_proof,
            srp_session=info.srp_session,
            key_salts=_parse_key_salts(resp.get("KeySalts")),
        )
        if status == "twofactor_required":
            return status, {
                "srp_session": info.srp_session,
                "two_fa_enabled": two_fa.get("Enabled", 0),
                "expected_server_proof": proofs.expected_server_proof,
                "access_token": resp.get("AccessToken"),
                "refresh_token": resp.get("RefreshToken"),
                "uid": resp.get("UID"),
                "user_id": resp.get("UserID"),
            }, None
        return status, result, message

    def complete_two_factor(self, pending: dict, raw_code: str) -> auth_logic.AuthResult:
        """Schritt 2: POST /auth/v4/2fa mit TOTP/Recovery-Code, dann Refresh."""
        code = auth_logic.normalize_two_factor_code(raw_code)
        body = {"TwoFactorCode": code, "SRPSession": pending["srp_session"]}
        resp = self._post(
            "/auth/v4/2fa", body,
            access_token=pending.get("access_token"),
            uid=pending.get("uid"),
            appversion="web-calendar@5.0.444.1",
        )
        if resp.get("Code") != 1000:
            raise ProtonApiException(f"2FA fehlgeschlagen: {resp.get('Error')}", api_code=resp.get("Code", -1))
        server_proof = resp.get("ServerProof", "")
        if server_proof and not auth_logic.verify_server_proof(pending["expected_server_proof"], server_proof):
            raise ProtonApiException("Ungültiger ServerProof — MITM-Verdacht!")
        refreshed = self.refresh(pending["uid"], pending["refresh_token"])
        if refreshed is None:
            raise ProtonApiException("Refresh nach 2FA fehlgeschlagen")
        salts = _parse_key_salts(resp.get("KeySalts")) or self.fetch_key_salts(refreshed.access_token, pending["uid"])
        return auth_logic.AuthResult(
            uid=refreshed.uid, user_id=refreshed.user_id,
            access_token=refreshed.access_token, refresh_token=refreshed.refresh_token,
            scope=resp.get("Scope", refreshed.scope), key_salts=salts,
        )

    def refresh(self, uid: str, refresh_token: str) -> auth_logic.AuthResult | None:
        """POST /auth/v4/refresh — neuer Access-/Refresh-Token."""
        body = auth_logic.build_refresh_request(uid, refresh_token)
        body = {
            "UID": body["Uid"], "RefreshToken": body["RefreshToken"],
            "ResponseType": body["ResponseType"], "GrantType": body["GrantType"],
            "RedirectURI": body["RedirectURI"], "State": body["State"],
        }
        last_err: str | None = None
        for av in AV_CHAIN:
            try:
                resp = self._post("/auth/v4/refresh", body, uid=uid, appversion=av)
            except ProtonApiException as e:
                last_err = str(e)
                continue
            result, err = auth_logic.classify_refresh_response(
                api_code=resp.get("Code", -1), error=resp.get("Error", ""),
                access_token=resp.get("AccessToken") or None,
                refresh_token=resp.get("RefreshToken") or None,
                uid=resp.get("UID") or None, user_id=resp.get("UserID") or None,
                scope=resp.get("Scope") or None,
            )
            if result is not None:
                return result
            last_err = err
        raise ProtonApiException(f"Refresh fehlgeschlagen: {last_err}")

    def fetch_key_salts(self, access_token: str, uid: str | None = None) -> list[tuple[str, str]]:
        """GET core/v4/keys/salts → [(Key-ID, KeySalt-bcrypt-base64)]."""
        for av in AV_CHAIN:
            try:
                resp = self._get("core/v4/keys/salts", access_token, uid, av)
                return _parse_key_salts(resp.get("KeySalts"))
            except ProtonApiException:
                continue
        raise ProtonApiException("GET core/v4/keys/salts failed")

    def fetch_user_keys(self, access_token: str, uid: str) -> list[dict]:
        """GET core/v4/users → User.Keys[] (inkl. armored PrivateKey)."""
        for av in AV_CHAIN:
            try:
                resp = self._get("core/v4/users", access_token, uid, av)
                return resp.get("User", {}).get("Keys", [])
            except ProtonApiException:
                continue
        raise ProtonApiException("GET core/v4/users failed")

    def fetch_addresses(self, access_token: str, uid: str) -> list[dict]:
        """GET core/v4/addresses → Addresses[] mit Keys[] (Address-Keys, E2E)."""
        for av in AV_CHAIN:
            try:
                resp = self._get("core/v4/addresses", access_token, uid, av)
                return resp.get("Addresses", [])
            except ProtonApiException:
                continue
        raise ProtonApiException("GET core/v4/addresses failed")


def _parse_key_salts(arr) -> list[tuple[str, str]]:
    if not arr:
        return []
    return [(k.get("ID", ""), k.get("KeySalt", "")) for k in arr if k.get("KeySalt")]


def _extract_clearsign_text(clearsign: str) -> str:
    """Base64-Payload aus einem clearsign-PGP-Block extrahieren (Port von extractClearsignText)."""
    lines = clearsign.splitlines()
    start = next((i for i, line in enumerate(lines) if line == "-----BEGIN PGP SIGNATURE-----"), len(lines))
    body = [
        line for line in lines[:start]
        if line.strip() and not line.startswith("-----") and not line.startswith("Hash:") and not line.startswith("Comment:")
    ]
    return "".join(body)


class ProtonCalendarClient:
    """calendar/v1 — Port von ProtonCalendarApiClient.kt (mit E2E-Cards)."""

    def __init__(self, access_token: str, uid: str, account_email: str = "",
                 http: httpx.Client | None = None,
                 token_refresher=None):
        self.access_token = access_token
        self.uid = uid
        self.account_email = account_email
        self._http = http or httpx.Client(timeout=60.0)
        self._token_refresher = token_refresher
        self._cal_keys: dict[str, dict] = {}
        self._address_key: crypto.GpgKeyring | None = None
        self._address_signing_key_armored: str | None = None
        self._id_by_uid: dict[str, str] = {}
        self._seq_by_uid: dict[str, int] = {}

    # --- HTTP ---

    def _request(self, method: str, path: str, body: dict | None = None, allow_retry: bool = True) -> dict:
        # Cookie-Auth: Wenn _cookie_session gesetzt, diese verwenden
        if hasattr(self, "_cookie_session") and self._cookie_session:
            headers = self._cookie_session._headers(AV_CALENDAR)
            resp = self._http.request(
                method, f"{CAL_BASE}/{path}", json=body, headers=headers
            )
            if 200 <= resp.status_code < 300:
                return resp.json()
            # CHANGED: Session abgelaufen (401) → einmal Cookie-Refresh
            # (rotiert die Cookies in-place) und den Request wiederholen.
            # Ohne dieses Retry lief der Sync nach ~1 h Session-Lebensdauer
            # dauerhaft auf 401 bis zum nächsten Add-on-Restart.
            if resp.status_code == 401 and allow_retry:
                self._cookie_session.refresh()
                return self._request(method, path, body, allow_retry=False)
            raise ProtonApiException(
                f"{method} {path} -> HTTP {resp.status_code}",
                resp.status_code,
            )
        # Bearer-Token-Auth (bestehender Pfad)
        last = None
        for av in AV_CHAIN:
            headers = {
                "Content-Type": CONTENT_TYPE,
                "Accept": ACCEPT,
                "User-Agent": USER_AGENT,
                "x-pm-appversion": av,
                "x-pm-locale": PM_LOCALE,
                "Authorization": f"Bearer {self.access_token}",
                "x-pm-uid": self.uid,
            }
            resp = self._http.request(
                method, f"{CAL_BASE}/{path}", json=body, headers=headers
            )
            if 200 <= resp.status_code < 300:
                return resp.json()
            last = resp
            if resp.status_code == 401 and allow_retry and self._token_refresher:
                self.access_token = self._token_refresher()
                return self._request(method, path, body, allow_retry=False)
            if resp.status_code != 401:
                break
        raise ProtonApiException(
            f"{method} {path} -> HTTP {last.status_code if last else '?'}",
            last.status_code if last else -1,
        )

    # --- Key-Chain ---

    def set_address_key(self, armored_private_key: str, passphrase: str):
        """Address-Key (privat) setzen — entschlüsselt Events und signiert Cards."""
        self._address_key = crypto.GpgKeyring(armored_private_key, passphrase)
        self._address_signing_key_armored = armored_private_key
        self._address_passphrase = passphrase  # CHANGED: für frischen Keyring pro Use

    def ensure_calendar_key(self, calendar_id: str) -> dict:
        """members → MemberID, passphrase → mit Address-Key entschlüsseln, keys → Calendar-Key."""
        if calendar_id in self._cal_keys:
            return self._cal_keys[calendar_id]
        if self._address_key is None:
            raise ProtonApiException("kein Address-Key gesetzt", -1)
        members = self._request("GET", f"calendar/v1/{calendar_id}/members").get("Members", [])
        member_id = ""
        for m in members:
            if self.account_email and m.get("Email", "").lower() == self.account_email.lower():
                member_id = m["ID"]
                break
        if not member_id and members:
            member_id = members[0]["ID"]
        pass_resp = self._request("GET", f"calendar/v1/{calendar_id}/passphrase")["Passphrase"]["MemberPassphrases"]
        passphrase_armored = None
        for p in pass_resp:
            if p.get("MemberID") == member_id:
                passphrase_armored = p["Passphrase"]
                break
        if passphrase_armored is None and pass_resp:
            passphrase_armored = pass_resp[0]["Passphrase"]
        if not passphrase_armored:
            raise ProtonApiException(f"keine MemberPassphrase für {calendar_id}", -1)
        cal_passphrase = self._address_key.decrypt_armored(passphrase_armored).decode("utf-8")
        keys = self._request("GET", f"calendar/v1/{calendar_id}/keys").get("Keys", [])
        for k in keys:
            priv = k.get("PrivateKey", "")
            if not priv:
                continue
            km = {"member_id": member_id, "passphrase": cal_passphrase, "private_key": priv}
            self._cal_keys[calendar_id] = km
            return km
        raise ProtonApiException(f"keine Calendar-Keys für {calendar_id}", -1)

    # --- Lesen ---

    def list_calendars(self) -> list[ProtonCalendar]:
        arr = self._request("GET", "calendar/v1").get("Calendars", [])
        out = []
        for c in arr:
            # CHANGED: Name kann am Calendar-Objekt fehlen — der Anzeigename
            # steht je Member (GET calendar/v1/{id}/members, wie ensure_calendar_key);
            # Fallback bleibt die ID.
            name = c.get("Name") or None
            if not name:
                try:
                    members = self._request(
                        "GET", f"calendar/v1/{c['ID']}/members"
                    ).get("Members", [])
                    name = next(
                        (m.get("Name") for m in members if m.get("Name")), None
                    )
                except ProtonApiException:
                    name = None
            out.append(
                ProtonCalendar(id=c["ID"], name=name or c["ID"], color=_parse_color(c.get("Color")))
            )
        return out

    def list_events(self, calendar_id: str) -> list[ProtonEvent]:
        arr = self._request("GET", f"calendar/v1/{calendar_id}/events").get("Events", [])
        return [self._event_from_json(e, calendar_id) for e in arr]

    def _event_from_json(self, o: dict, calendar_id: str) -> ProtonEvent:
        wire_uid = o.get("UID", "")
        wire_id = o.get("ID", "")
        if wire_uid and wire_id:
            self._id_by_uid[wire_uid] = wire_id
        start_ms = o.get("StartTime", 0) * 1000
        end_ms = o.get("EndTime", 0) * 1000
        all_day = o.get("FullDay", o.get("IsAllDay", False))
        modified_ms = o.get("ModifyTime", 0) * 1000
        deleted = o.get("IsDeleted", False)
        parsed = None
        try:
            km = self.ensure_calendar_key(calendar_id)
            with crypto.GpgKeyring(km["private_key"], km["passphrase"]) as cal_kr:
                # CHANGED: Beide Cards parsen und mergen — SharedEvents
                # (UID/SUMMARY/DTSTAMP) + CalendarEvents (DTSTART/DTEND).
                # Vorher: SharedEvents oder CalendarEvents (or), dadurch
                # wurden CalendarEvents übersprungen wenn SharedEvents
                # ein ParsedEvent zurückgab.
                parsed_shared = self._merge_cards(o.get("SharedEvents"), o.get("SharedKeyPacket"), cal_kr)
                parsed_cal = self._merge_cards(o.get("CalendarEvents"), o.get("CalendarKeyPacket"), cal_kr)
                if parsed_shared and parsed_cal:
                    parsed = _merge_parsed(parsed_shared, parsed_cal)
                else:
                    parsed = parsed_shared or parsed_cal
        except Exception:
            parsed = None
        if parsed:
            if parsed.start_ms:
                start_ms = parsed.start_ms
            if parsed.end_ms:
                end_ms = parsed.end_ms
            all_day = parsed.all_day
        return ProtonEvent(
            uid=wire_uid or (parsed.uid if parsed else ""),
            calendar_id=calendar_id,
            summary=(parsed.summary if parsed else "") or o.get("Summary", ""),
            description=(parsed.description if parsed else None) or (o.get("Description") or None),
            location=(parsed.location if parsed else None) or (o.get("Location") or None),
            start_ms=start_ms,
            end_ms=end_ms,
            all_day=all_day,
            recurrence_rule=(parsed.recurrence_rule if parsed else None) or (o.get("Recurrence") or None),
            exdates_ms=(parsed.exdates_ms if parsed else _opt_long_list(o, "Exdates")),
            reminders_minutes=(parsed.reminders_minutes if parsed else _opt_int_list(o, "Reminders")),
            attendees=_opt_str_list(o, "Attendees"),
            modified_ms=modified_ms,
            deleted=deleted,
            availability=(parsed.availability if parsed else o.get("Availability", 0)),
            server_id=wire_id,
        )

    def _merge_cards(self, arr, key_packet_b64, cal_kr: crypto.GpgKeyring):
        """Cards decrypt/parse and later-wins merge (port of mergeCards)."""
        if not arr:
            return None
        merged = None
        for part in arr:
            ctype = part.get("Type", 0)
            data = part.get("Data", "")
            if not data:
                continue
            if ctype in (0, 2):
                text = data  # Plaintext iCal (NOT base64!)
                try:
                    p = ical.parse_vevent(text)
                except Exception:
                    continue
            elif ctype in (1, 3):
                if not key_packet_b64:
                    continue
                raw = _b64d(data)
                key_pkt = _b64d(key_packet_b64)
                p = None
                # Versuch 1: Blob1 — Standard-Layout (wie Proton WebClient).
                # KeyPacket + SEIPD-only (abgeschnitten an Packet-Grenze).
                try:
                    blob = key_pkt + raw[: crypto.seipd_total(raw)]
                    plain = cal_kr.decrypt_packets(blob, ignore_mdc=True)
                    p = ical.parse_vevent(plain.decode("utf-8", errors="replace"))
                except Exception:
                    pass
                # Versuch 2: Blob2 — Fallback für Non-Standard-Layout
                # (z.B. Events vom anderen Projekt). KeyPacket + komplettes raw.
                # CHANGED: errors="replace" — Blob2 kann Binär-Müll am Ende
                # enthalten (extra Bytes nach SEIPD), die den UTF-8-Decode
                # ohne replace zum Scheitern bringen.
                if p is None:
                    try:
                        blob = key_pkt + raw
                        plain = cal_kr.decrypt_packets(blob, ignore_mdc=True)
                        p = ical.parse_vevent(plain.decode("utf-8", errors="replace"))
                    except Exception:
                        pass
                if p is None:
                    continue  # Beide Ansätze fehlgeschlagen
            else:
                continue
            merged = p if merged is None else _merge_parsed(merged, p)
        return merged

    # --- Schreiben ---

    def upsert_event(self, calendar_id: str, event: ProtonEvent) -> ProtonEvent:
        """PUT calendar/v1/{id}/events/sync — Create (mit Key-Paketen) oder Update (Rekey)."""
        km = self.ensure_calendar_key(calendar_id)
        is_create = not event.server_id
        
        # Sequence: Beim Create=0, beim Update = Server-Sequence + 1.
        # CHANGED: Server-Sequence lesen statt In-Memory-Cache — der Cache
        # ist bei neuem Client leer und sendet zu niedrige Sequence,
        # was der Server mit "Cannot update time data without also
        # incrementing Sequence" ablehnt.
        if is_create:
            sequence = 0
        else:
            existing = self._request("GET", f"calendar/v1/{calendar_id}/events/{event.server_id}")
            ev = existing.get("Event", existing)
            old_seq = _extract_sequence(ev)
            sequence = old_seq + 1
        self._seq_by_uid[event.uid] = sequence

        shared_signed = ical.to_shared_signed_string(
            uid=event.uid, start_ms=event.start_ms, end_ms=event.end_ms,
            all_day=event.all_day, recurrence_rule=event.recurrence_rule,
            exdates_ms=event.exdates_ms, modified_ms=event.modified_ms, sequence=sequence,
        ).encode()
        shared_enc = ical.to_vevent_string(
            uid=event.uid, summary=event.summary, description=event.description,
            location=event.location, start_ms=event.start_ms, end_ms=event.end_ms,
            all_day=event.all_day, recurrence_rule=event.recurrence_rule,
            exdates_ms=event.exdates_ms, reminders_minutes=event.reminders_minutes,
            modified_ms=event.modified_ms, availability=event.availability,
        ).encode()
        cal_signed_str, cal_enc_str = ical.to_calendar_card_strings(
            uid=event.uid, modified_ms=event.modified_ms, availability=event.availability
        )

        with crypto.GpgKeyring(km["private_key"], km["passphrase"]) as cal_kr:
            cal_fpr = cal_kr.fingerprints()[0]
            if is_create:
                shared_msg = cal_kr.encrypt_to_packets(shared_enc, cal_fpr)
                cal_msg = cal_kr.encrypt_to_packets(cal_enc_str.encode(), cal_fpr)
                shared_kp, shared_dp = crypto.split_key_and_data_packets(shared_msg)
                cal_kp, cal_dp = crypto.split_key_and_data_packets(cal_msg)
            else:
                # CHANGED: Rekey — Session-Keys aus dem bestehenden Event
                # recoveren, mit --override-session-key neu verschlüsseln.
                # KeyPackets werden NICHT gesendet (Server: "not allowed").
                # Der Server behält die bestehenden KeyPackets.
                ev = existing.get("Event", existing)
                shared_algo, shared_key = cal_kr.recover_session_key(
                    _b64d(ev["SharedKeyPacket"]),
                    _b64d(_first_encrypted_data(ev, "SharedEvents")),
                )
                cal_algo, cal_key = cal_kr.recover_session_key(
                    _b64d(ev["CalendarKeyPacket"]),
                    _b64d(_first_encrypted_data(ev, "CalendarEvents")),
                )
                shared_msg = cal_kr.encrypt_with_session_key(shared_enc, cal_fpr, shared_algo, shared_key)
                cal_msg = cal_kr.encrypt_with_session_key(cal_enc_str.encode(), cal_fpr, cal_algo, cal_key)
                shared_kp, shared_dp = crypto.split_key_and_data_packets(shared_msg)
                cal_kp, cal_dp = crypto.split_key_and_data_packets(cal_msg)

        # CHANGED: Frischen GpgKeyring erstellen — self._address_key als
        # Context Manager cleaned up nach dem ersten Use (temp dir gelöscht).
        with crypto.GpgKeyring(self._address_signing_key_armored, self._address_passphrase) as addr_kr:
            def card(ctype, plain, enc=None):
                sig = addr_kr.sign_detached(plain)
                if enc is not None:
                    return {"Type": ctype, "Data": _b64e(enc), "Signature": sig}
                return {"Type": ctype, "Data": plain.decode("utf-8"), "Signature": sig}

            event_json = {
                "Permissions": 1,
                "SharedEventContent": [card(2, shared_signed), card(3, shared_enc, shared_dp)],
                "CalendarEventContent": [card(2, cal_signed_str.encode()), card(3, cal_enc_str.encode(), cal_dp)],
                "AttendeesEventContent": [],
                "Attendees": [],
                "Notifications": None,
                "Color": None,
            }
            if is_create:
                event_json["SharedKeyPacket"] = _b64e(shared_kp)
                event_json["CalendarKeyPacket"] = _b64e(cal_kp)

        entry = {"Event": event_json}
        if is_create:
            entry["Overwrite"] = 0
        else:
            entry["ID"] = event.server_id
        body = {"Events": [entry], "MemberID": km["member_id"]}
        if is_create:
            body["IsImport"] = 0
        resp = self._request("PUT", f"calendar/v1/{calendar_id}/events/sync", body)
        responses = resp.get("Responses") or []
        if responses:
            r0 = responses[0]
            inner = r0.get("Response", {})
            code = inner.get("Code", r0.get("Code", 1000))
            if code != 1000:
                raise ProtonApiException(f"events/sync Code={code}: {json.dumps(r0)[:300]}", api_code=code)
            resp_event = inner.get("Event") or r0.get("Event") or r0
        else:
            evs = resp.get("Events") or []
            if not evs:
                raise ProtonApiException(f"keine Event-Antwort: {json.dumps(resp)[:300]}")
            resp_event = evs[0]
        return self._event_from_json(resp_event, calendar_id)

    def delete_event(self, calendar_id: str, uid: str) -> None:
        """PUT events/sync mit {Events:[{ID}]} — serverseitige Löschung."""
        id_ = self._id_by_uid.get(uid, uid)
        body = {"Events": [{"ID": id_}]}
        if calendar_id in self._cal_keys:
            body["MemberID"] = self._cal_keys[calendar_id]["member_id"]
        self._request("PUT", f"calendar/v1/{calendar_id}/events/sync", body)


def _parse_color(hex_color: str | None) -> str | None:
    """\"#RRGGBB\"/\"#AARRGGBB\" → normalisiert oder None."""
    if not hex_color or not hex_color.startswith("#"):
        return None
    return hex_color


def _opt_long_list(o: dict, key: str) -> list[int]:
    arr = o.get(key)
    return [int(v) * 1000 for v in arr] if arr else []


def _opt_int_list(o: dict, key: str) -> list[int]:
    arr = o.get(key)
    return [int(v) for v in arr] if arr else []


def _opt_str_list(o: dict, key: str) -> list[str]:
    arr = o.get(key)
    return [str(v) for v in arr] if arr else []


def _merge_parsed(a: ical.ParsedEvent, b: ical.ParsedEvent) -> ical.ParsedEvent:
    """later-wins-Merge zweier geparster Events (leere Felder überschreiben nicht)."""
    return ical.ParsedEvent(
        uid=b.uid or a.uid,
        summary=b.summary or a.summary,
        description=b.description if b.description is not None else a.description,
        location=b.location if b.location is not None else a.location,
        start_ms=b.start_ms if b.start_ms else a.start_ms,
        end_ms=b.end_ms if b.end_ms else a.end_ms,
        all_day=b.all_day or a.all_day,
        recurrence_rule=b.recurrence_rule or a.recurrence_rule,
        exdates_ms=b.exdates_ms or a.exdates_ms,
        reminders_minutes=b.reminders_minutes or a.reminders_minutes,
        availability=b.availability,
    )


def _first_encrypted_data(ev: dict, field: str) -> str:
    """Base64-Daten des ersten verschlüsselten Cards (Type 1/3) eines Event-Felds."""
    for c in ev.get(field) or []:
        if c.get("Type") in (1, 3) and c.get("Data"):
            return c["Data"]
    return ""


def _extract_sequence(ev: dict) -> int:
    """Extrahiert die SEQUENCE aus der SharedEvents Type=2 Card (unencrypted iCal)."""
    for c in ev.get("SharedEvents") or []:
        if c.get("Type") in (0, 2) and c.get("Data"):
            text = c["Data"]
            for line in text.replace("\r\n", "\n").split("\n"):
                if line.upper().startswith("SEQUENCE:"):
                    try:
                        return int(line.split(":", 1)[1].strip())
                    except ValueError:
                        pass
    return 0
