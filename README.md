# proton-calendar-ha

**Home-Assistant-Add-on für Proton Calendar** — Python-Port der Kotlin-Sync-Logik
aus [`proton-calendar-local-sync`](../proton-calendar-local-sync). Alle Proton-Kalender
erscheinen als HA-Kalender-Entities und sind in **Calendar Card Pro** anzeig- und
editierbar; Änderungen syncen bidirektional (E2E-verschlüsselt) zurück zu Proton.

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
proton_calendar_sync/  (reine Sync-Logik — Port des Kotlin :core, liegt in addon/proton-calendar/)
    login.py (curl-cffi Login, CAPTCHA-Bypass via TLS-Impersonation)
    srp.py · auth.py · crypto.py (gpg) · keychain.py (Key-Chain)
    ical.py (VEVENT roundtrip) · engine.py (bidirektionaler Sync) · client.py
```

## Verzeichnis

| Pfad | Inhalt |
|---|---|
| `addon/proton-calendar/` | HA-Add-on (self-contained): Dockerfile, config.yaml, server.py (REST+Sync), run.sh, `proton_calendar_sync/` (Sync-Logik) |
| `custom_components/proton_calendar/` | HA-Custom-Integration (Config-Flow, calendar-Entities mit CRUD) |
| `tests/` | pytest (47 Tests: SRP-KAT, iCal-Roundtrip, Engine, Crypto, Merge-Cards) |

## Installation

### Weg 1: Add-on über Custom Repository (empfohlen)

1. HA → **Einstellungen** → **Add-ons** → **Add-on-Store** → **⋮** → **Repositories**
2. Repository hinzufügen: `https://github.com/foxcris/proton-calendar-ha`
3. Add-on „Proton Calendar" installieren

### Weg 2: Custom Integration über HACS

1. **HACS** installieren (falls noch nicht vorhanden)
2. HACS → **Integrations** → **„Proton Calendar"** suchen → installieren
3. HA neu starten
4. **Einstellungen** → **Geräte & Dienste** → **Integration hinzufügen** → **„Proton Calendar"**

### Add-on-Optionen

| Option | Beschreibung |
|--------|-------------|
| `proton_username` | Dein Proton-Username |
| `proton_password` | Dein Proton-Passwort |
| `totp_seed` | Base32-TOTP-Seed (für 2FA) |
| `mailbox_password` | Mailbox-Passphrase (Default: `proton_password`) |
| `api_token` | Frei wählen, ≥ 16 Zeichen (Bearer-Token) |
| `sync_interval_seconds` | Sync-Intervall (Default: 3600) |
| `listen_port` | Add-on-Port (Default: 8099) |

### Nach der Installation

1. **Custom Integration** konfigurieren: Add-on-URL (`http://127.0.0.1:8099`) + API-Token
2. **Calendar Card Pro**: Entities `calendar.proton_*` in der Card einbinden

## Login-Flow (curl-cffi)

Der Login nutzt `curl-cffi` mit `impersonate='chrome'` um den TLS-Fingerprint
eines echten Browsers zu imitieren. Dadurch wird das CAPTCHA (Code 9001)
umgangen das mit reinem httpx auftritt.

```
POST /api/auth/v4/sessions     → UID, AccessToken, RefreshToken
POST /api/auth/v4/cookies      → AUTH-/REFRESH-Cookies setzen
POST /api/auth/v4/info         → SRP parameter (Modulus, Salt, ServerEphemeral)
POST /api/core/v4/auth         → SRP proof (Scopes: self, parent, user, twofactor)
POST /api/auth/v4/2fa          → TOTP code → FULL Scopes (calendar, mail, …)
GET  /api/core/v4/keys/salts   → KeySalts für Key-Chain
```

**Wichtig:** TOTP-Codes sind single-use (30s Fenster). Bei `TotpReuse` (Code 8002)
muss auf das nächste 30s-Fenster gewartet werden.

## Key-Chain

```
mailboxPassword + KeySalt → bcrypt → mailboxPass (31 chars)
User-Key (PrivateKey) + Address-Token + mailboxPass → Address-Passphrase (64 chars)
Address-Key + Address-Passphrase → Calendar-Passphrase (44 chars)
Calendar-Passphrase + Calendar-Key → Event-Entschlüsselung
```

## Event-Decodierung

Events haben zwei Card-Arten:

- **SharedEvents** (Type 2/3): UID, SUMMARY, DTSTAMP — kein DTSTART/DTEND
- **CalendarEvents** (Type 2/3): DTSTART, DTEND, DESCRIPTION, LOCATION

Beide werden geparst und gemerged. Für die encrypted Cards (Type 3):

1. **Blob1** (Standard): `KeyPacket + raw[:seipd_total(raw)]` — wie Proton WebClient
2. **Blob2** (Fallback): `KeyPacket + raw` (ganz) — für Events vom anderen Projekt
   mit Non-Standard-Layout (extra Bytes nach SEIPD)

UTF-8-Decode mit `errors='replace'` da Blob2 Binär-Müll enthalten kann.

## Verifikationsstatus (2026-12-23)

- **47 Unit-Tests grün**: SRP-KAT, iCal-Roundtrip, Engine, Crypto, Merge-Cards
- **Live verifiziert**: Vollständiger Login-Flow (curl-cffi + SRP + 2FA)
- **Live verifiziert**: Key-Chain (User-Key → Address-Key → Calendar-Passphrase → Calendar-Key)
- **Live verifiziert**: Event-Decodierung — 7/9 Events (Events 5-6 sind korrupt,
  auch im WebBrowser nicht lesbar — Problem der Events, nicht des Codes)
- **Live verifiziert**: Event-Create — 3 Test-Events über meinen Code angelegt,
  im Proton WebBrowser korrekt decodiert (Encryption kompatibel!)
- **Update-Pfad (Rekey)**: In Analyse — siehe `ANALYSE-UPDATE-REKEY.md`
- **HA-Installation (0.1.10)**: Add-on-Ordner self-contained (Build-Kontext = Add-on-Ordner),
  run.sh übergibt Options-Env per os.execv an den Server (vorher verloren — KeyError
  PROTON_USERNAME beim Container-Start, API_TOKEN leer)
- **Custom-Component (0.1.1, 2026-12-27)**: Zwei Setup-Fehler behoben —
  (1) `CalendarEntityFeature` statt nicht existierendem `CalendarEntity.Feature`
  (Import-Todesursache beim HA-Start → Config-Flow "Invalid handler specified"),
  (2) Entities werden jetzt korrekt über die Plattform-Datei `calendar.py`
  registriert (vorher TypeError `missing async_add_entities` beim Start des
  Config-Entry); Imports gegen HA 2026.12.0 verifiziert, 54 Unit-Tests grün.
  Live-Verifikation in HA (Config-Entry neu laden) steht noch aus.
- **Custom-Component (0.1.2, 2026-12-27)**: Dynamische Calendar-Entities
  (REQ-019) — neue/entfernte Proton-Kalender werden automatisch
  nachgezogen (Coordinator-Listener), kein manueller Reload mehr nötig;
  56 Unit-Tests grün. Live-Verifikation in HA ausstehend.
- **Custom-Component (0.1.3, 2026-12-27)**: Plattform-Forwarding
  (REQ-021) — Component-Setup leitet jetzt an `calendar.py` weiter
  (ohne Forwarding lud HA die Plattform nie → keine Entities trotz
  laufendem Coordinator); `async_unload_entry` + `services.yaml`
  ergänzt; 58 Unit-Tests grün. Live-Verifikation nach HACS-Update +
  HA-Neustart ausstehend.
- **Custom-Component (0.1.4) + Add-on, 2026-12-27**: Zwei Live-Befunde
  behoben — (1) `CalendarEvent(all_day=…)` wirft seit HA 2026.12 einen
  TypeError → Kalender mit Events erschienen als `unavailable`; jetzt
  feldbasierte Konstruktion (All-Day über date-Werte, Feldfilter).
  (2) Kalendernamen fehlten (Entities zeigten die Calendar-ID) — der
  Client liest den Namen jetzt aus `Members[]`. 64 Unit-Tests grün.
- **Custom-Component (0.1.6, 2026-12-28)**: Sofort-Sync — neue/gelöschte
  Termine werden sofort zum Add-on/Proton hochgeladen (Background-Task
  `POST /api/sync`); HA-Service `proton_calendar.sync` als „Sync jetzt"-
  Knopf nutzbar; 74 Unit-Tests grün.
- **Custom-Component (0.1.5, 2026-12-28)**: Write-Pfad an HA-2026-API
  angepasst (kwargs statt CalendarEvent; Update/Delete mit
  Recurrence-Argumenten) — behebt „unknown error" beim Anlegen von
  Terminen; 71 Unit-Tests grün. Live-Verifikation (Create) ausstehend.
- **Live verifiziert (2026-12-27, HA 2026.12.3 + Add-on 0.1.16)**: Beide
  Proton-Kalender erscheinen mit echten Namen („My calendar",
  „Zweiter Kalender"), verfügbar und mit Termine (6 Events, Klartext,
  vollständiger Datenpfad HA ↔ Add-on-API geprüft); Sync login ok.
  Offen: Session-Refresh (Sync fällt nach ~1 h auf 401).

## Offene Punkte

1. **Update-Pfad (Rekey)**: `--override-session-key` funktioniert offline perfekt,
   aber live erzeugt der Server korrupte Cards. Details in `ANALYSE-UPDATE-REKEY.md`.
   Create/Read/Delete funktionieren einwandfrei.
2. **Custom-Integration**: Live verifiziert (2026-12-27) — Entities mit echten
   Namen und Terminen; Setup-Registrierung in 0.1.1–0.1.4 behoben
   (Plattform-Forwarding, dynamische Entities, CalendarEvent-Kompatibilität).
3. ~~Session-Refresh (Sync-401)~~: Behoben (REQ-024, 2026-12-27) — bei 401
   refreshed der Client die Cookie-Session einmalig und wiederholt den Request.

## Sicherheit

- Credentials liegen nur in den Add-on-Optionen (`/data/options.json`) und im
  HA-Config-Entry — nie im Repo, nie in Logs (Live-Tests geben nur Längen/Counts aus).
- API nur lokal (host_network, LAN), Bearer-Token-Pflicht.
- PGP-Operationen über `gpg` im Container, Passphrase nie via argv
  (`--passphrase-fd` mit temporärer Datei, 0600).
- `.git-credentials` mit PAT liegt im Home-Verzeichnis, nicht im Repo.

## CI/CD

GitHub Actions (`/.github/workflows/ci.yml`):

- **pytest** — Unit-Tests
- **trivy** — Security-Scan (CRITICAL/HIGH = fail)
- **build-and-push** — Docker Image nach ghcr.io
- **bump-addon-version** — Version in `config.yaml` + CHANGELOG
- **release-hacs** — Tag `v<manifest.version>` + GitHub-Release für die
  Custom-Component (HACS liest die Version aus Releases)

Trigger: Push auf `master` + wöchentlich (Mo 06:00 UTC).
Dependabot: wöchentliche Updates für Docker, pip, GitHub-Actions.

## Tests

```bash
pip install -r addon/proton-calendar/requirements.txt pytest
python -m pytest tests/ -q            # 47 Tests
```
