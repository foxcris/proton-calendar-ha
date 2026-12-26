"""Auth-Flow-Klassifikation — Port von ProtonAuth.kt.

Reine Logik (netzwerkfrei): /auth/v4 Request-Erzeugung, ServerProof-Prüfung,
2FA/TOTP-Validierung, Token-Refresh-Klassifikation. HTTP selbst liegt in
``client.py`` (Add-on-Service).
"""

from __future__ import annotations

import base64
import secrets
from dataclasses import dataclass, field


@dataclass
class AuthResult:
    uid: str
    user_id: str
    access_token: str
    refresh_token: str
    scope: str
    # KeySalts aus /auth/v4 (ID → bcrypt-base64-Salt) für E2E-Key-Entschlüsselung
    key_salts: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class AuthInfo:
    """AuthInfo aus GET /auth/v4/info."""

    modulus: str  # base64
    salt: str  # base64
    server_ephemeral: str  # base64
    srp_session: str


@dataclass
class AuthRequest:
    username: str
    client_ephemeral: str  # base64
    client_proof: str  # base64
    srp_session: str


def build_auth_request(
    info: AuthInfo,
    username: str,
    password: str,
    client_secret: int | None = None,
) -> tuple[AuthRequest, bytes]:
    """Auth-Request aus AuthInfo erzeugen; Rückgabe: (request, erwarteter ServerProof)."""
    from proton_calendar_sync import srp

    proofs = srp.generate_proofs(
        username=username,
        password=password.encode("utf-8"),
        salt_b64=info.salt,
        modulus_b64=info.modulus,
        server_ephemeral_b64=info.server_ephemeral,
        client_secret=client_secret,
    )
    req = AuthRequest(
        username=username,
        client_ephemeral=base64.standard_b64encode(proofs.client_ephemeral).decode("ascii"),
        client_proof=base64.standard_b64encode(proofs.client_proof).decode("ascii"),
        srp_session=info.srp_session,
    )
    return req, proofs.expected_server_proof


def verify_server_proof(expected: bytes, server_proof_b64: str) -> bool:
    actual = base64.standard_b64decode(server_proof_b64)
    return actual == expected


# --- 2FA / TOTP ---


def normalize_two_factor_code(raw: str) -> str:
    """TOTP (6 Ziffern) oder Recovery-Code (6-64 Zeichen [0-9A-Za-z-]) normalisieren."""
    code = raw.strip().replace(" ", "")
    if not code:
        raise ValueError("Code darf nicht leer sein")
    if not 6 <= len(code) <= 64:
        raise ValueError(f"Code muss 6-64 Zeichen haben (hat {len(code)})")
    if not all(c.isdigit() or c.isalpha() or c == "-" for c in code):
        raise ValueError("Code enthält ungültige Zeichen")
    if len(code) == 6 and not all(c.isdigit() for c in code):
        raise ValueError("6-stelliger TOTP-Code muss aus Ziffern bestehen")
    return code


# --- Token-Refresh ---


def build_refresh_request(uid: str, refresh_token: str) -> dict:
    """POST /auth/v4/refresh Body (go-proton-api authRefresh)."""
    state = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    return {
        "Uid": uid,
        "RefreshToken": refresh_token,
        "ResponseType": "token",
        "GrantType": "refresh_token",
        "RedirectURI": "https://protonmail.com/upgrade",
        "State": state,
    }


def classify_refresh_response(
    api_code: int,
    error: str,
    access_token: str | None,
    refresh_token: str | None,
    uid: str | None,
    user_id: str | None,
    scope: str | None,
) -> tuple[AuthResult | None, str | None]:
    """Refresh-Antwort klassifizieren. Rückgabe: (AuthResult, None) oder (None, Fehlermeldung)."""
    if api_code != 1000:
        return None, error or f"Token-Refresh fehlgeschlagen (Code {api_code})"
    if access_token:
        return (
            AuthResult(
                uid=uid or "",
                user_id=user_id or "",
                access_token=access_token,
                refresh_token=refresh_token or "",
                scope=scope or "",
            ),
            None,
        )
    return None, f"Refresh-Antwort ohne AccessToken (Code {api_code})"


def classify_auth_response(
    api_code: int,
    error: str,
    two_fa_enabled: int,
    access_token: str | None,
    refresh_token: str | None,
    uid: str | None,
    user_id: str | None,
    scope: str | None,
    server_proof_b64: str | None,
    expected_server_proof: bytes,
    srp_session: str,
    key_salts: list[tuple[str, str]] | None = None,
) -> tuple[str, AuthResult | None, str | None]:
    """Auth-Antwort klassifizieren.

    Rückgabe: (status, result, message) mit status in
    {"success", "twofactor_required", "failure"}. ServerProof wird geprüft,
    sobald das Feld vorhanden ist (auch bei 2FA-Pflicht).
    """
    if api_code != 1000:
        return "failure", None, error or f"Auth fehlgeschlagen (Code {api_code})"
    if server_proof_b64 is not None and not verify_server_proof(expected_server_proof, server_proof_b64):
        return "failure", None, "Ungültiger ServerProof — MITM-Verdacht!"
    if two_fa_enabled != 0:
        return "twofactor_required", srp_session, None
    if access_token and refresh_token:
        return (
            "success",
            AuthResult(
                uid=uid or "",
                user_id=user_id or "",
                access_token=access_token,
                refresh_token=refresh_token,
                scope=scope or "",
                key_salts=key_salts or [],
            ),
            None,
        )
    return "failure", None, f"Unbekannte Auth-Antwort (kein Token, kein 2FA) (Code {api_code})"
