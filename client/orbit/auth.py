"""Licence verification against Supabase."""

import json
from datetime import datetime, timezone

from . import config, i18n
from .config import resolve_resource_path


class AuthError(Exception):
    """Licence verification failure; the message is shown to the user as-is."""


class MachineMismatchError(AuthError):
    """The licence is bound to a different hardware fingerprint."""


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


def _text(value):
    """Normalise a database value for comparison; never crash on a number."""
    return "" if value is None else str(value).strip()


def _same(value, other):
    """Case-insensitive comparison, so text and numeric rows both match."""
    return bool(_text(value)) and _text(value).lower() == _text(other).lower()


def _matches(value, candidates):
    return any(_same(value, candidate) for candidate in candidates)


def _legacy_binding(value):
    """True for a bare MAC/node value.

    Before 3.4.8 the licence stored the MAC address as digits. A fallback probe
    can also store such a node. Both are unstable: a private Wi-Fi address or a
    random fallback node changes without the customer touching the app. Once the
    username, password and key are verified, moving this weak binding to the
    strong fingerprint is safe and stops a false "other computer" lockout.
    """
    text = _text(value)
    return bool(text) and text.isdigit()


def _short_hwid(value):
    """A short, non-sensitive form for the support log."""
    text = _text(value)
    if len(text) <= 12:
        return text or "?"
    return f"{text[:8]}…{text[-4:]}"


def _save_binding(client, license_key, hwid):
    """Write the machine binding; return False when the service refuses it.

    The caller decides whether a failed write can be ignored. A key with no
    binding, or one that must move from an unstable legacy value, is rejected.
    A failed migration from a binding that already matched this computer does
    not weaken that binding and may continue.
    """
    try:
        (
            client.table("licenses")
            .update({"hwid": hwid})
            .eq("license_key", license_key)
            .execute()
        )
    except Exception as exc:  # network, permissions or a database error
        config.emit(f"[WARNING] Could not save the machine binding: {str(exc)[:160]}")
        return False
    return True


def authenticate_license(client, username, password, license_key, hwids):
    """Validate credentials; raise AuthError on failure.

    ``hwids`` is ordered most-authoritative first. A licence bound to a weaker
    fingerprint from an older release is migrated to the primary one on login so
    existing users are not locked out.
    """
    candidates = [value for value in (_text(item) for item in hwids) if value]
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
    if not _text(db_hwid):
        # A key with no binding must be locked to this computer before it can
        # be used. Fail closed: swallowing this error would make the key work on
        # every Mac while the write keeps failing.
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
        # The key already matched this computer (for example through its MAC
        # address). A failed move to the strong fingerprint does not weaken
        # that binding, so the login can continue.
        _save_binding(client, license_key, primary)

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
