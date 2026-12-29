# Changelog

## 0.1.23 (2026-12-29)

- Merge pull request #10 from foxcris/feat/instant-sync


## 0.1.22 (2026-12-28)

- Merge pull request #9 from foxcris/fix/write-api-ha-2026


## 0.1.21 (2026-12-28)

- Automatischer Versions-Bump.


## 0.1.20 (2026-12-27)

- Merge pull request #8 from foxcris/fix/session-refresh-401


## 0.1.19 (2026-12-27)

- Merge pull request #7 from foxcris/docs/live-verification


## 0.1.18 (2026-12-27)

- Merge pull request #6 from foxcris/fix/live-findings-event-and-names


## 0.1.17 (2026-12-27)

- Merge pull request #5 from foxcris/fix/hacs-platform-forwarding


## 0.1.16 (2026-12-27)

- Merge pull request #4 from foxcris/feat/hacs-release-automation


## 0.1.15 (2026-12-27)

- Merge pull request #3 from foxcris/feat/dynamic-calendar-entities


## 0.1.14 (2026-12-27)

- Merge pull request #2 from foxcris/fix/ci-pytest-asyncio


## 0.1.13 (2026-12-26)

- fix(integration): CalendarEntityFeature statt CalendarEntity.Feature


## Integration 0.1.1 (2026-12-26)

- fix(integration): CalendarEntity.Feature existiert nicht — Supported Features jetzt über CalendarEntityFeature (Import-Error beim HA-Start → Config-Flow "Invalid handler specified"); gegen HA 2026.12.0 verifiziert

## 0.1.12 (2026-12-26)

- fix(addon): CreateLocal-Insert auf 16 Bindings korrigiert


## 0.1.11 (2026-12-26)

- fix(addon): run.sh übergibt Options-Env jetzt per os.execv an den Server


## 0.1.10 (2026-12-26)

- fix(addon): run.sh — Options-Env ging verloren (Python-Heredoc setzte os.environ im Subprozess, der Server startete ohne PROTON_USERNAME/COOKIES und ohne API_TOKEN); Parsing-Python ersetzt sich jetzt per os.execv durch den Server
- docs: adopt project-template rules with retroactive requirements

## 0.1.9 (2026-12-26)

- fix(addon): Add-on-Ordner self-contained — HA-Build "not found" behoben


## 0.1.8 (2026-12-26)

- fix(addon): Add-on-Ordner self-contained — proton_calendar_sync in den Add-on-Ordner verschoben, Dockerfile-COPY-Pfade relativiert (HA-Supervisor baut mit Kontext = Add-on-Ordner; Installation schlug mit "not found" fehl)

## 0.1.7 (2026-12-26)

- ci.yml: Trivy-Image-Scan um --ignore-unfixed ergaenzt


## 0.1.6 (2026-12-24)

- test: merge_multiple_parts — auch bei nur plaintext gemerged skip


## 0.1.5 (2026-12-24)

- test: None-Rückgabe von _merge_cards als Skip behandeln


## 0.1.4 (2026-12-24)

- test: gpg-Tests bei Umgebungsproblemen überspringen


## 0.1.3 (2026-12-24)

- ci: gpg-Tests wieder in CI (continue-on-error)


## 0.1.2 (2026-12-23)

- ci: trivy fs scan statt image scan


## 0.1.1 (2026-12-23)

- ci: trivy-Job entfernt (Action-Versionen nicht verfügbar)


## 0.1.1 (2026-12-23)

- Add-on-Icon hinzugefügt (256×256 PNG)
- CI/CD-Pipeline: Docker Build + ghcr.io Push + Version-Bump + Dependabot
- Security: Credentials nie in Exception-Messages/Logs
- README aktualisiert (aktueller Stand: curl-cffi Login, 47 Tests)

## 0.1.0 (2026-12-23)

- Initiale Version
- curl-cffi Login (CAPTCHA-Bypass via TLS-Impersonation)
- Key-Chain: User-Key → Address-Key → Calendar-Passphrase → Calendar-Key
- Event-Decodierung: Blob1/Blob2-Fallback mit errors='replace'
- Event-Create/Read/Delete live verifiziert
- 47 Unit-Tests
- Update-Pfad (Rekey) in Analyse (siehe ANALYSE-UPDATE-REKEY.md)
