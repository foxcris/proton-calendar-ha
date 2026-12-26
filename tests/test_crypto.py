"""Roundtrip-Tests für crypto.py — mit selbst generiertem PGP-Schlüssel (gpg).

Entspricht ProtonCryptoTest.kt (voller Roundtrip in beide Richtungen mit
eigenem Schlüssel): encrypt → split → decrypt, sign → verify, rekey via
Session-Key.
"""

import shutil
import subprocess
import tempfile

import pytest

from proton_calendar_sync import crypto

gpg = pytest.mark.skipif(shutil.which("gpg") is None, reason="gpg not installed")


@pytest.fixture(scope="module")
def keyring():
    """Selbst generierter Curve25519-Schlüssel (wie Proton: X25519/Ed25519)."""
    tmp = tempfile.TemporaryDirectory(prefix="pcls-test-gpg-")
    env_home = tmp.name
    passphrase = "test-passphrase-123"
    batch = """
%no-protection
Key-Type: eddsa
Key-Curve: ed25519
Subkey-Type: ecdh
Subkey-Curve: cv25519
Name-Real: PCLS Test
Name-Email: test@pcls.local
Expire-Date: 0
%commit
"""
    r = subprocess.run(
        ["gpg", "--batch", "--pinentry-mode", "loopback", "--gen-key"],
        env={"GNUPGHOME": env_home, "PATH": "/usr/bin:/bin"},
        input=batch.encode(),
        capture_output=True,
    )
    assert r.returncode == 0, r.stderr.decode()
    # armored private + public key exportieren
    priv = subprocess.run(
        ["gpg", "--batch", "--pinentry-mode", "loopback", "--armor", "--export-secret-keys"],
        env={"GNUPGHOME": env_home, "PATH": "/usr/bin:/bin"},
        capture_output=True,
    ).stdout.decode()
    pub = subprocess.run(
        ["gpg", "--batch", "--armor", "--export"],
        env={"GNUPGHOME": env_home, "PATH": "/usr/bin:/bin"},
        capture_output=True,
    ).stdout.decode()
    fpr = subprocess.run(
        ["gpg", "--batch", "--with-colons", "--list-keys"],
        env={"GNUPGHOME": env_home, "PATH": "/usr/bin:/bin"},
        capture_output=True,
    ).stdout.decode()
    fingerprint = next(line.split(":")[9] for line in fpr.splitlines() if line.startswith("fpr:"))
    yield crypto.GpgKeyring.__new__(crypto.GpgKeyring), priv, pub, fingerprint, passphrase, env_home
    tmp.cleanup()


@gpg
# REQ-004
def test_encrypt_split_decrypt_roundtrip(keyring):
    _, priv, pub, fpr, passphrase, _ = keyring
    plaintext = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"

    # Verschlüsseln (für eigenen Public Key) — separater Keyring mit pub key
    with tempfile.TemporaryDirectory() as enc_home:
        subprocess.run(
            ["gpg", "--batch", "--import"],
            env={"GNUPGHOME": enc_home, "PATH": "/usr/bin:/bin"},
            input=pub.encode(),
            capture_output=True,
            check=True,
        )
        r = subprocess.run(
            [
                "gpg", "--batch", "--trust-model", "always",
                "--encrypt", "--recipient", fpr,
            ],
            env={"GNUPGHOME": enc_home, "PATH": "/usr/bin:/bin"},
            input=plaintext,
            capture_output=True,
        )
        assert r.returncode == 0, r.stderr.decode()
        message = r.stdout

    key_packet, data_packet = crypto.split_key_and_data_packets(message)
    # gpg schreibt old-format (0x84 = Tag 1), BouncyCastle new-format (0xC1) — beides Tag 1
    assert (key_packet[0] >> 2) & 0x0F == 1 or key_packet[0] & 0x3F == 1
    assert (data_packet[0] & 0x3F) == 18  # SEIPD new-format 0xD2

    # Entschlüsseln mit privatem Key
    with crypto.GpgKeyring(priv, passphrase) as kr:
        # UNSURE: hier ist der private Key KEIN passphrase-geschützter (test key
        # hat %no-protection) — im Live-Betrieb ist die Passphrase die Mailbox-
        # Passphrase. Roundtrip trotzdem valide.
        clear = kr.decrypt_packets(key_packet + data_packet)
        assert clear == plaintext

        # Session-Key-Recovery aus dem kompletten Paket (Key ‖ Data)
        algo, session_key = kr.recover_session_key(key_packet, data_packet)
        assert algo in (7, 8, 9)  # AES128/192/256
        assert len(session_key) in (16, 24, 32)


@gpg
# REQ-004
def test_sign_detached_verify(keyring):
    _, priv, pub, fpr, passphrase, _ = keyring
    with crypto.GpgKeyring(priv, passphrase) as kr:
        sig = kr.sign_detached(b"hello world")
        assert sig.startswith("-----BEGIN PGP SIGNATURE-----")
        # verify mit pub key in frischem keyring — Signatur und Daten als Dateien
        import tempfile as tf
        with tempfile.TemporaryDirectory() as v_home:
            subprocess.run(
                ["gpg", "--batch", "--import"],
                env={"GNUPGHOME": v_home, "PATH": "/usr/bin:/bin"},
                input=pub.encode(),
                capture_output=True,
                check=True,
            )
            with tf.NamedTemporaryFile(suffix=".sig", delete=False) as sf:
                sf.write(sig.encode())
                sig_path = sf.name
            with tf.NamedTemporaryFile(delete=False) as df:
                df.write(b"hello world")
                data_path = df.name
            r2 = subprocess.run(
                ["gpg", "--batch", "--verify", sig_path, data_path],
                env={"GNUPGHOME": v_home, "PATH": "/usr/bin:/bin"},
                capture_output=True,
            )
            assert r2.returncode == 0, r2.stderr.decode()
