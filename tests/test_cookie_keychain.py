"""Unit-Tests für cookie_auth.py und keychain.py."""

import base64
import json
import urllib.parse

import pytest

from proton_calendar_sync import keychain
from proton_calendar_sync.cookie_auth import CookieSession
from proton_calendar_sync.client import ProtonApiException


# --- bcrypt_b64encode ---


# REQ-003
def test_bcrypt_b64encode_known_vector():
    """Bekannter Vektor: bcrypt-base64 von 16 Bytes."""
    data = bytes(range(16))
    result = keychain.bcrypt_b64encode(data)
    #bcrypt-base64 verwendet anderes Alphabet als Standard-Base64
    assert len(result) == 22  # 16 Bytes → ceil(16/3)*4 = 22 chars (without padding)
    # Alle Zeichen müssen im bcrypt-Alphabet sein
    for c in result:
        assert c in keychain.B64_ALPHABET


# REQ-003
def test_bcrypt_b64encode_empty():
    assert keychain.bcrypt_b64encode(b"") == ""


# REQ-003
def test_bcrypt_b64encode_single_byte():
    result = keychain.bcrypt_b64encode(b"\x00")
    assert len(result) == 2
    assert result == ".."  # 0x00 → zwei Null-Zeichen im bcrypt-Alphabet


# --- derive_mailbox_password ---


# REQ-003
def test_derive_mailbox_password_deterministic():
    """Gleiche Input → gleiche Output (bcrypt ist deterministisch mit festem Salt)."""
    # Ein bekannter Salt (Standard-Base64, 16 Bytes)
    salt_bytes = bytes(range(16))
    salt_b64 = base64.standard_b64encode(salt_bytes).decode()
    pw1 = keychain.derive_mailbox_password("test-password", salt_b64)
    pw2 = keychain.derive_mailbox_password("test-password", salt_b64)
    assert pw1 == pw2
    assert len(pw1) == 31  # bcrypt-Hash ist 60 chars, [-31:] → 31 chars


# REQ-003
def test_derive_mailbox_password_different_salt():
    salt1 = base64.standard_b64encode(bytes(range(16))).decode()
    salt2 = base64.standard_b64encode(bytes(range(16, 32))).decode()
    pw1 = keychain.derive_mailbox_password("test-password", salt1)
    pw2 = keychain.derive_mailbox_password("test-password", salt2)
    assert pw1 != pw2


# REQ-003
def test_derive_mailbox_password_different_password():
    salt = base64.standard_b64encode(bytes(range(16))).decode()
    pw1 = keychain.derive_mailbox_password("password1", salt)
    pw2 = keychain.derive_mailbox_password("password2", salt)
    assert pw1 != pw2


# --- CookieSession ---


def _make_refresh_cookie(uid: str) -> str:
    """Erzeugt einen REFRESH-Cookie-Wert (URL-encodiertes JSON)."""
    data = {"UID": uid, "SessionID": "test-session"}
    return urllib.parse.quote(json.dumps(data))


# REQ-002
def test_cookie_session_extracts_uid():
    cookies = {
        "AUTH-uid": "some-auth-value",
        "REFRESH-uid": _make_refresh_cookie("test-uid-123"),
    }
    session = CookieSession(cookies)
    assert session.uid == "test-uid-123"


# REQ-002
def test_cookie_session_no_refresh_cookie_raises():
    cookies = {"AUTH-uid": "some-auth-value"}
    with pytest.raises(ProtonApiException, match="No REFRESH- cookie"):
        CookieSession(cookies)


# REQ-002
def test_cookie_session_cookie_header():
    cookies = {
        "AUTH-uid": "auth-value",
        "REFRESH-uid": _make_refresh_cookie("uid-123"),
    }
    session = CookieSession(cookies)
    header = session._cookie_header()
    assert "AUTH-uid=auth-value" in header
    assert "REFRESH-uid=" in header


# REQ-002
def test_cookie_session_properties():
    cookies = {"REFRESH-uid": _make_refresh_cookie("uid-456")}
    session = CookieSession(cookies, mailbox_password="test-pw")
    assert session.mailbox_password == "test-pw"
    assert session.cookies == cookies
    # cookies property returns a copy
    session.cookies["NEW"] = "value"
    assert "NEW" not in session._cookies


# --- seipd_total ---


# REQ-004
def test_seipd_total_short_form():
    from proton_calendar_sync.crypto import seipd_total
    # New-format packet, length < 192: 0xD2 0x05 ... → total = 2 + 5 = 7
    data = bytes([0xD2, 0x05, 0x01, 0x02, 0x03, 0x04, 0x05, 0xFF, 0xFF])
    assert seipd_total(data) == 7


# REQ-004
def test_seipd_total_two_byte_form():
    from proton_calendar_sync.crypto import seipd_total
    # New-format, length 192-223: 0xD2 0xC0 0x00 → 3 + ((0xC0-192)<<8) + 0 + 192
    # = 3 + 0 + 0 + 192 = 195
    data = bytes([0xD2, 0xC0, 0x00] + [0x00] * 300)
    assert seipd_total(data) == 195


# REQ-004
def test_seipd_total_five_byte_form():
    from proton_calendar_sync.crypto import seipd_total
    # New-format, length >= 255: 0xD2 0xFF <4-byte-length>
    data = bytes([0xD2, 0xFF, 0x00, 0x00, 0x01, 0x00] + [0x00] * 300)
    # length = 0x00000100 = 256, total = 6 + 256 = 262
    assert seipd_total(data) == 262


# REQ-004
def test_seipd_total_not_seipd():
    from proton_calendar_sync.crypto import seipd_total
    # Nicht SEIPD (erstes Byte != 0xD2) → ganze Länge
    data = bytes([0x85, 0x01, 0x02, 0x03])
    assert seipd_total(data) == 4


# REQ-004
def test_seipd_total_empty():
    from proton_calendar_sync.crypto import seipd_total
    assert seipd_total(b"") == 0
