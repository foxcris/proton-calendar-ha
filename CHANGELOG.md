# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/de/1.1.0/),
Versionierung nach [SemVer](https://semver.org/).
(Hinweis: das Add-on-CHANGELOG unter `addon/proton-calendar/` wird
automatisiert von der CI gepflegt.)

## [Unreleased]

### Added

- Retroaktive Anforderungsdokumentation (`docs/requirements.md`,
  REQ-001 bis REQ-018) inkl. Meta-Test zur Abdeckung
- Architektur-, Datenschutz-, Projekt-Fakten- und
  Entscheidungs-Doku (`docs/architecture.md`, `docs/data-protection.md`,
  `docs/project-facts.md`, `docs/decisions.md`)
- AGENTS.md auf das Projekt-Template-Regelwerk (Abschnitte 1–13)
  umgestellt
- Lint-Job (ruff, gepinnte Kernregeln) in der CI
- Client-Write-Pfad-Tests (upsert create, delete_event)
