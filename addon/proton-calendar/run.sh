#!/usr/bin/env bash
# Add-on-Entrypoint: Optionen aus /data/options.json als Env an den Service.
set -euo pipefail

OPTIONS=/data/options.json

# CHANGED: the option-parsing python now execs the server itself — env vars set
#          in the previous heredoc subprocess were lost before the server started
exec python3 - <<'PY'
import json, os, sys

with open("/data/options.json") as f:
    opts = json.load(f)

mapping = {
    "PROTON_USERNAME": "proton_username",
    "PROTON_PASSWORD": "proton_password",
    "TOTP_SEED": "totp_seed",
    "MAILBOX_PASSWORD": "mailbox_password",
    "PROTON_COOKIES": "proton_cookies",
    "API_TOKEN": "api_token",
    "SYNC_INTERVAL_SECONDS": "sync_interval_seconds",
    "LISTEN_PORT": "listen_port",
}
for env_key, opt_key in mapping.items():
    val = opts.get(opt_key)
    if val is not None and str(val) != "":
        os.environ[env_key] = str(val)

has_cookies = bool(os.environ.get("PROTON_COOKIES"))
has_credentials = bool(os.environ.get("PROTON_USERNAME")) and bool(os.environ.get("PROTON_PASSWORD"))
if not has_cookies and not has_credentials:
    print("FATAL: Entweder PROTON_COOKIES oder PROTON_USERNAME+PROTON_PASSWORD müssen gesetzt sein!", file=sys.stderr)
    sys.exit(1)
if not os.environ.get("API_TOKEN"):
    print("FATAL: API_TOKEN fehlt!", file=sys.stderr)
    sys.exit(1)

print(f"[run.sh] starting proton-calendar service on port {os.environ.get('LISTEN_PORT', '8099')}, "
      f"sync interval {os.environ.get('SYNC_INTERVAL_SECONDS', '3600')}s")

# CHANGED: replace this process with the server — options env is preserved
os.execv(sys.executable, [sys.executable, "/app/server.py"])
PY
