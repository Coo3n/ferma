"""Per-job platform evidence, without hardware or external transports."""
import json
from types import SimpleNamespace
import pytest
from farm import operations as ops, report
from farm.context import DeviceContext, StepFailed
from farm.devices import runner as rn


def receipt(op):
    return ops.Receipt(op.operation_id, op.account_id, op.payload_hash, op.revision, '<external>')


def context(tmp_path, monkeypatch):
    monkeypatch.setattr(ops, 'OPERATIONS_FILE', tmp_path / 'operations.sqlite3')
    job = rn.Job('abc123', 'demo', 'Demo', 'A', 'Phone', {})
    ctx = DeviceContext('A', logger=lambda _: None)
    ctx._execution_scenarios = SimpleNamespace(bundle_revision='rev')
    ctx.operation_note = job.operations.append
    return ctx, job


def execute(ctx, **overrides):
    return ctx.operation('<operation>', **({'account_id': 'private-account', 'payload': {'secret': 'private-payload'},
        'submit': lambda op: None, 'reconcile': receipt} | overrides))


def test_confirmed_cached_and_mismatched_calls_are_separate_job_evidence(tmp_path, monkeypatch):
    ctx, job = context(tmp_path, monkeypatch)
    execute(ctx)
    execute(ctx, submit=lambda _: pytest.fail('duplicate submit'))
    with pytest.raises(StepFailed):
        execute(ctx, account_id='other-account')
    assert [x['state'] for x in job.operations] == ['confirmed', 'confirmed', 'unavailable']
    assert job.operations[0]['external_id'] == '<external>'
    assert 'external_id' not in job.operations[2]
    public = json.dumps(job.to_dict(with_log=True)['operations'])
    assert 'private-account' not in public and 'private-payload' not in public
    other = rn.Job('def456', 'demo', 'Demo', 'A', 'Phone', {})
    assert other.to_dict(with_log=True)['operations'] == []


@pytest.mark.parametrize('phase', ['submit', 'reconcile'])
def test_adapter_exception_records_uncertainty_before_failure(tmp_path, monkeypatch, phase):
    ctx, job = context(tmp_path, monkeypatch)
    def fail(op):
        assert job.operations[0]['state'] == 'uncertain'
        raise TimeoutError('private-token')
    with pytest.raises(StepFailed) as caught:
        execute(ctx, **{phase: fail})
    assert 'private-token' not in str(caught.value)
    assert caught.value.failure_kind == 'operation_uncertain'
    assert job.operations == [{'operation_id': '<operation>', 'state': 'uncertain'}]


def test_receipt_survives_report_and_escapes_metadata(tmp_path, monkeypatch):
    ctx, job = context(tmp_path, monkeypatch)
    execute(ctx)
    monkeypatch.setattr(rn, '_app_version', lambda _: None)
    from farm import block_verification, device_run_evidence
    monkeypatch.setattr(block_verification, 'record_completed', lambda _: None)
    monkeypatch.setattr(device_run_evidence, 'record_completed', lambda _: None)
    rn._finish_timeline(job, tmp_path)
    saved = json.loads((tmp_path / 'report.json').read_text())
    assert saved['operations'] == job.operations
    html = report.render_html(saved, {})
    assert '&lt;external&gt;' in html and '<external>' not in html
    assert 'Подтверждено квитанцией' in html
    assert 'Результат на платформе' not in report.render_html({'status': 'passed'}, {})


@pytest.mark.parametrize('mode', ['confirmed', 'uncertain', 'later_failure'])
def test_runner_retains_evidence_when_scenario_passes_or_fails(tmp_path, monkeypatch, mode):
    confirmed = mode == 'confirmed'
    from farm import config, block_verification, device_run_evidence
    monkeypatch.setattr(ops, 'OPERATIONS_FILE', tmp_path / 'operations.sqlite3')
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path)
    monkeypatch.setattr(rn.registry, 'acquire', lambda *a: True)
    monkeypatch.setattr(rn.registry, 'release', lambda *a: None)
    monkeypatch.setattr(rn.control, 'clear_logcat', lambda *a: None)
    monkeypatch.setattr(rn.compatibility_environment, 'capture_run_environment', lambda *a: None)
    monkeypatch.setattr(rn.compatibility_environment, 'seal_run_environment', lambda *a: None)
    monkeypatch.setattr(rn, '_app_version', lambda _: None)
    monkeypatch.setattr(rn, '_collect_failure_artifacts', lambda *a: None)
    monkeypatch.setattr(rn, '_mark_failed_step', lambda *a: None)
    monkeypatch.setattr(rn, '_record_failure', lambda *a: None)
    monkeypatch.setattr(block_verification, 'record_completed', lambda _: None)
    monkeypatch.setattr(device_run_evidence, 'record_completed', lambda _: None)
    job = rn.Job('abc123', 'demo', 'Demo', 'A', 'Phone', {})
    def scenario(ctx):
        if mode == 'later_failure':
            try:
                execute(ctx, reconcile=lambda _: None)
            except StepFailed:
                pass
            ctx.fail('цель не найдена ни одним слоем')
        execute(ctx, reconcile=receipt if confirmed else lambda _: None)
    job._scenario = SimpleNamespace(path=str(tmp_path / 'demo.py'), recorded=False,
        execution_scenarios=SimpleNamespace(bundle_revision='rev'),
        module=SimpleNamespace(run=scenario))
    rn._execute(job)
    assert job.status == ('passed' if confirmed else 'failed')
    assert job.to_dict(with_log=True)['operations'][0]['state'] == ('confirmed' if confirmed else 'uncertain')
    saved = json.loads((tmp_path / 'abc123/report.json').read_text())
    assert saved['operations'] == job.operations
    if mode == 'later_failure':
        assert saved['error_info']['kind'] == 'not_found'
        assert job.to_dict()['error_info']['kind'] == 'not_found'
    elif not confirmed:
        assert saved['error_info']['kind'] == 'operation_uncertain'
        assert job.to_dict()['error_info']['title'] == 'Результат не подтверждён'


def test_failure_category_is_exception_scoped_not_previous_receipt(tmp_path, monkeypatch):
    ctx, job = context(tmp_path, monkeypatch)
    with pytest.raises(StepFailed) as caught:
        execute(ctx, reconcile=lambda _: None)
    assert caught.value.failure_kind == 'operation_uncertain'
    from farm.explain import explain
    info = explain(str(caught.value), kind=caught.value.failure_kind)
    assert info['title'] == 'Результат не подтверждён'
    assert 'сверку' in info['hint']
    with pytest.raises(StepFailed) as later:
        ctx.fail('unrelated failure')
    assert not getattr(later.value, 'failure_kind', '')
    with pytest.raises(StepFailed) as unavailable:
        execute(ctx, account_id='different')
    assert unavailable.value.failure_kind == 'operation_unavailable'
    assert 'только сверку' not in explain(str(unavailable.value), kind=unavailable.value.failure_kind)['hint']


@pytest.mark.parametrize('exception_name', ['Cancelled', 'Finished', 'StepFailed'])
def test_adapter_control_flow_preserves_original_exception(tmp_path, monkeypatch, exception_name):
    from farm import context as context_module
    ctx, job = context(tmp_path, monkeypatch)
    original = getattr(context_module, exception_name)('control flow')
    def fail(_):
        raise original
    with pytest.raises(type(original)) as caught:
        execute(ctx, submit=fail)
    assert caught.value is original
    assert not getattr(caught.value, 'failure_kind', '')
