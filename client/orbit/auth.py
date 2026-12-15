"""Licence verification through the Supabase server functions.

The client never reads or writes the licence tables. Login and heartbeat are
server-side functions. The publishable key in the build can call only those
functions.
"""

import base64
import json

from . import config, i18n
from .config import resolve_resource_path


class AuthError(Exception):
    """Licence verification failure; the message is shown to the user as-is."""


class MachineMismatchError(AuthError):
    """The licence is bound to a different hardware fingerprint."""


class DeviceNotRegisteredError(AuthError):
    """This computer has no device slot yet; it needs an approval code."""

    def __init__(self, machine_code, device_limit=0, devices_used=0):
        self.machine_code = _text(machine_code)
        self.device_limit = int(device_limit or 0)
        self.devices_used = int(devices_used or 0)
        super().__init__(
            i18n.t("auth.device_not_registered", code=self.machine_code or "?")
        )


class TooManyRunningError(AuthError):
    """Two registered computers already run the app on this licence."""

    def __init__(self, running=2):
        self.running = int(running or 2)
        super().__init__(i18n.t("auth.too_many_running"))


class ExpiredLicenceError(AuthError):
    """The licence is expired. Carries the owner's renewal fields."""

    def __init__(self, message, data=None):
        self.data = dict(data or {})
        super().__init__(message)


_ERROR_KEYS = {
    "no_hwid": "auth.no_hwid",
    "banned": "auth.banned",
    "invalid": "auth.invalid",
    "bad_expiry": "auth.bad_expiry",
    "expired": "auth.expired",
    "blocked": "auth.blocked",
    "pending": "auth.pending",
    "refused": "auth.refused",
    "binding_failed": "auth.binding_failed",
    "rate_limited": "auth.rate_limited",
}

# Errors returned by register_device. Each one has its own clear message.
_DEVICE_ERROR_KEYS = {
    "code_required": "auth.code_required",
    "bad_code": "auth.bad_code",
    "code_used": "auth.code_used",
    "code_expired": "auth.code_expired",
    "code_other_machine": "auth.code_other_machine",
    "slots_full": "auth.slots_full",
}


def _text(value):
    """Normalise a value for comparison; never crash on a number."""
    return "" if value is None else str(value).strip()


def _candidate_list(hwids):
    """Keep the probe order and drop empty or duplicate values."""
    candidates = []
    seen = set()
    for item in hwids or []:
        value = _text(item)
        if value and value not in seen:
            seen.add(value)
            candidates.append(value)
    return candidates


def _short_hwid(value):
    """A short, non-sensitive form for the support log."""
    text = _text(value)
    if len(text) <= 12:
        return text or "?"
    return f"{text[:8]}…{text[-4:]}"


def _jwt_role(token):
    """Return the unverified JWT role claim, or an empty string."""
    parts = str(token or "").split(".")
    if len(parts) != 3:
        return ""
    try:
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
    except (ValueError, TypeError, OSError):
        return ""
    return str(data.get("role") or "") if isinstance(data, dict) else ""


def _privileged_key(key):
    """Reject server keys that must never ship inside a desktop build."""
    text = str(key or "").strip()
    return text.startswith("sb_secret_") or _jwt_role(text) == "service_role"


def _rpc_payload(response):
    """Return the JSON object from a Supabase RPC response, or None."""
    data = getattr(response, "data", response)
    if isinstance(data, dict):
        return data
    if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
        item = data[0]
        if "ok" in item:
            return item
        if len(item) == 1:
            value = next(iter(item.values()))
            if isinstance(value, dict):
                return value
    return None


def _raise_login_error(payload, primary):
    error = payload.get("error") if isinstance(payload, dict) else None
    if error == "other_machine":
        stored = _text(payload.get("stored_code")) or "?"
        config.emit(
            "[AUTH] Machine mismatch: this computer "
            f"{_short_hwid(primary)}, licence bound to {stored}."
        )
        raise MachineMismatchError(
            i18n.t("auth.other_machine", code=_short_hwid(primary))
        )
    if error == "device_not_registered":
        code = _text(payload.get("machine_code")) or primary
        config.emit(f"[AUTH] New computer {_short_hwid(code)} needs an approval code.")
        raise DeviceNotRegisteredError(
            code,
            payload.get("device_limit") or 0,
            payload.get("devices_used") or 0,
        )
    if error == "expired":
        raise ExpiredLicenceError(i18n.t("auth.expired"), payload)
    key = _ERROR_KEYS.get(error)
    if key:
        raise AuthError(i18n.t(key))
    raise AuthError(i18n.t("auth.server_error"))


def authenticate_license(client, username, password, license_key, hwids):
    """Validate credentials through the server function.

    The server checks the blacklist, password hash, expiry and machine binding.
    It also moves a legacy binding to the primary fingerprint when needed.
    """
    candidates = _candidate_list(hwids)
    if not candidates:
        raise AuthError(i18n.t("auth.no_hwid"))
    primary = candidates[0]

    response = client.rpc(
        "login_licence",
        {
            "p_username": username,
            "p_password": password,
            "p_license_key": license_key,
            "p_hwids": candidates,
        },
    ).execute()
    payload = _rpc_payload(response)
    if not isinstance(payload, dict):
        raise AuthError(i18n.t("auth.server_error"))
    if not payload.get("ok"):
        _raise_login_error(payload, primary)

    license_data = payload.get("license")
    if not isinstance(license_data, dict) or not license_data:
        raise AuthError(i18n.t("auth.server_error"))
    if payload.get("binding_warning"):
        config.emit(
            "[WARNING] Could not update the machine binding; login continues."
        )
    return license_data


def authenticate_with_refresh(client, username, password, license_key, hwids, refresh):
    """Verify once, then retry with a deeper probe when the machine differs.

    ``refresh`` is a zero-argument callable that returns fresh candidates. It is
    only called on a machine mismatch, because the deep probe is slow. Returns
    ``(license_data, candidates_used)``.
    """
    current = list(hwids)
    try:
        return authenticate_license(client, username, password, license_key, current), current
    except MachineMismatchError:
        refreshed = list(refresh() or []) if refresh else []
        if not refreshed or refreshed == current:
            raise
    data = authenticate_license(client, username, password, license_key, refreshed)
    return data, refreshed


def report_session_status(client, username, license_key, hwid, status):
    """Send IDLE, FARMING or OFFLINE through the server heartbeat function."""
    response = client.rpc(
        "update_licence_heartbeat",
        {
            "p_username": username,
            "p_license_key": license_key,
            "p_hwid": hwid,
            "p_status": status,
        },
    ).execute()
    payload = _rpc_payload(response)
    if isinstance(payload, dict) and not payload.get("ok"):
        error = str(payload.get("error") or "").strip().lower()
        if error == "too_many_running":
            raise TooManyRunningError(payload.get("running"))
        if error == "device_not_registered":
            raise DeviceNotRegisteredError(_text(payload.get("machine_code")) or hwid)
    if not isinstance(payload, dict) or not payload.get("ok"):
        raise AuthError(i18n.t("login.network_error"))
    return True


def register_device(
    client,
    username,
    password,
    license_key,
    hwids,
    code,
    device_name="",
    platform="",
):
    """Register this computer with a one-time approval code from the owner.

    The server re-checks the password, the licence status, the free slots and
    the code. It spends the code only when the device row is written.
    """
    candidates = _candidate_list(hwids)
    if not candidates:
        raise AuthError(i18n.t("auth.no_hwid"))
    primary = candidates[0]

    response = client.rpc(
        "register_device",
        {
            "p_username": username,
            "p_password": password,
            "p_license_key": license_key,
            "p_hwids": candidates,
            "p_code": str(code or "").strip(),
            "p_device_name": str(device_name or "").strip(),
            "p_platform": str(platform or "").strip(),
        },
    ).execute()
    payload = _rpc_payload(response)
    if not isinstance(payload, dict):
        raise AuthError(i18n.t("auth.server_error"))
    if not payload.get("ok"):
        error = str(payload.get("error") or "").strip().lower()
        key = _DEVICE_ERROR_KEYS.get(error)
        if key:
            raise AuthError(i18n.t(key))
        _raise_login_error(payload, primary)

    license_data = payload.get("license")
    if not isinstance(license_data, dict) or not license_data:
        raise AuthError(i18n.t("auth.server_error"))
    return license_data


def list_devices(client, username, license_key, hwid):
    """Registered computers for this licence: ``(devices, device_limit)``."""
    response = client.rpc(
        "list_licence_devices",
        {"p_username": username, "p_license_key": license_key, "p_hwid": hwid},
    ).execute()
    payload = _rpc_payload(response)
    if not isinstance(payload, dict) or not payload.get("ok"):
        raise AuthError(i18n.t("auth.server_error"))
    devices = payload.get("devices")
    if not isinstance(devices, list):
        devices = []
    try:
        limit = int(payload.get("device_limit") or 0)
    except (TypeError, ValueError):
        limit = 0
    return devices, limit


def remove_device(client, username, license_key, hwid, device_id):
    """Free one device slot. Returns True when the server removed the row."""
    response = client.rpc(
        "remove_licence_device",
        {
            "p_username": username,
            "p_license_key": license_key,
            "p_hwid": hwid,
            "p_device_id": int(device_id),
        },
    ).execute()
    payload = _rpc_payload(response)
    return bool(isinstance(payload, dict) and payload.get("ok"))


def check_saved_licence_details(client, username, license_key, hwid):
    """Check a saved session and return ``(status, licence_data)``.

    Status is ``valid``, ``invalid``, ``blocked``, ``expired`` or
    ``unavailable``. The licence data carries plan and end date when valid.
    """
    try:
        response = client.rpc(
            "update_licence_heartbeat",
            {
                "p_username": username,
                "p_license_key": license_key,
                "p_hwid": hwid,
                "p_status": "IDLE",
            },
        ).execute()
    except Exception:
        return "unavailable", None
    payload = _rpc_payload(response)
    if not isinstance(payload, dict):
        return "unavailable", None
    if payload.get("ok"):
        license_data = payload.get("license")
        return "valid", license_data if isinstance(license_data, dict) else {}
    error = str(payload.get("error") or "").strip().lower()
    if error in ("blocked", "expired", "pending", "refused"):
        data = {"error": error}
        if error == "expired":
            # Keep the renewal fields so the UI can offer the renew button.
            for key in ("plan", "end_date", "days_left", "renew_url", "renew_message"):
                if key in payload:
                    data[key] = payload[key]
        return error, data
    if error in ("too_many_running", "device_not_registered"):
        return error, {"error": error}
    if error in ("invalid", "not_authorised", "invalid_status"):
        return "invalid", {"error": error}
    return "unavailable", {"error": error}


def check_saved_licence(client, username, license_key, hwid):
    """Check a saved session without the password: valid, invalid or unavailable."""
    status, _details = check_saved_licence_details(
        client, username, license_key, hwid
    )
    return "invalid" if status in ("blocked", "expired", "pending", "refused") else status


def request_account(client, username, email, password, license_key, message=""):
    """Ask the server to create one pending account request."""
    response = client.rpc(
        "request_account",
        {
            "p_username": username,
            "p_email": email,
            "p_password": password,
            "p_license_key": license_key,
            "p_message": message,
        },
    ).execute()
    payload = _rpc_payload(response)
    if not isinstance(payload, dict):
        return {"ok": False, "error": "server_error"}
    return payload


def redeem_discount_code(client, code, username, license_key):
    """Ask the server to validate and record one discount-code redemption."""
    response = client.rpc(
        "redeem_discount_code",
        {
            "p_code": code,
            "p_username": username,
            "p_license_key": license_key,
        },
    ).execute()
    payload = _rpc_payload(response)
    if not isinstance(payload, dict):
        return {"ok": False, "error": "server_error"}
    return payload


def load_secrets(filename="ge_secrets.json"):
    """Read the bundled Supabase credentials; return ``(data, error)``."""
    path = resolve_resource_path(filename)
    if not path:
        return None, i18n.t("auth.secrets_missing", filename=filename)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        return None, i18n.t("auth.secrets_unreadable", filename=filename, error=exc)
    if not isinstance(data, dict):
        return None, i18n.t("auth.secrets_invalid", filename=filename)
    missing = [key for key in ("SUPABASE_URL", "SUPABASE_KEY") if not data.get(key)]
    if missing:
        return None, i18n.t(
            "auth.secrets_incomplete", filename=filename, missing=", ".join(missing)
        )
    if not str(data.get("SUPABASE_URL") or "").strip().lower().startswith("https://"):
        return None, i18n.t("auth.secrets_insecure", filename=filename)
    if _privileged_key(data.get("SUPABASE_KEY")):
        return None, i18n.t("auth.secrets_privileged", filename=filename)
    return data, None
