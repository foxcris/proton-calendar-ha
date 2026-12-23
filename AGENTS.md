# AGENTS.md — proton-calendar-ha

## Projekt-Überblick

HA-Add-on für Proton Calendar: bidirektionaler Sync zwischen Proton Calendar und
Home Assistant. Alle Proton-Kalender als HA-Kalender-Entities (Calendar Card Pro).
E2E-verschlüsselt via OpenPGP/gpg.

## HA-Add-on-Anforderungen (Pflicht)

Bei JEDER Änderung am Add-on (`addon/proton-calendar/`) MUSS folgendes erfüllt sein:

### 1. README.md aktualisieren (Root)

Bei jeder Änderung die das Verhalten, die Installation oder die Konfiguration
betrifft, MUSS die `README.md` (Root) aktualisiert werden:

- **Verifikationsstatus** — aktueller Stand der Tests und Live-Verifikation
- **Offene Punkte** — was noch fehlt
- **Installation** — falls sich die Optionen geändert haben
- **Login-Flow** — falls sich der Auth-Ansatz geändert hat

### 2. CHANGELOG.md aktualisieren (addon/proton-calendar/)

Bei JEDER Änderung MUSS `addon/proton-calendar/CHANGELOG.md` mit einem neuen
Eintrag aktualisiert werden:

```markdown
## X.Y.Z (YYYY-MM-DD)

- Kurze Beschreibung der Änderung
- Weitere Bullet Points
```

Version-Schema: `X.Y.Z` (Semantic Versioning). Das CI-Pipeline bumped die Version
automatisch nach erfolgreichem Build — bei manuellen Commits die Version in
`config.yaml` selbst erhöhen.

### 3. config.yaml — Version erhöhen

Bei jeder Änderung die das Add-on Verhalten ändert, MUSS die `version` in
`addon/proton-calendar/config.yaml` erhöht werden (Patch-Level: `0.1.X` → `0.1.X+1`).

### 4. icon.png

Das Icon (`addon/proton-calendar/icon.png`, 256×256 PNG) muss bei visuellen
Änderungen aktualisiert werden.

## Projekt-spezifische Regeln

### Secrets — NIEMALS in Logs/Outputs

- Credentials, Tokens, Cookies, TOTP-Seeds dürfen NIEMALS in Log-Ausgaben,
  Exception-Messages oder Outputs landen
- Exception-Messages enthalten NUR HTTP-Status + API-Code, NIEMALS Response-Bodies
- `resp.text` / `last.text` in Exceptions ist VERBOTEN
- Live-Tests geben nur Längen/Counts/Booleans aus, nie Werte

### Login-Flow

- Verwendeter Flow: `login.py` mit `curl-cffi` (`impersonate='chrome'`)
- Der alte `ProtonAuthClient` (SRP/httpx) führt zu CAPTCHA 9001 — NICHT verwenden
- TOTP-Codes sind single-use (30s Fenster) — bei `TotpReuse` (Code 8002) auf
  nächstes Fenster warten

### Key-Chain

```
mailboxPassword + KeySalt → bcrypt → mailboxPass
User-Key + Address-Token + mailboxPass → Address-Passphrase
Address-Key + Address-Passphrase → Calendar-Passphrase
Calendar-Passphrase + Calendar-Key → Event-Entschlüsselung
```

### Event-Decodierung

- **Blob1** (Standard): `KeyPacket + raw[:seipd_total(raw)]` — wie Proton WebClient
- **Blob2** (Fallback): `KeyPacket + raw` (ganz) — für Non-Standard-Layout
- UTF-8-Decode mit `errors='replace'` (Blob2 kann Binär-Müll enthalten)
- SharedEvents (Type 2/3): UID, SUMMARY, DTSTAMP — kein DTSTART
- CalendarEvents (Type 2/3): DTSTART, DTEND, DESCRIPTION, LOCATION
- Beide Cards parsen und mergen

### Update-Pfad (Rekey) — OFFEN

Der Update-Pfad (`upsert_event` mit `server_id`) ist in Analyse. Details in
`ANALYSE-UPDATE-REKEY.md`. Create/Read/Delete funktionieren.

## CI/CD

- GitHub Actions: `.github/workflows/ci.yml`
- Trigger: Push auf `master` + wöchentlich (Mo 06:00 UTC)
- Jobs: pytest → trivy → build-and-push → bump-addon-version
- Dependabot: `.github/dependabot.yml` (wöchentliche Updates)

## Repository

- GitHub: `https://github.com/foxcris/proton-calendar-ha`
- Branch: `master`
- Remote: `origin` (HTTPS mit PAT in `~/.git-credentials`)

## Tests

```bash
pip install -r addon/proton-calendar/requirements.txt pytest
python -m pytest tests/ -q            # 47 Tests
```
