# Anforderungsdokumentation

Retroaktive Erfassung: Der Katalog beschreibt die im Projekt
umgesetzten Anforderungen nachträglich (Stand: Template-Adoption
2026-12). Jede Anforderung hat eine stabile ID (`REQ-###`) und einen
zugeordneten Test; die Tests referenzieren ihre REQ-ID im Kommentar
(`# REQ-###`).

## funktionale Anforderungen

| ID | Titel | Beschreibung | Status | Abgedeckt durch |
|----|-------|--------------|--------|-----------------|
| REQ-001 | Proton-Login | Anmeldung per SRP (reines Python, KAT-gegen-Go-Referenz) mit 2FA/TOTP; TLS-Fingerprint-Imitation via curl-cffi (`impersonate='chrome'`). | umgesetzt | `test_hash_password_v3_matches_go_srp`, `test_srp_proofs_match_go_srp`, `test_expand_hash_deterministic_256_bytes`, `test_normalize_password_over_72_bytes` |
| REQ-002 | Cookie-Session-Auth | Authentifizierung per Browser-Cookies (AUTH/REFRESH) als Alternative zum Passwort-Login. | umgesetzt | `test_cookie_session_extracts_uid`, `test_cookie_session_no_refresh_cookie_raises`, `test_cookie_session_cookie_header`, `test_cookie_session_properties` |
| REQ-003 | Key-Chain-Ableitung | Passphrase-Kette: mailboxPassword + KeySalt → bcrypt → mailboxPass (31) → Address-Passphrase (64) → Calendar-Passphrase (44). | umgesetzt | `test_bcrypt_b64encode_known_vector`, `test_bcrypt_b64encode_empty`, `test_bcrypt_b64encode_single_byte`, `test_derive_mailbox_password_deterministic`, `test_derive_mailbox_password_different_salt`, `test_derive_mailbox_password_different_password` |
| REQ-004 | E2E-OpenPGP-Krypto | Verschlüsseln/Entschlüsseln/Signieren via gpg-Binary; Session-Key-Recovery; Passphrase nie in argv (SEIPD-Paket-Parsing). | umgesetzt | `test_encrypt_split_decrypt_roundtrip`, `test_sign_detached_verify`, `test_seipd_total_*` (5) |
| REQ-005 | Event-Dekodierung | Verschlüsselte Event-Cards entschlüsseln und mergen: Blob1 (Standard-Layout), Blob2 (Fallback), Plaintext-Type-2, Korruptionsfälle. | umgesetzt | `test_plaintext_type2`, `test_encrypted_standard_layout`, `test_encrypted_nonstandard_layout`, `test_corrupted_both_fail`, `test_missing_key_packet`, `test_merge_multiple_parts`, `test_calendar_card_strings` |
| REQ-006 | iCal-Roundtrip | VEVENT parsen und serialisieren: Zeilen-Unfolding, Escapes, TZID, VALARM-Trigger, All-Day, SEQUENCE im Shared-Signed-String. | umgesetzt | `test_ical_roundtrip_full_event`, `test_ical_roundtrip_all_day`, `test_ical_parse_trigger`, `test_ical_unfold_and_escapes`, `test_shared_signed_string_contains_sequence` |
| REQ-007 | Bidirektionale Synchronisation | Sync-Planung (Create/Update/Delete × Local/Remote), Tombstones, Konfliktlösung Last-Write-Wins (Remote bei Gleichstand), Diff ohne Listen-Ordnung. | umgesetzt | `test_remote_new_without_mapping_creates_local`, `test_local_new_without_mapping_creates_remote`, `test_tombstone_deletes_local`, `test_local_deleted_with_mapping_deletes_remote`, `test_remote_newer_updates_local`, `test_local_newer_updates_remote`, `test_conflict_last_write_wins_remote_on_tie`, `test_conflict_local_wins_when_newer`, `test_no_changes_no_ops`, `test_resolve_conflict_directly`, `test_event_differs_ignores_list_order` |
| REQ-008 | Remote-Events erstellen | Event-Upload via events/sync: Create-Pfad mit KeyPackets, `IsImport=0`, MemberID. | umgesetzt | `test_upsert_event_create_sends_key_packets_and_import` |
| REQ-009 | Remote-Events löschen | Serverseitige Löschung via events/sync mit `Events:[{ID}]` und MemberID. | umgesetzt | `test_delete_event_puts_sync_body_with_id_and_member` |
| REQ-010 | REST-API | FastAPI-Endpunkte: `/health`, `/api/calendars`, `/api/calendars/{id}/events` (CRUD) mit `start_ms`/`end_ms`-Fensterfilter, `/api/sync`-Trigger. | umgesetzt | `test_calendars_and_events_crud`, `test_event_window_filter` |
| REQ-011 | API-Authentifizierung | Bearer-Token-Pflicht auf allen Endpunkten. | umgesetzt | `test_health_requires_auth` |
| REQ-012 | Lokale Persistenz | SQLite-Store unter `/data` für Events und Sync-Mappings. | umgesetzt | `test_calendars_and_events_crud` |
| REQ-019 | Dynamische Calendar-Entities | Coordinator-Listener gleicht nach jedem Refresh die Proton-Kalenderliste mit den registrierten Entities ab: neue Kalender erscheinen ohne Reload, entfernte Kalender löschen ihre Entity (Cleanup via `entry.async_on_unload`). | umgesetzt | `test_listener_adds_new_calendar_entity`, `test_listener_removes_deleted_calendar_entity` |
| REQ-021 | Plattform-Forwarding + Unload-Cleanup | Component-Setup leitet an die Calendar-Plattform weiter (`async_forward_entry_setups`, sonst lädt HA `calendar.py` nie); `async_unload_entry` entlädt die Plattform und schließt den HTTP-Client. | umgesetzt | `test_async_unload_entry_closes_client`, `test_component_setup_forwards_platforms` |
| REQ-022 | CalendarEvent-Kompatibilität HA 2026.12 | `CalendarEvent` kennt kein `all_day`-Argument mehr (TypeError beim Entity-Add → Entity unavailable); Konstruktion feldbasiert: All-Day-Events über date- statt datetime-Werte, unbekannte Felder werden gegen `dataclasses.fields` gefiltert. | umgesetzt | `test_to_calendar_event_timed`, `test_to_calendar_event_all_day`, `test_to_calendar_event_filters_unknown_fields` |
| REQ-023 | Kalendername aus Members[] | Fehlt das `Name`-Feld am Proton-Calendar-Objekt, wird der Anzeigename aus `GET calendar/v1/{id}/members` (`Members[].Name`) gelesen; Fallback bleibt die Calendar-ID. | umgesetzt | `test_name_from_members_when_calendar_has_no_name`, `test_name_falls_back_to_id_when_no_member_name`, `test_name_from_calendar_object_preferred` |
| REQ-024 | Session-Refresh bei 401 | Cookie-Auth-Pfad im Calendar-Client: bei 401 einmalig `CookieSession.refresh()` (rotiert Cookies in-place) und Request wiederholen; kein Retry-Loop, Fehler ≠ 401 unverändert. Behebt den Sync-401 nach ~1 h Session-Lebensdauer. | umgesetzt | `test_401_refreshes_session_and_retries`, `test_non_401_raises_without_refresh`, `test_401_after_refresh_raises_without_loop` |
| REQ-025 | Write-API-Kompatibilität HA 2026.12 | `async_create_event` nimmt RFC-5545-Felder als kwargs (dtstart/dtend als date|datetime → all_day abgeleitet, epoch-ms inkl. All-Day-Mitternacht UTC); `async_update_event(uid, event: dict, recurrence_id, recurrence_range)` → Delete+Create; `async_delete_event(uid, recurrence_id, recurrence_range)`. | umgesetzt | `test_create_event_with_kwargs`, `test_create_event_all_day`, `test_update_event_deletes_then_creates`, `test_delete_event_accepts_recurrence_kwargs` |
| REQ-026 | Sofort-Sync | Nach Create/Delete stößt die Entity `POST /api/sync` am Add-on im Hintergrund an (Upload in Sekunden statt bis zu 1 h); der HA-Service `proton_calendar.sync` triggert denselben Sync (vorher No-op-Stub). Fehler nur ins Log (fire-and-forget). | umgesetzt | `test_create_event_triggers_instant_sync`, `test_delete_event_triggers_instant_sync`, `test_sync_service_is_no_longer_noop` |

## Nicht testbare Anforderungen

| ID | Titel | Beschreibung | Letzte Prüfung |
|----|-------|--------------|----------------|
| REQ-013 | HA-Integration | Config-Flow (addon_url, api_token), eine CalendarEntity pro Proton-Kalender, DataUpdateCoordinator (5 min Polling). Requires HA-Runtime; manuell im HA-Testsystem verifiziert. | 2026-12 |
| REQ-014 | Add-on-Konfiguration | Optionen: proton_username/password, totp_seed, mailbox_password, proton_cookies, api_token, sync_interval_seconds, listen_port. Manuell im Add-on-Runtime verifiziert. | 2026-12 |
| REQ-015 | Container-Bereitstellung | Docker-Image (python:3.12-slim-bookworm + gnupg, APT_BUST), CI-Build nach ghcr.io. Verifikation über die CI-Pipeline. | 2026-12 (CI-Run) |
| REQ-016 | Release-Automatisierung | CI-Job bump-addon-version: Patch-Version in config.yaml + CHANGELOG-Eintrag aus Commit-Subjects. Verifikation über die CI-Pipeline. | 2026-12 (CI-Run) |
| REQ-017 | HA-Add-on-Konformität | Add-on-Struktur und Metadaten entsprechen den offiziellen Vorgaben (repository.yaml, ein Ordner pro Add-on, config.yaml-Schema, run.sh-Vertrag, Dockerfile-Konventionen); geprüft gegen die Quellen in DEC-001. | — |
| REQ-018 | HACS/Marketplace-Konformität | Integration entspricht den HACS-Vorgaben (hacs.json, README im Root, genau eine Integration unter custom_components/, gültige manifest.json mit domain + version). | — |
| REQ-020 | HACS-Release-Automatisierung | CI-Job `release-hacs`: auf master nach grünen Tests Tag `v<manifest.version>` + GitHub-Release anlegen, falls der Tag fehlt (HACS liest die Versionsanzeige aus Releases — ohne Release zeigt es Commit-SHAs). Verifikation über die CI-Pipeline. | — |

## Bekannte Abweichung

- Der Update-Pfad (Rekey) ist live-fehlerhaft (Server speichert
  zusätzliche Bytes, Cards entschlüsseln nicht) — Analyse und
  Kandidaten-Ansätze: `ANALYSE-UPDATE-REKEY.md`. Bis zur Lösung wird
  der Update-Pfad nicht als eigenes REQ geführt.
