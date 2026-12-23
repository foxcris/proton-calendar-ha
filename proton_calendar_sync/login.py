"""Proton Login-Flow — verifiziert live (2026-12-23).

Flow (aus Web-App-Requests extrahiert):
1. POST /api/auth/v4/sessions (x-enforce-unauthsession) → UID, AccessToken, RefreshToken
2. POST /api/auth/v4/cookies → setzt AUTH-/REFRESH-Cookies
3. POST /api/auth/v4/info (x-pm-uid) → Modulus, Salt, ServerEphemeral, SRPSession
4. SRP-Proofs generieren (lokal)
5. POST /api/core/v4/auth → SRP-Login (Scopes: self, parent, user, twofactor)
6. POST /api/auth/v4/2fa mit TOTP → volle Scopes (full, locked, calendar, ...)

Header (wichtig!):
- x-pm-appversion: web-account@5.8.1
- x-pm-locale: en_US
- referer: https://calendar.proton.me/login
- content-type: application/json
- accept: application/vnd.protonmail.v1+json

WICHTIG: Cookies müssen zwischen den Schritten mitgeschickt werden!
Die AUTH-/REFRESH-Cookies werden nach Schritt 2 gesetzt und sind nötig
für Schritt 3+ (sonst 401).
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field

import httpx

from proton_calendar_sync import srp
from proton_calendar_sync.client import ProtonApiException, totp_code

BASE = "https://account.proton.me/api"

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/161.0.0.0 Safari/537.36"
)
AV = "web-account@5.8.1"
LOCALE = "en_US"
ACCEPT = "application/vnd.protonmail.v1+json"
CONTENT_TYPE = "application/json"
REFERER = "https://calendar.proton.me/login"


@dataclass
class LoginResult:
    """Ergebnis des Login-Flows."""

    uid: str
    user_id: str
    access_token: str
    refresh_token: str
    scopes: list[str] = field(default_factory=list)
    cookies: dict[str, str] = field(default_factory=dict)
    key_salts: list[tuple[str, str]] = field(default_factory=list)


def _b64e(b: bytes) -> str:
    return base64.standard_b64encode(b).decode("ascii")


def _extract_clearsign(clearsign: str) -> str:
    """Base64-Payload aus clearsigned PGP-Block extrahieren."""
    lines = clearsign.splitlines()
    start = next(
        (i for i, l in enumerate(lines) if l == "-----BEGIN PGP SIGNATURE-----"),
        len(lines),
    )
    body = [
        l
        for l in lines[:start]
        if l.strip()
        and not l.startswith("-----")
        and not l.startswith("Hash:")
        and not l.startswith("Comment:")
    ]
    return "".join(body)


def _base_headers() -> dict:
    return {
        "Content-Type": CONTENT_TYPE,
        "Accept": ACCEPT,
        "User-Agent": UA,
        "x-pm-appversion": AV,
        "x-pm-locale": LOCALE,
        "Referer": REFERER,
        # Chrome-Client-Hints (werden von Browsern automatisch gesendet)
        "sec-ch-ua": '"Chromium";v="161", "Not;A=Brand";v="24"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Linux"',
    }


def login(
    username: str,
    password: str,
    totp_seed: str = "",
    http: httpx.Client | None = None,
) -> LoginResult:
    """Vollständiger Login-Flow mit 2FA.

    Args:
        username: Proton-Benutzername (E-Mail)
        password: Login-Passwort
        totp_seed: Base32-TOTP-Seed (für 2FA, optional falls kein 2FA)
        http: Optional httpx.Client (für Tests)

    Returns:
        LoginResult mit UID, Tokens, Scopes, Cookies, KeySalts

    Raises:
        ProtonApiException bei Login-Fehler
    """
    client = http or httpx.Client(timeout=30.0, cookies=httpx.Cookies())
    headers = _base_headers()

    # Schritt 1: Unauthentifizierte Session
    resp = client.post(
        f"{BASE}/auth/v4/sessions",
        json={},
        headers={**headers, "x-enforce-unauthsession": "true"},
    )
    if resp.status_code != 200:
        raise ProtonApiException(
            f"auth/v4/sessions -> HTTP {resp.status_code}: {resp.text[:200]}",
            resp.status_code,
        )
    data = resp.json()
    if data.get("Code") != 1000:
        raise ProtonApiException(
            f"auth/v4/sessions Code={data.get('Code')}: {data.get('Error', '')}",
            api_code=data.get("Code", -1),
        )
    uid = data.get("UID", "")
    access_token = data.get("AccessToken", "")
    refresh_token = data.get("RefreshToken", "")
    if not uid:
        raise ProtonApiException("auth/v4/sessions: keine UID erhalten")

    # Schritt 1b: Cookies setzen (AUTH-/REFRESH-Cookies)
    resp = client.post(
        f"{BASE}/auth/v4/cookies",
        json={
            "UID": uid,
            "ResponseType": "token",
            "GrantType": "refresh_token",
            "RefreshToken": refresh_token,
            "RedirectURI": "https://protonmail.com",
            "Persistent": 0,
            "State": "test",
        },
        headers={
            **headers,
            "x-pm-uid": uid,
            "Authorization": f"Bearer {access_token}",
        },
    )
    if resp.status_code != 200:
        raise ProtonApiException(
            f"auth/v4/cookies -> HTTP {resp.status_code}: {resp.text[:200]}",
            resp.status_code,
        )

    # Schritt 2: auth/v4/info für SRP
    resp = client.post(
        f"{BASE}/auth/v4/info",
        json={"Username": username, "Intent": "Auto"},
        headers={**headers, "x-pm-uid": uid},
    )
    if resp.status_code != 200:
        raise ProtonApiException(
            f"auth/v4/info -> HTTP {resp.status_code}: {resp.text[:200]}",
            resp.status_code,
        )
    data = resp.json()
    if data.get("Code") != 1000:
        raise ProtonApiException(
            f"auth/v4/info Code={data.get('Code')}: {data.get('Error', '')}",
            api_code=data.get("Code", -1),
        )
    modulus = _extract_clearsign(data["Modulus"])
    salt = data["Salt"]
    server_ephemeral = data["ServerEphemeral"]
    srp_session = data["SRPSession"]

    # Schritt 3: SRP-Proofs generieren
    proofs = srp.generate_proofs(
        username=username,
        password=password.encode("utf-8"),
        salt_b64=salt,
        modulus_b64=modulus,
        server_ephemeral_b64=server_ephemeral,
    )

    # Schritt 4: core/v4/auth (SRP-Login)
    resp = client.post(
        f"{BASE}/core/v4/auth",
        json={
            "Username": username,
            "ClientEphemeral": _b64e(proofs.client_ephemeral),
            "ClientProof": _b64e(proofs.client_proof),
            "SRPSession": srp_session,
            "PersistentCookies": 0,
        },
        headers={
            **headers,
            "x-pm-uid": uid,
            "Authorization": f"Bearer {access_token}",
        },
    )
    if resp.status_code != 200:
        raise ProtonApiException(
            f"core/v4/auth -> HTTP {resp.status_code}: {resp.text[:200]}",
            resp.status_code,
        )
    data = resp.json()
    if data.get("Code") != 1000:
        raise ProtonApiException(
            f"core/v4/auth Code={data.get('Code')}: {data.get('Error', '')}",
            api_code=data.get("Code", -1),
        )

    scopes = data.get("Scopes", [])
    user_id = data.get("UserID", "")
    two_factor = data.get("TwoFactor", 0) or data.get("2FA", {}).get("Enabled", 0)

    # Schritt 5: 2FA falls erforderlich
    if two_factor == 1:
        if not totp_seed:
            raise ProtonApiException(
                "2FA erforderlich aber kein TOTP Seed konfiguriert",
                api_code=9001,
            )
        code = totp_code(totp_seed)
        resp = client.post(
            f"{BASE}/auth/v4/2fa",
            json={"TwoFactorCode": code, "SRPSession": srp_session},
            headers={
                **headers,
                "x-pm-uid": uid,
                "Authorization": f"Bearer {access_token}",
            },
        )
        if resp.status_code != 200:
            raise ProtonApiException(
                f"auth/v4/2fa -> HTTP {resp.status_code}: {resp.text[:200]}",
                resp.status_code,
            )
        data = resp.json()
        if data.get("Code") != 1000:
            raise ProtonApiException(
                f"auth/v4/2fa Code={data.get('Code')}: {data.get('Error', '')}",
                api_code=data.get("Code", -1),
            )
        scopes = data.get("Scopes", scopes)

    # Schritt 6: KeySalts abrufen (mit Cookies)
    key_salts: list[tuple[str, str]] = []
    try:
        resp = client.get(
            f"{BASE}/core/v4/keys/salts",
            headers={**headers, "x-pm-uid": uid},
        )
        if resp.status_code == 200:
            salts = resp.json().get("KeySalts", [])
            key_salts = [
                (s.get("ID", ""), s.get("KeySalt", ""))
                for s in salts
                if s.get("KeySalt")
            ]
    except Exception:
        pass  # KeySalts sind optional — können auch später abgerufen werden

    # Cookies extrahieren
    cookies = {c.name: c.value for c in client.cookies.jar}

    return LoginResult(
        uid=uid,
        user_id=user_id,
        access_token=access_token,
        refresh_token=refresh_token,
        scopes=scopes,
        cookies=cookies,
        key_salts=key_salts,
    )
