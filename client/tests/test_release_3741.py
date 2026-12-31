"""Tests for the live fixes in 3.7.41.

The real GlobalExam "Choose the corresponding term(s) to fill in the blank(s)"
slide (FILL_BLANK_SELECT) has one [data-name="user-answer-container"] drop zone
per blank in the sentence and a [data-name="exam-answer-container"] word pool.

The 3.7.40 engine counted 11 dashed/bordered elements as blanks instead of 3
and also mistook a blank drop zone for a word-order box. The slide could then
never be complete: words were clicked again and again, and the question was
skipped.
"""

import asyncio
import os
from pathlib import Path

import pytest

from client.orbit import engine

ROOT = Path(__file__).resolve().parents[2]


def _browser_env():
    """Local browser libraries when the sandbox provides them (same as e2e tests)."""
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
        fonts_conf = os.path.join("/tmp", "orbit-3741-fonts.conf")
        entries = "".join(f"  <dir>{path}</dir>\n" for path in font_dirs)
        with open(fonts_conf, "w", encoding="utf-8") as handle:
            handle.write(
                '<?xml version="1.0"?>\n'
                '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n'
                "<fontconfig>\n"
                f"{entries}"
                "  <cachedir>/tmp/orbit-3741-fontcache</cachedir>\n"
                "</fontconfig>\n"
            )
        env["FONTCONFIG_FILE"] = fonts_conf
    return env

PLACEMENT_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><style>
  [data-name="user-answer-container"] { display: inline-block; min-width: 60px; height: 30px; }
  [data-name="exam-answer-container"] button { display: inline-block; width: 70px; height: 24px; }
  .decoy { display: block; width: 200px; height: 60px; border: 2px dashed #888; }
  .hidden { display: none; }
</style></head><body><div id="question-wrapper">
  <div id="question-header">Choose the corresponding term(s) to fill in the blank(s):</div>
  <div class="bullet-list">
    <span>We work with all the </span>
    <span data-name="user-answer-container" class="drop-zone"></span>
    <span> we know. Then we deal with </span>
    <span data-name="user-answer-container" class="drop-zone"></span>
    <span> and their </span>
    <span data-name="user-answer-container" class="drop-zone"></span>
    <span>.</span>
  </div>
  <div class="decoy">Another dashed element on the page, not a blank.</div>
  <div class="hidden drop-zone"></div>
  <div data-name="exam-answer-container">
    <button type="button" onclick="place(this)"><span>retailers</span></button>
    <button type="button" onclick="place(this)"><span>vendors</span></button>
    <button type="button" onclick="place(this)"><span>suppliers</span></button>
  </div>
</div>
<script>
function place(button) {
  const blank = Array.from(document.querySelectorAll('[data-name="user-answer-container"]'))
    .find((el) => !(el.innerText || el.textContent || '').trim());
  if (blank) blank.appendChild(button);
}
</script></body></html>"""


def controller_for(page):
    controller = engine.BotController(
        lambda *a: None, lambda *a: None, lambda *a: None, lambda *a: None
    )
    controller.page = page
    return controller


def _with_page(scenario):
    try:
        from playwright.async_api import async_playwright
    except Exception as exc:  # pragma: no cover - depends on the machine
        pytest.skip(f"Playwright is not installed: {exc}")

    # The cloud VM keeps the browser libraries in /tmp/deps, where Playwright's
    # host check does not look. The browser still runs with _browser_env().
    os.environ.setdefault("PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS", "1")

    async def run():
        async with async_playwright() as playright:
            try:
                browser = await playright.chromium.launch(
                    headless=True, args=["--no-sandbox"], env=_browser_env()
                )
            except Exception as exc:  # pragma: no cover - depends on the machine
                pytest.skip(f"Headless Chromium is not available: {exc}")
            page = await browser.new_page()
            await page.set_content(PLACEMENT_HTML)
            try:
                return await scenario(page)
            finally:
                await page.close()
                await browser.close()

    return asyncio.run(run())


def test_real_site_blank_detector_counts_only_the_three_real_blanks():
    async def scenario(page):
        controller = controller_for(page)
        words = ["retailers", "vendors", "suppliers"]
        empty = await controller.filled_blank_state(words)
        assert empty["detected"] is True
        assert empty["total"] == 3
        assert empty["filled"] == 0
        assert empty["pool"] == 3
        assert empty["empty"] == [0, 1, 2]
        assert controller.placement_fill_complete(empty, 3, 0, []) is False

        # The engine clicks the words in JSON order (different from the pool
        # order) and the site fills the blanks from left to right.
        for word in ("retailers", "suppliers", "vendors"):
            await page.locator("button", has_text=word).click()
        filled = await controller.filled_blank_state(words)
        assert filled["detected"] is True
        assert filled["total"] == 3
        assert filled["filled"] == 3
        assert filled["pool"] == 0
        assert filled["empty"] == []
        assert controller.placement_fill_complete(filled, 3, 3, []) is True
        return True

    assert _with_page(scenario) is True


def test_real_site_placement_slide_is_not_taken_for_a_word_order_box():
    async def scenario(page):
        controller = controller_for(page)
        state = await controller.word_order_state([{"text": "retailers"}, {"text": "vendors"}, {"text": "suppliers"}])
        assert state["detected"] is False
        return True

    assert _with_page(scenario) is True


def test_old_word_order_dom_is_still_detected_without_site_containers():
    async def scenario(page):
        await page.set_content(
            """<!doctype html><html><body><div id="question-wrapper">
            <div class="drop-zone" style="width:400px;height:80px;border:2px dashed #888"></div>
            <button style="width:60px;height:24px">the</button>
            <button style="width:60px;height:24px">director</button>
            </div></body></html>"""
        )
        controller = controller_for(page)
        state = await controller.word_order_state([{"text": "the"}, {"text": "director"}])
        assert state["detected"] is True
        assert state["pool"] >= 1
        return True

    assert _with_page(scenario) is True


def test_script_constants_keep_the_site_detector():
    source = (ROOT / "client" / "orbit" / "engine.py").read_text(encoding="utf-8")
    assert "user-answer-container" in source
    assert "exam-answer-container" in source
    assert "placement_fill_complete(filled, 3, 3, [])" not in source


def test_single_site_box_is_still_a_word_order_box():
    async def scenario(page):
        await page.set_content(
            """<!doctype html><html><head><style>
            [data-name="user-answer-container"] { display: block; width: 500px; height: 90px; border: 2px dashed #888; }
            [data-name="exam-answer-container"] button { display: inline-block; width: 60px; height: 24px; }
            </style></head><body><div id="question-wrapper">
            <div data-name="user-answer-container" class="drop-zone"><button style="width:60px;height:24px">Our</button></div>
            <div data-name="exam-answer-container">
              <button style="width:60px;height:24px">market.</button>
              <button style="width:60px;height:24px">product</button>
            </div>
            </div></body></html>"""
        )
        controller = controller_for(page)
        state = await controller.word_order_state(
            [{"text": "Our"}, {"text": "product"}, {"text": "market."}]
        )
        assert state["detected"] is True
        return True

    assert _with_page(scenario) is True


def test_cookie_popup_falls_back_to_the_general_closer(monkeypatch):
    async def run(close_works):
        class FakeMouse:
            async def click(self, x, y):
                return None

        class FakePage:
            mouse = FakeMouse()

            async def evaluate(self, script, payload=None):
                return {"text": "OK pour moi", "action": "accept", "x": 10, "y": 20}

        controller = controller_for(FakePage())
        visible = {"value": True}

        async def target_visible():
            return visible["value"]

        async def hide():
            return False

        calls = []

        async def fake_close_popups(page, log=None, sleep=None):
            calls.append(page)
            if close_works:
                visible["value"] = False
            return 1

        monkeypatch.setattr(controller, "_cookie_target_is_visible", target_visible)
        monkeypatch.setattr(controller, "hide_cookie_popup", hide)
        monkeypatch.setattr(engine.globalexam, "close_popups", fake_close_popups)
        result = await controller.dismiss_cookie_popup()
        return result, len(calls), visible["value"]

    assert asyncio.run(run(True)) == ("OK pour moi", 1, False)
    assert asyncio.run(run(False)) == (None, 1, True)


def test_release_3741_docs_and_version():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.41"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.41" in notes
    section = notes.split("## 3.7.41", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.41-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.41-macOS.dmg" in section
    assert "scripts/live_test.py" in section
    assert "## 3.7.40" in notes
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.41" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        assert "3.7.41" in (ROOT / name).read_text(encoding="utf-8")
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".live_test.env" in gitignore
    assert "live_test_report.json" in gitignore
    harness = (ROOT / "scripts" / "live_test.py").read_text(encoding="utf-8")
    assert "GLOBALEXAM_EMAIL" in harness
    assert "GLOBALEXAM_PASSWORD" in harness
    assert "Loupinette" not in harness
