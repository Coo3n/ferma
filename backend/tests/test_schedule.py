"""Смены: детерминированный план дня и логика «пора / пропустить»."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import pytest

from farm import schedule as S

MON = date(2026, 10, 12)  # понедельник


def sched(**kw):
    base = {"name": "Утро", "scenario": "demo", "days": list(range(7)),
            "window": {"from": "10:00", "to": "14:00"}, "runs_per_day": 3}
    base.update(kw)
    out = S.normalize(base)
    out["id"] = kw.get("id", "abc")
    return out


# ------------------------------------------------------------------ план

def test_plan_deterministic():
    s = sched()
    assert S.plan_times(s, MON, "p1") == S.plan_times(s, MON, "p1")
    assert S.plan_times(s, MON, "p1") != S.plan_times(s, MON, "p2")
    assert S.plan_times(s, MON, "p1") != S.plan_times(s, MON + timedelta(days=7), "p1")


@pytest.mark.parametrize("runs", [1, 3, 10])
def test_plan_inside_window_and_spaced(runs):
    s = sched(runs_per_day=runs)
    lo, hi = datetime(2026, 10, 12, 10), datetime(2026, 10, 12, 14)
    for i in range(50):
        times = S.plan_times(s, MON, f"phone{i}")
        assert len(times) == runs
        assert all(lo <= t < hi for t in times)
        assert all((b - a).total_seconds() >= S.MIN_GAP_S for a, b in zip(times, times[1:]))


def test_narrow_window_cuts_runs_not_gap():
    s = sched(window={"from": "10:00", "to": "10:50"}, runs_per_day=10)
    times = S.plan_times(s, MON, "p")
    assert len(times) == 3
    assert all((b - a).total_seconds() >= S.MIN_GAP_S for a, b in zip(times, times[1:]))


def test_days_filter():
    s = sched(days=[0, 2])  # пн, ср
    assert S.plan_times(s, MON, "p")
    assert S.plan_times(s, MON + timedelta(days=1), "p") == []
    assert S.plan_times(s, MON + timedelta(days=2), "p")


def test_normalize_rejects_bad():
    with pytest.raises(ValueError):
        sched(window={"from": "14:00", "to": "10:00"})
    with pytest.raises(ValueError):
        sched(runs_per_day=11)
    with pytest.raises(ValueError):
        sched(target={"kind": "group", "value": ""})
    with pytest.raises(ValueError):
        sched(days=[])


# -------------------------------------------------------------- подмены

@dataclass
class Dev:
    serial: str
    online: bool = True
    busy_job: str | None = None
    group: str = ""
    enabled: bool = True
    tags: list = field(default_factory=list)

    @property
    def name(self):
        return self.serial


class FakeRegistry:
    def __init__(self, devs):
        self.devs = {d.serial: d for d in devs}

    def all(self):
        return list(self.devs.values())

    def get(self, serial):
        return self.devs.get(serial)


@dataclass
class Job:
    id: str


class FakeRunner:
    def __init__(self):
        self.calls = []

    def submit(self, key, serials, params=None, batch=None, **kw):
        self.calls.append((key, list(serials), batch))
        return [Job(f"j{len(self.calls)}")]


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def make(tmp_path, devs, runs=1, created=datetime(2026, 10, 12, 0, 0), **kw):
    clock = Clock(created)
    reg, run = FakeRegistry(devs), FakeRunner()
    sc = S.Scheduler(tmp_path / "s.json", runner=run, registry=reg, clock=clock)
    s = sc.create({"name": "Утро", "scenario": "demo", "runs_per_day": runs,
                   "window": {"from": "10:00", "to": "14:00"}, **kw})
    # Постоянный id — постоянный план: тесты не зависят от случайного uuid.
    sc._since["t1"] = sc._since.pop(s["id"])
    sc._items[0]["id"] = s["id"] = "t1"
    return sc, s, clock, reg, run


def test_target_kinds():
    devs = [Dev("a", group="G", tags=["x"]), Dev("b"), Dev("c", tags=["x"])]
    assert S.target_serials(sched(), devs) == ["a", "b", "c"]
    assert S.target_serials(sched(target={"kind": "group", "value": "G"}), devs) == ["a"]
    assert S.target_serials(sched(target={"kind": "tag", "value": "x"}), devs) == ["a", "c"]
    assert S.target_serials(sched(target={"kind": "serials", "value": ["z"]}), devs) == ["z"]


def test_due_starts_once_per_slot(tmp_path):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    at = S.plan_times(s, MON, "p1")[0]
    clock.now = at - timedelta(seconds=10)
    assert sc.tick() == 0
    clock.now = at + timedelta(seconds=5)
    assert sc.tick() == 1
    assert run.calls == [("demo", ["p1"], f"sch-{s['id']}-2026-10-12")]
    clock.now += timedelta(seconds=30)
    assert sc.tick() == 0
    slot = sc.plan(s["id"], MON)["phones"][0]["slots"][0]
    assert slot["status"] == S.STARTED and slot["job"] == "j1"
    assert slot["time"] == at.strftime("%H:%M")  # Browser timezone must not reinterpret the schedule clock.


def test_state_survives_restart(tmp_path):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    at = S.plan_times(s, MON, "p1")[0]
    clock.now = at + timedelta(seconds=5)
    sc.tick()
    run2 = FakeRunner()
    sc2 = S.Scheduler(tmp_path / "s.json", runner=run2, registry=reg, clock=clock)
    clock.now += timedelta(seconds=30)
    assert sc2.tick() == 0 and run2.calls == []


def test_busy_retried_then_started(tmp_path):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1", busy_job="x")])
    at = S.plan_times(s, MON, "p1")[0]
    assert at + timedelta(seconds=S.RETRY_S * 2) < datetime(2026, 10, 12, 14)
    clock.now = at + timedelta(seconds=5)
    assert sc.tick() == 0
    slot = sc.plan(s["id"], MON)["phones"][0]["slots"][0]
    assert slot["status"] == S.WAIT and "занят" in slot["note"]
    reg.devs["p1"].busy_job = None
    clock.now += timedelta(seconds=60)          # повтор ещё не наступил
    assert sc.tick() == 0
    clock.now = at + timedelta(seconds=5 + S.RETRY_S)
    assert sc.tick() == 1


def test_offline_skipped_after_window(tmp_path):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1", online=False)])
    at = S.plan_times(s, MON, "p1")[0]
    clock.now = at + timedelta(seconds=5)
    sc.tick()
    clock.now = datetime(2026, 10, 12, 14, 0, 1)
    assert sc.tick() == 0
    slot = sc.plan(s["id"], MON)["phones"][0]["slots"][0]
    assert slot["status"] == S.SKIPPED and "не подключён" in slot["note"]
    assert run.calls == []


def test_slots_before_creation_skipped(tmp_path):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")], created=datetime(2026, 10, 12, 13, 59))
    clock.now = datetime(2026, 10, 12, 13, 59, 30)
    assert sc.tick() == 0
    assert run.calls == []
    assert sc.plan(s["id"], MON)["phones"][0]["slots"][0]["status"] == S.SKIPPED


def test_late_catchup_spread(tmp_path):
    """Ферма проспала момент — запуск откладывается на случайные 0..5 мин."""
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    at = S.plan_times(s, MON, "p1")[0]
    clock.now = at + timedelta(seconds=S.LATE_S + 10)
    assert sc.tick() == 0
    clock.now += timedelta(seconds=S.CATCHUP_SPREAD_S + 1)
    assert sc.tick() == 1


def test_disabled_and_day_off(tmp_path):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")], days=[1])  # только вторник
    clock.now = datetime(2026, 10, 12, 13, 59)
    assert sc.tick() == 0
    sc.toggle(s["id"], False)
    assert sc.plan(s["id"])["enabled"] is False
    clock.now = datetime(2026, 10, 13, 13, 59)
    assert sc.tick() == 0 and run.calls == []


def test_next_run(tmp_path):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1"), Dev("p2")])
    first = min(S.plan_times(s, MON, p)[0] for p in ("p1", "p2"))
    assert sc.next_run(sc.get(s["id"])) == first.timestamp()
    clock.now = datetime(2026, 10, 12, 15)
    tomorrow = min(S.plan_times(s, MON + timedelta(days=1), p)[0] for p in ("p1", "p2"))
    assert sc.next_run(sc.get(s["id"])) == tomorrow.timestamp()


def test_failed_dispatch_claim_does_not_submit(tmp_path, monkeypatch):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    clock.now = S.plan_times(s, MON, "p1")[0] + timedelta(seconds=5)

    def fail():
        raise S.SaveError("disk unavailable")

    monkeypatch.setattr(sc, "_save", fail)
    with pytest.raises(S.SaveError):
        sc.tick()
    assert run.calls == []
    assert sc.plan(s["id"])["phones"][0]["slots"][0]["status"] == S.WAIT


@pytest.mark.parametrize("failure", ["crash", "save"])
def test_accepted_dispatch_is_not_replayed_after_failure(tmp_path, monkeypatch, failure):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    sc._save()
    clock.now = S.plan_times(s, MON, "p1")[0] + timedelta(seconds=5)
    original_submit, original_save = run.submit, sc._save

    def submit(*a, **kw):
        jobs = original_submit(*a, **kw)
        if failure == "crash":
            raise SystemExit("process stopped after acceptance")
        return jobs

    def save():
        if run.calls:
            raise S.SaveError("disk unavailable after acceptance")
        original_save()

    monkeypatch.setattr(run, "submit", submit)
    monkeypatch.setattr(sc, "_save", save)
    with pytest.raises((SystemExit, S.SaveError)):
        sc.tick()
    assert len(run.calls) == 1
    restarted = S.Scheduler(sc.path, runner=FakeRunner(), registry=reg, clock=clock)
    clock.now += timedelta(seconds=30)
    assert restarted.tick() == 0
    assert restarted.runner.calls == []
    slot = restarted.plan(s["id"])["phones"][0]["slots"][0]
    assert slot["status"] == "unknown"
    assert "неизвестен" in slot["note"]


def test_failed_claim_retries_persistence_before_later_dispatch(tmp_path, monkeypatch):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    clock.now = S.plan_times(s, MON, "p1")[0] + timedelta(seconds=5)
    original_save = sc._save
    writes = []

    def fail():
        writes.append(True)
        raise S.SaveError("disk unavailable")

    monkeypatch.setattr(sc, "_save", fail)
    for _ in range(2):
        with pytest.raises(S.SaveError):
            sc.tick()
        assert run.calls == []
    assert len(writes) == 2
    monkeypatch.setattr(sc, "_save", original_save)
    assert sc.tick() == 1
    assert len(run.calls) == 1


def test_uncertain_slot_survives_pause_resume_and_edit(tmp_path, monkeypatch):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    clock.now = S.plan_times(s, MON, "p1")[0] + timedelta(seconds=5)

    def uncertain(*a, **kw):
        raise RuntimeError("delivery interrupted")

    monkeypatch.setattr(run, "submit", uncertain)
    assert sc.tick() == 0
    assert sc.pause_all() == 1
    sc.toggle(s["id"], True)
    sc.update(s["id"], {"name": "Renamed"})
    restarted = S.Scheduler(sc.path, runner=FakeRunner(), registry=reg, clock=clock)
    assert restarted.tick() == 0
    slot = restarted.plan(s["id"])["phones"][0]["slots"][0]
    assert slot["status"] == "unknown"
    assert "Автоматический повтор отключён" in slot["note"]
    assert restarted.runner.calls == []


@pytest.mark.parametrize("outcome", ["passed", "failed", "cancelled"])
def test_schedule_real_runner_reaches_terminal_result_once(tmp_path, monkeypatch, outcome):
    from types import SimpleNamespace
    from farm import config, block_verification, device_run_evidence
    from farm.devices import runner as R

    monkeypatch.setattr(block_verification, "_path", lambda: tmp_path / "verification.json")
    monkeypatch.setattr(device_run_evidence, "_path", lambda: tmp_path / "evidence.json")
    sc, s, clock, reg, _ = make(tmp_path, [Dev("p1")])
    reg.devs["p1"].rest = ""
    run = sc._runner = R.Runner()
    executed, queued, released = [], [], []

    def scenario_body(ctx):
        executed.append(ctx.serial)
        if outcome == "failed":
            raise RuntimeError("fixture scenario failure")
        if outcome == "cancelled":
            assert run.cancel(queued[0])

    scenario = SimpleNamespace(key="demo", name="Demo", error="", params={}, recorded=False,
        path=str(tmp_path / "demo.py"), module=SimpleNamespace(run=scenario_body))
    monkeypatch.setattr(R.scenarios, "get", lambda key: scenario)
    monkeypatch.setattr(R.scenarios, "resolve_params", lambda sc, p: dict(p or {}))
    monkeypatch.setattr(R.accounts, "snapshot_bindings", lambda serials: {s: {} for s in serials})
    monkeypatch.setattr(R, "registry", SimpleNamespace(get=reg.get,
        acquire=lambda *a: True, release=lambda *a: released.append(a)))
    monkeypatch.setattr(run, "_queue_for", lambda serial: SimpleNamespace(put=queued.append))
    monkeypatch.setattr(run, "_prune", lambda: None)
    monkeypatch.setattr(config, "ARTIFACTS_DIR", tmp_path / "artifacts")
    monkeypatch.setattr(R.control, "clear_logcat", lambda *a: None)
    monkeypatch.setattr(R.compatibility_environment, "capture_run_environment", lambda *a: None)
    monkeypatch.setattr(R.compatibility_environment, "seal_run_environment", lambda *a: None)
    monkeypatch.setattr(R, "_collect_failure_artifacts", lambda *a: None)
    monkeypatch.setattr(R, "_mark_failed_step", lambda *a: None)
    monkeypatch.setattr(R, "_record_failure", lambda *a: None)
    clock.now = S.plan_times(s, MON, "p1")[0] + timedelta(seconds=5)
    assert sc.tick() == 1
    assert len(queued) == len(run.jobs) == 1
    slot = sc.plan(s["id"])["phones"][0]["slots"][0]
    job = run.get(slot["job"])
    assert job is not None and job.id == queued[0]
    R._execute(job)
    assert executed == ["p1"]
    assert job.status == outcome
    assert job.finished_at and len(released) == 1
    assert run.job_dict(job)["status"] == outcome
    import json
    report = json.loads((config.ARTIFACTS_DIR / job.id / "report.json").read_text())
    assert report["job"] == job.id and report["status"] == outcome
    assert sc.tick() == 0
    restarted = S.Scheduler(sc.path, runner=R.Runner(), registry=reg, clock=clock)
    assert restarted.tick() == 0
    assert not restarted.runner.jobs


@pytest.mark.parametrize("change", [
    {"window": {"from": "15:00", "to": "17:00"}},
    {"days": [1]},
    {"target": {"kind": "serials", "value": ["p2"]}},
])
def test_unknown_dispatch_stays_visible_when_plan_changes(tmp_path, monkeypatch, change):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    at = S.plan_times(s, MON, "p1")[0]
    clock.now = at + timedelta(seconds=5)

    def uncertain(*a, **kw):
        raise RuntimeError("delivery interrupted")

    monkeypatch.setattr(run, "submit", uncertain)
    sc.tick()
    slot = sc.plan(s["id"])["phones"][0]["slots"][0]
    assert sc.plan(s["id"])["unresolved"] == []  # Already shown in the normal plan.
    sc.update(s["id"], change)
    restarted = S.Scheduler(sc.path, runner=FakeRunner(), registry=reg, clock=clock)
    plan = restarted.plan(s["id"])
    assert plan["unresolved"] == [{"serial": "p1", "name": "p1", "at": at.timestamp(),
                                    "note": slot["note"], "date": MON.isoformat(), "reviewed_at": None}]
    assert restarted.plan(s["id"], MON + timedelta(days=1))["unresolved"] == plan["unresolved"]
    assert restarted.runner.calls == []


def test_unknown_dispatch_for_removed_device_remains_visible(tmp_path, monkeypatch):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    at = S.plan_times(s, MON, "p1")[0]
    clock.now = at + timedelta(seconds=5)

    def uncertain(*a, **kw):
        raise RuntimeError("delivery interrupted")

    monkeypatch.setattr(run, "submit", uncertain)
    sc.tick()
    del reg.devs["p1"]
    plan = sc.plan(s["id"])
    assert plan["phones"] == []
    assert len(plan["unresolved"]) == 1
    assert plan["unresolved"][0]["serial"] == plan["unresolved"][0]["name"] == "p1"
    assert plan["unresolved"][0]["at"] == at.timestamp()


@pytest.mark.parametrize("elapsed_days", [1, 2, 5])
def test_unknown_dispatch_is_retained_and_blocks_later_days(tmp_path, monkeypatch, elapsed_days):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    at = S.plan_times(s, MON, "p1")[0]
    clock.now = at + timedelta(seconds=5)

    def uncertain(*a, **kw):
        raise RuntimeError("delivery interrupted")

    monkeypatch.setattr(run, "submit", uncertain)
    sc.tick()
    clock.now = at + timedelta(days=elapsed_days)
    sc.update(s["id"], {"name": "Still needs review"})  # Forces ordinary state pruning.
    restarted = S.Scheduler(sc.path, runner=FakeRunner(), registry=reg, clock=clock)
    assert restarted.tick() == 0
    assert restarted.next_run(restarted.get(s["id"])) is None
    plan = restarted.plan(s["id"])
    assert len(plan["unresolved"]) == 1
    assert plan["unresolved"][0]["date"] == MON.isoformat()
    assert plan["unresolved"][0]["at"] == at.timestamp()
    assert plan["phones"][0]["slots"][0]["status"] == S.WAIT
    assert "приостановлены" in plan["phones"][0]["slots"][0]["note"]
    assert restarted.runner.calls == []
    restarted._save()
    again = S.Scheduler(sc.path, runner=FakeRunner(), registry=reg, clock=clock)
    assert again.plan(s["id"])["unresolved"] == plan["unresolved"]


def test_unknown_dispatch_blocks_only_its_phone_in_this_schedule(tmp_path):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1"), Dev("p2")])
    at = S.plan_times(s, MON, "p1")[0]
    sc._slot(s["id"], MON, "p1", at).update(status=S.UNKNOWN, note="Needs review")
    sc._save()
    tomorrow = MON + timedelta(days=1)
    p2_at = S.plan_times(s, tomorrow, "p2")[0]
    clock.now = datetime.combine(tomorrow, datetime.min.time())
    assert sc.next_run(s) == p2_at.timestamp()
    clock.now = p2_at + timedelta(seconds=5)
    assert sc.tick() == 1
    assert len(run.calls) == 1 and run.calls[0][1] == ["p2"]
    assert sc.tick() == 0
    assert len(run.calls) == 1


def test_unknown_dispatch_blocks_later_slots_in_same_tick(tmp_path, monkeypatch):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")], runs=3)
    times = S.plan_times(s, MON, "p1")
    clock.now = times[-1] + timedelta(seconds=5)
    for at in times:
        sc._slot(s["id"], MON, "p1", at)["retry"] = clock.now.timestamp()
    attempts = []

    def uncertain(*a, **kw):
        attempts.append(True)
        raise RuntimeError("delivery interrupted")

    monkeypatch.setattr(run, "submit", uncertain)
    assert sc.tick() == 0
    assert attempts == [True]
    assert sc.tick() == 0
    assert attempts == [True]



def test_acknowledge_allows_only_future_slots_without_retrying_unknown(tmp_path):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")], runs=3)
    times = S.plan_times(s, MON, "p1")
    old = sc._slot(s["id"], MON, "p1", times[0])
    old.update(status=S.UNKNOWN, note="Needs review")
    sc._save()
    clock.now = times[1] + timedelta(seconds=5)
    reviewed_at = clock.now.timestamp()
    sc.acknowledge(s["id"], MON.isoformat(), "p1", int(times[0].timestamp()))
    assert run.calls == []
    assert old["status"] == S.UNKNOWN and old["reviewed_at"] == reviewed_at
    clock.now += timedelta(seconds=5)
    sc.acknowledge(s["id"], MON.isoformat(), "p1", int(times[0].timestamp()))
    assert old["reviewed_at"] == reviewed_at  # Idempotent: no new cutoff.
    assert sc.next_run(s) == times[2].timestamp()
    assert sc.tick() == 0
    clock.now = times[2] + timedelta(seconds=5)
    assert sc.tick() == 1
    assert len(run.calls) == 1
    assert old["status"] == S.UNKNOWN
    restarted = S.Scheduler(sc.path, runner=FakeRunner(), registry=reg, clock=clock)
    assert restarted.tick() == 0
    assert restarted.plan(s["id"])["phones"][0]["slots"][0]["reviewed_at"] == reviewed_at
    clock.now += timedelta(days=3)
    restarted._save()
    assert not list(restarted._unknown_slots(s["id"]))  # Reviewed history may expire.


def test_failed_acknowledge_keeps_unknown_block_and_disk(tmp_path, monkeypatch):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    at = S.plan_times(s, MON, "p1")[0]
    sc._slot(s["id"], MON, "p1", at).update(status=S.UNKNOWN, note="Needs review")
    sc._save()
    disk = sc.path.read_bytes()

    def fail():
        raise S.SaveError("disk unavailable")

    monkeypatch.setattr(sc, "_save", fail)
    with pytest.raises(S.SaveError):
        sc.acknowledge(s["id"], MON.isoformat(), "p1", int(at.timestamp()))
    assert sc.path.read_bytes() == disk
    assert sc.next_run(s) is None
    assert sc._peek(s["id"], MON, "p1", at).get("reviewed_at") is None
    assert run.calls == []


@pytest.mark.parametrize("bad", [
    {"sid": "missing"}, {"serial": "missing"}, {"at": 0},
    {"day": "20261012"}, {"day": None}, {"at": True}, {"at": 0.5}, {"at": None},
])
def test_acknowledge_requires_exact_existing_unknown(tmp_path, bad):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    at = S.plan_times(s, MON, "p1")[0]
    sc._slot(s["id"], MON, "p1", at).update(status=S.UNKNOWN, note="Needs review")
    sc._save()
    args = dict(sid=s["id"], day=MON.isoformat(), serial="p1", at=int(at.timestamp()))
    args.update(bad)
    with pytest.raises((KeyError, ValueError)):
        sc.acknowledge(**args)
    assert sc.next_run(s) is None
    assert run.calls == []


def test_acknowledge_rejects_non_unknown_slot(tmp_path):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    at = S.plan_times(s, MON, "p1")[0]
    sc._slot(s["id"], MON, "p1", at).update(status=S.STARTED, job="accepted")
    sc._save()
    with pytest.raises(ValueError):
        sc.acknowledge(s["id"], MON.isoformat(), "p1", int(at.timestamp()))
    assert sc._peek(s["id"], MON, "p1", at)["status"] == S.STARTED
    assert run.calls == []


def test_unknown_review_api_returns_current_plan_and_maps_invalid_references(tmp_path, monkeypatch):
    from fastapi import HTTPException
    from farm.api import schedule as api
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")])
    at = S.plan_times(s, MON, "p1")[0]
    sc._slot(s["id"], MON, "p1", at).update(status=S.UNKNOWN, note="Needs review")
    sc._save()
    clock.now += timedelta(days=1)
    monkeypatch.setattr(api, "scheduler", sc)
    request = {"date": MON.isoformat(), "serial": "p1", "at": int(at.timestamp())}
    result = api.review_unknown(s["id"], request)
    assert result["date"] == clock.now.date().isoformat()
    assert result["unresolved"] == []
    assert api.review_unknown(s["id"], request) == result
    assert run.calls == []
    assert any(r.path == "/api/schedules/{sid}/unknown/review" and "POST" in r.methods
               for r in api.router.routes)
    with pytest.raises(HTTPException) as missing:
        api.review_unknown(s["id"], {**request, "serial": "missing"})
    assert missing.value.status_code == 404
    with pytest.raises(HTTPException) as invalid:
        api.review_unknown(s["id"], {**request, "at": True})
    assert invalid.value.status_code == 400


def test_historical_review_retains_cutoff_until_future_slot_and_restart(tmp_path):
    sc, s, clock, reg, run = make(tmp_path, [Dev("p1")], runs=3)
    old_at = S.plan_times(s, MON, "p1")[0]
    sc._slot(s["id"], MON, "p1", old_at).update(status=S.UNKNOWN, note="Needs review")
    sc._save()
    today = MON + timedelta(days=5)
    times = S.plan_times(s, today, "p1")
    clock.now = times[1] + timedelta(seconds=5)
    cutoff = clock.now.timestamp()
    sc.acknowledge(s["id"], MON.isoformat(), "p1", int(old_at.timestamp()))
    assert sc._peek(s["id"], MON, "p1", old_at).get("reviewed_at") == cutoff
    restarted = S.Scheduler(sc.path, runner=FakeRunner(), registry=reg, clock=clock)
    restarted.acknowledge(s["id"], MON.isoformat(), "p1", int(old_at.timestamp()))
    assert restarted.next_run(s) == times[2].timestamp()
    assert restarted.tick() == 0
    clock.now += timedelta(seconds=S.CATCHUP_SPREAD_S + 1)
    assert restarted.tick() == 0
    assert restarted.runner.calls == []
    clock.now = times[2] + timedelta(seconds=5)
    assert restarted.tick() == 1
    assert len(restarted.runner.calls) == 1
    clock.now += timedelta(days=1)
    restarted._save()
    assert restarted._peek(s["id"], MON, "p1", old_at)["reviewed_at"] == cutoff
    clock.now += timedelta(days=1)
    restarted._save()
    assert restarted._peek(s["id"], MON, "p1", old_at)["status"] == S.WAIT


def test_next_run_serializes_state_iteration_with_another_schedule_tick(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    sc, s, clock, reg, run = make(tmp_path, [Dev("p1"), Dev("p2")],
                                 target={"kind": "serials", "value": ["p1"]})
    old_at = S.plan_times(s, MON, "p1")[0]
    sc._slot(s["id"], MON, "p1", old_at).update(status=S.UNKNOWN, note="Needs review")
    other = sc.create({"name": "Other", "scenario": "demo", "runs_per_day": 1,
                       "target": {"kind": "serials", "value": ["p2"]},
                       "window": {"from": "10:00", "to": "14:00"}})
    clock.now = S.plan_times(other, MON, "p2")[0] + timedelta(seconds=5)
    iterating, resume, ticking, ticked = Event(), Event(), Event(), Event()
    original = sc._unknown_slots

    def pause_iterator(sid):
        iterator = original(sid)
        if sid == s["id"] and not iterating.is_set():
            first = next(iterator)  # Hold an active iterator over _state.
            iterating.set()
            assert resume.wait(2)
            yield first
        yield from iterator

    def tick():
        ticking.set()
        try:
            return sc.tick()
        finally:
            ticked.set()

    monkeypatch.setattr(sc, "_unknown_slots", pause_iterator)
    with ThreadPoolExecutor(max_workers=2) as pool:
        reading = pool.submit(sc.next_run, s)
        try:
            assert iterating.wait(2)
            writing = pool.submit(tick)
            assert ticking.wait(2)
            ticked.wait(0.2)  # With the lock, tick waits; without it, it mutates the active iterator.
        finally:
            resume.set()
        assert reading.result(timeout=2) is None
        assert writing.result(timeout=2) == 1
    assert len(run.calls) == 1 and run.calls[0][1] == ["p2"]


def test_disabled_preview_matches_future_activation_without_replaying_past_slots(tmp_path):
    sc, s, clock, reg, run = make(tmp_path, [Dev('p1')], runs=3, enabled=False)
    first, second, _ = S.plan_times(s, MON, 'p1')
    clock.now = first + timedelta(seconds=1)
    assert sc.next_run(s) is None
    assert sc.preview_next_run(s) == second.timestamp()
    assert sc.get(s['id'])['enabled'] is False
    assert sc.tick() == 0 and not run.calls
    assert sc.next_run(sc.toggle(s['id'], True)) == second.timestamp()
    assert sc.tick() == 0 and not run.calls
