#!/usr/bin/env python3
"""Write the bundled ge_secrets.json used by Windows/macOS release builds.

The Supabase pair and the Discord support webhook are both required: a release
built without the webhook would save tickets but never alert the owner on
Discord.  The webhook comes from GE_SECRETS_JSON or the separate
DISCORD_WEBHOOK_URL secret.  Values are never printed.
"""

import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

REQUIRED_KEYS = ("SUPABASE_URL", "SUPABASE_KEY")
DISCORD_ENV_KEYS = ("DISCORD_WEBHOOK_URL", "GE_DISCORD_WEBHOOK_URL")
DISCORD_SECRET_KEY = "DISCORD_WEBHOOK_URL"
DISCORD_SECRET_KEYS = ("DISCORD_WEBHOOK_URL", "DISCORD_SUPPORT_WEBHOOK_URL", "DISCORD_WEBHOOK")
WEBHOOK_HOSTS = {
    "discord.com",
    "discordapp.com",
    "ptb.discord.com",
    "canary.discord.com",
    "ptb.discordapp.com",
    "canary.discordapp.com",
}
WEBHOOK_PATH = re.compile(r"^/api(?:/v\d+)?/webhooks/\d+/[^/?#\s]+$", re.IGNORECASE)


def valid_webhook_url(value):
    """Return the URL when it is a real https Discord webhook, else an empty string."""
    url = str(value or "").strip()
    if not url:
        return ""
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return ""
    if parsed.scheme.lower() != "https":
        return ""
    if (parsed.hostname or "").lower() not in WEBHOOK_HOSTS:
        return ""
    if not WEBHOOK_PATH.match(parsed.path or ""):
        return ""
    return url


def _webhook_from_mapping(data):
    lowered = {}
    for key, value in data.items():
        if isinstance(key, str):
            lowered.setdefault(key.strip().lower(), value)
    for key in DISCORD_SECRET_KEYS:
        url = valid_webhook_url(data.get(key)) or valid_webhook_url(lowered.get(key.lower()))
        if url:
            return url
    return ""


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
    webhook = _webhook_from_mapping(data)
    if not webhook:
        for key in DISCORD_ENV_KEYS:
            candidate = valid_webhook_url(environ.get(key))
            if candidate:
                webhook = candidate
                break
    if not webhook:
        raise ValueError(
            "Discord support webhook is missing: set DISCORD_WEBHOOK_URL "
            "(or DISCORD_WEBHOOK_URL inside GE_SECRETS_JSON) to "
            "https://discord.com/api/webhooks/<id>/<token>"
        )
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
