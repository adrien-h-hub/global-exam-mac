"""Live test of the real engine against the real GlobalExam site.

This is not part of the test suite. Run it by hand when a real login is
available::

    GLOBALEXAM_EMAIL=... GLOBALEXAM_PASSWORD=... python scripts/live_test.py
    python scripts/live_test.py --from-file .live_test.env

Credentials can also sit in ``.live_test.env`` at the repository root (two
lines, ``GLOBALEXAM_EMAIL=...`` and ``GLOBALEXAM_PASSWORD=...``). The file is
git-ignored. Credentials are never printed or written to the report.

The script uses the app's own engine (``client.orbit.engine.BotController``) and
its own modules (``client.orbit.globalexam``), in an isolated data folder, so it
does not touch the app's saved session, settings, licence or history.

Phases:
  1. Read the parcours on /levels/content (title, activities, states).
  2. Run a small real batch (default: 2 activities, short time each) through
     the normal engine loop: open, answer, save, leave the result page, finish.
  3. Recovery check: reload the page in the middle of an activity and check the
     engine carries on (only with --recovery, on the same small batch).

At the end it writes a short JSON report (no credentials) to the given path.
"""

import argparse
import asyncio
import json
import os
import stat
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

ENV_FILE = os.path.join(ROOT, ".live_test.env")
DEFAULT_REPORT = os.path.join(ROOT, "live_test_report.json")


def load_credentials(from_file=None):
    email = os.environ.get("GLOBALEXAM_EMAIL", "").strip()
    password = os.environ.get("GLOBALEXAM_PASSWORD", "")
    path = from_file or (ENV_FILE if os.path.isfile(ENV_FILE) else None)
    if path and os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key == "GLOBALEXAM_EMAIL" and not email:
                    email = value
                elif key == "GLOBALEXAM_PASSWORD" and not password:
                    password = value
    return email, password


def isolate_data_dir():
    """Give this run its own app data folder, before client.orbit.config loads."""
    base = tempfile.mkdtemp(prefix="ge-live-test-")
    try:
        os.chmod(base, stat.S_IRWXU)
    except OSError:
        pass
    os.environ["XDG_DATA_HOME"] = base
    return base


def _browser_env():
    """Local browser libraries when the sandbox provides them (same as tests)."""
    env = os.environ.copy()
    local_lib = "/tmp/deps/usr/lib/x86_64-linux-gnu"
    if os.path.isdir(local_lib):
        current = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = ":".join(
            item
            for item in (local_lib, "/tmp/deps/lib/x86_64-linux-gnu", current)
            if item
        )
    font_dirs = [
        item
        for item in ("/usr/share/fonts", "/tmp/deps/usr/share/fonts")
        if os.path.isdir(item)
    ]
    if font_dirs:
        fonts_conf = os.path.join("/tmp", "ge-live-fonts.conf")
        entries = "".join(f"  <dir>{path}</dir>\n" for path in font_dirs)
        with open(fonts_conf, "w", encoding="utf-8") as handle:
            handle.write(
                '<?xml version="1.0"?>\n'
                '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n'
                "<fontconfig>\n"
                f"{entries}"
                "  <cachedir>/tmp/ge-live-fontcache</cachedir>\n"
                "</fontconfig>\n"
            )
        env["FONTCONFIG_FILE"] = fonts_conf
    return env


def prepare_process_env():
    """Make the engine's own Chromium launch use the same browser libraries."""
    env = _browser_env()
    for key in ("LD_LIBRARY_PATH", "FONTCONFIG_FILE"):
        if env.get(key):
            os.environ[key] = env[key]


class Run:
    """Collect what the engine says, without printing credentials."""

    def __init__(self, log_path=None):
        self.logs = []
        self.statuses = []
        self.events = []
        self.progress = []
        self.telemetry = []
        self.log_path = log_path
        self._lock = threading.Lock()
        self._progress_events = []

    def log(self, message):
        line = str(message)
        with self._lock:
            self.logs.append(line)
        if self.log_path:
            with open(self.log_path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        if os.environ.get("LIVE_TEST_VERBOSE"):
            print(line, flush=True)

    def status(self, message):
        with self._lock:
            self.statuses.append(str(message))

    def progress_cb(self, fraction, text):
        with self._lock:
            self.progress.append((float(fraction), str(text)))

    def telemetry_cb(self, key, value):
        with self._lock:
            self.telemetry.append((str(key), bool(value)))

    def event(self, name, payload=None):
        with self._lock:
            self.events.append({"name": str(name), "payload": payload or {}})
        if name == "progress":
            with self._lock:
                self._progress_events.append(payload or {})

    def finished_events(self):
        with self._lock:
            return [e for e in self.events if e["name"] == "batch_complete"]

    def paused_events(self):
        with self._lock:
            return [e for e in self.events if e["name"] == "engine_paused"]

    def fatal_lines(self):
        with self._lock:
            return [
                line
                for line in self.logs
                if "[FATAL]" in line or "CRITICAL ENGINE ERROR" in line
            ]

    def last_progress(self):
        with self._lock:
            return list(self._progress_events)


def start_engine(run, controller):
    loop = asyncio.new_event_loop()

    def runner():
        asyncio.set_event_loop(loop)
        controller.loop = loop
        try:
            loop.run_until_complete(controller.main_loop())
        except Exception as exc:  # pragma: no cover - live only
            run.log(f"[CRITICAL ENGINE ERROR] {exc.__class__.__name__}: {exc}")

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    return loop, thread


async def read_parcours(engine_mod, globalexam, email, password, run, timeout=90.0):
    """Phase 1: sign in and read the real parcours through the app helpers."""
    from playwright.async_api import async_playwright

    result = {
        "logged_in": False,
        "url": "",
        "parcours_title": "",
        "activity_count": 0,
        "todo_count": 0,
        "done_count": 0,
        "locked_count": 0,
        "activities": [],
        "picked": {},
        "open_activity_ok": False,
        "opened_url": "",
        "error": "",
    }
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            headless=True, args=["--no-sandbox"], env=_browser_env()
        )
        context = await browser.new_context(viewport=dict(engine_mod.DESKTOP_VIEWPORT))
        page = await context.new_page()
        try:
            try:
                await page.goto(
                    "https://auth.global-exam.com/login",
                    wait_until="domcontentloaded",
                    timeout=30000,
                )
            except Exception as exc:
                result["error"] = f"login page load: {exc.__class__.__name__}"
                return result
            await asyncio.sleep(1.0)
            await globalexam.close_popups(page, log=run.log, sleep=asyncio.sleep)
            ok = await asyncio.wait_for(
                globalexam.login(
                    page, email, password, log=run.log, timeout=min(30.0, timeout)
                ),
                timeout=timeout,
            )
            if not ok or not globalexam.is_logged_in(page):
                result["url"] = page.url
                result["error"] = "login failed"
                return result
            result["logged_in"] = True
            await globalexam._open_levels_page(page, log=run.log, sleep=asyncio.sleep)
            await asyncio.sleep(2.0)
            result["url"] = page.url
            props = await globalexam.read_page_props(page)
            entries = []
            if isinstance(props, dict):
                raw = props
                for module, index, activity in globalexam.iter_mode_activities(raw):
                    entry = globalexam._activity_entry(activity, module, index)
                    if entry:
                        entries.append(entry)
                current_mode = raw.get("currentMode")
                if isinstance(current_mode, dict):
                    current_mode = current_mode.get("data", current_mode)
                if isinstance(current_mode, dict):
                    result["parcours_title"] = str(
                        (current_mode.get("translations") or {}).get("title")
                        or current_mode.get("title")
                        or current_mode.get("name")
                        or ""
                    )
            result["activity_count"] = len(entries)
            result["done_count"] = sum(1 for e in entries if e["state"] == "DONE")
            result["locked_count"] = sum(1 for e in entries if e["state"] == "LOCKED")
            result["todo_count"] = sum(
                1 for e in entries if e["state"] not in ("DONE", "LOCKED")
            )
            result["activities"] = [
                {
                    "id": e["id"],
                    "title": e["title"],
                    "state": e["state"],
                    "row_id": e["row_id"],
                }
                for e in entries
            ]
            picked = globalexam.pick_next_activity(props)
            if picked:
                result["picked"] = {
                    "id": picked.get("id"),
                    "title": picked.get("title"),
                    "state": picked.get("state"),
                    "row_id": picked.get("row_id"),
                }
            opened = await globalexam.open_activity(
                page, log=run.log, sleep=asyncio.sleep, timeout=25.0
            )
            result["open_activity_ok"] = bool(opened)
            result["opened_url"] = page.url
            result["opened_is_activity"] = bool(globalexam.is_activity_page(page.url))
        finally:
            try:
                await context.close()
            except Exception:
                pass
            try:
                await browser.close()
            except Exception:
                pass
    return result


def build_controller(engine_mod, run, email, password, options, work_dir):
    controller = engine_mod.BotController(
        log_callback=run.log,
        status_callback=run.status,
        progress_callback=run.progress_cb,
        telemetry_callback=run.telemetry_cb,
        event_callback=run.event,
        profile_dir=os.path.join(work_dir, "profile"),
        batch_state_path=os.path.join(work_dir, "batch.json"),
    )
    controller.set_globalexam_credentials(email, password)
    controller.set_rhythm(options.rhythm)
    controller.headless = True
    controller.target_activities = options.activities
    controller.time_per_activity_mins = options.minutes
    controller.target_accuracy = options.accuracy
    controller.stop_on_missing_answer = True
    controller.auto_chain = True
    return controller


def wait_for_batch(run, controller, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if run.finished_events():
            return True
        if run.paused_events():
            return False
        if not controller.engine_alive and run.fatal_lines():
            return False
        time.sleep(1.0)
    return False


def summarize_batch(run, controller, work_dir):
    finished = run.finished_events()
    payload = finished[0]["payload"] if finished else {}
    progress_events = run.last_progress()
    final_progress = progress_events[-1] if progress_events else {}
    saved_batch_exists = os.path.exists(os.path.join(work_dir, "batch.json"))
    return {
        "finished": bool(finished),
        "payload": payload,
        "final_progress": final_progress,
        "batch_file_left": saved_batch_exists,
        "paused": run.paused_events(),
        "fatal": run.fatal_lines(),
        "answer_errors": [
            line
            for line in run.logs
            if "validation" in line.lower()
            or "failed to" in line.lower()
            or "[RESUME]" in line
            or "matching" in line.lower()
            or "placement" in line.lower()
        ][-20:],
        "batch_done_logs": [
            line for line in run.logs if "[BATCH DONE]" in line or "Activity" in line
        ][-10:],
    }


def run_recovery_reload(controller, run, delay=6.0):
    """Phase 3: reload the page during an activity and check the engine goes on."""

    def trigger():
        time.sleep(delay)
        loop = controller.loop
        page = controller.page
        if loop is None or page is None:
            return
        async def _reload():
            try:
                await page.reload(wait_until="domcontentloaded", timeout=20000)
                run.log("[LIVE-TEST] Page reloaded on purpose during the activity.")
            except Exception as exc:
                run.log(f"[LIVE-TEST] Reload failed: {exc.__class__.__name__}")
        try:
            asyncio.run_coroutine_threadsafe(_reload(), loop)
        except Exception as exc:
            run.log(f"[LIVE-TEST] Reload schedule failed: {exc.__class__.__name__}")

    thread = threading.Thread(target=trigger, daemon=True)
    thread.start()
    return thread


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-file", default=None, help="env file with the login")
    parser.add_argument("--activities", type=int, default=2)
    parser.add_argument("--minutes", type=float, default=1.0)
    parser.add_argument("--accuracy", type=int, default=100)
    parser.add_argument("--rhythm", default="fast")
    parser.add_argument("--timeout", type=float, default=900.0)
    parser.add_argument("--recovery", action="store_true")
    parser.add_argument("--report", default=DEFAULT_REPORT)
    parser.add_argument("--log", default=None)
    parser.add_argument("--parcours-only", action="store_true")
    options = parser.parse_args(argv)

    email, password = load_credentials(options.from_file)
    if not email or not password:
        print(
            "Missing login. Set GLOBALEXAM_EMAIL and GLOBALEXAM_PASSWORD, "
            "or put them in .live_test.env."
        )
        return 2

    # The cloud VM has the browser libraries in /tmp/deps, not in the system
    # paths Playwright checks, so it would refuse to start Chromium otherwise.
    # On a desktop with a normal browser this variable changes nothing.
    os.environ["PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS"] = "1"
    prepare_process_env()
    work_dir = isolate_data_dir()
    log_path = options.log or os.path.join(work_dir, "engine.log")
    run = Run(log_path=log_path)

    from client.orbit import engine as engine_mod
    from client.orbit import globalexam

    report = {
        "version": __import__("client.orbit.config", fromlist=["CURRENT_VERSION"]).CURRENT_VERSION,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "options": {
            "activities": options.activities,
            "minutes": options.minutes,
            "accuracy": options.accuracy,
            "rhythm": options.rhythm,
            "recovery": options.recovery,
        },
        "parcours": {},
        "batch": {},
        "recovery": {},
    }

    print("Phase 1: login and parcours...", flush=True)
    try:
        report["parcours"] = asyncio.run(
            read_parcours(engine_mod, globalexam, email, password, run)
        )
    except Exception as exc:
        report["parcours"] = {"error": f"{exc.__class__.__name__}: {exc}"}
    p = report["parcours"]
    print(
        "  login=%s parcours=%r activities=%s opened=%s"
        % (
            p.get("logged_in"),
            p.get("parcours_title"),
            p.get("activity_count"),
            p.get("open_activity_ok"),
        ),
        flush=True,
    )
    if options.parcours_only or not p.get("logged_in"):
        _write_report(report, options.report)
        return 0 if p.get("logged_in") else 1

    print("Phase 2: real batch (%s activities)...", flush=True)
    controller = build_controller(engine_mod, run, email, password, options, work_dir)
    loop, thread = start_engine(run, controller)
    deadline = time.monotonic() + 60.0
    while not controller.browser_ready and time.monotonic() < deadline:
        time.sleep(0.5)
    report["engine_ready"] = bool(controller.browser_ready)
    if controller.browser_ready:
        controller.running = True
        if options.recovery:
            run_recovery_reload(controller, run)
        finished = wait_for_batch(run, controller, options.timeout)
        time.sleep(2.0)
        report["batch"] = summarize_batch(run, controller, work_dir)
        report["batch"]["finished"] = finished or bool(report["batch"]["finished"])
        if options.recovery:
            report["recovery"] = {
                "reload_sent": True,
                "continued_after_reload": bool(run.finished_events()),
                "restarts": getattr(controller, "restart_count", 0),
            }
    else:
        report["batch"] = {"error": "engine did not become ready", "fatal": run.fatal_lines()}

    controller.shutdown_requested = True
    try:
        controller.running = False
        controller.request_restart()
    except Exception:
        pass
    thread.join(timeout=10)
    _write_report(report, options.report)
    _print_summary(report)
    batch = report.get("batch", {})
    ok = (
        report["parcours"].get("logged_in")
        and report["parcours"].get("open_activity_ok")
        and batch.get("finished")
        and not batch.get("fatal")
        and not batch.get("paused")
    )
    return 0 if ok else 1


def _write_report(report, path):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False, default=str)


def _print_summary(report):
    p = report.get("parcours", {})
    b = report.get("batch", {})
    payload = b.get("payload", {})
    print("---- live test summary ----")
    print("version:", report.get("version"))
    print(
        "parcours: logged_in=%s title=%r count=%s open=%s"
        % (
            p.get("logged_in"),
            p.get("parcours_title"),
            p.get("activity_count"),
            p.get("open_activity_ok"),
        )
    )
    print(
        "batch: finished=%s completed=%s target=%s answers=%s score=%s"
        % (
            b.get("finished"),
            payload.get("completed"),
            payload.get("target"),
            payload.get("answers"),
            payload.get("score"),
        )
    )
    print(
        "final progress: %s"
        % (
            {
                k: b.get("final_progress", {}).get(k)
                for k in ("state", "completed", "target", "question", "total", "activity")
            }
        )
    )
    print("paused:", b.get("paused"))
    print("fatal:", b.get("fatal"))
    if report.get("recovery"):
        print("recovery:", report["recovery"])


if __name__ == "__main__":
    raise SystemExit(main())
