"""Tests for 3.7.42: Discord ticket alerts and the Mac recovery loop.

Bug 1: the Discord alert for a new support ticket did not show up for the Mac
user.  The webhook is present and valid in the release bundle; the client POST
used ``urllib`` with no CA bundle (frozen macOS uses OpenSSL, not the Keychain)
and every failure was swallowed.  The tests cover the certifi TLS context, the
webhook lookup, the visible log lines and the required webhook at build time.

Bug 2: the Mac batch stayed on "Recuperation de la page apres un probleme
(3/5)..." at activity 21 of 25.  The tests cover the end-of-activity page
("Activite suivante", "Voir mes resultats"...), the full page reload when the
retry budget is used up, the pause that stops it, and a 25-activity batch that
finishes after a stuck activity 21.
"""

import asyncio
import json
import shutil
import ssl
import subprocess
import sys
import urllib.error
from types import SimpleNamespace
from pathlib import Path

import pytest

from client.orbit import config, discord_alert, engine, globalexam, i18n, support
from client.tests.test_engine_recovery import make_controller

ROOT = Path(__file__).resolve().parents[2]
WEBHOOK = "https://discord.com/api/webhooks/1582761505693241435/" + "A" * 68
ACTIVITY_101_URL = "https://general.global-exam.com/activity/101/content/1"
ACTIVITY_102_URL = "https://general.global-exam.com/activity/102/content/1"


def _no_sleep(_seconds):
    async def done():
        return None

    return done()


# ---------------------------------------------------------------------------
# 1. Discord support ticket alert
# ---------------------------------------------------------------------------


def test_release_3742_docs_and_version():
    version = (ROOT / "client" / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "3.7.42"
    notes = (ROOT / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "## 3.7.42" in notes
    section = notes.split("## 3.7.42", 1)[1].split("\n## ", 1)[0]
    assert "### Français" in section
    assert "### English" in section
    assert "Global-Exam-Bot-3.7.42-windows-x64.zip" in section
    assert "Global-Exam-Bot-3.7.42-macOS.dmg" in section
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "Current release: 3.7.42" in security
    for name in ("README.md", "README.fr.md", "CONTRACTS.md", "requirements.txt"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "3.7.42" in text


def test_send_payload_uses_certifi_ssl_context_with_default_opener(monkeypatch):
    original_build = discord_alert.build_ssl_context
    context = original_build()
    assert isinstance(context, ssl.SSLContext)
    certifi = pytest.importorskip("certifi")
    assert discord_alert.build_ssl_context() is not None
    assert str(certifi.where()).endswith("cacert.pem")

    captured = {}
    sentinel = object()

    class Response:
        status = 204

        def read(self):
            return b""

        def close(self):
            pass

    def fake_urlopen(request, timeout=None, context=None):
        captured["request"] = request
        captured["timeout"] = timeout
        captured["context"] = context
        return Response()

    monkeypatch.setattr(discord_alert, "build_ssl_context", lambda: sentinel)
    monkeypatch.setattr(discord_alert.urllib.request, "urlopen", fake_urlopen)
    result = discord_alert.send_payload(WEBHOOK, {"content": "hello"}, timeout=4)
    assert result == {"ok": True, "status": 204}
    assert captured["context"] is sentinel
    assert captured["timeout"] == 4.0
    assert captured["request"].get_header("Content-type") == "application/json"


def test_webhook_lookup_is_case_insensitive_and_accepts_versioned_urls():
    url = "https://discord.com/api/v10/webhooks/1582761505693241435/token"
    assert (
        discord_alert.load_webhook_url(secrets={"discord_webhook_url": url}, environ={})
        == url
    )
    canary = "https://canary.discord.com/api/webhooks/123/token"
    assert (
        discord_alert.load_webhook_url(secrets={"Discord_Webhook_Url": canary}, environ={})
        == canary
    )
    assert discord_alert._valid_webhook_url(
        "https://ptb.discord.com/api/v9/webhooks/42/token"
    )
    assert discord_alert._valid_webhook_url(WEBHOOK) == WEBHOOK
    for bad in (
        "http://discord.com/api/webhooks/1/token",
        "https://evil.test/api/webhooks/1/token",
        "https://discord.com/api/webhooks/",
        "https://discord.com/api/webhooks/abc/token",
        "https://discord.com/channels/1/2",
        "",
    ):
        assert discord_alert._valid_webhook_url(bad) == ""


def test_webhook_lookup_reads_ge_secrets_file_after_a_supabase_validation_error(
    tmp_path, monkeypatch
):
    path = tmp_path / "ge_secrets.json"
    path.write_text(
        json.dumps(
            {
                "SUPABASE_URL": "https://example.test",
                "SUPABASE_KEY": "not-a-publishable-key",
                "discord_webhook_url": WEBHOOK,
            }
        ),
        encoding="utf-8",
    )
    from client.orbit import auth

    monkeypatch.setattr(
        auth, "load_secrets", lambda filename="ge_secrets.json": (None, "invalid_key")
    )
    monkeypatch.setattr(
        config, "resolve_resource_path", lambda filename="ge_secrets.json": str(path)
    )
    assert discord_alert.load_webhook_url(secrets={}, environ={}) == WEBHOOK


def test_missing_webhook_and_failed_delivery_are_logged(monkeypatch):
    lines = []
    monkeypatch.setattr(discord_alert.config, "emit", lines.append)
    monkeypatch.setattr(discord_alert, "load_webhook_url", lambda **kwargs: "")

    assert (
        discord_alert.notify_ticket_saved(
            ticket_number=7,
            username="Ishak",
            version="3.7.42",
            os_name="macOS",
            description="alert missing",
            secrets={},
            environ={},
            background=False,
        )
        is False
    )
    assert any(
        "[DISCORD]" in line and "skipped" in line and "#7" in line and "webhook" in line
        for line in lines
    )

    def offline(request, timeout=None):
        raise OSError("offline")

    lines.clear()
    assert (
        discord_alert.notify_ticket_saved(
            ticket_number=8,
            username="Ishak",
            version="3.7.42",
            os_name="macOS",
            description="alert missing",
            webhook_url=WEBHOOK,
            background=False,
            opener=offline,
        )
        is False
    )
    assert any(
        "[DISCORD]" in line and "not delivered" in line and "#8" in line and "OSError" in line
        for line in lines
    )

    def unauthorized(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)

    lines.clear()
    assert (
        discord_alert.notify_ticket_saved(
            ticket_number=9,
            username="Ishak",
            version="3.7.42",
            os_name="macOS",
            description="alert missing",
            webhook_url=WEBHOOK,
            background=False,
            opener=unauthorized,
        )
        is False
    )
    assert any(
        "[DISCORD]" in line and "not delivered" in line and "http_error 401" in line
        for line in lines
    )

    class Response:
        status = 204

        def read(self):
            return b""

        def close(self):
            pass

    lines.clear()
    assert (
        discord_alert.notify_ticket_saved(
            ticket_number=10,
            username="Ishak",
            version="3.7.42",
            os_name="macOS",
            description="alert works",
            webhook_url=WEBHOOK,
            background=False,
            opener=lambda request, timeout=None: Response(),
        )
        is True
    )
    assert any(
        "[DISCORD]" in line and "sent" in line and "#10" in line and "204" in line
        for line in lines
    )


def test_create_ticket_logs_discord_failure_instead_of_swallowing(monkeypatch):
    class Client:
        def rpc(self, name, params):
            assert name == "create_support_ticket"
            return self

        def execute(self):
            return SimpleNamespace(data={"ok": True, "ticket_number": 21})

    lines = []
    monkeypatch.setattr(config, "emit", lines.append)

    def boom(**kwargs):
        raise RuntimeError("webhook down")

    monkeypatch.setattr(discord_alert, "notify_ticket_saved", boom)
    result = support.create_ticket(
        Client(),
        username="Ishak",
        license_key="KEY",
        hwid="HWID",
        version="3.7.42",
        os_name="macOS",
        description="alert test",
    )
    assert result == {"ok": True, "ticket_number": 21}
    assert any(
        "[DISCORD]" in line
        and "#21" in line
        and "RuntimeError" in line
        and "webhook down" in line
        for line in lines
    )


def test_build_secrets_requires_a_valid_discord_webhook(tmp_path):
    sys.path.insert(0, "scripts")
    try:
        import write_build_secrets
    finally:
        sys.path.pop(0)
    base = {"SUPABASE_URL": "https://x.test", "SUPABASE_KEY": "anon"}
    with pytest.raises(ValueError) as missing:
        write_build_secrets.build_secrets({"GE_SECRETS_JSON": json.dumps(base)})
    assert "webhook" in str(missing.value).lower()
    with pytest.raises(ValueError):
        write_build_secrets.build_secrets(
            {
                "GE_SECRETS_JSON": json.dumps(base),
                "DISCORD_WEBHOOK_URL": "https://example.test/hook",
            }
        )
    data = write_build_secrets.build_secrets(
        {
            "GE_SECRETS_JSON": json.dumps(
                {**base, "discord_webhook_url": "https://discord.com/api/webhooks/7/tok"}
            )
        }
    )
    assert data["DISCORD_WEBHOOK_URL"] == "https://discord.com/api/webhooks/7/tok"
    output = tmp_path / "ge_secrets.json"
    write_build_secrets.write_secrets(
        str(output),
        {
            "GE_SECRETS_JSON": json.dumps(base),
            "DISCORD_WEBHOOK_URL": WEBHOOK,
        },
    )
    assert json.loads(output.read_text(encoding="utf-8"))["DISCORD_WEBHOOK_URL"] == WEBHOOK
    workflow = (ROOT / ".github" / "workflows" / "build-releases.yml").read_text(
        encoding="utf-8"
    )
    assert workflow.count("scripts/write_build_secrets.py") == 2
    assert "DISCORD_WEBHOOK_URL: ${{ secrets.DISCORD_WEBHOOK_URL }}" in workflow


# ---------------------------------------------------------------------------
# 2. Mac end-of-activity page and recovery loop
# ---------------------------------------------------------------------------


def test_result_signature_accepts_end_of_activity_pages():
    assert (
        globalexam.result_signature_is_result(
            {
                "bravo": False,
                "finished": False,
                "back": True,
                "answer_controls": False,
                "active_control": False,
                "end_control": True,
            }
        )
        is True
    )
    assert (
        globalexam.result_signature_is_result(
            {
                "finished": True,
                "back": False,
                "answer_controls": True,
                "active_control": True,
            }
        )
        is True
    )
    # A question page with "Retour au parcours" and a working "Valider" is not a result.
    assert (
        globalexam.result_signature_is_result(
            {
                "bravo": False,
                "back": True,
                "answer_controls": False,
                "active_control": True,
                "end_control": False,
            }
        )
        is False
    )
    # Visible answer inputs still block the short text rule.
    assert (
        globalexam.result_signature_is_result(
            {
                "bravo": False,
                "back": True,
                "answer_controls": True,
                "active_control": False,
                "end_control": True,
            }
        )
        is False
    )
    assert globalexam.result_signature_is_result({"back": False}) is False
    assert globalexam.result_signature_is_result(None) is False


def test_result_script_detects_the_end_page_in_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    program = r"""
const script = process.argv[1];
const state = JSON.parse(process.argv[2]);
global.window = { getComputedStyle: () => ({ display: "block", visibility: "visible" }) };
const el = (text) => ({
  innerText: text,
  value: text,
  disabled: false,
  getAttribute: () => "",
  scrollIntoView: () => {},
  click: () => {},
  getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 40 }),
});
global.document = {
  body: { innerText: state.body, textContent: state.body },
  querySelectorAll: (selector) => {
    if (selector.includes("input[type=")) return (state.inputs || []).map(el);
    return (state.buttons || []).map(el);
  },
};
const fn = new Function("return (" + script + ")")();
console.log(JSON.stringify(fn()));
"""
    cases = [
        (
            {
                "body": "Activite terminee Retour au parcours",
                "buttons": ["Retour au parcours", "Activite suivante"],
                "inputs": [],
            },
            True,
        ),
        (
            {
                "body": "Retour au parcours",
                "buttons": ["Retour au parcours", "Terminer l'activite"],
                "inputs": [],
            },
            True,
        ),
        (
            {
                "body": "Retour au parcours",
                "buttons": ["Retour au parcours", "Voir mes resultats"],
                "inputs": [],
            },
            True,
        ),
        (
            {
                "body": "Retour au parcours",
                "buttons": ["Valider"],
                "inputs": ["radio"],
            },
            False,
        ),
        (
            {
                "body": "Bravo pour ce resultat ! Retour au parcours",
                "buttons": ["Retour au parcours", "Activite suivante"],
                "inputs": [],
            },
            True,
        ),
    ]
    for state, expected in cases:
        out = subprocess.run(
            [node, "-e", program, globalexam._RESULT_PAGE_TEXT_SCRIPT, json.dumps(state)],
            capture_output=True,
            text=True,
            check=True,
        )
        info = json.loads(out.stdout)
        assert globalexam.result_signature_is_result(info) is expected, (state, info)


class EndPage:
    """Mac result page at an activity URL: dead 'Retour au parcours', live CTA."""

    def __init__(self):
        self.url = ACTIVITY_101_URL
        self.clicks = []
        self.gotos = []
        self.result = True

    async def goto(self, url, **_kwargs):
        self.gotos.append(url)
        self.url = url

    async def wait_for_load_state(self, *_args, **_kwargs):
        return None

    def on(self, *_args):
        pass

    async def evaluate(self, script, payload=None):
        if script == globalexam._RESULT_PAGE_TEXT_SCRIPT:
            return {
                "bravo": False,
                "finished": False,
                "back": self.result,
                "answer_controls": False,
                "active_control": False,
                "end_control": self.result,
            }
        if script == globalexam._POPUP_CLOSE_SCRIPT:
            return {"closed": False}
        if script == globalexam._CLICK_CONTROL_SCRIPT:
            labels = [str(item) for item in (payload or {}).get("labels") or []]
            if any("Retour au parcours" in label for label in labels):
                self.clicks.append("Retour au parcours")
                # The click is reported but the SPA stays on the result page.
                return {"clicked": True, "text": "retour au parcours"}
            if any("Activité suivante" in label for label in labels):
                self.clicks.append("Activité suivante")
                self.result = False
                self.url = ACTIVITY_102_URL
                return {"clicked": True, "text": "activité suivante"}
            return {"clicked": False}
        if script == globalexam._PAGE_PROPS_SCRIPT:
            return None
        if script == globalexam._LIST_ACTIVITY_ROWS_SCRIPT:
            return []
        return None


def test_open_activity_takes_the_end_button_when_the_back_link_stays(monkeypatch):
    page = EndPage()
    opened = asyncio.run(
        globalexam.open_activity(page, sleep=_no_sleep, timeout=1.0)
    )
    assert opened is True
    assert page.clicks == ["Retour au parcours", "Activité suivante"]
    assert page.url == ACTIVITY_102_URL
    assert page.gotos == []


class RecoveryPage:
    def __init__(self, url=globalexam.LEVELS_URL):
        self.url = url
        self.reloads = 0
        self.gotos = []

    def on(self, *_args):
        pass

    async def reload(self, **_kwargs):
        self.reloads += 1

    async def goto(self, url, **_kwargs):
        self.gotos.append(url)
        self.url = url

    async def wait_for_load_state(self, *_args, **_kwargs):
        return None

    async def evaluate(self, script, payload=None):
        return None


def _wire_recovery(monkeypatch, controller, page, sleeps):
    async def fake_dismiss(*args, **kwargs):
        return False

    async def fake_looks_logged_out(_page):
        return False

    async def fake_sleep(delay):
        sleeps.append(delay)

    controller.page = page
    controller._sleep = fake_sleep
    monkeypatch.setattr(globalexam, "dismiss_unknown_popup", fake_dismiss)
    monkeypatch.setattr(globalexam, "looks_logged_out", fake_looks_logged_out)


def test_recovery_after_budget_does_a_full_page_reload_and_clears_status(monkeypatch):
    logs, statuses, events, sleeps, attempts = [], [], [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    page = RecoveryPage(globalexam.LEVELS_URL)
    _wire_recovery(monkeypatch, controller, page, sleeps)

    async def fake_ensure():
        attempts.append(True)
        return len(attempts) >= 7

    controller._ensure_activity_page = fake_ensure
    assert asyncio.run(controller._ensure_activity_page_with_retry()) is True
    assert len(attempts) == engine.ACTIVITY_OPEN_RETRIES + 2
    assert page.gotos == [globalexam.HOME_URL, globalexam.LEVELS_URL]
    assert logs.count(i18n.t("engine.activity_full_reload")) == 1
    assert any(
        line == i18n.t("engine.recovered", reason=i18n.t("engine.stop_reason.activity"))
        for line in logs
    )
    assert i18n.t("engine.recovery_status", attempt=5, max=5) in statuses
    assert statuses[-1] == i18n.t("engine.activity_recovered_status")
    assert statuses.index(i18n.t("engine.activity_recovered_status")) > statuses.index(
        i18n.t("engine.recovery_status", attempt=5, max=5)
    )
    assert "Récupération" not in statuses[-1]
    assert controller._recovery_key == ""
    assert controller._recovery_attempts == 0
    assert not any("gave up" in line.lower() or "Still blocked" in line for line in logs)
    assert not any("[BATCH STOP]" in line for line in logs)
    assert controller.running is True


def test_running_batch_keeps_reloading_until_paused(monkeypatch):
    logs, statuses, events, sleeps, attempts = [], [], [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    page = RecoveryPage(globalexam.LEVELS_URL)
    _wire_recovery(monkeypatch, controller, page, sleeps)

    async def fake_ensure():
        attempts.append(True)
        if len(attempts) == 12:
            controller.running = False
        return False

    controller._ensure_activity_page = fake_ensure
    assert asyncio.run(controller._ensure_activity_page_with_retry()) is False
    assert len(attempts) == 12
    assert page.gotos == [
        globalexam.HOME_URL,
        globalexam.LEVELS_URL,
        globalexam.HOME_URL,
        globalexam.LEVELS_URL,
    ]
    assert logs.count(i18n.t("engine.activity_full_reload")) == 2
    assert sleeps.count(min(engine.RECOVERY_WAIT_MAX_SECONDS, engine.RECOVERY_WAIT_SECONDS * 5)) == 2
    assert not any("[BATCH STOP]" in line for line in logs)


def test_pause_stops_the_running_batch_recovery_at_once(monkeypatch):
    logs, statuses, events, sleeps, attempts = [], [], [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)
    controller.running = True
    page = RecoveryPage(globalexam.LEVELS_URL)
    _wire_recovery(monkeypatch, controller, page, sleeps)

    async def fake_ensure():
        attempts.append(True)
        return False

    async def paused_sleep(delay):
        sleeps.append(delay)
        controller.running = False
        return None

    controller._ensure_activity_page = fake_ensure
    controller._sleep = paused_sleep
    assert asyncio.run(controller._ensure_activity_page_with_retry()) is False
    assert len(attempts) == 1
    assert page.reloads == 0
    assert page.gotos == []


def test_mac_batch_stuck_at_21_completes_25_after_full_reload(monkeypatch):
    from client.tests.test_release_3735 import (
        EngineSitePage,
        FakeSite,
        _run_engine,
        _wire_engine,
    )

    activities = []
    for index in range(25):
        activity_id = 101 + index
        activities.append(
            {
                "id": activity_id,
                "name": f"Activity {index + 1}",
                "translations": {"title": f"Activity {index + 1}"},
                "stats": {"state": "IN_PROGRESS" if index == 0 else "TODO"},
            }
        )
    site = FakeSite(activities)
    site.result_by_text = True  # result shown by text at the activity URL
    page = EngineSitePage(site)
    logs, statuses, events = [], [], []
    controller = make_controller(logs=logs, statuses=statuses, events=events)

    monkeypatch.setattr(engine.orbit_state, "load_batch", lambda *a, **k: None)
    monkeypatch.setattr(engine.orbit_state, "save_batch", lambda *a, **k: None)
    _wire_engine(monkeypatch, controller, site, page, target=25)
    real_open = globalexam.open_activity
    calls = {"refused": 0}

    async def flaky_open(active_page, **kwargs):
        # On Ishak's Mac the parcours no longer opened activity 21.  The
        # activity opens again only after the full page reload (home again).
        if len(site.visited) >= 20 and page.gotos.count(globalexam.HOME_URL) < 2:
            calls["refused"] += 1
            return False
        return await real_open(active_page, **kwargs)

    monkeypatch.setattr(globalexam, "open_activity", flaky_open)

    def on_event(name, payload):
        events.append((name, payload))
        if name == "batch_complete":
            controller.shutdown_requested = True

    controller.event_callback = on_event

    _run_engine(monkeypatch, controller)

    assert site.visited == list(range(101, 126))
    assert len(site.solve_calls) == 25
    assert calls["refused"] == engine.ACTIVITY_OPEN_RETRIES
    assert page.gotos.count(globalexam.HOME_URL) == 2
    assert page.gotos[-2:] == [globalexam.HOME_URL, globalexam.LEVELS_URL]
    assert logs.count(i18n.t("engine.activity_full_reload")) == 1
    assert any(
        line == i18n.t("engine.recovered", reason=i18n.t("engine.stop_reason.activity"))
        for line in logs
    )
    assert sum("[COMPLETED]" in line for line in logs) == 25
    assert i18n.t("engine.activity_recovered_status") in statuses
    recovery_status = i18n.t("engine.recovery_status", attempt=5, max=5)
    assert recovery_status in statuses
    assert statuses.index(i18n.t("engine.activity_recovered_status")) > statuses.index(
        recovery_status
    )
    assert "Récupération" not in statuses[-1]
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 25
    assert complete[-1]["target"] == 25
    assert controller.running is False


def test_both_languages_have_the_full_reload_and_recovered_status_keys():
    for language in ("en", "fr"):
        catalog = i18n.CATALOG[language]
        assert "[RECOVERY]" in catalog["engine.activity_full_reload"]
        assert catalog["engine.activity_recovered_status"]
    assert "full page reload" in i18n.CATALOG["en"]["engine.activity_full_reload"]
    assert "rechargement complet" in i18n.CATALOG["fr"]["engine.activity_full_reload"]
