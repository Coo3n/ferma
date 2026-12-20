"""Use the u2 watcher implementation with a local fake device, no transport."""
from types import SimpleNamespace

import pytest

from farm import config
from farm.context import DeviceContext
from farm.devices import pool, runner as R


@pytest.fixture
def watchers(monkeypatch, tmp_path):
    Watcher = pytest.importorskip("uiautomator2.watcher").Watcher
    device = SimpleNamespace()
    foreign = device.watcher = Watcher(device)
    foreign("other").when("Keep").click()
    foreign.start(interval=60)
    original_rules = list(foreign._watchers)
    started = []
    calls = []
    start = Watcher.start

    def track_start(self):
        started.append(self)
        return start(self, interval=60)

    monkeypatch.setattr(Watcher, "start", track_start)
    monkeypatch.setattr(pool, "get", lambda serial: calls.append(serial) or device)
    monkeypatch.setattr(config, "ARTIFACTS_DIR", tmp_path)
    monkeypatch.setattr(R.registry, "get", lambda s: SimpleNamespace())
    monkeypatch.setattr(R.registry, "acquire", lambda *args: True)
    monkeypatch.setattr(R.registry, "release", lambda *args: None)
    monkeypatch.setattr(R.compatibility_environment, "capture_run_environment", lambda *args: None)
    monkeypatch.setattr(R.compatibility_environment, "seal_run_environment", lambda *args: None)
    monkeypatch.setattr(R.control, "clear_logcat", lambda *args: None)
    for name in ("_collect_failure_artifacts", "_mark_failed_step", "_record_failure", "_finish_timeline"):
        monkeypatch.setattr(R, name, lambda *args: None)
    try:
        yield started, calls
        assert foreign.running() and foreign._watchers == original_rules
    finally:
        for watcher in started + [foreign]:
            if watcher.running():
                watcher.stop()


def execute(run):
    job = R.Job("job", "example", "Example", "A", "A", {})
    job._scenario = SimpleNamespace(path="example.py", module=SimpleNamespace(run=run))
    R._execute(job)
    return job


@pytest.mark.parametrize("outcome", [R.PASSED, R.FAILED, R.CANCELLED])
def test_watchers_are_private_and_released_after_each_run(watchers, outcome):
    started, _ = watchers
    active_rules = []

    def run(ctx):
        ctx.watch_popups("Allow")
        ctx.watch_popups("Allow", "OK")
        active_rules.append([r["xpaths"] for r in started[-1]._watchers])
        if outcome == R.CANCELLED:
            raise R.Cancelled("cancel")
        if outcome == R.FAILED:
            raise RuntimeError("error")

    for i in range(2):
        job = execute(run)
        assert job.status == outcome, job.error
        assert len(started) == i + 1
        assert active_rules[-1] == [["Allow"], ["OK"]]
        assert not started[-1].running()
        assert not started[-1]._watchers


def test_without_watcher_no_u2_connection_or_background_thread(watchers):
    started, calls = watchers
    job = execute(lambda ctx: None)
    assert job.status == R.PASSED, job.error
    assert started == [] and calls == []


def test_late_callback_cannot_tap_after_cancel_or_cleanup(watchers):
    started, _ = watchers
    tapped = []
    cancelled = False
    ctx = DeviceContext("A", cancel_check=lambda: cancelled)
    ctx.watch_popups("Allow")
    click = started[0]._watchers[0]["callback"]
    selector = SimpleNamespace(get_last_match=lambda: SimpleNamespace(click=lambda: tapped.append(True)))
    click(selector)
    cancelled = True
    click(selector)
    ctx._stop_popup_watcher()
    ctx._stop_popup_watcher()
    cancelled = False
    click(selector)
    assert tapped == [True]
