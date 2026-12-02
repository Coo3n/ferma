"""An AI trial's last frame belongs to the job that still owns the phone."""
import threading
from types import SimpleNamespace

import pytest

from farm import config, execution, resume_observation, scenarios
from farm.devices import runner as R
from farm.recorder import save, steps


SAFE_XML = '<hierarchy rotation="0"><node text="Done" password="false" /></hierarchy>'
SECRET_XML = '<hierarchy rotation="0"><node text="Password" password="true" /></hierarchy>'


@pytest.fixture
def trial(tmp_path, monkeypatch):
    source = tmp_path / 'scenarios'
    source.mkdir()
    monkeypatch.setattr(config, 'SCENARIOS_DIR', source)
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path / 'artifacts')
    scenarios._cache.clear()
    save.save('demo', {'name': 'Demo', 'watch_popups': False}, {},
              steps.normalize_steps([{'kind': 'sleep', 'args': {'seconds': 0}}]), overwrite=True)
    monkeypatch.setattr(R.registry, 'get', lambda s: SimpleNamespace(rest=''))
    monkeypatch.setattr(R.registry, 'acquire', lambda *a: True)
    monkeypatch.setattr(R.control, 'clear_logcat', lambda *a: None)
    monkeypatch.setattr(R.compatibility_environment, 'capture_run_environment', lambda *a: None)
    monkeypatch.setattr(R.compatibility_environment, 'seal_run_environment', lambda *a: None)
    monkeypatch.setattr(resume_observation, 'read_hierarchy', lambda serial: SAFE_XML)

    def make():
        return R.Job('trial', 'demo', 'Demo', 'synthetic', 'Phone', {}, step_shots=True,
                     capture_final_shot_before_release=True,
                     _scenario=execution.freeze(scenarios.get('demo')))

    yield make
    scenarios._cache.clear()


def test_final_capture_finishes_before_release(trial, monkeypatch, tmp_path):
    entered = threading.Event()
    continue_capture = threading.Event()
    released = threading.Event()
    events = []

    def capture(serial, path):
        events.append('capture-start')
        entered.set()
        assert continue_capture.wait(2)
        path.write_bytes(b'jpeg')
        events.append('capture-end')

    monkeypatch.setattr(resume_observation, 'capture_failure', capture)
    monkeypatch.setattr(R.registry, 'release', lambda *a: (events.append('release'), released.set()))
    job = trial()
    worker = threading.Thread(target=R._execute, args=(job,))
    worker.start()
    try:
        assert entered.wait(2)
        assert not released.is_set()
    finally:
        continue_capture.set()
        worker.join(timeout=3)
    assert not worker.is_alive()
    assert events == ['capture-start', 'capture-end', 'release']
    assert job.status == R.PASSED
    assert job.timeline[0]['shot'] == 'step_01.jpg'
    assert (config.ARTIFACTS_DIR / job.id / 'step_01.jpg').read_bytes() == b'jpeg'


@pytest.mark.parametrize('problem', ['capture-error', 'ui-unavailable', 'secret'])
def test_failed_or_private_observation_skips_frame_and_releases(trial, monkeypatch, problem):
    calls = []
    monkeypatch.setattr(R.registry, 'release', lambda *a: calls.append('release'))
    monkeypatch.setattr(R.control, 'screenshot', lambda *a, **k: pytest.fail('post-release fallback'))

    if problem == 'capture-error':
        def capture(*a):
            calls.append('capture')
            raise TimeoutError('capture timeout')
        monkeypatch.setattr(resume_observation, 'capture_failure', capture)
    elif problem == 'ui-unavailable':
        def hierarchy(*a):
            raise TimeoutError('UI timeout')
        monkeypatch.setattr(resume_observation, 'read_hierarchy', hierarchy)
        monkeypatch.setattr(resume_observation, 'capture_failure',
                            lambda *a: pytest.fail('capture without safe UI'))
    else:
        monkeypatch.setattr(resume_observation, 'read_hierarchy', lambda *a: SECRET_XML)
        monkeypatch.setattr(resume_observation, 'capture_failure',
                            lambda *a: pytest.fail('secret screen captured'))

    job = trial()
    R._execute(job)
    assert calls[-1] == 'release'
    assert job.status == R.PASSED
    assert 'shot' not in job.timeline[0]
    assert not (config.ARTIFACTS_DIR / job.id / 'step_01.jpg').exists()
