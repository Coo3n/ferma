"""A power observation lost while waiting must not become a device timeout."""
from types import SimpleNamespace

import pytest

from farm.devices import runner as R


@pytest.mark.parametrize('when', ['before', 'waiting', 'acquired'])
def test_power_block_prevents_start_and_closes_durable_delivery(monkeypatch, when):
    reason = 'Не удалось проверить заряд и температуру'
    dev = SimpleNamespace(rest='', start_block_reason=reason if when == 'before' else '',
                          start_block_code='power_poll_failed')
    calls, releases, closed = [], [], []
    def acquire(serial, job_id):
        calls.append(job_id)
        dev.start_block_reason = reason
        return when == 'acquired'
    monkeypatch.setattr(R.registry, 'get', lambda _: dev)
    monkeypatch.setattr(R.registry, 'acquire', acquire)
    monkeypatch.setattr(R.registry, 'release', lambda *args: releases.append(args))
    monkeypatch.setattr(R.time, 'sleep', lambda _: pytest.fail('must explain the known block without waiting'))
    job = R.Job('power-guard', 's', 'Scenario', 'phone', 'Phone', {})
    job._resume_attempt = 'attempt'
    job._resume_service = SimpleNamespace(store=SimpleNamespace(fail_claimed=lambda *args: closed.append(args)))
    R._execute(job)
    assert job.status == R.FAILED
    assert job.started_at is None and job.finished_at is not None
    assert job.error == reason
    assert closed == [('attempt', 'power_poll_failed')]
    assert len(calls) == (0 if when == 'before' else 1)
    assert releases == ([('phone', job.id)] if when == 'acquired' else [])


def test_cancellation_while_waiting_takes_precedence_over_power_block(monkeypatch):
    dev = SimpleNamespace(rest='', start_block_reason='', start_block_code='power_poll_failed')
    job = R.Job('cancel-power', 's', 'Scenario', 'phone', 'Phone', {})
    def acquire(*args):
        job._cancel.set()
        dev.start_block_reason = 'Не удалось проверить заряд и температуру'
        return False
    monkeypatch.setattr(R.registry, 'get', lambda _: dev)
    monkeypatch.setattr(R.registry, 'acquire', acquire)
    R._execute(job)
    assert job.status == R.CANCELLED and job.started_at is None


def test_cancelled_job_is_not_reclassified_by_initial_power_check(monkeypatch):
    dev = SimpleNamespace(rest='', start_block_reason='Нет свежих данных', start_block_code='power_poll_failed')
    monkeypatch.setattr(R.registry, 'get', lambda _: dev)
    job = R.Job('already-cancelled', 's', 'Scenario', 'phone', 'Phone', {})
    job.status = R.CANCELLED
    job._cancel.set()
    R._execute(job)
    assert job.status == R.CANCELLED and job.started_at is None
