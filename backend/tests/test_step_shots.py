"""Снимки после шагов: только по желанию, у упавшего шага — свой кадр сбоя."""
from types import SimpleNamespace

import pytest

from farm import config
from farm.devices import runner


def _job(tmp_path, monkeypatch, shots):
    monkeypatch.setattr(config, "ARTIFACTS_DIR", str(tmp_path))
    job = runner.Job(id="j1", scenario_key="s", scenario_name="S", serial="X", device_name="P", params={},
                     step_shots=shots)
    (tmp_path / job.id).mkdir()
    job.step_total = 3
    return job


def test_step_shot_written_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(runner.control, "screenshot", lambda serial, **kw: b"\xff\xd8jpeg")
    job = _job(tmp_path, monkeypatch, True)
    runner._open_step(job, 0, ["a", "b", "c"])
    runner._open_step(job, 1, ["a", "b", "c"])
    first = job.timeline[0]
    assert first["shot"] == "step_01.jpg"
    assert (tmp_path / "j1" / "step_01.jpg").read_bytes() == b"\xff\xd8jpeg"
    assert "shot" not in job.timeline[1]   # текущий шаг ещё идёт


def test_no_shots_by_default(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(runner.control, "screenshot", lambda serial, **kw: calls.append(1) or b"x")
    job = _job(tmp_path, monkeypatch, False)
    runner._open_step(job, 0, ["a", "b"])
    runner._open_step(job, 1, ["a", "b"])
    assert not calls and "shot" not in job.timeline[0]


def test_shot_failure_does_not_break_run(tmp_path, monkeypatch):
    def boom(serial, **kw):
        raise RuntimeError("нет экрана")

    monkeypatch.setattr(runner.control, "screenshot", boom)
    job = _job(tmp_path, monkeypatch, True)
    runner._open_step(job, 0, ["a", "b"])
    runner._open_step(job, 1, ["a", "b"])
    assert "shot" not in job.timeline[0]
    assert any("снимок шага 1 не снят" in line for line in job.lines)


@pytest.mark.parametrize("key,delay", [("enter", 0.60), ("back", 0.35)])
@pytest.mark.parametrize("cancel", [False, True])
def test_navigation_shot_waits_before_capture_and_respects_cancel(tmp_path, monkeypatch, key, delay, cancel):
    job = _job(tmp_path, monkeypatch, True)
    job._scenario = SimpleNamespace(execution_recipe={"steps": [
        {"kind": "type"}, {"kind": "key", "args": {"name": key}},
    ]})
    events = []
    monkeypatch.setattr(job._cancel, "wait", lambda seconds: events.append(seconds) or cancel)
    monkeypatch.setattr(runner.control, "screenshot", lambda *a, **kw: events.append("shot") or b"jpeg")
    entry = {"i": 1, "status": "ok"}
    runner._step_shot(job, entry)
    assert events == ([delay] if cancel else [delay, "shot"])
    assert entry.get("shot") == (None if cancel else "step_02.jpg")
    assert (tmp_path / job.id / "step_02.jpg").exists() is not cancel


@pytest.mark.parametrize("mode", ["disabled", "private", "failed", "guarded", "resume", "skipped", "home"])
def test_navigation_delay_only_for_executed_keys_with_allowed_shots(tmp_path, monkeypatch, mode):
    job = _job(tmp_path, monkeypatch, mode != "disabled")
    job._scenario = SimpleNamespace(execution_recipe={"steps": [
        {"kind": "key", "args": {"name": "home" if mode == "home" else "enter"}},
    ]})
    if mode == "guarded":
        job._resume_service = object()
    if mode == "resume":
        job._resume_source = "previous"
    monkeypatch.setattr(job._cancel, "wait", lambda seconds: pytest.fail("unexpected delay"))
    monkeypatch.setattr(runner.control, "screenshot", lambda *a, **kw: b"jpeg")
    entry = {"i": 0, "private_screen": mode == "private",
             "status": mode if mode in ("failed", "skipped") else "ok"}
    runner._step_shot(job, entry)
    assert ("shot" in entry) == (mode in ("skipped", "home"))
