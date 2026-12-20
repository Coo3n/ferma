"""A verified rule is step-local evidence, not proof of the run's expected result."""
import json
from types import SimpleNamespace

import pytest

from farm import block_verification, device_run_evidence, expected_outcome
from farm.devices import runner
from farm.situation_runtime import SituationRuntime
from test_situation_runtime import Context, rule


@pytest.fixture
def job(monkeypatch):
    item = runner.Job("situationtest", "parent", "Parent", "test", "Test", {})
    item._scenario = SimpleNamespace(execution_recipe={"steps": [{"uid": "step1"}, {"uid": "step2"}]})
    item._expected_outcome = {"state": "not_confirmed", "scope": "screen", "step_index": 0}
    item.situation_events = []
    ctx = item._situation_context = Context([rule("scenario")])
    ctx._situation_leaf = item._scenario
    ctx._situation_step_index = 0
    ctx._stack = []
    ctx.situation_note = lambda event: runner._note_situation(item, event)
    monkeypatch.setattr(block_verification, "record_completed", lambda job: None)
    monkeypatch.setattr(device_run_evidence, "record_completed", lambda job: None)
    monkeypatch.setattr(runner, "_app_version", lambda job: None)
    runner._open_step(item, 0, ["First", "Second"])
    return item


def finish(job, path, status=runner.PASSED):
    job.status = status
    job._execution_returned = status == runner.PASSED
    job.finished_at = 1
    runner._finish_timeline(job, path)
    return json.loads((path / "report.json").read_text())


def test_real_rule_only_marks_closed_step_and_report(job, tmp_path):
    ctx = job._situation_context
    assert SituationRuntime(ctx).recover("step_missing")
    assert [r["outcome"] for r in job.situation_events] == ["started", "verified"]
    assert "situation_verified" not in job.timeline[0]
    report = finish(job, tmp_path)
    assert job.to_dict(with_log=True)["timeline"][0]["situation_verified"] is True
    assert report["steps"][0]["situation_verified"] is True
    assert "rule_id" not in json.dumps(report)
    assert report["expected_outcome"] == expected_outcome.for_job(job) == job._expected_outcome
    assert not job.review_flags


def test_marker_does_not_move_to_next_step_and_loop_failure_clears_it(job):
    assert SituationRuntime(job._situation_context).recover("step_missing")
    runner._open_step(job, 1, ["First", "Second"])
    assert job.timeline[0]["situation_verified"]
    assert "situation_verified" not in job.timeline[-1]
    runner._open_step(job, 0, ["First", "Second"])
    runner._mark_step(job, "failed")
    assert all("situation_verified" not in row for row in job.timeline)


@pytest.mark.parametrize("reason", [
    "wrong-owner", "wrong-uid", "nested", "other-leaf", "wrong-index", "no-uid",
    "started", "result_failed", "failed", "skipped", "blind", "private", "cancelled",
])
def test_unrelated_or_incomplete_events_are_not_evidence(job, tmp_path, reason):
    ctx = job._situation_context
    event = {"scenario": "parent", "step_uid": "step1", "outcome": "verified"}
    if reason == "wrong-owner":
        event["scenario"] = "child"
    if reason == "wrong-uid":
        event["step_uid"] = "other"
    if reason == "nested":
        ctx._stack = ["nested"]
    if reason == "other-leaf":
        ctx._situation_leaf = object()
    if reason == "wrong-index":
        ctx._situation_step_index = 1
    if reason == "no-uid":
        job.timeline[-1].pop("uid")
        event["step_uid"] = ""
    if reason in ("started", "result_failed"):
        event["outcome"] = reason
    ctx.situation_note(event)
    if reason in ("failed", "skipped", "blind"):
        runner._mark_step(job, reason)
    if reason == "private":
        runner._note_account_check(job, {})
    status = {"cancelled": runner.CANCELLED, "failed": runner.FAILED}.get(reason, runner.PASSED)
    report = finish(job, tmp_path, status)
    assert "situation_verified" not in job.timeline[0]
    assert "situation_verified" not in report["steps"][0]
