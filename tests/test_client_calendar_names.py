"""Client-Test: Kalendername aus Members[], wenn das Calendar-Objekt keinen
Name trägt (REQ-023 — in HA erschienen sonst die Calendar-IDs als Namen).

gpg-unabhängig: nur die HTTP-Schicht (_request) wird gemockt.
"""

from proton_calendar_sync.client import ProtonCalendarClient
from proton_calendar_sync.models import ProtonCalendar


def _client_with(monkeypatch, responses):
    """Client bauen und _request gegen eine Pfad-Tabelle tauschen."""
    # Dummy-Session-Werte — die HTTP-Schicht ist ohnehin gemockt
    c = ProtonCalendarClient(access_token="test-token", uid="test-uid")
    calls = []

    def fake_request(method, path, **kwargs):
        calls.append((method, path))
        if path in responses:
            return responses[path]
        raise AssertionError(f"unerwarteter Pfad: {path}")

    monkeypatch.setattr(c, "_request", fake_request)
    return c, calls


def test_name_from_members_when_calendar_has_no_name(monkeypatch):
    """Calendar-Objekt ohne Name → Anzeigename aus Members[].Name."""
    c, calls = _client_with(monkeypatch, {
        "calendar/v1": {"Calendars": [{"ID": "cal1", "Color": "#123456"}]},
        "calendar/v1/cal1/members": {"Members": [
            {"ID": "m1", "Name": "Privat", "Email": "x@example.com"},
        ]},
    })
    out = c.list_calendars()
    assert out == [ProtonCalendar(id="cal1", name="Privat", color="#123456")]
    # Members wurden nachgeladen
    assert ("GET", "calendar/v1/cal1/members") in calls


def test_name_falls_back_to_id_when_no_member_name(monkeypatch):
    """Weder Calendar.Name noch Member.Name → Fallback bleibt die ID."""
    c, _ = _client_with(monkeypatch, {
        "calendar/v1": {"Calendars": [{"ID": "cal2"}]},
        "calendar/v1/cal2/members": {"Members": [{"ID": "m1", "Name": ""}]},
    })
    out = c.list_calendars()
    assert out == [ProtonCalendar(id="cal2", name="cal2", color=None)]


def test_name_from_calendar_object_preferred(monkeypatch):
    """Hat das Calendar-Objekt einen Namen, wird kein Members-Call gemacht."""
    c, calls = _client_with(monkeypatch, {
        "calendar/v1": {"Calendars": [{"ID": "cal3", "Name": "Familie"}]},
    })
    out = c.list_calendars()
    assert out == [ProtonCalendar(id="cal3", name="Familie", color=None)]
    assert not any("members" in p for _, p in calls)
