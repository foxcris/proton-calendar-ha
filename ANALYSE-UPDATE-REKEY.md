# Update-Pfad (Rekey) — Analyse & Findings

**Stand:** 2026-12-23
**Status:** Nicht gelöst — Create/Read/Delete funktionieren, Update (Rekey) erzeugt korrupte Cards

---

## Problem

Beim Update eines Events (bestehendes Event mit `server_id`) sollen die encrypted Cards (Type 3) mit dem **bestehenden Session-Key** neu verschlüsselt werden (Rekey). Der Server behält die bestehenden KeyPackets und akzeptiert nur neue DataPackets.

## Was funktioniert

| Komponente | Status | Notiz |
|------------|--------|-------|
| `recover_session_key` | ✅ | Session-Key aus bestehendem KeyPacket + DataPacket extrahierbar |
| `encrypt_with_session_key` (`--override-session-key`) | ✅ offline | Offline-Test mit selbst generiertem Key: perfekt |
| `encrypt_with_session_key` + `decrypt_packets` | ✅ live | In isolation funktioniert der Zyklus |
| Sequence-Fix | ✅ | Server verlangt `SEQUENCE` increment — `_extract_sequence()` liest vom Server |
| KeyPackets beim Update | ❌ | Server: `"SharedKeyPacket is not allowed"` — dürfen nicht gesendet werden |

## Was nicht funktioniert

| Komponente | Status | Notiz |
|------------|--------|-------|
| Update → Server speichert korruptes Data | ❌ | Decrypt der Type=3 Cards nach Update schlägt fehl |
| Server raw vs. gesendetes Data | ⚠️ | Server speichert `raw=467-469 bytes`, gesendet `448 bytes` — Differenz ~19-21 bytes |

## Detaillierte Findings

### 1. Server modifiziert das DataPacket?

```
 Gesendet (Base64→raw):  448 bytes, first byte=0xd2
 Server speichert:       467-469 bytes, first byte=0xd2
 Differenz:              ~19-21 bytes (≈ MDC-Größe?)
```

`gpg --list-packets` auf dem Server-Blob zeigt **korrektes Layout** (PKESK + SEIPD, keine invalid packets). Aber `--decrypt` schlägt fehl.

### 2. Session-Key Recovery funktioniert aus korruptem Event

```python
algo, skey = cal_kr.recover_session_key(server_kp, server_raw)
# ✅ FUNKTIONIERT — algo=9, len=32
```

Aber `decrypt_packets(server_kp + server_raw)` schlägt fehl. Widerspruch: `--show-session-key` kann den Key extrahieren, aber `--decrypt` kann nicht decrypted.

### 3. KeyPacket Vergleich

```
Server kp: 845e03ed50f6a4cfd3207512010740605de30e72...
Mein kp:   845e03ed50f6a4cfd32075120107406b447efb6b...
Gleiche Key ID: True (ED50F6A4CFD32075)
Unterschied ab Byte 15: normale zufällige Ephemeral-Werte
```

### 4. Server-Fehlermeldungen (chronologisch)

1. `"Cannot update time data without also incrementing Sequence"` → Sequence-Fix implementiert
2. `"SharedKeyPacket is not allowed"` → KeyPackets dürfen beim Update nicht gesendet werden
3. Nach beiden Fixes: Update wird akzeptiert, aber Cards sind korrupt

### 5. Offline-Test `--override-session-key`

```
Normal encrypt:    197 bytes, PKESK + SEIPD + compressed + literal
Override encrypt:  197 bytes, identische Struktur
Decrypt override:  ✅ FUNKTIONIERT
```

Offline funktioniert `--override-session-key` perfekt. Das Problem liegt im Live-Server-Verhalten.

## Ansatz für später

Mögliche Richtungen:

1. **Server-Modifikation untersuchen**: Warum speichern 467 bytes statt 448? Was appended der Server?
2. **Proton APK analysieren**: Wie macht der originale Android-Client Updates? (Decompiled APK liegt in `.tmp/apk/decompiled/`)
3. **WebClient-Requests capture**: Playwright auf calendar.proton.me, Update durchführen, Requests capture
4. **Manuelles SEIPD bauen**: AES-CFB + MDC manuell in Python (vermeidet gpg `--override-session-key`)

## Relevante Dateien

- `proton_calendar_sync/client.py` — `upsert_event()` Update-Pfad (Zeile ~540)
- `proton_calendar_sync/crypto.py` — `encrypt_with_session_key()`, `recover_session_key()`
- `proton_calendar_sync/client.py` — `_extract_sequence()` (neue Helper)
- `.tmp/update_test_event.json` — Dump eines korrupten Events
- `.tmp/server_raw.bin`, `.tmp/my_dp.bin` — Byte-Vergleich

## Test-Events im Account

| UID | Status |
|-----|--------|
| `ha-update-test@proton.me` | Gelöscht |
| `ha-update-test2@proton.me` | Korrupt (mehrfach upgedatet) |
| `ha-update-test3@proton.me` | Nicht erstellt |
| `ha-update-test4@proton.me` | Erstellt, Update fehlgeschlagen |
| `ha-update-test5@proton.me` | Korrupt nach Rekey-Update |
