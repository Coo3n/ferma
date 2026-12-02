"""A failed startup/shutdown must not leave the farm's other workers active."""
import asyncio

import pytest

from farm import server
from farm import task_packages
from farm.resume import service as resume_service


@pytest.fixture
def workers(monkeypatch):
    events, active = [], set()
    faults = {"start": None, "stop": None, "recovery": False, "packages": False}
    monkeypatch.setattr(server.security, "validate_network", lambda: None)
    monkeypatch.setattr(server.tls, "browser_url", lambda: "https://localhost")
    for name, worker in (("registry", server.registry), ("network", server.net), ("scheduler", server.scheduler)):
        def start(name=name):
            events.append("start:" + name)
            active.add(name)
            if faults["start"] == name:
                raise RuntimeError("start failed: " + name)

        def stop(name=name):
            events.append("stop:" + name)
            active.discard(name)
            if faults["stop"] == name:
                raise RuntimeError("stop failed: " + name)

        monkeypatch.setattr(worker, "start", start)
        monkeypatch.setattr(worker, "stop", stop)

    def recover(_):
        events.append("recover")
        if faults["recovery"]:
            raise RuntimeError("damaged ledger")

    monkeypatch.setattr(resume_service, "recover_delivery", recover)
    def restore_packages():
        events.append('packages')
        if faults['packages']:
            raise RuntimeError('package inventory unavailable')
    monkeypatch.setattr(task_packages, 'get_service', restore_packages)
    return events, active, faults


@pytest.mark.parametrize("failed", ["registry", "network", "scheduler"])
def test_partial_start_is_cleaned_up(workers, failed):
    events, active, faults = workers
    faults["start"] = failed

    async def run():
        async with server.lifespan(server.app):
            pytest.fail("failed startup reached request serving")

    with pytest.raises(RuntimeError, match="start failed"):
        asyncio.run(run())
    assert not active
    started = [event.split(":")[1] for event in events if event.startswith("start:")]
    assert [event for event in events if event.startswith("stop:")] == ["stop:" + name for name in reversed(started)]


def test_exception_while_serving_still_stops_all_workers(workers):
    _, active, _ = workers

    async def run():
        async with server.lifespan(server.app):
            raise RuntimeError("server failed")

    with pytest.raises(RuntimeError, match="server failed"):
        asyncio.run(run())
    assert not active


def test_one_stop_failure_does_not_skip_other_workers(workers):
    events, active, faults = workers
    faults["stop"] = "scheduler"

    async def run():
        async with server.lifespan(server.app):
            assert active == {"registry", "network", "scheduler"}

    with pytest.raises(RuntimeError, match="stop failed"):
        asyncio.run(run())
    assert not active
    assert events[-3:] == ["stop:scheduler", "stop:network", "stop:registry"]


def test_damaged_resume_ledger_does_not_disable_unrelated_work(workers):
    events, active, faults = workers
    faults["recovery"] = True

    async def run():
        async with server.lifespan(server.app):
            assert active == {"registry", "network", "scheduler"}

    asyncio.run(run())
    assert events[:5] == ["packages", "start:registry", "recover", "start:network", "start:scheduler"]
    assert not active


def test_accepted_package_reservations_restore_before_any_worker_or_admission(workers):
    events, _, _ = workers
    async def run():
        async with server.lifespan(server.app):
            events.append('serve')
    asyncio.run(run())
    assert events[0] == 'packages'
    assert events.index('packages') < events.index('start:scheduler') < events.index('serve')


def test_missing_package_inventory_does_not_admit_unreserved_work(workers):
    events, active, faults = workers
    faults['packages'] = True
    async def run():
        async with server.lifespan(server.app):
            pytest.fail('cannot admit until accepted reservations are known')
    with pytest.raises(RuntimeError, match='package inventory'):
        asyncio.run(run())
    assert events == ['packages'] and not active
