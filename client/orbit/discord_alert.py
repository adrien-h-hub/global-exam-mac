"""Free Discord webhook alert for new support tickets.

The webhook URL lives in the bundled ``ge_secrets.json`` next to the Supabase
keys (or in ``DISCORD_WEBHOOK_URL`` for a source run).  A Discord failure must
never change the ticket result: the caller already saved the ticket before this
module is used, and every network or JSON error is caught here.
"""

import json
import os
import threading
import urllib.error
import urllib.request

from . import config

DISCORD_USERNAME = "Global Exam Bot"
DISCORD_PING_USER_ID = "1069960682981826601"
PING_SECRET_KEY = "DISCORD_PING_USER_ID"
DESCRIPTION_LIMIT = 200
WEBHOOK_SECRET_KEYS = (
    "DISCORD_WEBHOOK_URL",
    "DISCORD_SUPPORT_WEBHOOK_URL",
    "DISCORD_WEBHOOK",
)
WEBHOOK_ENV_KEYS = ("DISCORD_WEBHOOK_URL", "GE_DISCORD_WEBHOOK_URL")
DEFAULT_TIMEOUT = 5.0
DIAGNOSTIC_LOG_LIMIT = 1400
DISCORD_MESSAGE_LIMIT = 1950


def _clean_line(value, limit=None):
    text = " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split())
    if limit is not None:
        text = text[: int(limit)]
    return text


def _valid_ping_user_id(value):
    text = str(value or "").strip()
    if text.isdigit() and len(text) >= 5:
        return text
    return ""


def load_ping_user_id(secrets=None, environ=None, filename="ge_secrets.json"):
    """Read DISCORD_PING_USER_ID from secrets, else use the owner constant."""
    environ = os.environ if environ is None else environ
    if isinstance(secrets, dict):
        user_id = _valid_ping_user_id(secrets.get(PING_SECRET_KEY))
        if user_id:
            return user_id
    user_id = _valid_ping_user_id(environ.get(PING_SECRET_KEY))
    if user_id:
        return user_id
    try:
        from . import auth

        data, error = auth.load_secrets(filename)
    except Exception:
        data, error = None, "unavailable"
    if not error and isinstance(data, dict):
        user_id = _valid_ping_user_id(data.get(PING_SECRET_KEY))
        if user_id:
            return user_id
    return DISCORD_PING_USER_ID


def _diagnostic_log_excerpt(report=None, diagnostic_log=None, limit=DIAGNOSTIC_LOG_LIMIT):
    """Return a bounded text excerpt of the hidden diagnostic log."""
    text = ""
    if diagnostic_log is not None:
        if isinstance(diagnostic_log, (list, tuple)):
            text = "\n".join(str(line) for line in diagnostic_log)
        else:
            text = str(diagnostic_log)
    elif isinstance(report, dict):
        lines = report.get("log_tail")
        if isinstance(lines, (list, tuple)):
            text = "\n".join(str(line) for line in lines)
        elif lines:
            text = str(lines)
        if not text.strip():
            text = str(report.get("report_text") or "")
    lines = [
        line.rstrip()
        for line in str(text or "").replace("\r\n", "\n").replace("\r", "\n").splitlines()
    ]
    try:
        from . import support

        lines = support.redact_log_lines(lines)
    except Exception:
        pass
    text = "\n".join(lines).strip()
    if not text:
        return ""
    limit = max(120, int(limit or DIAGNOSTIC_LOG_LIMIT))
    if len(text) > limit:
        text = text[-limit:]
    return text


def build_ticket_message(
    ticket_number,
    username,
    version,
    os_name,
    description="",
    ping_user_id=DISCORD_PING_USER_ID,
    report=None,
    diagnostic_log=None,
):
    """Short readable line for the owner's Discord channel, with a user ping."""
    number = str(ticket_number).strip()
    user = _clean_line(username, 80) or "unknown"
    app_version = _clean_line(version, 40) or "unknown"
    platform = _clean_line(os_name, 60) or "unknown"
    summary = _clean_line(description, DESCRIPTION_LIMIT)
    ping_id = _valid_ping_user_id(ping_user_id) or DISCORD_PING_USER_ID
    message = (
        f"<@{ping_id}> New support ticket #{number} from {user} "
        f"(v{app_version}, {platform}): {summary}"
    )
    excerpt = _diagnostic_log_excerpt(report=report, diagnostic_log=diagnostic_log)
    if excerpt:
        header = "\n\nDiagnostic log (hidden from user):\n```\n"
        footer = "\n```"
        room = DISCORD_MESSAGE_LIMIT - len(message) - len(header) - len(footer)
        if room >= 120:
            message += header + excerpt[-room:] + footer
    return message[:DISCORD_MESSAGE_LIMIT]


def build_ticket_payload(
    ticket_number,
    username,
    version,
    os_name,
    description="",
    ping_user_id=DISCORD_PING_USER_ID,
    report=None,
    diagnostic_log=None,
):
    """Exact Discord webhook JSON body; only the owner user ping is allowed."""
    ping_id = _valid_ping_user_id(ping_user_id) or DISCORD_PING_USER_ID
    return {
        "username": DISCORD_USERNAME,
        "content": build_ticket_message(
            ticket_number,
            username,
            version,
            os_name,
            description,
            ping_user_id=ping_id,
            report=report,
            diagnostic_log=diagnostic_log,
        ),
        "allowed_mentions": {"users": [ping_id]},
    }


def _valid_webhook_url(value):
    url = str(value or "").strip()
    if not url:
        return ""
    low = url.lower()
    if not low.startswith("https://"):
        return ""
    if "discord.com/api/webhooks/" not in low and "discordapp.com/api/webhooks/" not in low:
        return ""
    return url


def load_webhook_url(secrets=None, environ=None, filename="ge_secrets.json"):
    """Resolve the Discord webhook from bundled secrets, with environment fallback."""
    environ = os.environ if environ is None else environ
    if isinstance(secrets, dict):
        for key in WEBHOOK_SECRET_KEYS:
            url = _valid_webhook_url(secrets.get(key))
            if url:
                return url
    for key in WEBHOOK_ENV_KEYS:
        url = _valid_webhook_url(environ.get(key))
        if url:
            return url
    try:
        from . import auth

        data, error = auth.load_secrets(filename)
    except Exception:
        data, error = None, "unavailable"
    if not error and isinstance(data, dict):
        for key in WEBHOOK_SECRET_KEYS:
            url = _valid_webhook_url(data.get(key))
            if url:
                return url
    return ""


def send_payload(url, payload, timeout=DEFAULT_TIMEOUT, opener=None):
    """POST one JSON payload.  Returns a small result dict, never raises."""
    webhook = _valid_webhook_url(url)
    if not webhook:
        return {"ok": False, "error": "missing_webhook"}
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        webhook,
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "GlobalExamBot/" + str(config.CURRENT_VERSION or ""),
        },
        method="POST",
    )
    opener = opener or urllib.request.urlopen
    response = None
    try:
        response = opener(request, timeout=float(timeout or DEFAULT_TIMEOUT))
        status = getattr(response, "status", None)
        if status is None and hasattr(response, "getcode"):
            status = response.getcode()
        if status is None:
            status = 204
        try:
            response.read()
        except Exception:
            pass
        ok = 200 <= int(status) < 300
        return {"ok": ok, "status": int(status)}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": getattr(exc, "code", 0), "error": "http_error"}
    except Exception as exc:
        return {"ok": False, "error": exc.__class__.__name__}
    finally:
        if response is not None:
            try:
                response.close()
            except Exception:
                pass


def notify_ticket_saved(
    *,
    ticket_number,
    username,
    version,
    os_name,
    description="",
    report=None,
    diagnostic_log=None,
    webhook_url=None,
    secrets=None,
    background=True,
    timeout=DEFAULT_TIMEOUT,
    opener=None,
    environ=None,
):
    """Send the ticket alert after the database saved the ticket.

    With ``background=True`` (the app default) a daemon thread posts the
    message, so a slow or broken Discord endpoint cannot delay the ticket UI.
    Returns ``True`` when a message was queued/sent, ``False`` when no webhook
    is configured.  Every error is contained.
    """
    try:
        url = _valid_webhook_url(webhook_url) or load_webhook_url(
            secrets=secrets, environ=environ
        )
    except Exception:
        url = ""
    if not url:
        return False
    try:
        ping_user_id = load_ping_user_id(secrets=secrets, environ=environ)
        payload = build_ticket_payload(
            ticket_number,
            username,
            version,
            os_name,
            description,
            ping_user_id=ping_user_id,
            report=report,
            diagnostic_log=diagnostic_log,
        )
    except Exception:
        return False

    def deliver():
        try:
            result = send_payload(url, payload, timeout=timeout, opener=opener)
            if not result.get("ok"):
                config.emit(
                    "[DISCORD] Ticket alert not delivered: "
                    + str(result.get("error") or result.get("status") or "unknown")
                )
            return result
        except Exception as exc:  # a notification must never crash a worker
            config.emit(f"[DISCORD] Ticket alert failed: {exc.__class__.__name__}")
            return {"ok": False, "error": "exception"}

    if background:
        try:
            threading.Thread(target=deliver, daemon=True).start()
        except Exception:
            return False
        return True
    try:
        result = deliver()
    except Exception:
        return False
    return bool(result.get("ok"))
