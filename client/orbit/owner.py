"""Owner panel service key loading and admin RPC helpers.

The owner panel needs a privileged Supabase key on the owner's machine only.
The key is never read from the bundled publishable secrets file and is never
written by the app. It comes from the environment or from an owner-only file in
the app data directory (``owner_key.json`` or ``owner_key.env``).
"""

import json
import os
from pathlib import Path

from . import config, plans

OWNER_FILE_NAMES = ("owner_key.json", "owner_key.env")
MAX_DEVICE_SLOTS = 5
OWNER_KEY_NAMES = (
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_SERVICE_KEY",
    "SERVICE_ROLE_KEY",
)

try:  # Imported lazily in tests through the ``_supabase_create_client`` seam.
    from supabase import create_client as _supabase_create_client
except Exception:  # pragma: no cover - exercised only when the package is absent
    _supabase_create_client = None


def owner_key_path(data_dir=None):
    """Default owner credential file path shown in the setup notice."""
    base = Path(data_dir) if data_dir else Path(config.DATA_DIR)
    return str(base / "owner_key.json")


def _credential_file(path):
    text = Path(path).read_text(encoding="utf-8")
    stripped = text.strip()
    if not stripped:
        return {}
    try:
        data = json.loads(stripped)
    except ValueError:
        data = {}
        for line in stripped.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            data[key.strip()] = value.strip().strip("'\"")
    if not isinstance(data, dict):
        return {}
    return {str(key).upper(): value for key, value in data.items()}


def _owner_file(data_dir=None):
    base = Path(data_dir) if data_dir else Path(config.DATA_DIR)
    for name in OWNER_FILE_NAMES:
        candidate = base / name
        try:
            if candidate.is_file():
                return candidate, _credential_file(candidate)
        except OSError:
            continue
    return base / OWNER_FILE_NAMES[0], {}


def _privileged_key(key):
    """True only for a Supabase service-role key (never an anon key)."""
    try:
        from .auth import _privileged_key as is_privileged

        return bool(is_privileged(key))
    except Exception:
        return False


def load_owner_credentials(env=None, data_dir=None, app_secrets=None):
    """Return ``(url, service_key, key_path)`` without ever raising.

    Environment values take precedence over the owner file. The URL may also
    come from the bundled publishable secrets, but the privileged key may not.
    ``SUPABASE_KEY`` is never accepted as an owner key.
    """
    env = os.environ if env is None else env
    env_data = {str(key).upper(): value for key, value in env.items()}
    bundled = app_secrets if isinstance(app_secrets, dict) else {}
    bundled_url = str(
        bundled.get("SUPABASE_URL") or bundled.get("SUPABASE_PROJECT_URL") or ""
    ).strip()
    path, file_data = _owner_file(data_dir)

    def pick(mapping, names):
        for name in names:
            value = mapping.get(name)
            if value:
                return str(value).strip()
        return ""

    url = (
        pick(env_data, ("SUPABASE_URL", "SUPABASE_PROJECT_URL"))
        or pick(file_data, ("SUPABASE_URL", "SUPABASE_PROJECT_URL"))
        or bundled_url
    )
    candidate = pick(env_data, OWNER_KEY_NAMES) or pick(file_data, OWNER_KEY_NAMES)
    key = candidate if _privileged_key(candidate) else ""
    return url, key, str(path)


def owner_credentials_ready(url, key):
    """True when a usable https URL and a privileged owner key exist."""
    return (
        bool(str(url or "").strip().lower().startswith("https://"))
        and bool(str(key or "").strip())
        and _privileged_key(key)
    )


def create_owner_client(url, key):
    """Create a separate privileged Supabase client for the owner panel."""
    if not owner_credentials_ready(url, key):
        raise ValueError("Owner credentials are missing or incomplete.")
    factory = _supabase_create_client
    if factory is None:
        try:
            from supabase import create_client as factory
        except Exception as exc:  # pragma: no cover - depends on environment
            raise RuntimeError("The supabase package is not installed.") from exc
    return factory(url, key)


def _response_data(response):
    return getattr(response, "data", response)


def _error_payload(exc):
    text = str(exc).strip() or exc.__class__.__name__
    return {"ok": False, "error": "request_failed", "detail": text[:300]}


def _action(client, name, params):
    try:
        data = _response_data(client.rpc(name, params).execute())
    except Exception as exc:
        return _error_payload(exc)
    if isinstance(data, dict):
        if data.get("ok") is False:
            return data
        if "ok" not in data:
            return {"ok": True, "data": data}
        return data
    if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
        item = data[0]
        return item if "ok" in item else {"ok": True, "data": item}
    return {"ok": True, "data": data}


def _list(client, name):
    try:
        data = _response_data(client.rpc(name, {}).execute())
    except Exception as exc:
        return _error_payload(exc)
    if isinstance(data, dict) and data.get("ok") is False:
        return data
    if isinstance(data, dict):
        for key in ("rows", "items", "data"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
        else:
            data = [data]
    if not isinstance(data, list):
        data = []
    return {"ok": True, "rows": [row for row in data if isinstance(row, dict)]}


def list_account_requests(client):
    return _list(client, "admin_list_account_requests")


def list_licences(client):
    return _list(client, "admin_list_licences")


def decide_account(
    client,
    request_id,
    decision,
    note="",
    license_key=None,
    plan=None,
    overwrite=False,
):
    params = {
        "p_request_id": int(request_id),
        "p_decision": str(decision),
        "p_license_key": license_key or None,
        "p_plan": plans.normalise_plan(plan) or plan or None,
        "p_start_date": None,
        "p_end_date": None,
        "p_note": (note or "").strip(),
        "p_decided_by": "owner-panel",
        "p_overwrite": bool(overwrite),
    }
    return _action(client, "decide_account", params)


def set_licence_status(client, license_key, status):
    return _action(
        client,
        "admin_set_licence_status",
        {"p_license_key": str(license_key or "").strip(), "p_status": str(status)},
    )


def extend_licence(client, license_key, end_date):
    return _action(
        client,
        "admin_extend_licence",
        {
            "p_license_key": str(license_key or "").strip(),
            "p_end_date": str(end_date),
        },
    )


def set_plan(client, license_key, plan):
    return _action(
        client,
        "admin_set_plan",
        {
            "p_license_key": str(license_key or "").strip(),
            "p_plan": str(plan or "").strip().lower(),
        },
    )


def set_renewal(client, license_key, renew_url, renew_message):
    from . import renewal

    url = str(renew_url or "").strip()
    if url and not renewal.clean_url(url):
        return {"ok": False, "error": "invalid_url"}
    return _action(
        client,
        "admin_set_renewal",
        {
            "p_license_key": str(license_key or "").strip(),
            "p_renew_url": url,
            "p_renew_message": str(renew_message or "").strip(),
        },
    )


def set_device_limit(client, license_key, limit):
    return _action(
        client,
        "admin_set_device_limit",
        {
            "p_license_key": str(license_key or "").strip(),
            "p_device_limit": int(limit),
        },
    )


def list_support_tickets(client):
    return _list(client, "admin_list_support_tickets")


def close_support_ticket(client, ticket_number, reply=""):
    try:
        number = int(ticket_number)
    except (TypeError, ValueError):
        return {"ok": False, "error": "invalid"}
    return _action(
        client,
        "admin_close_support_ticket",
        {
            "p_ticket_number": number,
            "p_reply": str(reply or "").strip()[:2000],
        },
    )


def newest_tickets(rows):
    """Owner ticket list, newest first."""
    items = [row for row in (rows or []) if isinstance(row, dict)]

    def key(row):
        try:
            number = int(row.get("ticket_number") or 0)
        except (TypeError, ValueError):
            number = 0
        return (str(row.get("created_at") or ""), number)

    return sorted(items, key=key, reverse=True)


def ticket_report_preview(report, limit=1200):
    """Readable masked report text for one owner ticket card."""
    if isinstance(report, str):
        text = report
    elif isinstance(report, dict):
        parts = []
        summary = report.get("report_text") or report.get("summary")
        if summary:
            parts.append(str(summary))
        settings = report.get("settings")
        if isinstance(settings, dict) and settings:
            parts.append(
                "Settings: "
                + json.dumps(settings, ensure_ascii=False, sort_keys=True, default=str)
            )
        log_tail = report.get("log_tail") or report.get("logs")
        if isinstance(log_tail, list) and log_tail:
            parts.append("Log:\n" + "\n".join(str(line) for line in log_tail))
        if not parts and report:
            parts.append(
                json.dumps(report, ensure_ascii=False, sort_keys=True, default=str)
            )
        text = "\n".join(parts)
    else:
        text = ""
    text = str(text).strip()
    if limit and len(text) > int(limit):
        return text[: max(0, int(limit) - 1)].rstrip() + "…"
    return text


def pending_requests(rows):
    """Keep only pending requests, newest first."""
    pending = [
        row
        for row in (rows or [])
        if isinstance(row, dict)
        and str(row.get("status") or "").strip().lower() == "pending"
    ]
    pending.sort(
        key=lambda row: str(row.get("created_at") or row.get("id") or ""),
        reverse=True,
    )
    return pending


def short_device(value):
    text = str(value or "").strip()
    if len(text) <= 18:
        return text
    return text[:8] + "..." + text[-6:]


def licence_devices(row):
    """Return readable registered device labels from one licence row."""
    row = row if isinstance(row, dict) else {}
    devices = row.get("devices")
    labels = []
    if isinstance(devices, list):
        for item in devices:
            if isinstance(item, dict):
                value = (
                    item.get("hwid")
                    or item.get("device_id")
                    or item.get("id")
                    or item.get("name")
                    or ""
                )
                status = str(item.get("status") or "").strip()
                label = short_device(value)
                if label and status:
                    label = f"{label} ({status})"
                if label:
                    labels.append(label)
            elif item:
                labels.append(short_device(item))
    elif isinstance(devices, int) and not isinstance(devices, bool) and devices > 0:
        labels.append(str(devices))
    if not labels:
        for name in ("hwid", "device_hwid", "device_id"):
            value = row.get(name)
            if value:
                labels.append(short_device(value))
                break
    return labels
