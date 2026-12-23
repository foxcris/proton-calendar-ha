"""Playwright: Proton Login mit 2FA + Cookie-Extraktion."""

import json
from playwright.sync_api import sync_playwright

from proton_calendar_sync.client import totp_code

CREDS_PATH = "/home/foxcris/.config/proton-calendar-ha/live.json"


def main():
    creds = json.load(open(CREDS_PATH))
    username = creds["username"]
    password = creds["password"]
    totp_seed = creds.get("totpSeed", "")
    print(f"TOTP Seed: {bool(totp_seed)}")

    requests_log = []
    responses_log = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()

        def on_request(request):
            if any(k in request.url for k in ["auth/v4", "keys/salts", "core/v4", "calendar/v1", "auth/refresh", "2fa"]):
                requests_log.append({
                    "method": request.method,
                    "url": request.url,
                    "headers": dict(request.headers),
                    "post_data": request.post_data,
                })
                print(f"[REQ] {request.method} {request.url}", flush=True)

        def on_response(response):
            if any(k in response.url for k in ["auth/v4", "keys/salts", "core/v4", "calendar/v1", "auth/refresh", "2fa"]):
                try:
                    body = response.text()
                    responses_log.append({
                        "url": response.url,
                        "status": response.status,
                        "body": body[:2000],
                    })
                    print(f"[RES] {response.status} {response.url}", flush=True)
                except:
                    pass

        page.on("request", on_request)
        page.on("response", on_response)

        # Zu calendar.proton.me
        print("Navigiere zu calendar.proton.me ...", flush=True)
        page.goto("https://calendar.proton.me", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)

        # Schritt 1: Email
        print(f"Schritt 1: Email {username} ...", flush=True)
        page.fill('input[type="email"], input[name="username"], input[autocomplete="username"]', username, timeout=10000)
        page.click('button:has-text("Continue"), button[type="submit"]', timeout=10000)

        # Schritt 2: Passwort
        page.wait_for_selector('input[type="password"]', timeout=15000)
        print("Schritt 2: Passwort ...", flush=True)
        page.fill('input[type="password"]', password, timeout=10000)
        page.click('button:has-text("Sign in"), button[type="submit"]', timeout=10000)
        print("Sign in geklickt.", flush=True)

        # Schritt 3: 2FA-Code
        print("Warte auf 2FA-Bildschirm ...", flush=True)
        page.wait_for_selector('input[inputmode="numeric"], input[autocomplete="one-time-code"]', timeout=15000)
        code = totp_code(totp_seed)
        print(f"Schritt 3: 2FA-Code {code} ...", flush=True)
        # 6 Einzel-Felder oder ein Feld
        try:
            # Ein Feld mit 6 Ziffern
            page.fill('input[inputmode="numeric"], input[autocomplete="one-time-code"]', code, timeout=5000)
        except:
            # 6 separate Felder
            inputs = page.query_selector_all('input[inputmode="numeric"]')
            for i, digit in enumerate(code):
                if i < len(inputs):
                    inputs[i].fill(digit)
        page.click('button:has-text("Authenticate"), button[type="submit"]', timeout=10000)
        print("Authenticate geklickt.", flush=True)

        print("Warte 30 Sekunden auf Calendar-APIs ...", flush=True)
        page.wait_for_timeout(30000)

        # Cookies extrahieren
        cookies = context.cookies()
        cookie_dict = {}
        for c in cookies:
            if "proton" in c["domain"]:
                cookie_dict[c["name"]] = c["value"]
        print(f"\n{len(cookie_dict)} Cookies:", flush=True)
        for name, val in cookie_dict.items():
            print(f"  {name}: {val[:40]}...", flush=True)

        with open("/tmp/proton_cookies.json", "w") as f:
            json.dump(cookie_dict, f, indent=2)
        print(f"Cookies gespeichert in /tmp/proton_cookies.json", flush=True)

        with open("/tmp/proton_requests.json", "w") as f:
            json.dump({"requests": requests_log, "responses": responses_log}, f, indent=2)
        print(f"Requests gespeichert in /tmp/proton_requests.json", flush=True)

        page.screenshot(path="/tmp/proton_calendar.png")
        print("Screenshot: /tmp/proton_calendar.png", flush=True)

        browser.close()


if __name__ == "__main__":
    main()
