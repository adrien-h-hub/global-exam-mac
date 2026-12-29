"""Regression tests for 3.7.32: a skipped question counts as a wrong answer.

The accuracy plan ("target accuracy", sabotage) makes the bot miss a few
slides on purpose.  A skipped question must count as a wrong answer in the
same tracking, so the plan never adds intentional errors on top of skips.
"""

import asyncio

from client.orbit import i18n
from client.tests.test_batch_never_stops_3731 import (
    FakePage,
    NORMAL_QUESTION,
    UNKNOWN_QUESTION,
    build_site_controller,
    patch_loop_environment,
)
from client.tests.test_engine_recovery import make_controller


def run_batch(monkeypatch, questions, sabotage_slides, target_accuracy=90):
    page = FakePage(questions=questions)
    controller, logs, statuses, events, fake_sleep, _sim = build_site_controller(page)
    patch_loop_environment(monkeypatch, fake_sleep)
    controller.target_accuracy = target_accuracy
    calls = []
    plan_calls = []

    def fake_plan(total=10):
        plan_calls.append(total)
        return set(sabotage_slides)

    controller.build_sabotage_set = fake_plan

    async def fake_solve(q, q_idx=0, sabotage=False):
        q_type = q.get("exam_question_type_code")
        calls.append((q_type, bool(sabotage)))
        if q_type == "HOTSPOT_UNKNOWN":
            controller._answer_registered = False
            controller._answer_kind = ""
            controller._unsupported_question = True
            return False
        controller._answer_registered = True
        controller._answer_kind = ""
        controller._unsupported_question = False
        return True

    controller.solve_question = fake_solve
    wrong_events = []
    real_note = controller.note_wrong_answer

    def spy(*, skipped=False):
        value = real_note(skipped=skipped)
        wrong_events.append((skipped, value))
        return value

    controller.note_wrong_answer = spy
    asyncio.run(controller._run_engine())
    return controller, page, logs, events, calls, wrong_events


def three_questions():
    return {
        1: (UNKNOWN_QUESTION, "unknown"),
        2: (NORMAL_QUESTION, "normal"),
        3: (NORMAL_QUESTION, "normal"),
    }


def test_skip_counts_as_a_wrong_answer_and_uses_one_planned_error(monkeypatch):
    """One skip + a plan of 2 wrongs: only one intentional error after it."""
    controller, page, logs, events, calls, wrong_events = run_batch(
        monkeypatch, three_questions(), sabotage_slides={2, 3}
    )

    assert page.seen == [1, 2, 3]
    assert page.state == "result"
    # Q1 (unknown) is skipped, Q2 uses the remaining wrong slot, Q3 is accurate.
    assert calls == [
        ("HOTSPOT_UNKNOWN", False),
        ("SINGLE_SELECTION", True),
        ("SINGLE_SELECTION", False),
    ]
    # The skip counted as wrong answer 1; the deliberate miss was 2.
    assert wrong_events == [(True, 1), (False, 2)]
    joined = "\n".join(logs)
    assert i18n.t("engine.skip_counted_wrong", wrong=1) in joined
    assert i18n.t("engine.sabotage_cancelled_quota") in joined
    assert not any(line.startswith("[BATCH STOP]") for line in logs)
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 1


def test_a_skip_fills_the_whole_wrong_budget_so_no_slide_is_missed_on_purpose(
    monkeypatch,
):
    """Plan of 1 wrong at Q2: the skip at Q1 already fills it, Q2 is accurate."""
    controller, page, logs, events, calls, wrong_events = run_batch(
        monkeypatch, three_questions(), sabotage_slides={2}
    )

    assert page.seen == [1, 2, 3]
    assert page.state == "result"
    assert calls == [
        ("HOTSPOT_UNKNOWN", False),
        ("SINGLE_SELECTION", False),
        ("SINGLE_SELECTION", False),
    ]
    assert wrong_events == [(True, 1)]
    joined = "\n".join(logs)
    assert i18n.t("engine.skip_counted_wrong", wrong=1) in joined
    assert i18n.t("engine.sabotage_cancelled_quota") in joined
    assert "SABOTAGE" not in joined
    assert not any(line.startswith("[BATCH STOP]") for line in logs)
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 1


def test_planned_wrong_answer_is_still_made_when_nothing_was_skipped(monkeypatch):
    """Without any skip the accuracy plan works as before."""
    questions = {
        1: (NORMAL_QUESTION, "normal"),
        2: (NORMAL_QUESTION, "normal"),
        3: (NORMAL_QUESTION, "normal"),
    }
    controller, page, logs, events, calls, wrong_events = run_batch(
        monkeypatch, questions, sabotage_slides={2}
    )

    assert page.state == "result"
    assert calls == [
        ("SINGLE_SELECTION", False),
        ("SINGLE_SELECTION", True),
        ("SINGLE_SELECTION", False),
    ]
    assert wrong_events == [(False, 1)]
    assert i18n.t("engine.sabotage_cancelled_quota") not in "\n".join(logs)
    assert not any(line.startswith("[BATCH STOP]") for line in logs)
    complete = [payload for name, payload in events if name == "batch_complete"]
    assert complete and complete[-1]["completed"] == 1


def test_note_wrong_answer_counts_and_resets_with_the_activity():
    controller = make_controller()
    controller._activity_wrong_answers = 0
    assert controller.accuracy_plan_allows_wrong(0) is False
    assert controller.accuracy_plan_allows_wrong(1) is True
    assert controller.note_wrong_answer(skipped=True) == 1
    assert controller.accuracy_plan_allows_wrong(1) is False
    assert controller.accuracy_plan_allows_wrong(2) is True
    assert controller.note_wrong_answer() == 2
    controller._reset_slide_tracking()
    assert controller._activity_wrong_answers == 0
    assert controller.accuracy_plan_allows_wrong(1) is True


def test_skip_log_names_the_wrong_answer_total():
    logs = []
    controller = make_controller(logs=logs)
    controller._activity_wrong_answers = 0
    assert controller.note_wrong_answer(skipped=True) == 1
    assert any(
        i18n.t("engine.skip_counted_wrong", wrong=1) in line for line in logs
    )
