"""Proton SRP (auth/v4) — Python port of ProtonSrp.kt (proton-calendar-local-sync).



Wire byte order is LITTLE-endian with fixed width (bitLength/8); internal
math uses Python ints (arbitrary precision, big-endian). Known-answer tests
run against the official ProtonMail/go-srp v0.0.7 vectors (tests/test_srp.py).

Notes on bcrypt:
- pyca/bcrypt (actively maintained) is used. It does not accept the ``$2y$``
  prefix, but 2a/2b/2y are output-identical variants for the same salt+password,
  so ``$2b$10$`` is used internally and the 60-char MCF string is equivalent.
- ``bcrypt_base64_encode`` port of the Kotlin ``bcryptBase64`` (custom alphabet,
  no padding).
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass

import bcrypt


def expand_hash(data: bytes) -> bytes:
    """SHA-512(data‖0) ‖ SHA-512(data‖1) ‖ SHA-512(data‖2) ‖ SHA-512(data‖3) → 256 Bytes."""
    out = b""
    for i in range(4):
        out += hashlib.sha512(data + bytes([i])).digest()
    return out


def to_wire_le(n: int, bit_length: int = 2048) -> bytes:
    """BigInteger → little-endian, feste Breite (bitLength/8 Bytes)."""
    size = bit_length // 8
    be = n.to_bytes((n.bit_length() + 7) // 8 or 1, "big")
    be = be[-size:] if len(be) > size else be
    out = bytearray(size)
    out[: len(be)] = be[::-1]
    return bytes(out)


def from_wire_le(wire: bytes) -> int:
    """little-endian (Wire) → BigInteger."""
    return int.from_bytes(wire[::-1], "big")


_BCRYPT_ALPHABET = "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def bcrypt_base64_encode(data: bytes) -> str:
    """bcrypt-Base64 (eigenes Alphabet, ohne Padding) — Port der Kotlin-Funktion."""
    out = []
    for i in range(0, len(data) - 2, 3):
        v = (data[i] << 16) | (data[i + 1] << 8) | data[i + 2]
        out.append(_BCRYPT_ALPHABET[(v >> 18) & 63])
        out.append(_BCRYPT_ALPHABET[(v >> 12) & 63])
        out.append(_BCRYPT_ALPHABET[(v >> 6) & 63])
        out.append(_BCRYPT_ALPHABET[v & 63])
    rem = len(data) % 3
    if rem == 1:
        v = data[-1] << 16
        out += [_BCRYPT_ALPHABET[(v >> 18) & 63], _BCRYPT_ALPHABET[(v >> 12) & 63]]
    elif rem == 2:
        v = (data[-2] << 16) | (data[-1] << 8)
        out += [_BCRYPT_ALPHABET[(v >> 18) & 63], _BCRYPT_ALPHABET[(v >> 12) & 63], _BCRYPT_ALPHABET[(v >> 6) & 63]]
    return "".join(out)


def normalize_password(password: bytes) -> bytes:
    """Passwörter > 72 Bytes: SHA-512-Pre-Hash vor bcrypt (Verhalten der offiziellen Clients)."""
    return hashlib.sha512(password).digest() if len(password) > 72 else password


def _bcrypt_mcf(password: bytes, salt: bytes) -> str:
    """60-Zeichen-MCF-String ($2y$10$…).

    pyca/bcrypt akzeptiert das ``$2y$``-Präfix; gegen die offiziellen go-srp-
    Vektoren verifiziert (tests/test_srp.py): nur ``$2y$`` + Passwort ohne
    angehängtes Null-Byte liefert den erwarteten Hash (Kotlin VERSION_2Y).
    """
    encoded_salt = bcrypt_base64_encode(salt)[:22]
    crypted = bcrypt.hashpw(normalize_password(password), b"$2y$10$" + encoded_salt.encode("ascii"))
    return crypted.decode("ascii")


def hash_password_v3(password: bytes, salt: bytes, modulus: bytes) -> bytes:
    """Port von hashPasswordV3: expandHash(bcryptMCF ‖ modulus) → 256 Bytes (x).

    ``salt`` ist der rohe 16-Byte-Salt aus der AuthInfo; der encoded Salt
    ``bcryptBase64(salt + "proton")[:22]`` ist ein No-op-Roundtrip und
    entspricht exakt ``bcryptBase64(salt)`` (22 Zeichen = 16 Bytes).
    """
    crypted = _bcrypt_mcf(password, salt + b"proton")
    return expand_hash(crypted.encode("ascii") + modulus)


def mailbox_password(password: bytes, key_salt_b64: str) -> str:
    """Mailbox-Passphrase (go-srp): **letzte 31 Zeichen** des 60-Byte-MCF.

    Port von ``ProtonSrp.mailboxPassword``. ``key_salt_b64`` ist Standard-Base64
    der rohen Salt-Bytes (KeySalt aus /auth/v4 bzw. /keys/salts — zum primären
    User-Key wählen, nicht den ersten KeySalts-Eintrag).
    """
    salt_bytes = base64.standard_b64decode(key_salt_b64)
    mcf = _bcrypt_mcf(password, salt_bytes)
    return mcf[-31:]


@dataclass
class Proofs:
    client_ephemeral: bytes
    client_proof: bytes
    expected_server_proof: bytes


def generate_proofs(
    username: str,
    password: bytes,
    salt_b64: str,
    modulus_b64: str,
    server_ephemeral_b64: str,
    bit_length: int = 2048,
    client_secret: int | None = None,
) -> Proofs:
    """SRP-Proofs (Client-Seite) für auth/v4 — Port von ``generateProofs``.

    ``client_secret`` nur für Tests (go-srp-KAT: 256 × 0x42), sonst 256-Bit-Zufall.
    """
    del username  # Teil der Signatur-Parität mit Kotlin; geht nicht in die Proofs ein
    salt = base64.standard_b64decode(salt_b64)
    modulus_bytes = base64.standard_b64decode(modulus_b64)
    b_bytes = base64.standard_b64decode(server_ephemeral_b64)

    n = from_wire_le(modulus_bytes)
    b = from_wire_le(b_bytes)
    x = from_wire_le(hash_password_v3(password, salt, modulus_bytes))

    g = 2
    k = from_wire_le(expand_hash(to_wire_le(g, bit_length) + to_wire_le(n, bit_length))) % n

    a = client_secret if client_secret is not None else secrets.randbits(256) | (1 << 255)
    big_a = pow(g, a, n)
    a_wire = to_wire_le(big_a, bit_length)
    b_wire = to_wire_le(b, bit_length)

    u = from_wire_le(expand_hash(a_wire + b_wire))
    base = (b - k * pow(g, x, n)) % n
    exponent = (u * x + a) % (n - 1)
    s = pow(base, exponent, n)
    s_wire = to_wire_le(s, bit_length)

    client_proof = expand_hash(a_wire + b_wire + s_wire)
    server_proof = expand_hash(a_wire + client_proof + s_wire)
    return Proofs(client_ephemeral=a_wire, client_proof=client_proof, expected_server_proof=server_proof)
