# Projekt-Fakten — proton-calendar-ha

Dieses Dokument ist reines Wissen ohne Regelcharakter. Regeln leben in `AGENTS.md`.

## Login & Authentifizierung

- `curl-cffi` mit `impersonate='chrome'` ist Pflicht; plain httpx führt wegen des TLS-Fingerprints zur CAPTCHA (Code 9001).
- Headers enthalten u. a. `x-pm-appversion: web-account@5.8.1` sowie Chrome Client Hints.
- TOTP ist single-use mit 30 s Fenster; bei `TotpReuse` (Code 8002) auf das nächste Fenster warten.
- SRP ist eine reine Python-Implementierung, KAT-verifiziert gegen eine Go-Referenz.
- Alternative: `CookieSession` aus Browser-Cookies (AUTH/REFRESH) — allerdings fehlt Browser-Sessions der `"locked"`-Scope, Keys/Salts liefern dann 403.

## Krypto

- `gpg`-Binary im Container, keine Python-PGP-Bibliothek.
- Passphrase per `--passphrase-fd` + Temp-Datei mit Rechten `0600`.
- `recover_session_key` extrahiert Session-Keys aus bestehenden KeyPackets (Basis für Rekey).
- Blob1 als Standard-Layout, Blob2 als Fallback für nicht-standardkonforme Blobs; UTF-8-Dekodierung mit `errors='replace'`.

## Key-Chain

Ableitungskette:

```
mailboxPassword + KeySalt
        │ bcrypt
        ▼
mailboxPass (31 Zeichen)
        ▼
Address-Passphrase (64 Zeichen)
        ▼
Calendar-Passphrase (44 Zeichen)
```

## Sync

- SQLite unter `/data`, Standard-Intervall 1 h (`sync_interval_seconds`).
- Tombstones werden geführt; Konflikte werden per Last-Write-Wins aufgelöst (bei Gleichstand gewinnt remote).
- Der Server verlangt bei Updates einen SEQUENCE-Increment und lehnt KeyPackets bei Updates ab.
- `SharedEvents` (ohne DTSTART/DTEND) und `CalendarEvents` werden zu einem Event zusammengeführt.

## Netzwerk

- `host_network`, Port 8099.
- REST nur lokal, mit Pflicht-Bearer-Token.
- HA-Integration nutzt als Standard `http://127.0.0.1:8099`.

## Bekannte Einschränkungen

| Einschränkung | Begründung |
| --- | --- |
| Update/Rekey live defekt | Server speichert ~19–21 Extra-Bytes, Cards schlagen bei der Entschlüsselung fehl; Analyse in `ANALYSE-UPDATE-REKEY.md` |
| Cookie-Sessions ohne `"locked"`-Scope | Browser-Sessions erhalten den Scope nicht; Keys/Salts liefern 403 |
| 7 von 9 Live-Events lesbar | 2 Events sind serverseitig korrupt |
| gpg-Tests versionsabhängig | Verhalten variiert je nach gpg-Version, CI daher `continue-on-error` |

## Verweise

| Dokument | Inhalt |
| --- | --- |
| `README.md` | Architektur, Verifikationsstatus |
| `ANALYSE-STAND.md` | Endpoint-Matrix aus APK 2.34.1 |
| `ANALYSE-UPDATE-REKEY.md` | Rekey-Deep-Dive |
| `docs/requirements.md` | Anforderungen |
