"""Live-Verifikation gegen das echte Proton-Testkonto.

Ausführen:  PROTON_CREDENTIALS=~/.config/proton-calendar-ha/live.json python3 tests/live_proton_sync.py

Ablauf (wie LiveProtonSyncTest.kt): SRP-Login → TOTP-2FA → Refresh → KeySalts →
User-Keys → Address-Keys → Mailbox-Passphrase → privater Address-Key →
Kalender laden → Events laden + E2E-entschlüsseln.

Secrets werden ausschließlich aus dem Credentials-File gelesen und nie
ausgegeben (nur abgeleitete Fakten: Längen, Status, Counts).
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from proton_calendar_sync import srp
from proton_calendar_sync.client import (
    ProtonAuthClient,
    ProtonCalendarClient,
    ProtonApiException,
    totp_code,
)


def main() -> int:
    cred_path = os.environ.get("PROTON_CREDENTIALS", os.path.expanduser("~/.config/proton-calendar-ha/live.json"))
    with open(cred_path) as f:
        creds = json.load(f)
    # nur abgeleitete Fakten loggen
    print(f"[live] credentials file ok, fields: {sorted(creds)}")
    username = creds["username"]
    password = creds["password"]
    totp_seed = creds.get("totpSeed", "")
    mailbox_pw = creds.get("mailboxPassword", "")

    auth = ProtonAuthClient()

    print("[live] step 1: /auth/v4/info + SRP /auth/v4 ...")
    status, payload, err = auth.login(username, password)
    print(f"[live] login status: {status}" + (f" error: {err}" if err else ""))
    if status == "failure":
        return 1

    if status == "twofactor_required":
        if not totp_seed:
            print("[live] 2FA required, but no totpSeed in credentials")
            return 1
        code = totp_code(totp_seed)
        print(f"[live] step 2: /auth/v4/2fa (TOTP, len={len(code)}) ...")
        result = auth.complete_two_factor(payload, code)
        print(f"[live] 2FA ok, uid len={len(result.uid)}, scope={result.scope!r}")
    else:
        result = payload
        print(f"[live] login success without 2FA, uid len={len(result.uid)}")

    print("[live] step 3: key salts ...")
    salts = result.key_salts or auth.fetch_key_salts(result.access_token, result.uid)
    print(f"[live] keySalts count: {len(salts)}")

    print("[live] step 4: user keys (core/v4/users) ...")
    user_keys = auth.fetch_user_keys(result.access_token, result.uid)
    print(f"[live] user keys count: {len(user_keys)}")
    primary = next((k for k in user_keys if k.get("Primary") == 1), user_keys[0] if user_keys else None)
    if not primary or not primary.get("PrivateKey"):
        print("[live] FAIL: no primary user key with PrivateKey")
        return 1

    print("[live] step 5: addresses (core/v4/addresses) ...")
    addresses = auth.fetch_addresses(result.access_token, result.uid)
    print(f"[live] addresses count: {len(addresses)}, emails: {[a.get('Email') for a in addresses]}")
    addr_keys = [k for a in addresses for k in a.get("Keys", []) if k.get("PrivateKey")]
    print(f"[live] address keys with PrivateKey: {len(addr_keys)}")
    if not addr_keys:
        print("[live] FAIL: no address key with PrivateKey")
        return 1
    addr_key = next((k for k in addr_keys if k.get("Primary") == 1), addr_keys[0])

    print("[live] step 6: mailbox passphrase + decrypt address key (E2E) ...")
    # KeySalt zum primären User-Key wählen (nicht den ersten Eintrag)
    primary_salt = next((s for kid, s in salts if kid == primary.get("ID")), salts[0][1] if salts else "")
    passphrase = srp.mailbox_password(password.encode(), primary_salt) if primary_salt else mailbox_pw
    print(f"[live] passphrase derived, len={len(passphrase)}")

    cal = ProtonCalendarClient(result.access_token, result.uid, account_email=username)
    cal.set_address_key(addr_key["PrivateKey"], passphrase)
    print("[live] address key imported into gpg keyring")

    print("[live] step 7: list calendars ...")
    calendars = cal.list_calendars()
    print(f"[live] calendars: {[(c.id, c.name, c.color) for c in calendars]}")
    if not calendars:
        print("[live] FAIL: no calendars")
        return 1

    total_events = 0
    for c in calendars:
        print(f"[live] step 8: calendar {c.name!r} — key chain + events ...")
        km = cal.ensure_calendar_key(c.id)
        print(f"[live]   calendar key ok, member_id len={len(km['member_id'])}")
        events = cal.list_events(c.id)
        total_events += len(events)
        for e in events[:5]:
            print(
                f"[live]   event uid={e.uid[:12]}... summary={e.summary!r} "
                f"start={e.start_ms} deleted={e.deleted} rrule={e.recurrence_rule!r}"
            )
        print(f"[live]   events in {c.name!r}: {len(events)}")

    print(f"[live] DONE — calendars={len(calendars)} events_total={total_events}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
