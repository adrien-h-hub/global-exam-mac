"""Real headless-browser tests against a local GlobalExam fixture.

These tests launch Chromium in headless mode and drive the real
``client.orbit.globalexam`` helpers.  A small local HTTP server serves fixture
pages, and Playwright routes the real ``*.global-exam.com`` URLs to that local
server.  The browser therefore executes the same DOM, JavaScript, mouse clicks
and pop-up code as the app, with no external network and no real account.
"""

import asyncio
import json
import os
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import pytest

from client.orbit import engine, globalexam, guard, live_check

TEST_EMAIL = "adrien.test@example.com"
TEST_PASSWORD = "fixture-pass-123"
LEVELS_URL = "https://general.global-exam.com/levels/content"
ACTIVITY_URL = "https://general.global-exam.com/activity/99/content/1"


def _browser_env():
    """Add the local Linux browser libraries when the sandbox provides them."""
    env = os.environ.copy()
    local_lib = "/tmp/deps/usr/lib/x86_64-linux-gnu"
    if os.path.isdir(local_lib):
        current = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = ":".join(
            item for item in (local_lib, "/tmp/deps/lib/x86_64-linux-gnu", current) if item
        )
    font_dirs = [
        item
        for item in (
            "/tmp/deps/usr/share/fonts",
            os.path.join(os.path.expanduser("~"), ".fonts"),
            "/usr/share/fonts",
        )
        if os.path.isdir(item)
    ]
    if font_dirs:
        fonts_conf = os.path.join("/tmp", "orbit-e2e-fonts.conf")
        entries = "".join(f"  <dir>{path}</dir>\n" for path in font_dirs)
        with open(fonts_conf, "w", encoding="utf-8") as handle:
            handle.write(
                '<?xml version="1.0"?>\n'
                '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n'
                "<fontconfig>\n"
                f"{entries}"
                "  <cachedir>/tmp/orbit-fontconfig-cache</cachedir>\n"
                "</fontconfig>\n"
            )
        env["FONTCONFIG_FILE"] = fonts_conf
    return env


def _props_json():
    props = {
        "props": {
            "modeItems": {
                "data": [
                    {
                        "id": 7,
                        "order": 1,
                        "translations": {"title": "Module 1"},
                        "activities": [
                            {
                                "id": 99,
                                "name": "Reading",
                                "translations": {"title": "Reading"},
                                "stats": {"state": "TODO"},
                            }
                        ],
                    }
                ]
            }
        }
    }
    return json.dumps(props)


LOGIN_HTML = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>GlobalExam</title></head>
<body>
<form id="login-form">
  <input name="email" type="email" autocomplete="username">
  <input name="password" type="password" autocomplete="current-password">
  <button data-testid="login-button" type="submit">Se connecter</button>
  <div id="login-error" role="alert" style="display:none"></div>
</form>
<script>
document.getElementById('login-form').addEventListener('submit', function (event) {{
  event.preventDefault();
  var email = document.querySelector('input[name="email"]').value.trim();
  var password = document.querySelector('input[name="password"]').value;
  if (email === {json.dumps(TEST_EMAIL)} && password === {json.dumps(TEST_PASSWORD)}) {{
    window.location.assign({json.dumps(LEVELS_URL)});
    return;
  }}
  var error = document.getElementById('login-error');
  error.textContent = 'Identifiants incorrects';
  error.style.display = 'block';
}});
</script>
</body></html>
"""

HOME_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>GlobalExam</title></head>
<body>
<h1>Accueil</h1>
<a href="/levels/content">Ouvrir le parcours</a>
</body></html>
"""

LEVELS_HTML = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Parcours</title>
<style>body {{ margin: 20px; }}</style></head>
<body>
<h1>Mon parcours</h1>
<script data-page="app" type="application/json">{_props_json()}</script>
<div id="ge-flow-item-7-99" class="activity-row" style="display:flex;gap:16px;align-items:center">
  <span>Reading</span>
  <div class="cursor-pointer" aria-label="Reading"
       style="width:48px;height:48px;border-radius:50%;background:#e0c36a;text-align:center;line-height:48px"
       onclick='window.location.assign({json.dumps(ACTIVITY_URL)})'>&#9654;</div>
</div>
<div id="cookie-banner" style="position:fixed;bottom:20px;left:20px;padding:12px;background:#fff;border:1px solid #999">
  <span>Cookies</span>
  <button id="axeptio_btn_acceptAll" onclick="acceptCookies()">Tout accepter</button>
</div>
<div id="tuto-popin" role="dialog" aria-modal="true" class="tuto-popin"
     style="display:none;position:fixed;top:30px;left:30px;padding:16px;background:#fff;border:1px solid #999">
  <p>Guide de prise en main</p>
  <button data-testid="popin-tuto-skip" onclick="skipTuto()">Passer</button>
</div>
<div id="feedback-popin" role="dialog" aria-modal="true" class="feedback-modal"
     style="display:none;position:fixed;top:30px;left:30px;padding:16px;background:#fff;border:1px solid #999">
  <p>Votre avis</p>
  <button data-testid="close-button-desktop" onclick="closeFeedback()">Fermer</button>
</div>
<script>
function acceptCookies() {{
  document.getElementById('cookie-banner').style.display = 'none';
  document.getElementById('tuto-popin').style.display = 'block';
  window.__popupsClosed = (window.__popupsClosed || 0) + 1;
}}
function skipTuto() {{
  document.getElementById('tuto-popin').style.display = 'none';
  document.getElementById('feedback-popin').style.display = 'block';
  window.__popupsClosed = (window.__popupsClosed || 0) + 1;
}}
function closeFeedback() {{
  document.getElementById('feedback-popin').style.display = 'none';
  window.__popupsClosed = (window.__popupsClosed || 0) + 1;
}}
</script>
</body></html>
"""

ACTIVITY_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>Activité</title>
<style>
body { margin: 20px; font-family: sans-serif; }
[data-testid="activity-header"] { position: absolute; top: 8px; right: 8px; }
</style></head>
<body>
<header data-testid="activity-header">
  <button data-testid="close-button-desktop"
          style="width:32px;height:32px"
          onclick="window.__activityClosed = true; window.location.assign('https://general.global-exam.com/levels/content')">X</button>
</header>
<h1>Reading</h1>
<p>Question 1 sur 3</p>
<label><input type="radio" name="q1"> A</label>
<label><input type="radio" name="q1"> B</label>
</body></html>
"""

RESULT_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>Résultat</title></head>
<body>
<header data-testid="activity-header">
  <button data-testid="close-button-desktop"
          onclick="window.__resultClosed = true; window.location.assign('https://general.global-exam.com/levels/content')">X</button>
</header>
<h1>Bravo pour ce résultat !</h1>
<p>10/12</p>
<a id="back-link" href="/levels/content">Retour au parcours</a>
<div id="guide-card" class="guide-card"
     style="position:fixed;top:80px;right:30px;padding:14px;background:#fff;border:1px solid #999">
  <p>Information Overload</p>
  <button id="result-skip" style="width:150px;height:30px"
          onclick="document.getElementById('guide-card').remove(); window.__resultGuideSkipped = true">Passer à la suite &#8594;</button>
</div>
</body></html>
"""

PAGES = {
    "/": ("text/html; charset=utf-8", HOME_HTML),
    "/login": ("text/html; charset=utf-8", LOGIN_HTML),
    "/levels/content": ("text/html; charset=utf-8", LEVELS_HTML),
    "/activity/99/content/1": ("text/html; charset=utf-8", ACTIVITY_HTML),
    "/activity/99/result": ("text/html; charset=utf-8", RESULT_HTML),
}


class _FixtureServer:
    """Local HTTP server that serves the GlobalExam fixture pages."""

    def __init__(self):
        pages = PAGES

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                path = urlparse(self.path).path
                entry = pages.get(path)
                if entry is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                content_type, body = entry
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_args):
                return

        class Server(ThreadingHTTPServer):
            daemon_threads = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


@contextmanager
def _fixture_server():
    with _FixtureServer() as server:
        yield server


def _read_local(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status, response.headers.get_content_type(), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, "text/plain", b""


async def _route_globalexam(route, fixture_url):
    parsed = urlparse(route.request.url)
    if parsed.hostname not in ("auth.global-exam.com", "general.global-exam.com"):
        await route.abort()
        return
    local_url = fixture_url + (parsed.path or "/")
    if parsed.query:
        local_url += "?" + parsed.query
    status, content_type, body = await asyncio.to_thread(_read_local, local_url)
    await route.fulfill(status=status, content_type=content_type, body=body)


async def _with_browser(scenario):
    try:
        from playwright.async_api import async_playwright
    except Exception as exc:  # pragma: no cover - depends on the machine
        pytest.skip(f"Playwright is not installed: {exc}")

    with _fixture_server() as fixture:
        async with async_playwright() as playright:
            try:
                browser = await playright.chromium.launch(
                    headless=True, args=["--no-sandbox"], env=_browser_env()
                )
            except Exception as exc:  # pragma: no cover - depends on the machine
                pytest.skip(f"Headless Chromium is not available: {exc}")
            context = await browser.new_context(ignore_https_errors=True)
            await context.route(
                "**/*", lambda route: _route_globalexam(route, fixture.url)
            )
            page = await context.new_page()
            try:
                await scenario(page)
            finally:
                await context.close()
                await browser.close()


async def _sign_in(page):
    await page.goto(globalexam.LOGIN_URL, wait_until="domcontentloaded")
    logs = []
    ok = await globalexam.login(
        page,
        TEST_EMAIL,
        TEST_PASSWORD,
        log=logs.append,
        sleep=asyncio.sleep,
        timeout=8.0,
    )
    assert ok is True
    assert page.url == LEVELS_URL
    assert globalexam.is_logged_in(page) is True
    assert "Signed in successfully" in "\n".join(logs)
    assert TEST_PASSWORD not in "\n".join(logs)
    return logs


def _bot_for(page, stuck_seconds=guard.STUCK_SECONDS):
    bot = object.__new__(engine.BotController)
    bot.page = page
    bot.current_props = {}
    bot.current_question = 0
    bot.guard = guard.GuardWatch(stuck_seconds=stuck_seconds)
    bot.guard_alert = None
    bot.guard_dismiss_popup = False
    bot.running = True
    events = []
    logs = []
    statuses = []
    bot._emit_event = lambda name, payload=None: events.append((name, payload))
    bot.log = logs.append
    bot.set_status = statuses.append
    return bot, events, logs, statuses


# -- hidden browser login ----------------------------------------------------


def test_hidden_browser_login_signs_in_and_closes_each_initial_popup():
    async def scenario(page):
        logs = await _sign_in(page)
        # The fixture shows cookie, tutorial, then feedback pop-ups on the
        # parcours page.  The real login helper closed all three in a loop.
        assert await page.evaluate("window.__popupsClosed") == 3
        joined = "\n".join(logs)
        assert joined.count("[POPUP] Closed popup:") >= 3
        assert await page.locator("#axeptio_btn_acceptAll").is_visible() is False
        assert await page.locator("[data-testid='popin-tuto-skip']").is_visible() is False
        assert await page.locator("[data-testid='close-button-desktop']").is_visible() is False

    asyncio.run(_with_browser(scenario))


# -- activity without a Continuer button and repeated pop-ups ----------------


def test_activity_starts_without_continuer_and_closes_repeated_popups():
    async def scenario(page):
        await _sign_in(page)
        assert await page.locator("button:has-text('Continuer')").count() == 0
        assert "Continuer" not in await page.locator("body").inner_text()

        logs = []
        opened = await globalexam.open_activity(
            page, log=logs.append, sleep=asyncio.sleep, timeout=8.0
        )
        assert opened is True
        assert globalexam.is_activity_page(page.url) is True
        assert await page.evaluate("window.__activityClosed") is None
        joined = "\n".join(logs)
        assert "Selected activity: 'Reading'" in joined
        assert "Clicked the activity circle" in joined
        assert "Activity page opened" in joined

        # The activity page's own close button must stay untouched, and a new
        # pop-up must be closed each time it appears.
        assert await page.locator("[data-testid='activity-header'] [data-testid='close-button-desktop']").is_visible()
        for expected in (1, 2):
            await page.evaluate(
                """() => {
                    const button = document.createElement('button');
                    button.id = 'axeptio_btn_acceptAll';
                    button.textContent = 'Tout accepter';
                    button.style.cssText = 'position:fixed;top:12px;left:12px;width:120px;height:32px;z-index:9999';
                    button.addEventListener('click', () => {
                        button.remove();
                        window.__latePopups = (window.__latePopups || 0) + 1;
                    });
                    document.body.appendChild(button);
                }"""
            )
            closed = await globalexam.close_popups(
                page, log=logs.append, sleep=asyncio.sleep
            )
            assert closed == 1
            assert await page.evaluate("window.__latePopups") == expected
            assert await page.locator("#axeptio_btn_acceptAll").count() == 0
            assert page.url == ACTIVITY_URL
            assert await page.evaluate("window.__activityClosed") is None

    asyncio.run(_with_browser(scenario))


# -- Oeil de garde: three cases ---------------------------------------------


def test_guard_logged_out_page_stops_batch_once():
    async def scenario(page):
        await page.goto(globalexam.LOGIN_URL, wait_until="domcontentloaded")
        assert globalexam.is_logged_in(page) is False
        assert await globalexam.looks_logged_out(page) is True

        bot, events, logs, statuses = _bot_for(page)
        alert = await bot._guard_observe()
        assert alert is not None
        assert alert["reason"] == guard.LOGGED_OUT
        assert alert["action"] == "reconnect"
        bot._handle_guard_alert(alert)
        assert bot.running is False
        assert bot.guard_alert["action"] == "reconnect"
        assert len(events) == 1
        assert events[0][0] == "guard_alert"
        assert events[0][1]["reason"] == guard.LOGGED_OUT
        assert logs and statuses

    asyncio.run(_with_browser(scenario))


def test_guard_stuck_page_stops_batch_once():
    async def scenario(page):
        await page.goto(ACTIVITY_URL, wait_until="domcontentloaded")
        assert await globalexam.looks_logged_out(page) is False
        assert await globalexam.detect_unknown_popup(page) is None

        bot, events, logs, statuses = _bot_for(page, stuck_seconds=1.0)
        assert await bot._guard_observe() is None
        await asyncio.sleep(1.1)
        alert = await bot._guard_observe()
        assert alert is not None
        assert alert["reason"] == guard.STUCK
        assert alert["action"] == "retry"
        bot._handle_guard_alert(alert)
        assert bot.running is False
        assert bot.guard_alert["reason"] == guard.STUCK
        assert len(events) == 1
        assert events[0][0] == "guard_alert"
        assert logs and statuses

        # The same alert is not repeated before the user acts.
        await bot._guard_observe()
        assert len(events) == 1

    asyncio.run(_with_browser(scenario))


def test_guard_unknown_popup_stops_batch_and_closes_once():
    async def scenario(page):
        await page.goto(ACTIVITY_URL, wait_until="domcontentloaded")
        await page.evaluate(
            """() => {
                const dialog = document.createElement('div');
                dialog.id = 'mystery-dialog';
                dialog.setAttribute('role', 'dialog');
                dialog.setAttribute('aria-modal', 'true');
                dialog.className = 'mystery-overlay';
                dialog.style.cssText = 'position:fixed;top:40px;left:40px;width:320px;height:160px;background:#fff;z-index:9999';
                dialog.innerHTML = '<p>Sondage de satisfaction</p><button id="mystery-ok">Compris</button>';
                document.body.appendChild(dialog);
                document.getElementById('mystery-ok').addEventListener('click', () => dialog.remove());
            }"""
        )
        # Known pop-up closing does not understand this button, so the pop-up
        # stays and the watchdog sees it.
        assert await globalexam.close_popups(page, sleep=asyncio.sleep) == 0
        assert await page.locator("#mystery-dialog").count() == 1

        popup = await globalexam.detect_unknown_popup(page)
        assert popup is not None
        assert popup["selector"] == '[role="dialog"]'
        assert "Sondage" in popup["text"]

        bot, events, logs, statuses = _bot_for(page)
        alert = await bot._guard_observe()
        assert alert is not None
        assert alert["reason"] == guard.UNKNOWN_POPUP
        assert alert["action"] == "close"
        bot._handle_guard_alert(alert)
        assert bot.running is False
        assert events[0][1]["reason"] == guard.UNKNOWN_POPUP
        assert logs and statuses

        dismissed = await globalexam.dismiss_unknown_popup(
            page, log=logs.append, sleep=asyncio.sleep
        )
        assert dismissed is True
        assert await page.locator("#mystery-dialog").count() == 0
        bot.reset_guard()
        assert await bot._guard_observe() is None

    asyncio.run(_with_browser(scenario))


def test_result_page_guide_popin_passer_a_la_suite_is_clicked():
    result_url = "https://general.global-exam.com/activity/99/result"

    async def scenario(page):
        await page.goto(result_url, wait_until="domcontentloaded")
        logs = []
        closed = await globalexam.dismiss_result_popups(
            page, log=logs.append, sleep=asyncio.sleep
        )
        assert closed == 1
        assert await page.evaluate("window.__resultGuideSkipped") is True
        assert await page.locator("#guide-card").count() == 0
        # The result page's own activity X button stayed untouched.
        assert await page.evaluate("window.__resultClosed") is None
        assert page.url == result_url
        assert any("passer a la suite" in line.lower() for line in logs)

        # A dialog-style guide pop-in is also closed by the regular pass.
        await page.evaluate(
            """() => {
                const dialog = document.createElement('div');
                dialog.id = 'guide-dialog';
                dialog.setAttribute('role', 'dialog');
                dialog.setAttribute('aria-modal', 'true');
                dialog.className = 'tuto-popin';
                dialog.style.cssText = 'position:fixed;top:50px;left:50px;width:300px;height:140px;background:#fff;z-index:9999';
                dialog.innerHTML = '<p>Information Overload</p><button id="dialog-skip">Passer à la suite →</button>';
                document.body.appendChild(dialog);
                document.getElementById('dialog-skip').addEventListener('click', () => dialog.remove());
            }"""
        )
        assert await globalexam.close_popups(page, sleep=asyncio.sleep) == 1
        assert await page.locator("#guide-dialog").count() == 0
        assert page.url == result_url
        assert await page.evaluate("window.__resultClosed") is None

    asyncio.run(_with_browser(scenario))


# -- safe live check against the fixture ------------------------------------


def test_live_check_signs_in_opens_activity_and_stops_without_answering():
    async def scenario(page):
        logs = []
        result = await live_check.check_page(
            page,
            email=TEST_EMAIL,
            password=TEST_PASSWORD,
            log=logs.append,
            sleep=asyncio.sleep,
            timeout=8.0,
        )
        assert result["ok"] is True
        assert result["stage"] == "done"
        assert result["answered"] is False
        assert result["url"] == ACTIVITY_URL
        assert page.url == ACTIVITY_URL
        # No answer or validation control was touched, and the activity stayed open.
        assert await page.locator("input:checked").count() == 0
        assert await page.evaluate("window.__activityClosed") is None
        assert "Activity page opened" in "\n".join(logs)
        assert TEST_PASSWORD not in "\n".join(logs)

    asyncio.run(_with_browser(scenario))
