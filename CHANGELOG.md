# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/de/1.1.0/),
Versionierung nach [SemVer](https://semver.org/).
(Hinweis: das Add-on-CHANGELOG unter `addon/proton-calendar/` wird
automatisiert von der CI gepflegt.)

## [Unreleased]

### Added

- feat(hacs): Sofort-Sync (REQ-026) — nach Create/Delete feuert die
  Entity `POST /api/sync` ans Add-on (Upload in Sekunden statt bis zu
  1 h); der HA-Service `proton_calendar.sync` ist kein No-op mehr und
  triggert denselben Sync. Custom-Component-Version: 0.1.6
  (unveröffentlicht)

- Retroaktive Anforderungsdokumentation (`docs/requirements.md`,
  REQ-001 bis REQ-018) inkl. Meta-Test zur Abdeckung
- Architektur-, Datenschutz-, Projekt-Fakten- und
  Entscheidungs-Doku (`docs/architecture.md`, `docs/data-protection.md`,
  `docs/project-facts.md`, `docs/decisions.md`)
- AGENTS.md auf das Projekt-Template-Regelwerk (Abschnitte 1–13)
  umgestellt
- Lint-Job (ruff, gepinnte Kernregeln) in der CI
- Client-Write-Pfad-Tests (upsert create, delete_event)
- feat(hacs): Calendar-Entities dynamisch nachregistrieren (REQ-019) —
  ein Coordinator-Listener gleicht nach jedem Refresh die Proton-
  Kalenderliste mit den registrierten Entities ab: neue Kalender
  erscheinen ohne Reload, entfernte Kalender löschen ihre Entity.
  Custom-Component-Version: 0.1.2 (unveröffentlicht)
- ci(hacs): Automatisches Release der Custom-Component (REQ-020) —
  CI-Job `release-hacs` legt nach grünen Tests auf master Tag
  `v<manifest.version>` + GitHub-Release an, falls der Tag fehlt
  (HACS zeigt sonst nur Commit-SHAs als Version an)

### Fixed

- fix(hacs): Write-API-Kompatibilität mit HA 2026.12 (REQ-025) —
  `async_create_event` nimmt RFC-5545-Felder als kwargs (HA ruft mit
  dtstart/dtend/summary auf; vorher CalendarEvent-Objekt → TypeError
  → „unknown error" beim Anlegen im Calendar Card Pro);
  `async_update_event` nimmt jetzt uid + event-dict (+ Recurrence-Args),
  `async_delete_event` akzeptiert Recurrence-Argumente.
  Custom-Component-Version: 0.1.5 (unveröffentlicht)
- fix(addon): Session-Refresh bei 401 (REQ-024) — der Cookie-Auth-Pfad
  im Calendar-Client wirft bei 401 jetzt vorher einmalig einen
  Cookie-Refresh (`/auth/refresh`, rotierte Cookies) und wiederholt
  den Request; behebt den Sync-401 nach ~1 h Session-Lebensdauer
  (bisher nur per Add-on-Restart zu beheben)
- fix(hacs): CalendarEvent-Kompatibilität mit HA 2026.12 (REQ-022) —
  `CalendarEvent` nimmt kein `all_day`-Argument mehr (TypeError beim
  Entity-Add → Kalender mit Events erschienen als `unavailable`); die
  Konstruktion ist jetzt feldbasiert: All-Day-Events über date- statt
  datetime-Werte, unbekannte Felder werden gefiltert.
  Custom-Component-Version: 0.1.4 (unveröffentlicht)
- fix(addon): Kalendername aus Members[] lesen (REQ-023) — fehlt das
  `Name`-Feld am Proton-Calendar-Objekt, wird der Anzeigename aus dem
  Member-Objekt nachgeladen (sonst erschienen die Calendar-IDs als
  „verschlüsselt" wirkende Entity-Namen)
- fix(hacs): Plattform-Forwarding ergänzt (REQ-021) — das Component-Setup
  leitet jetzt an die Calendar-Plattform weiter
  (`async_forward_entry_setups`); ohne diesen Aufruf lud HA `calendar.py`
  nie, sodass auch nach Reload/Neustart keine Entities erschienen. Neu:
  `async_unload_entry` (Plattform entladen + HTTP-Client schließen) und
  `services.yaml` (behebt den wiederkehrenden Log-Fehler „Failed to load
  services.yaml"). Custom-Component-Version: 0.1.3 (unveröffentlicht);
  58 Unit-Tests grün.
- fix(hacs): Plattform-Registrierung der Custom-Component korrigiert —
  die `async_setup_entry` der Komponente erwartete fälschlich
  `async_add_entities` (TypeError `missing 1 required positional
  argument` beim Setup in HA); die Entity-Registrierung liegt jetzt in
  `calendar.py` (Plattform-Ebene). Custom-Component-Version: 0.1.1
  (unveröffentlicht); Unit-Tests für die Plattform-Registrierung
  ergänzt (`tests/test_calendar_platform.py`).
