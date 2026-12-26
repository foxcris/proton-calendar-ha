# Architektur

Das Projekt besteht aus vier Schichten, die über klar definierte Schnittstellen verbunden sind.

## Schichten

| Schicht | Ort | Verantwortung |
| --- | --- | --- |
| 1. HA-Integration | `custom_components/proton_calendar` | Dünne Integration: Config Flow mit `addon_url` + `api_token`, ein `CalendarEntity` pro Proton-Kalender, `DataUpdateCoordinator` mit 5-Minuten-Polling, httpx gegen die Add-on-REST-API |
| 2. Add-on | `addon/proton-calendar` | FastAPI-Server (`server.py`): SQLite-Store unter `/data`, Bearer-Token-Auth auf jedem Endpoint, `sync_once`/`sync_loop`; Endpoints: `GET /health`, `GET /api/calendars`, `GET /api/calendars/{id}/events` mit `start_ms`/`end_ms`-Fensterfilter, POST Event-Erstellung, DELETE Event, `POST /api/sync`; `run.sh` liest `/data/options.json` in Umgebungsvariablen; `host_network`, Port 8099 |
| 3. Sync-Bibliothek | `proton_calendar_sync` | `login.py`, `srp.py`, `client.py`, `crypto.py`, `keychain.py`, `cookie_auth.py`, `ical.py`, `engine.py`, `models.py` — Python-Port des Kotlin-Kerns von proton-calendar-local-sync |
| 4. Proton API + E2E | extern | Proton-API-Zugriff mit Ende-zu-Ende-OpenPGP über das `gpg`-Binary |

## Datenfluss

```
Calendar Card Pro (HA-Frontend)
        │
        ▼
HA-Integration (custom_components/proton_calendar)
        │  REST, Bearer-Token
        ▼
Sync-Engine (proton_calendar_sync)
        │
        ▼
Proton API (E2E OpenPGP)
```

## Krypto-Grundsätze

- Das `gpg`-Binary wird im Container genutzt; keine Python-PGP-Bibliothek.
- Die Passphrase wird per `--passphrase-fd` über eine Temp-Datei mit Rechten `0600` übergeben, niemals über `argv`.
- Session-Key-Recovery für Rekey: Session-Keys werden aus bestehenden KeyPackets extrahiert.
- Blob1 als Standard-Layout, Blob2 als Fallback-Dekodierung.

## Betrieb

| Komponente | Details |
| --- | --- |
| Docker-Image | `ghcr.io/foxcris/proton-calendar-ha` (Tags `latest` + SHA) |
| CI-Jobs | lint, pytest mit gpg-split, trivy (fs + image), build-and-push, bump-addon-version |
| Basis-Image | `python:3.12-slim-bookworm` + `gnupg` |
| Build-Arg | `APT_BUST` |

## Bekannte Einschränkungen

- Der Update-/Rekey-Pfad ist live defekt (siehe `ANALYSE-UPDATE-REKEY.md`).
- Browser-Cookie-Sessions haben keinen `"locked"`-Scope; Keys/Salts liefern dann 403.
- Live-Dekodierung: 7 von 9 Events lesbar.
- gpg-Tests sind versionsabhängig (CI daher mit `continue-on-error`).
