"""Regression tests for 3.7.22: batch continuation and Farm digit typing."""

import types

from client import app
from client.orbit import cadran, state
from client.tests.test_cadran import _cadran_dashboard, _patch_widgets
from client.tests.test_engine_recovery import make_controller


def test_farm_target_does_not_leak_into_normal_or_planner_batches(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard(tab="farm")
    dashboard.settings = state.normalise_settings({"activities": 7})
    dashboard.bot.target_activities = 7
    starts = []
    dashboard.start_bot = lambda: starts.append(True)
    dashboard._cadran_mount()
    dashboard._cadran_show_tab("farm", animate=False)
    dashboard._cadran_farm_entries["activities"].insert_text("1")
    assert dashboard._cadran_start_farm() is True
    assert starts == [True]
    # Farm runs with its own activity target (one activity here).
    assert dashboard.bot.target_activities == 1
    assert dashboard.bot.farm_activity_target == 1

    # Finishing or cancelling Farm must restore the normal queue target.
    dashboard._clear_farm_batch()
    assert dashboard.bot.target_activities == 7
    assert dashboard.bot.farm_activity_target == 0
    assert dashboard.bot.farm_score_target == 0
    assert dashboard.bot.farm_time_target_seconds == 0

    # The engine decision keeps both a normal/planner multi-activity batch and
    # a multi-activity Farm batch moving after the first result page.
    controller = make_controller()
    controller.auto_chain = False
    assert controller._farm_batch_decision(1, 7) is None
    controller.set_farm_target(activities=3)
    assert controller._farm_batch_decision(1, 3) is None
    assert controller._farm_batch_decision(2, 3) is None
    reached = controller._farm_batch_decision(3, 3)
    assert reached["reason"] == "farm_reached"


def test_planner_and_cadran_start_restore_target_and_chain():
    class FakeBot:
        def __init__(self):
            self.running = False
            self.browser_ready = True
            self.engine_alive = True
            self.engine_error = None
            self.target_activities = 1
            self.time_per_activity_mins = 15
            self.target_accuracy = 85
            self.completed_activities = 0
            self.auto_chain = False
            self.farm_activity_target = 1
            self.farm_score_target = 0.0
            self.farm_time_target_seconds = 0

        def clear_farm_target(self):
            self.farm_activity_target = 0
            self.farm_score_target = 0.0
            self.farm_time_target_seconds = 0

        def set_rhythm(self, name):
            return name

    class FakeDashboard:
        _closed = False
        _use_cadran = True
        _preflight_running = False
        _start_when_ready = False
        countdown_active = False
        _batch_paused_recorded = False
        _farm_start_requested = False
        _paused_error = None
        _saved_engine_error = None
        _planner_state = {"enabled": True, "active_session": {"owned": True}}
        settings = state.normalise_settings({"activities": 7})
        rhythm_name = "normal"
        _clear_engine_failure = app.GlobalExamDashboard._clear_engine_failure
        _normal_activity_target = app.GlobalExamDashboard._normal_activity_target
        _restore_normal_activity_target = app.GlobalExamDashboard._restore_normal_activity_target
        _clear_farm_batch = app.GlobalExamDashboard._clear_farm_batch
        _planner_enabled = app.GlobalExamDashboard._planner_enabled
        _planner_launch_bot = app.GlobalExamDashboard._planner_launch_bot
        _start_batch_now = app.GlobalExamDashboard._start_batch_now

        def __init__(self):
            self.bot = FakeBot()
            self.logs = []
            self.statuses = []
            self.badges = []
            self.refreshed = 0

        def append_log(self, message):
            self.logs.append(message)

        def update_status(self, message):
            self.statuses.append(message)

        def set_badge(self, *args):
            self.badges.append(args)

        def _sync_action_buttons(self):
            pass

        def _refresh_next_step(self):
            self.refreshed += 1

        def _tick_timer(self):
            pass

        def _tr(self, key, **kwargs):
            return app.i18n.t(key, **kwargs)

    dashboard = FakeDashboard()
    assert dashboard._planner_launch_bot() is True
    assert dashboard.bot.running is True
    assert dashboard.bot.target_activities == 7
    assert dashboard.bot.farm_activity_target == 0
    assert dashboard.bot.auto_chain is True

    # Normal Cadran Start also restores the target and chains the whole batch.
    dashboard.bot.running = False
    dashboard.bot.auto_chain = False
    dashboard.bot.target_activities = 1
    dashboard.bot.farm_activity_target = 1
    dashboard._planner_state = {"enabled": False, "active_session": None}
    dashboard._start_batch_now()
    assert dashboard.bot.running is True
    assert dashboard.bot.target_activities == 7
    assert dashboard.bot.farm_activity_target == 0
    assert dashboard.bot.auto_chain is True

    # A Farm start keeps its own activity target during the batch.
    dashboard.bot.running = False
    dashboard.bot.auto_chain = False
    dashboard.bot.target_activities = 1
    dashboard.bot.farm_activity_target = 1
    dashboard._farm_start_requested = True
    dashboard._start_batch_now()
    assert dashboard.bot.running is True
    assert dashboard.bot.target_activities == 1
    assert dashboard._farm_active is True


def test_shortcuts_do_not_switch_tabs_while_typing_in_an_entry(monkeypatch):
    _patch_widgets(monkeypatch)
    dashboard = _cadran_dashboard(tab="farm")
    bound = {}
    dashboard.bind = lambda sequence, callback, *args, **kwargs: bound.__setitem__(
        sequence, callback
    )
    calls = []
    dashboard._cadran_show_tab = lambda tab, animate=True: calls.append(tab)
    dashboard._cadran_bind_shortcuts()
    entry_event = types.SimpleNamespace(
        widget=types.SimpleNamespace(
            winfo_class=lambda: "Entry", master=None
        )
    )
    # A digit shortcut while an entry has focus stays in the entry.
    assert bound["<Control-Key-3>"](entry_event) is None
    assert calls == []
    # The same shortcut works outside text fields.
    canvas_event = types.SimpleNamespace(
        widget=types.SimpleNamespace(
            winfo_class=lambda: "Canvas", master=None
        )
    )
    assert bound["<Control-Key-3>"](canvas_event) == "break"
    assert calls == [cadran.TAB_IDS[2]]
