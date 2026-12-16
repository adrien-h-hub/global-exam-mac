#!/usr/bin/env python3
"""Write the bundled ge_secrets.json used by Windows/macOS release builds.

The Supabase pair is required.  The Discord support webhook is optional: it
comes from GE_SECRETS_JSON or the separate DISCORD_WEBHOOK_URL secret and is
written next to the Supabase keys.  Values are never printed.
"""

import json
import os
import sys
from pathlib import Path

REQUIRED_KEYS = ("SUPABASE_URL", "SUPABASE_KEY")
DISCORD_ENV_KEYS = ("DISCORD_WEBHOOK_URL", "GE_DISCORD_WEBHOOK_URL")
DISCORD_SECRET_KEY = "DISCORD_WEBHOOK_URL"


def build_secrets(environ=None):
    environ = os.environ if environ is None else environ
    raw = str(environ.get("GE_SECRETS_JSON", "") or "").strip()
    if not raw:
        raise ValueError("GE_SECRETS_JSON repository secret is not set")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ValueError(f"GE_SECRETS_JSON is not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise ValueError("GE_SECRETS_JSON must be a JSON object")
    missing = [key for key in REQUIRED_KEYS if not data.get(key)]
    if missing:
        raise ValueError("GE_SECRETS_JSON is missing: " + ", ".join(missing))
    webhook = str(data.get(DISCORD_SECRET_KEY) or "").strip()
    if not webhook:
        for key in DISCORD_ENV_KEYS:
            candidate = str(environ.get(key, "") or "").strip()
            if candidate:
                webhook = candidate
                break
    if webhook:
        if not webhook.lower().startswith("https://"):
            raise ValueError("Discord webhook URL must use https://")
        data[DISCORD_SECRET_KEY] = webhook
    return data


def write_secrets(output, environ=None):
    data = build_secrets(environ)
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    keys = ", ".join(sorted(data))
    print(f"wrote {path} keys: {keys}")
    return path


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    output = argv[0] if argv else "ge_secrets.json"
    try:
        write_secrets(output)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    return 0


if __name__ == "__main__":
    sys.exit(main())
