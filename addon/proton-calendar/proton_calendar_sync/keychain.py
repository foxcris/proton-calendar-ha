"""Key chain: mailboxPassword → User-Key → Address-Passphrase → Calendar-Passphrase.

Port of the Kotlin logic from LoginActivity.kt (setupEncryptionKey) and
ProtonSrp.kt (mailboxPassword / bcryptBase64).

Live-verified (2026-12-22): full chain walkthrough with a real account.
"""

from __future__ import annotations

import base64

import bcrypt

from proton_calendar_sync import crypto

B64_ALPHABET = "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def bcrypt_b64encode(data: bytes) -> str:
    """bcrypt-specific Base64 encoding (OpenBSD alphabet, no padding)."""
    out = []
    for i in range(0, len(data), 3):
        chunks = data[i : i + 3]
        n = len(chunks)
        b0 = chunks[0]
        b1 = chunks[1] if n > 1 else 0
        b2 = chunks[2] if n > 2 else 0
        out.append(B64_ALPHABET[(b0 >> 2) & 0x3F])
        out.append(B64_ALPHABET[((b0 & 0x03) << 4) | ((b1 >> 4) & 0x0F)])
        if n > 1:
            out.append(B64_ALPHABET[((b1 & 0x0F) << 2) | ((b2 >> 6) & 0x03)])
        if n > 2:
            out.append(B64_ALPHABET[b2 & 0x3F])
    return "".join(out)


def derive_mailbox_password(mailbox_password: str, key_salt_b64: str) -> str:
    """mailboxPass = bcrypt(mailboxPassword, salt)[-31:] — port of ProtonSrp.kt.

    Args:
        mailbox_password: The mailbox-specific password (NOT the login password!)
        key_salt_b64: KeySalt from core/v4/keys/salts (standard Base64)

    Returns:
        mailboxPass (31 chars) for decrypting the User-Key
    """
    raw_salt = base64.standard_b64decode(key_salt_b64 + "=" * (-len(key_salt_b64) % 4))
    salt_string = f"$2y$10${bcrypt_b64encode(raw_salt)[:22]}"
    return bcrypt.hashpw(mailbox_password.encode(), salt_string.encode()).decode()[-31:]


def unlock_address_passphrase(
    user_private_key_armored: str,
    address_key_token_armored: str,
    mailbox_pass: str,
) -> str:
    """Unlock User-Key → decrypt Address-Token → Address-Passphrase.

    Args:
        user_private_key_armored: Primary UserKey PrivateKey (armored)
        address_key_token_armored: AddressKey.Token (armored, from core/v4/addresses)
        mailbox_pass: From derive_mailbox_password()

    Returns:
        Address-Passphrase (64 chars)
    """
    with crypto.GpgKeyring(user_private_key_armored, mailbox_pass) as kr:
        return kr.decrypt_armored(address_key_token_armored).decode("utf-8")


def unlock_calendar_passphrase(
    address_private_key_armored: str,
    address_passphrase: str,
    member_passphrase_armored: str,
) -> str:
    """Unlock Address-Key → decrypt MemberPassphrase → Calendar-Passphrase.

    Args:
        address_private_key_armored: AddressKey.PrivateKey (armored)
        address_passphrase: From unlock_address_passphrase()
        member_passphrase_armored: MemberPassphrases[].Passphrase (armored)

    Returns:
        Calendar-Passphrase (44 chars, Base64)
    """
    with crypto.GpgKeyring(address_private_key_armored, address_passphrase) as kr:
        return kr.decrypt_armored(member_passphrase_armored).decode("utf-8")
