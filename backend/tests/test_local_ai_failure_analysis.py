"""Local-only model review of ordinary saved run failures."""
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from farm import config
from farm.api import jobs as api
from farm.localmodel.ollama import V1_URL
from farm.vlm import analyze, settings


@pytest.fixture
def run(monkeypatch, tmp_path):
    root = tmp_path / 'artifacts'
    directory = root / 'abcdef123456'
    directory.mkdir(parents=True)
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', root)
    scenario = SimpleNamespace(execution_recipe={'steps': [{'kind': 'wait', 'args': {}}],
                                                 'code_sha256': 'code'},
                               execution_revision='v1', execution_bundle_revision='bundle', sha256='code')
    job = SimpleNamespace(id='abcdef123456', status='failed', failure_kind='not_found',
                          timeline=[{'i': 0, 'label': 'Continue', 'status': 'failed'}],
                          error='цель не найдена', _scenario=scenario)
    report = {'job': job.id, 'execution_revision': 'v1',
              'execution_bundle_revision': 'bundle', 'steps': job.timeline}
    (directory / 'report.json').write_text(json.dumps(report), encoding='utf-8')
    monkeypatch.setattr(api.runner, 'get', lambda key: job if key == job.id else None)
    monkeypatch.setattr(settings, 'get', lambda: settings.Settings(enabled=True, url=V1_URL,
                                                                  model='local:vision', vision='yes'))
    return job, directory


def test_local_review_uses_accepted_snapshot_and_never_sends_images(run, monkeypatch):
    job, _ = run
    monkeypatch.setattr(settings, 'get', lambda: settings.Settings(enabled=True, url=V1_URL,
                                                                  model='local:text', vision='no'))
    observed = {}
    def fake(steps, report, shots, error, **kwargs):
        observed.update(steps=steps, shots=shots, cfg=kwargs['cfg'])
        return {'observations': [{'text': 'Возможная причина', 'basis': 'probable'}],
                'suggestions': [{'title': 'Проверить шаг', 'why': 'Возможен сдвиг', 'fix': {'op': 'replace'}}]}
    monkeypatch.setattr(analyze, 'run', fake)
    result = api.local_ai_failure_analysis(job.id)
    assert observed['steps'] is job._scenario.execution_recipe['steps']
    assert observed['shots'] == {} and observed['cfg'].url == V1_URL
    assert result['suggestions'][0]['fix'] is None


@pytest.mark.parametrize('change', ['external', 'key', 'private', 'secret', 'stale'])
def test_unsafe_run_never_reaches_model(run, monkeypatch, change):
    job, directory = run
    monkeypatch.setattr(analyze, 'run', lambda *a, **k: pytest.fail('model must not be called'))
    if change == 'external':
        monkeypatch.setattr(settings, 'get', lambda: settings.Settings(enabled=True,
                                                                      url='https://example.com/v1',
                                                                      model='remote', vision='yes'))
    elif change == 'key':
        monkeypatch.setattr(settings, 'get', lambda: settings.Settings(enabled=True, url=V1_URL,
                                                                      model='local:vision', vision='yes',
                                                                      key='cloud-secret'))
    elif change == 'private':
        job.timeline[0]['private_screen'] = True
    elif change == 'secret':
        job._scenario.execution_recipe['steps'][0]['note'] = 'ввести пароль'
    else:
        report = json.loads((directory / 'report.json').read_text())
        report['execution_revision'] = 'other'
        (directory / 'report.json').write_text(json.dumps(report))
    with pytest.raises(HTTPException) as error:
        api.local_ai_failure_analysis(job.id)
    assert error.value.status_code == 409
