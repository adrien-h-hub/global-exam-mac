"""Licence verification through the Supabase server functions.

The client never reads or writes the licence tables. Login and heartbeat are
server-side functions. The publishable key in the build can call only those
functions.
"""

import base64
import json
import os
from datetime import datetime, timezone

from . import config, i18n
from .config import resolve_resource_path


class AuthError(Exception):
    """Licence verification failure; the message is shown to the user as-is."""


class MachineMismatchError(AuthError):
    """The licence is bound to a different hardware fingerprint."""


_ERROR_KEYS = {
    "no_hwid": "auth.no_hwid",
    "banned": "auth.banned",
    "invalid": "auth.invalid",
    "bad_expiry": "auth.bad_expiry",
    "expired": "auth.expired",
    "binding_failed": "auth.binding_failed",
    "rate_limited": "auth.rate_limited",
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


def parse_expiry(value):
    """Parse a Supabase timestamp into an aware UTC datetime, or None."""
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _same(value, other):
    """Case-insensitive comparison, so text and numeric rows both match."""
    return bool(_text(value)) and _text(value).lower() == _text(other).lower()


def _matches(value, candidates):
    return any(_same(value, candidate) for candidate in candidates)


def _legacy_binding(value):
    """True for a bare MAC/node value from releases before 3.4.8."""
    text = _text(value)
    return bool(text) and text.isdigit()


def _save_binding(client, license_key, hwid):
    """Write the machine binding; return False when the service refuses it."""
    try:
        (
            client.table("licenses")
            .update({"hwid": hwid})
            .eq("license_key", license_key)
            .execute()
        )
    except Exception as exc:
        config.emit(f"[WARNING] Could not save the machine binding: {str(exc)[:160]}")
        return False
    return True


def _is_missing_rpc(exc):
    """True only when the server has not installed our login function yet."""
    text = " ".join(
        str(part or "")
        for part in (exc, getattr(exc, "code", ""), getattr(exc, "message", ""))
    ).lower()
    return "login_licence" in text and (
        "pgrst202" in text
        or "could not find the function" in text
        or "schema cache" in text
    )


def _legacy_login(client, username, password, license_key, candidates):
    """Transitional table login for databases without login_licence yet.

    It is used only when the RPC function is missing. Once the lock-down SQL is
    applied, the RPC exists and this path is never reached.
    """
    primary = candidates[0]
    for hwid in candidates:
        blacklist = client.table("hwid_blacklist").select("*").eq("hwid", hwid).execute()
        if blacklist.data:
            raise AuthError(i18n.t("auth.banned"))

    response = (
        client.table("licenses")
        .select("*")
        .eq("license_key", license_key)
        .eq("app_username", username)
        .eq("app_password", password)
        .execute()
    )
    if not response.data:
        raise AuthError(i18n.t("auth.invalid"))
    license_data = response.data[0]

    expires_at = parse_expiry(license_data.get("expires_at"))
    if expires_at is None:
        raise AuthError(i18n.t("auth.bad_expiry"))
    if datetime.now(timezone.utc) > expires_at:
        raise AuthError(i18n.t("auth.expired"))

    db_hwid = license_data.get("hwid")
    if not _text(db_hwid):
        if not _save_binding(client, license_key, primary):
            raise AuthError(i18n.t("auth.binding_failed"))
    elif not _matches(db_hwid, candidates):
        if _legacy_binding(db_hwid):
            config.emit(
                "[AUTH] Moving a legacy machine binding "
                f"({_short_hwid(db_hwid)}) to this computer ({_short_hwid(primary)})."
            )
            if not _save_binding(client, license_key, primary):
                raise AuthError(i18n.t("auth.binding_failed"))
        else:
            config.emit(
                "[AUTH] Machine mismatch: this computer "
                f"{_short_hwid(primary)}, licence bound to {_short_hwid(db_hwid)}."
            )
            raise MachineMismatchError(
                i18n.t("auth.other_machine", code=_short_hwid(primary))
            )
    elif not _same(db_hwid, primary):
        _save_binding(client, license_key, primary)
    return license_data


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

    try:
        response = client.rpc(
            "login_licence",
            {
                "p_username": username,
                "p_password": password,
                "p_license_key": license_key,
                "p_hwids": candidates,
            },
        ).execute()
    except Exception as exc:
        if _is_missing_rpc(exc) and os.environ.get("ORBIT_DISABLE_LEGACY_LOGIN") != "1":
            config.emit(
                "[AUTH] login_licence is not installed yet; using the legacy login "
                "until the database lock is applied."
            )
            return _legacy_login(client, username, password, license_key, candidates)
        raise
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
    try:
        response = client.rpc(
            "update_licence_heartbeat",
            {
                "p_username": username,
                "p_license_key": license_key,
                "p_hwid": hwid,
                "p_status": status,
            },
        ).execute()
    except Exception as exc:
        text = f"{exc} {getattr(exc, 'code', '')} {getattr(exc, 'message', '')}".lower()
        if (
            "update_licence_heartbeat" in text
            and ("pgrst202" in text or "could not find the function" in text or "schema cache" in text)
            and os.environ.get("ORBIT_DISABLE_LEGACY_LOGIN") != "1"
        ):
            client.table("active_sessions").upsert(
                {
                    "app_username": username,
                    "hwid": hwid,
                    "current_status": status,
                    "last_heartbeat": datetime.now(timezone.utc).isoformat(),
                }
            ).execute()
            return True
        raise
    payload = _rpc_payload(response)
    if not isinstance(payload, dict) or not payload.get("ok"):
        raise AuthError(i18n.t("login.network_error"))
    return True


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
