"""Synthetic host-only Runner check; no ADB, model, HTTP, or live storage calls.

Run manually with the repository .venv/bin/python. This is a reproducible check,
not an SLA or hardware capacity measurement. The recorded sample is in the audit.
"""
import json
import os
import sys
import tempfile
import threading
import time
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'backend'))


def main():
    with tempfile.TemporaryDirectory(prefix='farm-admission-host-check-') as scratch:
        os.environ['FARM_DATA_DIR'] = scratch
        from farm.devices import runner as R
        assert (R.config.QUEUE_ACTIVE_PER_DEVICE, R.config.QUEUE_ACTIVE_TOTAL) == (1000, 10000)
        fleet, churn = R.Runner(), R.Runner()
        fleet.WORKER_IDLE = churn.WORKER_IDLE = .02
        release = threading.Event()
        condition = threading.Condition()
        started = set()
        sc = SimpleNamespace(key='host-check', name='Host check', error='', params={}, recorded=False,
                             execution_recipe={}, module=SimpleNamespace(run=lambda _: None))

        def occupied(job):
            job.status = R.RUNNING
            with condition:
                started.add(job.serial)
                condition.notify_all()
            release.wait()
            job.status = R.CANCELLED

        def wait_workers(expected):
            with condition:
                assert condition.wait_for(lambda: len(started) == expected, timeout=5), 'workers failed to start'

        def snapshot(runner):
            return (frozenset(runner.jobs), tuple(runner.order),
                    {serial: q.qsize() for serial, q in runner._queues.items()})

        def reject_all(runner, serials):
            before = snapshot(runner)
            tick = time.perf_counter()
            try:
                runner.submit('host-check', serials)
            except R.QueueCapacityError:
                elapsed = time.perf_counter() - tick
            else:
                raise AssertionError('over-capacity request accepted')
            assert snapshot(runner) == before, 'partial publication on rejected request'
            return round(elapsed * 1000, 3)

        with ExitStack() as stack:
            for obj, name, value in [
                (R.scenarios, 'get', lambda _: sc),
                (R.scenarios, 'resolve_params', lambda *_: {}),
                (R.execution, 'freeze', lambda sc: sc),
                (R.registry, 'get', lambda serial: SimpleNamespace(name=serial)),
                (R.accounts, 'snapshot_bindings', lambda serials: {s: {} for s in serials}),
                (R, 'sweep_artifacts', lambda: None),
                (R, '_execute', occupied),
                (R, '_package_done', lambda _: None),
            ]:
                stack.enter_context(patch.object(obj, name, value))
            result = {'kind': 'synthetic host Python submission/queue check; no ADB, hardware or storage benchmark'}
            try:
                phones = [f'phone-{i:02}' for i in range(40)]
                tick = time.perf_counter()
                accepted = fleet.submit('host-check', phones, repeat=200)
                submit_ms = (time.perf_counter() - tick) * 1000
                wait_workers(40)
                per_device = Counter(j.serial for j in fleet.jobs.values() if j.status in R.ACTIVE)
                assert len(accepted) == len(fleet.jobs) == 8000
                assert set(per_device.values()) == {200} and len(per_device) == 40
                assert sum(q.qsize() for q in fleet._queues.values()) == 7960
                result['empty_fleet'] = {'submitted': 8000, 'active': 8000, 'running': 40,
                                         'queued': 7960, 'submit_ms': round(submit_ms, 3)}
                for _ in range(4):
                    fleet.submit('host-check', [phones[0]], repeat=200)
                assert sum(j.serial == phones[0] and j.status in R.ACTIVE for j in fleet.jobs.values()) == 1000
                result['per_device_refusal'] = {'active_before': len(fleet.jobs), 'request_size': 2,
                                               'active_after': 8800, 'added': 0,
                                               'reject_ms': reject_all(fleet, [phones[1], phones[0]])}
                fleet.submit('host-check', phones[1:7], repeat=200)
                assert len(fleet.jobs) == 10000
                result['global_refusal'] = {'active_before': 10000, 'request_size': 2,
                                           'active_after': 10000, 'added': 0,
                                           'reject_ms': reject_all(fleet, phones[-2:])}
                queue_sizes = []
                tick = time.perf_counter()
                for cycle in range(10):
                    jobs = churn.submit('host-check', ['churn-phone'], repeat=200)
                    if cycle == 0:
                        wait_workers(41)
                    assert all(churn.cancel(job.id) for job in jobs)
                    queue_sizes.append(churn._queues['churn-phone'].qsize())
                    assert queue_sizes[-1] <= 200
                    assert sum(j.status in R.ACTIVE for j in churn.jobs.values()) == 1
                final_jobs = churn.submit('host-check', ['churn-phone'], repeat=200)
                elapsed = time.perf_counter() - tick
                assert churn._queues['churn-phone'].qsize() == 200
                assert set(churn._queues['churn-phone'].queue) == {j.id for j in final_jobs}
                assert sum(j.status in R.ACTIVE for j in churn.jobs.values()) == 201
                result['cancel_churn'] = {'cycles': 10, 'batch': 200, 'total_submitted': 2200,
                                          'qsize_after_each_cancel': queue_sizes, 'final_queued': 200,
                                          'final_active': 201, 'cancelling_worker': 1,
                                          'total_ms': round(elapsed * 1000, 3)}
            finally:
                workers = list(fleet._workers.values()) + list(churn._workers.values())
                for runner in [fleet, churn]:
                    with runner._lock:
                        for job in runner.jobs.values():
                            job.status = R.CANCELLED
                release.set()
                for worker in workers:
                    worker.join(2)
                assert not any(worker.is_alive() for worker in workers), 'worker cleanup failed'
            result['worker_threads_cleaned_up'] = len(workers)
            print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
