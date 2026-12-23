"""OpenPGP-Operations für Proton E2E — Port von ProtonCrypto.kt.

Alle PGP-Operationen werden an das ``gpg``-Binary (≥ 2.2, im Add-on-Container
Debian gnupg) in einem temporären GNUPGHOME delegiert. Kein Hand-rollen von
OpenPGP-CFB/AES-Framing in Python.

Verwendete gpg-Operationen:
- ``decrypt_packets``:    gpg --decrypt über rohe/binäre Pakete (PKESK ‖ SEIPD)
- ``sign_detached``:       gpg --detach-sign --armor
- ``encrypt_to_packets``:  gpg --encrypt (liefert PKESK ‖ SEIPD kombiniert; das
                           Splitten in die zwei Proton-Felder erfolgt im Client
                           anhand der Paketgrenzen — siehe client.py)
- ``recover_session_key``: gpg --show-session-key (Rekey-Pfad beim Update)

Passphrasen werden nie über argv übergeben, sondern über ``--passphrase-fd``
(aus einem tempfile) — Secrets landen nicht in der Prozessliste.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile


class CryptoError(Exception):
    """PGP-Operation fehlgeschlagen."""


def _gpg_path() -> str:
    gpg = shutil.which("gpg") or shutil.which("gpg2")
    if not gpg:
        raise CryptoError("gpg binary not found (apt install gnupg)")
    return gpg


class GpgKeyring:
    """Temporärer gpg-Keyring mit importiertem privaten Schlüssel.

    Kontextmanager — räumt das GNUPGHOME nach Gebrauch auf.
    """

    def __init__(self, armored_private_key: str | None = None, passphrase: str = ""):
        self._tmp = tempfile.TemporaryDirectory(prefix="pcls-gpg-")
        self.gnupg_home = self._tmp.name
        self._passphrase = passphrase
        self._pw_path: str | None = None
        if passphrase:
            pw = tempfile.NamedTemporaryFile(prefix="pcls-pw-", delete=False, mode="w")
            pw.write(passphrase)
            pw.close()
            os.chmod(pw.name, 0o600)
            self._pw_path = pw.name
        if armored_private_key is not None:
            self.import_key(armored_private_key)

    def __enter__(self) -> "GpgKeyring":
        return self

    def __exit__(self, *exc):
        self._tmp.cleanup()
        if self._pw_path:
            try:
                os.unlink(self._pw_path)
            except OSError:
                pass
        return False

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["GNUPGHOME"] = self.gnupg_home
        return env

    def _base_cmd(self) -> list[str]:
        cmd = [
            _gpg_path(),
            "--batch",
            "--yes",
            "--pinentry-mode",
            "loopback",
            "--no-tty",
        ]
        if self._passphrase and self._pw_path:
            fd = os.open(self._pw_path, os.O_RDONLY)
            cmd += ["--passphrase-fd", str(fd)]
            # fd an subprocess durchreichen und danach schließen
            self._last_fd = fd
        return cmd

    def _run(self, args: list[str], input_bytes: bytes = b"") -> subprocess.CompletedProcess:
        cmd = self._base_cmd() + args
        pass_fds = ()
        fd = getattr(self, "_last_fd", None)
        if fd is not None:
            pass_fds = (fd,)
        try:
            return subprocess.run(
                cmd, env=self._env(), input=input_bytes, capture_output=True, pass_fds=pass_fds
            )
        finally:
            if fd is not None:
                os.close(fd)
                self._last_fd = None

    def import_key(self, armored_key: str) -> None:
        r = self._run(["--import"], armored_key.encode("utf-8"))
        if r.returncode != 0:
            raise CryptoError(f"gpg --import failed: {r.stderr.decode(errors='replace')[:300]}")

    # --- public operations ---

    def decrypt_packets(self, packets: bytes, ignore_mdc: bool = False) -> bytes:
        """Decrypts raw PGP packets (PKESK ‖ SEIPD) — port of decryptBinary.

        Args:
            packets: Raw PGP packet (PKESK ‖ SEIPD)
            ignore_mdc: If True, pass `--ignore-mdc-error` to gpg.
                        Needed for events created by third parties (e.g. the
                        Kotlin Proton-Calendar-Local-Sync), whose MDC trailer
                        deviates from the standard.
        """
        args = ["--decrypt"]
        if ignore_mdc:
            args.append("--ignore-mdc-error")
        r = self._run(args, packets)
        if r.returncode != 0:
            raise CryptoError(f"gpg --decrypt failed: {r.stderr.decode(errors='replace')[:300]}")
        return r.stdout

    def decrypt_armored(self, armored: str) -> bytes:
        """Entschlüsselt eine armored PGP-Nachricht — Port von decryptArmored."""
        return self.decrypt_packets(armored.encode("utf-8"))

    def recover_session_key(self, key_packet: bytes, data_packet: bytes = b"") -> tuple[int, bytes]:
        """Session-Key aus einem PKESK-Key-Packet — Port von recoverSessionKey.

        Nutzt ``gpg --show-session-key --decrypt`` auf dem kompletten Paket
        (PKESK ‖ SEIPD). Der Kotlin-Port hängt ein Dummy-SEIPD an, um die
        PKESK-Liste für BouncyCastle sauber abzuschließen — gpg ≥ 2.4 lehnt
        dieses Dummy-Paket ab („packet(18) too short“), daher wird hier das
        echte Daten-Paket verwendet (im Update-Pfad ohnehin vorhanden).
        """
        stream = key_packet + data_packet
        r = self._run(["--show-session-key", "--decrypt"], stream)
        err = r.stderr.decode(errors="replace")
        for line in err.splitlines():
            if "session key" in line and "'" in line:
                payload = line.split("'", 2)[1]
                algo_str, _, hexkey = payload.partition(":")
                return int(algo_str), bytes.fromhex(hexkey)
        raise CryptoError(f"kein Session-Key in gpg-Ausgabe: {err[:300]}")

    def sign_detached(self, plaintext: bytes) -> str:
        """Detached-Signatur (armored) — Port von signDetached (Type 0x00 binary doc)."""
        r = self._run(["--detach-sign", "--armor"], plaintext)
        if r.returncode != 0:
            raise CryptoError(f"gpg --detach-sign failed: {r.stderr.decode(errors='replace')[:300]}")
        return r.stdout.decode("utf-8")

    def encrypt_to_packets(self, plaintext: bytes, recipient_fingerprint: str) -> bytes:
        """Verschlüsselt für einen Recipient — liefert PKESK ‖ SEIPD (kombiniert).

        Port von encryptToPackets (Rückgabe als ein kombinierter Stream; das
        Splitten in KeyPacket/DataPacket macht der Client anhand der
        New-Format-Paketgrenze — siehe client.py).
        """
        r = self._run(
            ["--trust-model", "always", "--encrypt", "--recipient", recipient_fingerprint],
            plaintext,
        )
        if r.returncode != 0:
            raise CryptoError(f"gpg --encrypt failed: {r.stderr.decode(errors='replace')[:300]}")
        return r.stdout

    def encrypt_with_session_key(self, plaintext: bytes, recipient_fingerprint: str,
                                  algo: int, session_key: bytes) -> bytes:
        """Verschlüsselt mit einem bestehenden Session-Key (Rekey).

        Nutzt gpg ``--override-session-key`` — der Session-Key wird nicht
        neu generiert, sondern aus dem vorhandenen Event übernommen.
        Liefert PKESK ‖ SEIPD (kombiniert), wie ``encrypt_to_packets``.
        """
        algo_names = {7: "AES128", 8: "AES192", 9: "AES256"}
        algo_name = algo_names.get(algo, str(algo))
        key_hex = session_key.hex()
        r = self._run(
            [
                "--trust-model", "always",
                "--override-session-key", f"{algo}:{key_hex}",
                "--encrypt", "--recipient", recipient_fingerprint,
            ],
            plaintext,
        )
        if r.returncode != 0:
            raise CryptoError(
                f"gpg --override-session-key encrypt failed: {r.stderr.decode(errors='replace')[:300]}"
            )
        return r.stdout

    def fingerprints(self) -> list[str]:
        """Alle Key-Fingerprints im Keyring (für Recipient-Auswahl)."""
        r = self._run(["--with-colons", "--list-keys"])
        fps = []
        for line in r.stdout.decode(errors="replace").splitlines():
            if line.startswith("fpr:"):
                fps.append(line.split(":")[9])
        return fps

    def public_key_armored(self, fingerprint: str) -> str:
        """Exportiert den armored Public Key eines Fingerprints."""
        r = self._run(["--armor", "--export", fingerprint])
        if r.returncode != 0:
            raise CryptoError("gpg --export failed")
        return r.stdout.decode("utf-8")


def _packet_header_len(message: bytes) -> int:
    """Gesamtlänge (Header + Body) des ersten Pakets — new- UND old-format (gpg nutzt old)."""
    b0 = message[0]
    if b0 & 0x80 == 0:
        raise CryptoError("ungültiger Paket-Header (kein high bit)")
    if b0 & 0x40:  # new format
        tag = b0 & 0x3F
        len_byte = message[1]
        if len_byte < 192:
            return 2 + len_byte
        if len_byte < 224:
            return 3 + ((len_byte - 192) << 8) + message[2] + 192
        if len_byte == 255:
            return 6 + int.from_bytes(message[2:6], "big")
        raise CryptoError("partielle Paketlänge nicht erwartet")
    # old format
    tag = (b0 >> 2) & 0x0F
    ltype = b0 & 0x03
    if ltype == 0:
        return 2 + message[1]
    if ltype == 1:
        return 3 + int.from_bytes(message[1:3], "big")
    if ltype == 2:
        return 5 + int.from_bytes(message[1:5], "big")
    raise CryptoError("indeterminate length nicht erwartet")


def split_key_and_data_packets(message: bytes) -> tuple[bytes, bytes]:
    """Splittet einen kombinierten PGP-Stream an der ersten Paketgrenze (PKESK ‖ SEIPD).

    Port der Kotlin-Logik aus ``encryptToPackets`` — erweitert um old-format-
    Header (gpg ≥ 2.4 schreibt old-format, BouncyCastle new-format).
    """
    b0 = message[0] if message else 0
    tag = (b0 & 0x3F) if (b0 & 0x40) else ((b0 >> 2) & 0x0F)
    if tag != 1:
        raise CryptoError(f"erstes Paket ist kein PKESK (Tag 1), sondern Tag {tag}")
    split = _packet_header_len(message)
    second_tag = (message[split] & 0x3F) if (message[split] & 0x40) else ((message[split] >> 2) & 0x0F)
    if second_tag != 18:
        raise CryptoError(f"an der Paketgrenze liegt kein SEIPD (Tag 18), sondern Tag {second_tag}")
    return message[:split], message[split:]


def seipd_total(data: bytes) -> int:
    """Total length of the SEIPD packet at the start of data (new format).

    Proton events can contain blob data that extends beyond the actual
    SEIPD packet (e.g. through Base64 concatenation of KeyPacket + Data).
    This function determines the exact packet boundary so gpg can parse
    the packet correctly.
    """
    if not data or data[0] != 0xD2:
        return len(data)
    lb = data[1]
    if lb < 192:
        return 2 + lb
    if lb < 224:
        return 3 + (((lb - 192) << 8) + data[2] + 192)
    return 6 + int.from_bytes(data[2:6], "big")
