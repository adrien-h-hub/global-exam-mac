"""Safe live GlobalExam check: sign in and open one activity, then stop.

The check uses the saved GlobalExam account and a fresh temporary browser
profile.  It never answers a question, never clicks a validation button and
never saves cookies.  It exists to catch site changes before a real batch runs.
"""

import asyncio
import json
import os
import platform
import tempfile
from datetime import datetime, timezone

from . import config, globalexam, i18n
from .engine import HIDDEN_WINDOW_ARGS
from .session import SessionStore

GLOBALEXAM_SERVICE = "OrbitAutoPilotGlobalExam"
GLOBALEXAM_ACCOUNT = "globalexam"
BROWSER_ARGS = [
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-extensions",
]
LIVE_CHECK_TIMEOUT = 30.0


def load_saved_account(store=None, path=None):
    """Return ``{"email", "password"}`` from the saved account, or ``None``."""
    if store is None:
        try:
            from .hwid import candidate_hwids

            hwids = [str(item) for item in (candidate_hwids() or []) if item]
        except Exception:
            hwids = []
        if not hwids:
            return None
        store = SessionStore(
            hwid=hwids[0],
            alternate_hwids=hwids[1:],
            path=path or config.GLOBALEXAM_SESSION_PATH,
            service=GLOBALEXAM_SERVICE,
            account=GLOBALEXAM_ACCOUNT,
        )
    try:
        stored = store.load()
    except Exception:
        return None
    if not isinstance(stored, dict):
        return None
    email = str(stored.get("email") or "").strip()
    password = str(stored.get("password") or "")
    if not email or not password:
        return None
    return {"email": email, "password": password}


def _first_line(exc):
    text = str(exc or "").strip()
    return text.splitlines()[0][:200] if text else exc.__class__.__name__


def _result(ok, stage, page, detail=""):
    return {
        "ok": bool(ok),
        "stage": stage,
        "url": str(getattr(page, "url", "") or ""),
        "detail": str(detail or ""),
        "answered": False,
    }


async def check_page(
    page,
    *,
    email,
    password,
    log=None,
    sleep=asyncio.sleep,
    timeout=LIVE_CHECK_TIMEOUT,
):
    """Run the read-only check on an open page; return a result dict."""
    email = str(email or "").strip()
    password = str(password or "")
    if not email or not password:
        return _result(False, "login", page, "missing account")
    logs = []
    log_fn = log if callable(log) else logs.append
    try:
        signed_in = await globalexam.login(
            page,
            email,
            password,
            log=log_fn,
            sleep=sleep,
            timeout=timeout,
        )
    except Exception as exc:
        return _result(False, "login", page, _first_line(exc))
    if not signed_in or not globalexam.is_logged_in(page):
        return _result(False, "login", page, "sign-in failed")
    try:
        opened = await globalexam.open_activity(
            page,
            log=log_fn,
            sleep=sleep,
            timeout=timeout,
        )
    except Exception as exc:
        return _result(False, "activity", page, _first_line(exc))
    if not opened or not globalexam.is_activity_page(page.url):
        return _result(False, "activity", page, "activity did not open")
    # Stop here on purpose: no answer click, no validation, no batch start.
    return _result(True, "done", page)


def _hidden_fallback_available():
    if platform.system() in ("Windows", "Darwin"):
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _launch_attempts():
    attempts = [{"headless": True, "args": list(BROWSER_ARGS)}]
    if _hidden_fallback_available():
        attempts.append(
            {
                "headless": False,
                "args": list(BROWSER_ARGS) + list(HIDDEN_WINDOW_ARGS),
            }
        )
    return attempts


def _launch_failure(exc):
    return _result(False, "launch", None, _first_line(exc))


async def run_live_check(
    email,
    password,
    *,
    log=None,
    sleep=asyncio.sleep,
    timeout=LIVE_CHECK_TIMEOUT,
):
    """Launch a fresh hidden browser, sign in, open one activity and stop."""
    logs = []
    log_fn = log if callable(log) else logs.append
    try:
        from playwright.async_api import async_playwright
    except Exception as exc:
        result = _launch_failure(exc)
        result["log"] = logs
        return result

    result = None
    try:
        async with async_playwright() as playwright:
            for attempt in _launch_attempts():
                browser = None
                context = None
                try:
                    browser = await playwright.chromium.launch(
                        timeout=int(float(timeout) * 1000),
                        **attempt,
                    )
                    context = await browser.new_context(
                        viewport={"width": 1440, "height": 900}
                    )
                    page = await context.new_page()
                    attempt_result = await check_page(
                        page,
                        email=email,
                        password=password,
                        log=log_fn,
                        sleep=sleep,
                        timeout=timeout,
                    )
                    result = attempt_result
                    if attempt_result["ok"]:
                        break
                except Exception as exc:
                    # Keep a real sign-in/activity failure when the fallback
                    # browser cannot launch after an earlier attempt.
                    if result is None or result.get("stage") == "launch":
                        result = _launch_failure(exc)
                finally:
                    if context is not None:
                        try:
                            await context.close()
                        except Exception:
                            pass
                    if browser is not None:
                        try:
                            await browser.close()
                        except Exception:
                            pass
    except Exception as exc:
        if result is None or result.get("stage") == "launch":
            result = _launch_failure(exc)
    output = dict(result or _launch_failure(RuntimeError("not started")))
    output["log"] = logs[-80:]
    return output


def check_saved_account(store=None, path=None, log=None, sleep=asyncio.sleep, timeout=LIVE_CHECK_TIMEOUT):
    """Run the read-only check with the account saved on this computer."""
    account = load_saved_account(store=store, path=path)
    if not account:
        result = _result(False, "account", None, "")
        result["log"] = []
        return result
    logs = []
    log_fn = log if callable(log) else logs.append
    try:
        result = asyncio.run(
            run_live_check(
                account["email"],
                account["password"],
                log=log_fn,
                sleep=sleep,
                timeout=timeout,
            )
        )
    except Exception as exc:
        result = _launch_failure(exc)
    output = dict(result or _launch_failure(RuntimeError("not started")))
    if not callable(log):
        output.setdefault("log", logs[-80:])
    return output


def _checked_at(now=None):
    if now is None:
        moment = datetime.now(timezone.utc)
    elif isinstance(now, datetime):
        moment = now
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
    else:
        return str(now)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def save_last_result(result, path=None, now=None):
    """Store the last check summary (no credentials, no browser log)."""
    data = result if isinstance(result, dict) else {}
    record = {
        "ok": bool(data.get("ok")),
        "stage": str(data.get("stage") or "launch")[:40],
        "detail": _first_line(data.get("detail") or "")[:200]
        if data.get("detail")
        else "",
        "checked_at": _checked_at(now),
        "answered": False,
    }
    target = path or config.LIVE_CHECK_RESULT_PATH
    directory = os.path.dirname(os.path.abspath(target)) or "."
    temp_path = None
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(dir=directory, prefix=".live-check-")
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        config.restrict_permissions(temp_path, 0o600)
        os.replace(temp_path, target)
    except OSError:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        raise
    return record


def load_last_result(path=None):
    """Return the last check summary, or ``None`` when absent or unreadable."""
    target = path or config.LIVE_CHECK_RESULT_PATH
    try:
        with open(target, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    checked_at = str(data.get("checked_at") or "").strip()
    stage = str(data.get("stage") or "").strip()
    if not checked_at or not stage:
        return None
    return {
        "ok": bool(data.get("ok")),
        "stage": stage[:40],
        "detail": str(data.get("detail") or "")[:200],
        "checked_at": checked_at,
        "answered": False,
    }


def format_result(result):
    """Localised one-line summary of a live check result."""
    if isinstance(result, dict) and result.get("ok"):
        return i18n.t("live_check.ok")
    data = result if isinstance(result, dict) else {}
    stage = str(data.get("stage") or "launch")
    key = "live_check.stage." + stage
    label = i18n.t(key)
    if label == key:
        label = stage
    return i18n.t(
        "live_check.failed",
        stage=label,
        detail=str(data.get("detail") or "unknown error"),
    )


def run_cli(log=None):
    """Command-line entry for ``--live-check``; return an exit status."""
    emit = log if callable(log) else config.emit
    account = load_saved_account()
    if not account:
        emit(i18n.t("live_check.no_account"))
        return 2
    logs = []
    try:
        result = asyncio.run(
            run_live_check(
                account["email"],
                account["password"],
                log=logs.append,
            )
        )
    except Exception as exc:
        result = _launch_failure(exc)
    for line in logs[-20:]:
        emit(line)
    emit(format_result(result))
    return 0 if result.get("ok") else 1
