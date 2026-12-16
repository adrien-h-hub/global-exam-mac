"""Support tickets: migration, RPC helper, masking, offline retry and owner flow."""

import json
import types
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from client import app
from client.orbit import i18n, owner, support

from client.tests.test_dashboard_build import _bind, _dialog_dashboard


@pytest.fixture(autouse=True)
def restore_language():
    previous = i18n.get_language()
    yield
    i18n.set_language(previous)


class Result:
    def __init__(self, data):
        self.data = data


class FakeRpc:
    def __init__(self, client, name, params):
        self.client = client
        self.name = name
        self.params = params

    def execute(self):
        self.client.calls.append((self.name, dict(self.params)))
        if isinstance(self.client.response, Exception):
            raise self.client.response
        return Result(self.client.response)


class FakeClient:
    def __init__(self, response=None):
        self.response = response
        self.calls = []

    def rpc(self, name, params):
        return FakeRpc(self, name, params)


def _write_zip(path, files):
    with zipfile.ZipFile(path, "w") as bundle:
        for name, content in files.items():
            if isinstance(content, bytes):
                bundle.writestr(name, content)
            elif isinstance(content, str):
                bundle.writestr(name, content)
            else:
                bundle.writestr(name, json.dumps(content))


def _minimal_report(tmp_path, name="OrbitAutoPilot-support-20261215-120000-v3.7.0.zip"):
    archive = tmp_path / name
    _write_zip(
        archive,
        {
            "settings.json": {"license_key": "***", "activities": 5},
            "report.txt": "OrbitAutoPilot support report\nApp version: 3.7.0\n",
            "orbitautopilot.log": "line 1\n[KEYBOARD TYPE] -> '***'\n",
        },
    )
    return str(archive)


def test_sql_lists_and_files_use_the_exact_migration_order():
    order = (
        "20261215170000_plans_and_discount_codes.sql",
        "20261215180000_account_requests.sql",
        "20261215190000_device_slots_and_approval_codes.sql",
        "20261215200000_owner_panel.sql",
        "20261215210000_renewal.sql",
        "20261215220000_support_tickets.sql",
    )
    expected = "\n".join(
        f"{index}. `supabase/migrations/{name}`"
        for index, name in enumerate(order, 1)
    )
    notes = Path("RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert notes.count(expected) == 2
    assert expected in Path("README.fr.md").read_text(encoding="utf-8")
    names = {path.name for path in Path("supabase/migrations").glob("*.sql")}
    assert "20261215210000_support_tickets.sql" not in names
    assert set(order) <= names
    assert Path("supabase/migrations/20261215220000_support_tickets.sql").is_file()


def test_support_tickets_migration_defines_table_throttle_and_owner_rpcs():
    migration = Path("supabase/migrations/20261215220000_support_tickets.sql")
    sql = migration.read_text(encoding="utf-8")
    role = "service_" + "role"

    assert "create table if not exists public.support_tickets" in sql
    for column in (
        "ticket_number bigserial primary key",
        "license_key text not null",
        "app_username text not null",
        "app_version text not null",
        "os text not null",
        "description text not null",
        "masked_report jsonb not null",
        "status text not null default 'new'",
        "check (status in ('new', 'seen', 'closed'))",
        "owner_reply text not null",
        "created_at timestamptz not null",
        "updated_at timestamptz not null",
        "closed_at timestamptz",
    ):
        assert column in sql

    assert "alter table public.support_tickets enable row level security;" in sql
    assert "create policy" not in sql.lower()
    assert (
        "revoke all privileges on table public.support_tickets\n"
        "    from public, anon, authenticated;"
    ) in sql
    assert f"grant all privileges on table public.support_tickets to {role};" in sql
    assert "grant all privileges on table public.support_tickets to anon" not in sql
    assert "grant all privileges on table public.support_tickets to authenticated" not in sql
    assert "revoke all privileges on sequence public.support_tickets_ticket_number_seq" in sql

    assert "create or replace function public.create_support_ticket(" in sql
    assert "security definer" in sql
    assert "set search_path = public, pg_temp" in sql
    assert "from public.licenses l" in sql
    assert "join public.licence_devices d" in sql
    assert "lower(d.hwid) = lower(v_hwid)" in sql
    assert "return jsonb_build_object('ok', false, 'error', 'not_authorised');" in sql
    assert "return jsonb_build_object('ok', false, 'error', 'blocked');" in sql
    assert "return jsonb_build_object('ok', false, 'error', 'expired');" in sql
    assert "t.status in ('new', 'seen')" in sql
    assert "date_trunc('day', now() at time zone 'utc') at time zone 'utc'" in sql
    assert "if v_open_count >= 3 then" in sql
    assert "return jsonb_build_object('ok', false, 'error', 'rate_limited');" in sql
    assert "'ticket_number', v_ticket_number" in sql

    assert "create or replace function public.admin_list_support_tickets()" in sql
    assert "create or replace function public.admin_close_support_ticket(" in sql
    assert "p_ticket_number bigint" in sql
    assert "p_reply text default ''" in sql
    assert "set status = 'closed'" in sql
    assert "return jsonb_build_object('ok', false, 'error', 'not_found');" in sql
    assert "order by row_data.created_at desc, row_data.ticket_number desc" in sql

    assert (
        "grant execute on function public.create_support_ticket(\n"
        "    text, text, text, text, text, text, jsonb\n"
        f") to anon, {role};"
    ) in sql
    assert (
        "grant execute on function public.admin_list_support_tickets()\n"
        f"    to {role};"
    ) in sql
    assert (
        "grant execute on function public.admin_close_support_ticket(bigint, text)\n"
        f"    to {role};"
    ) in sql
    assert (
        "grant execute on function public.admin_list_support_tickets()\n"
        "    to anon;" not in sql
    )
    assert (
        "grant execute on function public.admin_close_support_ticket(bigint, text)\n"
        "    to anon;" not in sql
    )
    assert (
        "grant execute on function public.admin_close_support_ticket(bigint, text)\n"
        "    to authenticated;" not in sql
    )


def test_create_support_ticket_helper_sends_masked_payload_and_reads_number():
    client = FakeClient([{"ok": True, "ticket_number": 1234}])
    report = {
        "report_text": "App version: 3.7.0",
        "settings": {"license_key": "***"},
        "log_tail": ["line 1"],
    }
    result = support.create_ticket(
        client,
        username=" alice ",
        license_key=" KEY-A ",
        hwid=" HWID-1 ",
        version="3.7.0",
        os_name="macOS 15.1",
        description="  " + "x" * 600,
        report=report,
    )
    assert result == {"ok": True, "ticket_number": 1234}
    name, params = client.calls[0]
    assert name == "create_support_ticket"
    assert params["p_username"] == "alice"
    assert params["p_license_key"] == "KEY-A"
    assert params["p_hwid"] == "HWID-1"
    assert params["p_app_version"] == "3.7.0"
    assert params["p_os"] == "macOS 15.1"
    assert len(params["p_description"]) == 500
    assert params["p_report"] == report

    direct = support.create_ticket(
        FakeClient({"ok": True, "ticket_number": 7}),
        username="alice",
        license_key="KEY-A",
        hwid="HWID-1",
        version="v" * 80,
        os_name="o" * 200,
        description="short",
        report="not-an-object",
    )
    assert direct == {"ok": True, "ticket_number": 7}
    assert len(client.calls) == 1

    limited = FakeClient({"ok": False, "error": "rate_limited"})
    denied = support.create_ticket(
        limited,
        username="alice",
        license_key="KEY-A",
        hwid="HWID-1",
        version="3.7.0",
        os_name="macOS",
    )
    assert denied == {"ok": False, "error": "rate_limited"}

    offline = FakeClient(RuntimeError("network down"))
    failed = support.create_ticket(
        offline,
        username="alice",
        license_key="KEY-A",
        hwid="HWID-1",
        version="3.7.0",
        os_name="macOS",
    )
    assert failed["ok"] is False
    assert failed["error"] == "request_failed"
    assert "network down" in failed["detail"]

    missing = support.create_ticket(
        FakeClient({"ok": True}),
        username="alice",
        license_key="KEY-A",
        hwid="HWID-1",
        version="3.7.0",
        os_name="macOS",
    )
    assert missing == {"ok": False, "error": "server_error"}
    no_client = support.create_ticket(
        None,
        username="alice",
        license_key="KEY-A",
        hwid="HWID-1",
        version="3.7.0",
        os_name="macOS",
    )
    assert no_client["ok"] is False
    assert no_client["error"] == "request_failed"


def test_build_ticket_report_keeps_local_zip_and_masks_every_secret(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps(
            {
                "format": 2,
                "settings": {
                    "activities": 5,
                    "license_key": "LICENCE-SECRET-123",
                    "email": "user@example.com",
                    "password": "PASSWORD-SECRET",
                    "nested": {"licence": "NESTED-SECRET"},
                },
            }
        ),
        encoding="utf-8",
    )
    log = tmp_path / "orbitautopilot.log"
    lines = [f"line {index}" for index in range(260)]
    lines[-2] = "[KEYBOARD TYPE] -> 'secret answer'"
    lines[-1] = "[Q#3 | ACCURATE] MCQ -> ['secret answer']"
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")

    archive, report_text = support.write_support_report(
        data_dir=str(tmp_path),
        log_path=str(log),
        settings_path=str(settings),
        batch_path=str(tmp_path / "missing-batch.json"),
        version="3.7.0",
        language="fr",
        timestamp=datetime(2026, 12, 15, 12, 0, 0),
        now=datetime(2026, 12, 15, 12, 0, 0),
        return_text=True,
    )
    payload = support.build_ticket_report(archive, report_text)
    serialized = json.dumps(payload, ensure_ascii=False)

    assert Path(archive).is_file()
    assert payload["settings"]["settings"]["license_key"] == "***"
    assert payload["settings"]["settings"]["email"] == "***"
    assert payload["settings"]["settings"]["password"] == "***"
    assert payload["settings"]["settings"]["nested"]["licence"] == "***"
    assert len(payload["log_tail"]) <= 200
    assert "App version: 3.7.0" in payload["report_text"]
    for secret in (
        "LICENCE-SECRET-123",
        "user@example.com",
        "PASSWORD-SECRET",
        "NESTED-SECRET",
        "secret answer",
    ):
        assert secret not in serialized

    with zipfile.ZipFile(archive) as bundle:
        names = set(bundle.namelist())
        stored_settings = json.loads(bundle.read("settings.json").decode("utf-8"))
        stored_log = bundle.read("orbitautopilot.log").decode("utf-8")
    assert {"settings.json", "report.txt", "orbitautopilot.log"} <= names
    assert stored_settings["settings"]["license_key"] == "***"
    assert "secret answer" not in stored_log


def test_build_ticket_report_redacts_again_even_if_zip_was_not_masked(tmp_path):
    archive = tmp_path / "raw.zip"
    _write_zip(
        archive,
        {
            "settings.json": {
                "license_key": "RAW-LICENCE",
                "email": "raw@example.com",
                "nested": {"password": "RAW-PASSWORD"},
            },
            "report.txt": (
                "App version: 3.7.0\n"
                "[KEYBOARD TYPE] -> 'RAW-ANSWER'\n"
                "[CLICK WORD] -> 'RAW-CLICK'\n"
            ),
            "orbitautopilot.log": (
                "line 1\n"
                "[Q#1 | ACCURATE] MCQ -> ['RAW-ANSWER']\n"
            ),
        },
    )
    payload = support.build_ticket_report(str(archive))
    serialized = json.dumps(payload, ensure_ascii=False)

    assert payload["settings"]["license_key"] == "***"
    assert payload["settings"]["email"] == "***"
    assert payload["settings"]["nested"]["password"] == "***"
    assert payload["log_tail"] == ["line 1", "[Q#1 | ACCURATE] MCQ -> ***"]
    assert "[KEYBOARD TYPE] -> '***'" in payload["report_text"]
    assert "[CLICK WORD] -> '***'" in payload["report_text"]
    for secret in (
        "RAW-LICENCE",
        "raw@example.com",
        "RAW-PASSWORD",
        "RAW-ANSWER",
        "RAW-CLICK",
    ):
        assert secret not in serialized


class ImmediateThread:
    def __init__(self, target, daemon=True):
        self.target = target

    def start(self):
        self.target()


def _ticket_dashboard(monkeypatch, logs=None):
    dashboard = _dialog_dashboard(monkeypatch)
    dashboard.username = "alice"
    dashboard.license_key = "KEY-A"
    dashboard.supabase = object()
    dashboard._support_report_window = None
    dashboard._support_ticket_sending = False
    dashboard._support_ticket_pending = None
    dashboard.after = lambda delay, callback, *args: callback(*args)
    if logs is None:
        logs = []
    dashboard.logs = logs
    dashboard.append_log = logs.append
    for name in (
        "_support_report_ready",
        "_support_ticket_send",
        "_support_ticket_error_text",
        "_support_ticket_done",
        "copy_support_summary",
    ):
        _bind(dashboard, name)
    monkeypatch.setattr(app.support, "open_folder", lambda path: (True, path))
    monkeypatch.setattr(app.threading, "Thread", ImmediateThread)
    monkeypatch.setattr(app, "candidate_hwids", lambda: ["HWID-A"])
    return dashboard


def test_support_report_offline_failure_keeps_zip_and_retries_to_ticket_number(
    monkeypatch, tmp_path
):
    i18n.set_language("fr")
    archive = _minimal_report(tmp_path)
    logs = []
    dashboard = _ticket_dashboard(monkeypatch, logs)
    responses = iter(
        [
            {"ok": False, "error": "request_failed", "detail": "offline"},
            {"ok": True, "ticket_number": 1234},
        ]
    )
    calls = []

    def fake_create(client, **kwargs):
        calls.append((client, kwargs))
        return next(responses)

    monkeypatch.setattr(app.support, "create_ticket", fake_create)
    app.GlobalExamDashboard._support_report_ready(dashboard, archive, "report text")
    assert dashboard._support_ticket_send_btn.kwargs["text"] == i18n.t(
        "support.ticket.send"
    )
    assert dashboard._support_ticket_entry.kwargs["placeholder_text"] == (
        "Une courte ligne (facultatif)"
    )
    dashboard._support_ticket_entry.value = "Écran bloqué"

    from client.tests.test_app import _flush_ui_queue

    app.GlobalExamDashboard._support_ticket_send(dashboard)
    _flush_ui_queue()
    assert len(calls) == 1
    assert Path(archive).is_file()
    assert dashboard._support_ticket_sending is False
    assert dashboard._support_ticket_pending is not None
    assert dashboard._support_ticket_status_lbl.kwargs["text"] == i18n.t(
        "support.ticket.saved_local"
    )
    assert dashboard._support_ticket_result_lbl.kwargs["text"] == ""
    assert dashboard._support_ticket_send_btn.kwargs["text"] == i18n.t(
        "support.ticket.retry"
    )
    assert dashboard._support_ticket_send_btn.kwargs["state"] == "normal"

    app.GlobalExamDashboard._support_ticket_send(dashboard)
    _flush_ui_queue()
    assert len(calls) == 2
    client, kwargs = calls[0]
    assert client is dashboard.supabase
    assert kwargs["username"] == "alice"
    assert kwargs["license_key"] == "KEY-A"
    assert kwargs["hwid"] == "HWID-A"
    assert kwargs["version"] == "3.5.9"
    assert kwargs["description"] == "Écran bloqué"
    assert "settings" in kwargs["report"]
    assert "report_text" in kwargs["report"]

    expected = "Ticket n° 1234 créé. Le propriétaire l'a reçu."
    assert i18n.t("support.ticket.created", number=1234) == expected
    assert dashboard._support_ticket_result_lbl.kwargs["text"] == expected
    assert dashboard._support_ticket_result_lbl.kwargs["font"] is not None
    assert dashboard._support_ticket_send_btn.kwargs["state"] == "disabled"
    assert dashboard._support_ticket_pending is None
    assert Path(archive).is_file()
    assert any("1234" in line for line in logs)


def test_support_report_ticket_rate_limit_shows_reason_and_english_success(
    monkeypatch, tmp_path
):
    i18n.set_language("en")
    archive = _minimal_report(tmp_path)
    dashboard = _ticket_dashboard(monkeypatch)
    responses = iter(
        [
            {"ok": False, "error": "rate_limited"},
            {"ok": True, "ticket_number": 1234},
        ]
    )
    calls = []

    def fake_create(client, **kwargs):
        calls.append(kwargs)
        return next(responses)

    monkeypatch.setattr(app.support, "create_ticket", fake_create)
    app.GlobalExamDashboard._support_report_ready(dashboard, archive, "report")
    app.GlobalExamDashboard._support_ticket_send(dashboard)
    from client.tests.test_app import _flush_ui_queue

    _flush_ui_queue()
    assert dashboard._support_ticket_status_lbl.kwargs["text"] == i18n.t(
        "support.ticket.error.rate_limited"
    )
    assert dashboard._support_ticket_send_btn.kwargs["state"] == "normal"
    assert Path(archive).is_file()

    app.GlobalExamDashboard._support_ticket_send(dashboard)
    _flush_ui_queue()
    expected = "Ticket #1234 created. The owner received it."
    assert i18n.t("support.ticket.created", number=1234) == expected
    assert dashboard._support_ticket_result_lbl.kwargs["text"] == expected
    assert dashboard._support_ticket_send_btn.kwargs["state"] == "disabled"
    assert Path(archive).is_file()

    dashboard._support_ticket_error_text = types.MethodType(
        app.GlobalExamDashboard._support_ticket_error_text, dashboard
    )
    assert dashboard._support_ticket_error_text(
        {"ok": False, "error": "blocked"}
    ) == i18n.t("support.ticket.error.blocked")
    raw = dashboard._support_ticket_error_text(
        {"ok": False, "error": "boom", "detail": "raw detail"}
    )
    assert "boom" in raw and "raw detail" in raw
    assert dashboard._support_ticket_error_text(
        {"ok": False, "error": "request_failed", "detail": "offline"}
    ) == i18n.t("support.ticket.saved_local")


def test_owner_ticket_functions_in_new_migration_are_not_granted_to_anon():
    sql = Path("supabase/migrations/20261215220000_support_tickets.sql").read_text(
        encoding="utf-8"
    )
    role = "service_" + "role"
    assert "revoke all on function public.admin_list_support_tickets()" in sql
    assert "from public, anon, authenticated;" in sql
    assert f"grant execute on function public.admin_list_support_tickets()\n    to {role};" in sql
    assert "grant execute on function public.admin_close_support_ticket(bigint, text)\n    to anon" not in sql
    assert "grant execute on function public.admin_close_support_ticket(bigint, text)\n    to authenticated" not in sql


def test_owner_panel_lists_and_closes_real_ticket_shape(monkeypatch):
    # The owner helpers keep the rows sorted newest first and pass reply text
    # only through admin_close_support_ticket.
    client = FakeClient({"ok": True, "ticket_number": 1234, "status": "closed"})
    result = owner.close_support_ticket(client, "1234", "  Done  ")
    assert result["ok"] is True
    assert client.calls == [
        (
            "admin_close_support_ticket",
            {"p_ticket_number": 1234, "p_reply": "Done"},
        )
    ]
    rows = owner.newest_tickets(
        [
            {"ticket_number": 2, "created_at": "2026-12-15T09:00:00Z"},
            {"ticket_number": 5, "created_at": "2026-12-15T10:00:00Z"},
        ]
    )
    assert [row["ticket_number"] for row in rows] == [5, 2]
