# Testplan

Zuordnung Tests ↔ Anforderungen. Der Meta-Test
`tests/test_requirements_coverage.py` prüft, dass jede `REQ-###` aus
`docs/requirements.md` in `tests/` referenziert wird.

## Testorganisation

| Datei | Inhalt |
|-------|--------|
| `tests/test_srp.py` | SRP gegen Go-Referenzvektoren (KAT), Passwort-Normalisierung |
| `tests/test_ical_engine.py` | iCal-Roundtrip + Sync-Planung (LWW, Tombstones) |
| `tests/test_crypto.py` | gpg-Krypto: encrypt/split/decrypt, detached sign (gpg-abhängig) |
| `tests/test_merge_cards.py` | Blob1/Blob2-Dekodierung und Card-Merge (gpg-abhängig) |
| `tests/test_server.py` | FastAPI-Endpunkte: Auth, CRUD, Fensterfilter |
| `tests/test_cookie_keychain.py` | Cookie-Session, Key-Chain-Ableitung, SEIPD-Parsing |
| `tests/test_client_write.py` | Client-Write-Pfade (upsert create, delete) mit Fake-Keyring |

## gpg-Split in der CI

Die gpg-abhängigen Tests (`test_crypto.py`, `test_merge_cards.py`)
laufen in der CI getrennt mit `continue-on-error` (gpg-
versionsabhängig). Alle übrigen Tests müssen grün sein.

## Traceability

Die vollständige Zuordnung REQ ↔ Tests steht in
`docs/requirements.md` (Spalte „Abgedeckt durch"); die Tests selbst
tragen ihre REQ-ID als Kommentar (`# REQ-###`) über der
Testfunktion.

## Regeln

- Neue Funktionalität kommt mit Tests; der REQ-Kommentar ist Pflicht
  (sonst failt der Meta-Test).
- Nicht automatisiert prüfbare Anforderungen (z. B. REQ-013
  HA-Integration) stehen im Abschnitt „Nicht testbare Anforderungen"
  und werden manuell verifiziert.
- Ausführen: `python -m pytest tests/ -q`
