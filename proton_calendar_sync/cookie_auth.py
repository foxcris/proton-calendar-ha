"""Cookie-based authentication — alternative to SRP password login.

The user copies the AUTH-/REFRESH- cookies once from the browser DevTools
(Application → Cookies) into the add-on configuration. The add-on then
refreshes the session autonomously via POST /auth/refresh.

Live-verified (2026-12-22): Full Scope, all APIs reachable.

SECURITY: Cookie values are never logged or written to disk in the repo.
They live only in memory (add-on options / environment).
"""

from __future__ import annotations

import json
import urllib.parse

import httpx

from proton_calendar_sync.client import (
    ACCEPT,
    CONTENT_TYPE,
    PM_LOCALE,
    USER_AGENT,
    ProtonApiException,
)

AUTH_BASE = "https://account.proton.me/api"

# App versions (live-verified, Dec 2026)
AV_ACCOUNT = "web-account@5.7.0"
AV_CALENDAR = "web-calendar@5.0.146.5"


class CookieSession:
    """Manages Proton session cookies with autonomous refresh."""

    def __init__(
        self,
        cookies: dict[str, str],
        mailbox_password: str = "",
        http: httpx.Client | None = None,
    ):
        # cookies: {name: value} copied from browser DevTools
        # mailbox_password: for the key chain (not needed for auth itself)
        self._cookies = dict(cookies)
        self._mailbox_password = mailbox_password
        self._http = http or httpx.Client(timeout=30.0)
        self._uid = self._extract_uid()

    def _extract_uid(self) -> str:
        """Extract UID from the REFRESH- cookie (URL-decoded JSON)."""
        for name, value in self._cookies.items():
            if name.startswith("REFRESH-"):
                try:
                    data = json.loads(urllib.parse.unquote(value))
                    return data.get("UID", "")
                except (json.JSONDecodeError, ValueError):
                    continue
        raise ProtonApiException(
            "No REFRESH- cookie found — setup incomplete?"
        )

    def _cookie_header(self) -> str:
        return "; ".join(f"{k}={v}" for k, v in self._cookies.items())

    def _headers(self, appversion: str = AV_ACCOUNT) -> dict:
        return {
            "Content-Type": CONTENT_TYPE,
            "Accept": ACCEPT,
            "User-Agent": USER_AGENT,
            "x-pm-appversion": appversion,
            "x-pm-locale": PM_LOCALE,
            "x-pm-uid": self._uid,
            "Cookie": self._cookie_header(),
        }

    def refresh(self) -> dict:
        """POST /auth/refresh → returns rotated cookies from Set-Cookie.

        IMPORTANT: Cookie values are taken 1:1 from Set-Cookie (no unquote/quote!).
        Double-encoding breaks the session.
        """
        body = {"ResponseType": "token", "GrantType": "refresh_token"}
        resp = self._http.post(
            f"{AUTH_BASE}/auth/refresh",
            json=body,
            headers=self._headers(),
        )
        if resp.status_code != 200:
            raise ProtonApiException(
                f"auth/refresh -> HTTP {resp.status_code}: {resp.text[:200]}",
                resp.status_code,
            )
        data = resp.json()
        if data.get("Code") != 1000:
            raise ProtonApiException(
                f"auth/refresh Code={data.get('Code')}: {data.get('Error', '')}",
                api_code=data.get("Code", -1),
            )
        # Extract rotated cookies from Set-Cookie headers
        new_cookies = {}
        for header, value in resp.headers.multi_items():
            if header.lower() == "set-cookie":
                # "NAME=VALUE; Path=/; ..."
                pair = value.split(";", 1)[0]
                if "=" in pair:
                    name, val = pair.split("=", 1)
                    new_cookies[name.strip()] = val.strip()
        if new_cookies:
            self._cookies.update(new_cookies)
            self._uid = self._extract_uid()
        return data

    def get(self, path: str, appversion: str = AV_ACCOUNT) -> dict:
        resp = self._http.get(
            f"{AUTH_BASE}/{path}",
            headers=self._headers(appversion),
        )
        if resp.status_code != 200:
            raise ProtonApiException(
                f"GET {path} -> HTTP {resp.status_code}: {resp.text[:200]}",
                resp.status_code,
            )
        return resp.json()

    @property
    def cookies(self) -> dict[str, str]:
        return dict(self._cookies)

    @property
    def uid(self) -> str:
        return self._uid

    @property
    def mailbox_password(self) -> str:
        return self._mailbox_password
