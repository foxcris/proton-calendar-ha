# Proton Calendar HA — Analyse-Stand (2026-12-23)

## Zusammenfassung

Wir bauen eine Home Assistant Integration für Proton Calendar. Das Ziel ist:
alle Proton-Kalender als HA-Kalender-Entities bereitstellen (anzeige- und
editierbar via Calendar Card Pro), E2E-verschlüsselt, bidirektional sync.

## Aktueller Stand: Auth-Problem

### Was funktioniert

- **Cookie-Auth (Browser-Session):** Calendar-APIs (`calendar/v1`) funktionieren
  mit Browser-Cookies. Die Session hat `full` Scope aber **nicht `locked`**.
- **Calendar-List & Events (unentschlüsselt):** `GET calendar/v1` und
  `GET calendar/v1/{id}/events` liefern Daten (Events sind E2E-verschlüsselt).

### Was nicht funktioniert

- **`core/v4/keys/salts`:** Braucht `locked` Scope → 403 für Browser-Sessions.
- **Key-Chain (mailboxPass → User-Key → Address-Passphrase → Calendar-Passphrase):**
  Blockiert ohne KeySalts.
- **E2E-Entschlüsselung:** Blockiert ohne Key-Chain.
- **Headless-Passwort-Login:** `/auth/v4` → 9001 CAPTCHA (offener Punkt).

### API-Endpoints (aus Original-APK 2.34.1, 18.11.2026)

| Endpoint | Methode | Base-URL | Status |
|---|---|---|---|
| `auth/info` | POST | `calendar-api.proton.me` | 401 (meine Tests) |
| `auth` | POST | `calendar-api.proton.me` | 401 (meine Tests) |
| `auth/refresh` | POST | `calendar-api.proton.me` | nicht getestet |
| `core/v4/keys/salts` | GET | `calendar-api.proton.me` | 403 (fehlt "locked") |
| `core/v4/users` | GET | `account.proton.me/api` | 200 (Cookie-Session) |
| `core/v4/addresses` | GET | `account.proton.me/api` | 200 (Cookie-Session) |
| `calendar/v1` | GET | `calendar.proton.me/api` | 200 (Cookie-Session) |

### Header der Original-App

```
User-Agent: ProtonCalendar/2.34.1 (Android {VERSION}; {BRAND} {MODEL})
x-pm-appversion: android-calendar@2.34.1
Content-Type: application/json; charset=utf-8
```

### Login-Body (Original-App)

```json
{
  "Username": "...",
  "SRPSession": "...",
  "ClientEphemeral": "...",
  "ClientProof": "...",
  "TwoFactorCode": "..."
}
```

### Login-Info-Response (Original-App)

```json
{
  "Modulus": "...",
  "Salt": "...",
  "ServerEphemeral": "...",
  "SRPSession": "...",
  "Version": 4
}
```

## Offene Fragen

1. **Warum 401 bei `auth/info`?** Die Original-App nutzt diesen Endpoint.
   Mögliche Gründe:
   - API hat sich seit 18.11. geändert (unwahrscheinlich — offizielle APK)
   - Zusätzliche Header/Interceptor die ich nicht gefunden habe
   - DoH-Umleitung ändert effective Base-URL

2. **Wie bekommt die App "locked" Scope?** Die App nutzt `core/v4/keys/salts`.
   Browser-Sessions haben nur "full", nicht "locked".

## Nächste Schritte

1. **Waydroid-NAT reparieren** (Root needed) → Original-App live testen
2. **APK weiter analysieren** — ClientVersionValidator, zusätzliche Header
3. **Web-App DevTools** — Network-Requests aufzeichnen um korrekte Requests zu sehen
4. **Cookie-Auth für Calendar-APIs** — funktioniert bereits, KeyChain blockiert

## Dateien

- Original-APK: `/home/foxcris/workspace/vibe/analysis/samples/proton-calendar.apk`
- Dekompiliert: `.tmp/apk/decompiled/sources/`
- Live-Test-Skript: `.tmp/live_test_new_modules.py`
- Referenz (Kotlin): `.tmp/final_read.py` (funktionierte am 22.12. früh)
