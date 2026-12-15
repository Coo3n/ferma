"""Synthetic lease hand-off. No device or scenario is touched."""
import threading

import pytest

from farm.devices import runner as R
from farm.devices.registry import Device, Registry


def fleet():
    reg = Registry()
    reg._devices = {s: Device(s, state='device') for s in ('A', 'B')}
    return reg


def test_release_in_subscription_gap_never_sleeps(monkeypatch):
    reg = fleet()
    assert reg.acquire('A', 'first')
    assert not reg.acquire('A', 'next')
    reg.release('A', 'first')
    wake = threading.Event()
    monkeypatch.setattr(wake, 'wait', lambda *_: pytest.fail('missed release'))
    reg.wait_for_release('A', wake, threading.Event(), 1)
    assert not reg._release_waiters
    assert reg.acquire('A', 'next')


def test_timeout_unregisters_and_does_not_transfer_lease():
    reg = fleet()
    assert reg.acquire('A', 'owner')
    wake = threading.Event()
    reg.wait_for_release('A', wake, threading.Event(), 0)
    assert not reg._release_waiters
    assert not reg.acquire('A', 'next')
    reg.release('A', 'owner')
    assert not wake.is_set()


@pytest.mark.parametrize('action', ['release', 'manual', 'cancel', 'disable', 'power'])
def test_worker_wakes_and_rechecks_admission(monkeypatch, action):
    reg = fleet()
    monkeypatch.setattr(R, 'registry', reg)
    runner = R.Runner()
    job = R.Job('next', 'demo', 'Demo', 'A', 'A', {})
    runner.jobs[job.id] = job
    waiting = threading.Event()
    signals = []
    acquired = []
    old_wait = reg.wait_for_release
    old_acquire = reg.acquire

    def observe(serial, wake, cancel, delay):
        wait = wake.wait

        def listen(timeout):
            waiting.set()
            signals.append(wait(timeout))

        wake.wait = listen
        old_wait(serial, wake, cancel, delay)

    def acquire(serial, job_id):
        if not old_acquire(serial, job_id):
            return False
        acquired.append(job_id)
        # Stop exactly at the lease boundary, before any device operations.
        job._cancel.set()
        return True

    monkeypatch.setattr(reg, 'wait_for_release', observe)
    monkeypatch.setattr(reg, 'acquire', acquire)
    worker = threading.Thread(target=R._execute, args=(job,), daemon=True)

    def begin():
        worker.start()
        assert waiting.wait(2)
        reg.release('B')
        reg.release('A', 'wrong-owner')
        assert not job._device_wake.is_set()

    if action == 'manual':
        with reg.idle_action('A'):
            begin()
    else:
        assert old_acquire('A', 'first')
        begin()
        if action == 'cancel':
            assert runner.cancel(job.id)
        elif action == 'disable':
            reg.set_enabled('A', False)
        else:
            if action == 'power':
                reg.get('A').rest = 'battery'
            reg.release('A', 'first')
    worker.join(2)
    assert not worker.is_alive()
    assert signals == [True]  # The notification, not the polling fallback.
    assert acquired == (['next'] if action in ('release', 'manual') else [])
    assert job.status == (R.FAILED if action in ('power', 'disable') else R.CANCELLED)
    assert job.started_at is None and job._device_wake is None
    assert reg.get('A').busy_job == ('first' if action in ('cancel', 'disable') else None)
    assert not reg._release_waiters
