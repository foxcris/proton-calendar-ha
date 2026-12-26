"""Tests für den Add-on-REST-Server (Proton-Client gemockt, SQLite in tmp)."""

import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "addon", "proton-calendar"))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("API_TOKEN", "test-token-123")
    monkeypatch.setenv("PROTON_USERNAME", "u")
    monkeypatch.setenv("PROTON_PASSWORD", "p")
    monkeypatch.setenv("SYNC_INTERVAL_SECONDS", "3600")
    import importlib
    import server as srv
    importlib.reload(srv)
    srv.API_TOKEN = "test-token-123"
    srv.DB_PATH = str(tmp_path / "store.db")
    srv.init_db()
    # login/sync mocken — kein Netzwerk im Test
    monkeypatch.setattr(srv, "proton_login", lambda: None)
    with TestClient(srv.app) as c:
        yield c, srv


AUTH = {"Authorization": "Bearer test-token-123"}


# REQ-011
def test_health_requires_auth(client):
    c, _ = client
    assert c.get("/api/health").status_code == 401
    assert c.get("/api/health", headers=AUTH).status_code == 200


# REQ-010 / REQ-012
def test_calendars_and_events_crud(client):
    c, srv = client
    with srv._db() as conn:
        conn.execute(
            "INSERT INTO calendars VALUES ('cal-1','Persönlich','#FF009688')"
        )
        conn.execute(
            "INSERT INTO events VALUES ('local-1','cal-1','uid-1','Zahnarzt',NULL,NULL,"
            "1767789600000,1767793200000,0,NULL,'[]','[]','[]',0,0,0)"
        )
    cals = c.get("/api/calendars", headers=AUTH).json()
    assert cals[0]["name"] == "Persönlich"
    evs = c.get("/api/calendars/cal-1/events", headers=AUTH).json()
    assert evs[0]["title"] == "Zahnarzt"

    # create
    r = c.post("/api/calendars/cal-1/events", headers=AUTH, json={
        "title": "Neu", "start_ms": 1000, "end_ms": 2000,
    })
    assert r.status_code == 200
    lid = r.json()["local_id"]
    with srv._db() as conn:
        row = conn.execute("SELECT dirty FROM events WHERE local_id=?", (lid,)).fetchone()
        assert row["dirty"] == 1  # lokal dirty → wird beim Sync zu Proton gespielt

    # delete
    assert c.delete(f"/api/events/{lid}", headers=AUTH).status_code == 200
    with srv._db() as conn:
        assert conn.execute("SELECT COUNT(*) c FROM events WHERE local_id=?", (lid,)).fetchone()["c"] == 0


# REQ-010
def test_event_window_filter(client):
    c, srv = client
    with srv._db() as conn:
        conn.execute("INSERT INTO calendars VALUES ('cal-1','C',NULL)")
        conn.execute(
            "INSERT INTO events VALUES ('e1','cal-1','u1','Alt',NULL,NULL,1000,2000,0,NULL,'[]','[]','[]',0,0,0)"
        )
    evs = c.get("/api/calendars/cal-1/events", headers=AUTH, params={"start_ms": 5000, "end_ms": 9000}).json()
    assert evs == []  # Event liegt vor dem Fenster


# Regression: CreateLocal-Insert braucht 16 Bindings für 16 Spalten (15?-Bug)
def test_local_to_row_insert_matches_schema(tmp_path, monkeypatch):
    monkeypatch.setenv('DATA_DIR', str(tmp_path))
    import importlib
    import server as srv
    importlib.reload(srv)
    srv.init_db()
    from proton_calendar_sync.models import LocalEvent
    e = LocalEvent(local_id='l1', title='t', description=None, location=None,
                   start_ms=0, end_ms=1)
    row = srv.local_to_row(e, 'cal1', 'uid1', 0)
    assert len(row) == 16
    with srv._db() as conn:
        conn.execute(
            'INSERT OR REPLACE INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', row)
        assert conn.execute('SELECT dirty FROM events WHERE local_id=?', ('l1',)).fetchone()[0] == 0
