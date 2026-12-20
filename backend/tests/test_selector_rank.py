"""Selector order is evidence of an exact match, separate from degraded layers."""
import json
from types import SimpleNamespace

import pytest

from farm import block_verification, device_run_evidence, resolve
from farm.context import AmbiguousTarget
from farm.devices import runner
from test_scope import Ctx, LIKE2


def make_job():
    job = runner.Job("ranktest", "example", "Example", "test", "Test", {})
    job.timeline = [{"i": 0, "status": "ok"}]
    return job


def test_record_backup_selector_without_raw_values(tmp_path, monkeypatch):
    ctx = Ctx(xml="<hierarchy/>")
    calls = []

    def find(timeout, **selector):
        calls.append(selector)
        if selector.get("text") == "private-text":
            return SimpleNamespace(count=1, info={"bounds": {"left": 2, "right": 50, "top": 4, "bottom": 28}})
        return None

    ctx.find = find
    job = make_job()
    ctx.layer_note = lambda hit: runner._note_layer(job, hit)
    chain = [{"resourceId": "retired"}, {"text": "private-text"}, {"description": "unused"}]
    ctx.click_target(sel=chain, timeout=0)
    assert calls == chain[:2]
    assert len(ctx.taps) == 1
    assert job.timeline[0] == {"i": 0, "status": "ok", "selector_rank": 2, "degraded": False,
                               "layer": "selector", "detail": ""}
    assert not job.review_flags
    monkeypatch.setattr(block_verification, "record_completed", lambda job: None)
    monkeypatch.setattr(device_run_evidence, "record_completed", lambda job: None)
    monkeypatch.setattr(runner, "_app_version", lambda job: None)
    runner._finish_timeline(job, tmp_path)
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["steps"] == job.to_dict(with_log=True)["timeline"]
    assert "private-text" not in json.dumps(report)


def test_scoped_fallback_respects_anchor_and_worst_exact_rank():
    ctx, job = Ctx(), make_job()
    ctx.layer_note = lambda hit: runner._note_layer(job, hit)
    primary = {"resourceId": "app:id/like"}
    for chain, expected in [([primary], 1), ([{"text": "absent"}, {"text": "also absent"}, primary], 3),
                            ([primary], 3)]:
        ctx.click_target(sel=chain, near={"text": "Иван Петров"}, timeout=0)
        assert job.timeline[0]["selector_rank"] == expected
    assert ctx.taps == [LIKE2] * 3
    assert job.timeline[0]["selector_rank"] == 3
    assert not job.timeline[0]["degraded"] and not job.review_flags
    runner._note_layer(job, resolve.Hit(.1, .2, "tree-text", "Match"))
    runner._note_layer(job, resolve.Hit(.1, .2, "selector", "private", selector_rank=2))
    assert "selector_rank" not in job.timeline[0]
    assert job.timeline[0]["layer"] == "tree-text"
    assert job.timeline[0]["degraded"] and job.review_flags == ["fallback"]


def test_learned_rule_is_not_a_declared_selector():
    job = make_job()
    runner._note_layer(job, resolve.Hit(.1, .2, "selector", "private", repair=object()))
    assert "selector_rank" not in job.timeline[0]
    assert job.timeline[0]["detail"] == ""
    assert not job.review_flags


def test_ambiguous_first_selector_still_stops_the_search():
    ctx, calls = Ctx(), []

    def find(timeout, **selector):
        calls.append(selector)
        return SimpleNamespace(count=2)

    ctx.find = find
    chain = [{"resourceId": "duplicate"}, {"text": "other"}]
    with pytest.raises(AmbiguousTarget):
        resolve.resolve(ctx, sel=chain, timeout=0)
    assert calls == chain[:1]
    assert ctx.taps == []
