"""Proton Login-Flow mit 2FA (TOTP)."""

import base64
import json
import struct
import time
import hmac
import hashlib

import httpx

import sys
sys.path.insert(0, "/home/foxcris/workspace/vibe/proton-calendar-ha")
from proton_calendar_sync import srp
from proton_calendar_sync.client import totp_code

CREDS_PATH = "/home/foxcris/.config/proton-calendar-ha/live.json"

BASE = "https://account.proton.me/api"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/161.0.0.0 Safari/537.36"
AV = "web-account@5.8.1"
LOCALE = "en_US"
ACCEPT = "application/vnd.protonmail.v1+json"
REFERER = "https://account.proton.me/login"


def b64e(b: bytes) -> str:
    return base64.standard_b64encode(b).decode("ascii")


def extract_clearsign(clearsign: str) -> str:
    lines = clearsign.splitlines()
    start = next((i for i, l in enumerate(lines) if l == "-----BEGIN PGP SIGNATURE-----"), len(lines))
    body = [
        l for l in lines[:start]
        if l.strip() and not l.startswith("-----") and not l.startswith("Hash:") and not l.startswith("Comment:")
    ]
    return "".join(body)


def main():
    creds = json.load(open(CREDS_PATH))
    username = creds["username"]
    password = creds["password"]
    totp_seed = creds.get("totpSeed", "")
    print(f"TOTP Seed vorhanden: {bool(totp_seed)}")

    c = httpx.Client(timeout=30, cookies=httpx.Cookies())

    base_headers = {
        "Content-Type": "application/json",
        "Accept": ACCEPT,
        "User-Agent": UA,
        "x-pm-appversion": AV,
        "x-pm-locale": LOCALE,
        "Referer": REFERER,
    }

    # Schritt 1: Session
    print("[1] POST /auth/v4/sessions ...")
    resp = c.post(f"{BASE}/auth/v4/sessions", json={}, headers={
        **base_headers, "x-enforce-unauthsession": "true",
    })
    data = resp.json()
    uid = data.get("UID", "")
    access_token = data.get("AccessToken", "")
    refresh_token = data.get("RefreshToken", "")
    print(f"    UID: {uid}")

    # Schritt 1b: Cookies
    print("[1b] POST /auth/v4/cookies ...")
    resp = c.post(f"{BASE}/auth/v4/cookies", json={
        "UID": uid, "ResponseType": "token", "GrantType": "refresh_token",
        "RefreshToken": refresh_token, "RedirectURI": "https://protonmail.com",
        "Persistent": 0, "State": "test",
    }, headers={**base_headers, "x-pm-uid": uid, "Authorization": f"Bearer {access_token}"})
    print(f"    Status: {resp.status_code}")

    # Schritt 2: auth/v4/info
    print("[2] POST /auth/v4/info ...")
    resp = c.post(f"{BASE}/auth/v4/info", json={"Username": username, "Intent": "Auto"},
                  headers={**base_headers, "x-pm-uid": uid})
    data = resp.json()
    print(f"    Status: {resp.status_code}, Code: {data.get('Code')}")
    if data.get("Code") != 1000:
        return
    modulus = extract_clearsign(data["Modulus"])
    salt = data["Salt"]
    server_ephemeral = data["ServerEphemeral"]
    srp_session = data["SRPSession"]

    # Schritt 3: SRP-Proofs
    print("[3] SRP-Proofs ...")
    proofs = srp.generate_proofs(
        username=username, password=password.encode(),
        salt_b64=salt, modulus_b64=modulus, server_ephemeral_b64=server_ephemeral,
    )

    # Schritt 4: core/v4/auth
    print("[4] POST /core/v4/auth ...")
    resp = c.post(f"{BASE}/core/v4/auth", json={
        "Username": username,
        "ClientEphemeral": b64e(proofs.client_ephemeral),
        "ClientProof": b64e(proofs.client_proof),
        "SRPSession": srp_session,
        "PersistentCookies": 0,
    }, headers={**base_headers, "x-pm-uid": uid, "Authorization": f"Bearer {access_token}"})
    data = resp.json()
    print(f"    Status: {resp.status_code}, Code: {data.get('Code')}")
    print(f"    Scopes: {data.get('Scopes')}")
    print(f"    TwoFactor: {data.get('TwoFactor')}, 2FA.Enabled: {data.get('2FA', {}).get('Enabled')}")

    if data.get("TwoFactor") == 1 or data.get("2FA", {}).get("Enabled") == 1:
        print("\n[5] 2FA erforderlich! TOTP-Code generieren ...")
        if not totp_seed:
            print("    FEHLER: Kein TOTP Seed in Credentials!")
            return
        code = totp_code(totp_seed)
        print(f"    TOTP-Code: {code}")

        print("[5b] POST /auth/v4/2fa ...")
        resp = c.post(f"{BASE}/auth/v4/2fa", json={
            "TwoFactorCode": code,
            "SRPSession": srp_session,
        }, headers={
            **base_headers,
            "x-pm-uid": uid,
            "Authorization": f"Bearer {access_token}",
        })
        print(f"    Status: {resp.status_code}")
        data = resp.json()
        print(f"    Code: {data.get('Code')}")
        print(f"    Scopes: {data.get('Scopes')}")
        print(f"    Scope: {data.get('Scope', 'N/A')}")

        if data.get("Code") == 1000:
            # Schritt 6: keys/salts
            print("\n[6] GET /core/v4/keys/salts ...")
            resp = c.get(f"{BASE}/core/v4/keys/salts", headers={
                "Accept": ACCEPT, "User-Agent": UA,
                "x-pm-appversion": AV, "x-pm-locale": LOCALE,
                "x-pm-uid": uid, "Referer": REFERER,
            })
            print(f"    Status: {resp.status_code}")
            if resp.status_code == 200:
                salts = resp.json().get("KeySalts", [])
                print(f"    ✅ {len(salts)} KeySalts!")
                for s in salts:
                    print(f"      ID: {s.get('ID', '')[:20]}...")
            else:
                print(f"    Error: {resp.text[:200]}")


if __name__ == "__main__":
    main()
