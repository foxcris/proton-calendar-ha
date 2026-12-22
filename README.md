# proton-calendar-ha

**Home-Assistant-App für Proton Calendar** — Python-Port der Kotlin-Sync-Logik
aus [`proton-calendar-local-sync`](../proton-calendar-local-sync), als HA-Add-on +
Custom-Integration. Alle Proton-Kalender erscheinen als HA-Kalender-Entities und
sind in **Calendar Card Pro anzeig- und editierbar**; Änderungen syncen
bidirektional (E2E-verschlüsselt) zurück zu Proton.

## Architektur

```
Calendar Card Pro (HA Frontend)
        │  calendar-Entities (CRUD)
        ▼
custom_components/proton_calendar   (dünne HA-Integration, Config-Flow)
        │  lokales REST-API, Bearer-Token
        ▼
addon/proton-calendar (Add-on, host_network)  ── E2E (OpenPGP/gpg) ──▶  Proton API
        │  SQLite-Store /data + Sync-Loop (Default 1 h, Last-Write-Wins, Tombstones)
        ▼
proton_calendar_sync/  (reine Sync-Logik — Port des Kotlin :core)
    srp.py (SRP auth/v4, KAT gegen go-srp) · auth.py · crypto.py (gpg)
    ical.py (VEVENT roundtrip) · engine.py (bidirektionaler Sync) · client.py
```

## Verzeichnis

| Pfad | Inhalt |
|---|---|
| `proton_calendar_sync/` | Reine Sync-Logik (Python-Port des Kotlin-`:core`), unit-getestet |
| `addon/proton-calendar/` | HA-Add-on: Dockerfile, config.yaml, server.py (REST+Sync), run.sh |
| `custom_components/proton_calendar/` | HA-Custom-Integration (Config-Flow, calendar-Entities mit CRUD) |
| `tests/` | pytest (SRP-KAT, iCal-Roundtrip, Engine, Crypto-Roundtrip) + `live_proton_sync.py` |

## Installation

1. **Add-on**: Repo als benutzerdefiniertes Add-on-Repository in HA eintragen,
   Add-on „Proton Calendar" installieren, Optionen setzen:
   - `proton_username`, `proton_password`, ggf. `totp_seed` (2FA), `mailbox_password` (nur Zwei-Passwort-Konten)
   - `api_token` (frei wählen, ≥ 16 Zeichen)
   - `sync_interval_seconds` (Default 3600), `listen_port` (Default 8099)
2. **Custom-Integration**: `custom_components/proton_calendar/` nach
   `/config/custom_components/` kopieren, HA neu starten, dann
   *Einstellungen → Geräte & Dienste → Integration hinzufügen → „Proton Calendar“*
   mit Add-on-URL (`http://127.0.0.1:8099`) + API-Token.
3. **Calendar Card Pro**: Entities `calendar.proton_*` in der Card konfigurieren.

## Verifikationsstatus

- **Verifiziert (Unit-Tests grün, 26 passed):** SRP gegen offizielle
  go-srp-v0.0.7-Vektoren, iCal-Roundtrip, SyncEngine-Regeln (Last-Write-Wins,
  Tombstones), PGP-Roundtrip via gpg (encrypt/decrypt/sign/session-key).
- **Live verifiziert (2026-12-22, Cookie-Auth):** Vollständiger Read-Flow gegen
  das echte Proton-Konto über Browser-Session-Cookies (Falkon-Profil):
  `auth/refresh` → Full-Scope-Session → Key-Chain (mailboxPass aus
  `mailboxPassword` + Primary-UserKey-Salt → User-Key → Address-Token →
  Address-Passphrase → Calendar-Passphrase → Calendar-Key) → Events E2E
  entschlüsselt (13/16 Events als iCal mit SUMMARY; 3 Events mit korrupten
  Blobs, alte Test-Reste). Rotierte Cookies werden 1:1 in die Browser-DB
  zurückgeschrieben (Session bleibt konsistent).
- **Auth-Endpunkte (Live-Befund 2026-12-22):**
  - `POST /auth/v4/sessions` (SRP, headless): funktioniert, Token hat aber
    Scope `0` → alle Daten-APIs mit 9106 MissingScopes gesperrt.
  - `POST /auth/v4` (SRP): antwortet headless durchgehend mit 9001 CAPTCHA
    (Human Verification), unabhängig von UA/AV/Headern/TLS-Fingerprint
    (curl-impersonate chrome116 getestet).
  - Cookie-Session (AUTH-/REFRESH-Cookies aus Browser): Full Scope
    (`full, locked, self, … mail, calendar`), alle APIs erreichbar.
- **Update-Pfad (Rekey):** serverseitig sind Key-Pakete beim Update verboten;
  der Kotlin-Port re-verschlüsselt mit dem bestehenden Session-Key. In Python
  noch nicht freigegeben — bis zur Live-Verifikation nur Create/Delete.

## Offene Punkte

1. **Headless-Password-Login (`/auth/v4`) ohne CAPTCHA.** Der Browser-Login
   funktioniert ohne CAPTCHA, headless Skripte (httpx/curl/curl-impersonate
   chrome116) erhalten durchgehend 9001. Hypothese: Proton nutzt
   Browser-spezifische Signale (aktueller TLS-Fingerprint, Cookies, JS).
   Mögliche Lösungen: Headless-Chromium für den Login (Flatpak-Chrome ist
   installiert) oder neuere curl-impersonate-Version mit aktuellem
   Chrome-Fingerprint. Bis dahin: Cookie-Auth als Setup-Weg (Nutzer kopiert
   AUTH-/REFRESH-Cookies einmalig aus den Browser-DevTools in die Add-on-
   Konfiguration; danach refresht das Add-on autonom).

## Sicherheit

- Credentials liegen nur in den Add-on-Optionen (`/data/options.json`) und im
  HA-Config-Entry — nie im Repo, nie in Logs (Live-Test gibt nur Längen/Counts aus).
- API nur lokal (host_network, LAN), Bearer-Token-Pflicht.
- PGP-Operationen über `gpg` im Container, Passphrase nie via argv.

## Tests

```bash
pip install -r addon/proton-calendar/requirements.txt pytest
python -m pytest tests/ -q            # 23 Tests (SRP-KAT, iCal, Engine, Crypto)
PROTON_CREDENTIALS=~/.config/proton-calendar-ha/live.json \
  python3 tests/live_proton_sync.py   # Live-Test gegen echtes Konto (optional)
```
