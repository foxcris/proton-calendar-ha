"""Session-Refresh-Tests (REQ-024): Cookie-Auth-Pfad im Calendar-Client
refreshed bei 401 einmalig und wiederholt den Request — ohne Retry-Loop.

HTTP-Schicht via httpx.MockTransport gemockt; CookieSession gefakt.
"""

import httpx
import pytest

from proton_calendar_sync.client import ProtonCalendarClient, ProtonApiException


class FakeCookieSession:
    """CookieSession-Ersatz: zählendes refresh(), umschaltbarer Header."""

    def __init__(self, always_expired: bool = False):
        self.refreshed = 0
        self.always_expired = always_expired

    def _headers(self, appversion="AV"):
        marker = "expired" if (self.refreshed == 0 or self.always_expired) else "fresh"
        return {"Cookie": f"session={marker}", "x-pm-uid": "uid-1"}

    def refresh(self):
        self.refreshed += 1


def _client(session: FakeCookieSession, handler) -> ProtonCalendarClient:
    c = ProtonCalendarClient(access_token="", uid="uid-1", http=httpx.Client(transport=httpx.MockTransport(handler)))
    c._cookie_session = session
    return c


def test_401_refreshes_session_and_retries(monkeypatch=None):
    """401 → einmal refresh() → Retry erfolgreich."""
    session = FakeCookieSession()

    def handler(request: httpx.Request) -> httpx.Response:
        if "session=expired" in request.headers.get("Cookie", ""):
            return httpx.Response(401)
        return httpx.Response(200, json={"ok": True})

    c = _client(session, handler)
    out = c._request("GET", "calendar/v1")
    assert out == {"ok": True}
    assert session.refreshed == 1


def test_non_401_raises_without_refresh():
    """Fehler ≠ 401 → Exception wie bisher, kein refresh()."""
    session = FakeCookieSession()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    c = _client(session, handler)
    with pytest.raises(ProtonApiException) as exc:
        c._request("GET", "calendar/v1")
    assert exc.value.http_code == 500
    assert session.refreshed == 0


def test_401_after_refresh_raises_without_loop():
    """Auch nach Refresh 401 → Exception, refresh() nur genau 1× (kein Loop)."""
    session = FakeCookieSession(always_expired=True)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401)

    c = _client(session, handler)
    with pytest.raises(ProtonApiException) as exc:
        c._request("GET", "calendar/v1")
    assert exc.value.http_code == 401
    assert session.refreshed == 1
