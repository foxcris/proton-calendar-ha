# AGENTS.md — proton-calendar-ha

## HA-Add-on-Pflichten (bei JEDER Add-on-Änderung)

1. **README.md** (Root) aktualisieren — Verifikationsstatus, offene Punkte
2. **CHANGELOG.md** (`addon/proton-calendar/`) — neuer Eintrag mit Version + Datum
3. **config.yaml** — `version` bei Behavioral Changes erhöhen

## Secrets — NIEMALS in Logs/Outputs

- Keine Credentials/Tokens/Cookies/TOTP in Exception-Messages oder Logs
- Exception-Messages: nur HTTP-Status + API-Code, NIEMALS `resp.text`
- Live-Tests: nur Längen/Counts/Booleans, nie Werte

## Coding-Regeln

- **Minimal-invasiv:** Nur betroffene Stellen ändern, Struktur/Namen beibehalten
- **Markierung:** `# CHANGED: <was und warum>` bei jeder Änderung
- **Sprache:** Englisch in Code, Deutsch in Konversation
- **Style:** 4 Leerzeichen, Single Quotes, Semikolons (TS/JS)

## Projekt-Fakten

- **Login:** `login.py` mit `curl-cffi` (`impersonate='chrome'`) — alter SRP/httpx-Flow verboten (CAPTCHA 9001)
- **TOTP:** Single-use (30s) — bei `TotpReuse` (Code 8002) auf nächstes Fenster warten
- **Event-Decodierung:** Blob1 (Standard) → Blob2 (Fallback), `errors='replace'`
- **Update-Pfad (Rekey):** Offen — siehe `ANALYSE-UPDATE-REKEY.md`
- **Tests:** `python -m pytest tests/ -q` (47 Tests)
- **Repo:** `foxcris/proton-calendar-ha`, Branch `master`

## Globale Regeln (aus ~/.vibe/AGENTS.md)

- **Ehrlichkeit:** Keine Halluzinationen — Unsicheres als `[UNSURE:]` markieren
- **Freigabe:** Vor Fixes/Config-Änderungen Plan als Klartext zeigen + Freigabe abwarten
- **Prüfen heißt prüfen:** „prüfe" = nur untersuchen + Befund, keine Fixes
