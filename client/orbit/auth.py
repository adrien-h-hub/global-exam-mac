"""Licence verification against Supabase."""

import json
from datetime import datetime, timezone

from . import i18n
from .config import resolve_resource_path


class AuthError(Exception):
    """Licence verification failure; the message is shown to the user as-is."""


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


def authenticate_license(client, username, password, license_key, hwids):
    """Validate credentials; raise AuthError on failure.

    ``hwids`` is ordered most-authoritative first. A licence bound to a weaker
    fingerprint from an older release is migrated to the primary one on login so
    existing users are not locked out.
    """
    candidates = [value for value in hwids if value]
    if not candidates:
        raise AuthError(i18n.t("auth.no_hwid"))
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
    if not db_hwid:
        client.table("licenses").update({"hwid": primary}).eq("license_key", license_key).execute()
    elif db_hwid not in candidates:
        raise AuthError(i18n.t("auth.other_machine"))
    elif db_hwid != primary:
        client.table("licenses").update({"hwid": primary}).eq("license_key", license_key).execute()

    return license_data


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
    return data, None
