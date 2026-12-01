"""Durable CSV facts remain independent of execution and operator review."""
import copy
import csv
import importlib
import io
import pytest
from test_task_packages import service, accept

OLD_COLUMNS = ['package_id', 'manifest_revision', 'row', 'line', 'serial', 'status',
               'attempts', 'clean', 'first_pass_clean', 'latest_job_id', 'measured_attempts',
               'execution_seconds', 'known_assistance_attempts', 'operator_actions']
FACT_COLUMNS = ['execution_evidence', 'review_state', 'reviewed_at', 'files_expected',
                'files_verified', 'files_failed', 'files_unknown', 'file_delivery_state']


def attachment(**changes):
    return dict({'id': 'asset', 'parameter': 'media', 'sha256': 'a' * 64, 'size': 12,
                 'remote_path': '/private/file', 'name': 'secret-name'}, **changes)


def export(row):
    module = importlib.import_module('farm.package_insights')
    raw = module.results_csv({'package_id': 'pkg', 'manifest_revision': 'rev', 'rows': [row]})
    return list(csv.DictReader(io.StringIO(raw.lstrip('\ufeff'))))[0], raw


def row_with(files=None, evidence=None, **attempt):
    return {'status': 'unknown', 'files': files if files is not None else [attachment()],
            'attempts': [dict({'status': 'unknown', 'file_delivery': evidence or []}, **attempt)]}


def counts(record):
    return tuple(int(record[key]) for key in FACT_COLUMNS[3:7])


def test_csv_appends_facts_and_keeps_delivery_separate_from_execution():
    row = row_with(evidence=[attachment(status='verified')], outcome_evidence='needs_review')
    before = copy.deepcopy(row)
    record, _ = export(row)
    assert list(record) == OLD_COLUMNS + FACT_COLUMNS
    assert counts(record) == (1, 1, 0, 0)
    assert record['file_delivery_state'] == 'verified'
    assert record['execution_evidence'] == 'needs_review'
    assert record['status'] == 'unknown' and record['clean'] == 'false'
    assert row == before


@pytest.mark.parametrize('evidence,want,state', [
    ([], (2, 0, 0, 2), 'unknown'),
    ([attachment(status='verified')], (2, 1, 0, 1), 'partial'),
    ([attachment(status='verified'), attachment(parameter='caption', status='verified')], (2, 2, 0, 0), 'verified'),
    ([attachment(status='verified'), attachment(parameter='caption', status='failed')], (2, 1, 1, 0), 'failed'),
])
def test_same_asset_in_two_parameters_counts_two_assignments(evidence, want, state):
    record, _ = export(row_with([attachment(), attachment(parameter='caption')], evidence))
    assert counts(record) == want
    assert record['file_delivery_state'] == state


@pytest.mark.parametrize('change', [
    {'id': 'other'}, {'parameter': 'other'}, {'sha256': 'b' * 64}, {'sha256': None},
    {'size': 13}, {'size': True}, {'size': '12'}, {'size': -1}, {'remote_path': '/other'},
    {'remote_path': None}, {'status': 'future'}, {'status': {'secret': 'bad'}},
])
def test_delivery_mismatch_or_malformed_fields_are_unknown(change):
    record, _ = export(row_with(evidence=[attachment(**({'status': 'verified'} | change))]))
    assert counts(record) == (1, 0, 0, 1)
    assert record['file_delivery_state'] == 'unknown'


@pytest.mark.parametrize('field,bad', [('id', None), ('parameter', ''), ('sha256', 'not-a-hash'),
                                     ('size', True), ('size', None), ('remote_path', '')])
def test_matching_invalid_metadata_never_confirms_delivery(field, bad):
    item = attachment(**{field: bad})
    record, _ = export(row_with([item], [dict(item, status='verified')]))
    assert counts(record) == (1, 0, 0, 1)


@pytest.mark.parametrize('delivery', [[attachment(status='verified'), attachment(status='failed')],
                                    [attachment(status='verified'), attachment(status='verified')],
                                    [None], {'status': 'verified'}])
def test_ambiguous_or_malformed_delivery_is_unknown(delivery):
    record, _ = export(row_with(evidence=delivery))
    assert counts(record) == (1, 0, 0, 1)


def test_duplicate_assignment_identity_is_not_counted_twice_as_verified():
    record, _ = export(row_with([attachment(), attachment()], [attachment(status='verified')]))
    assert counts(record) == (2, 0, 0, 2)


def test_no_files_is_not_required_and_malformed_assignment_is_unknown():
    record, _ = export(row_with([], []))
    assert counts(record) == (0, 0, 0, 0)
    assert record['file_delivery_state'] == 'not_required'
    record, _ = export(row_with([None], []))
    assert counts(record) == (1, 0, 0, 1)


def test_previous_attempt_and_row_projection_cannot_supply_current_facts():
    row = row_with(evidence=[attachment(status='verified')], outcome_evidence='execution_completed',
                   resolution={'kind': 'operator_confirmed_complete', 'reviewed_at': 10})
    row['outcome_evidence'] = 'execution_completed'
    row['resolution'] = row['attempts'][0]['resolution']
    row['attempts'].append({'status': 'unknown'})
    record, _ = export(row)
    assert counts(record) == (1, 0, 0, 1)
    assert record['execution_evidence'] == 'not_observed'
    assert record['review_state'] == 'not_recorded' and record['reviewed_at'] == ''
    row['attempts'].append(None)
    record, _ = export(row)
    assert counts(record) == (1, 0, 0, 1)


@pytest.mark.parametrize('status,evidence,want', [
    ('passed', 'execution_completed', 'execution_completed'),
    ('failed', 'execution_completed', 'unknown'), ('unknown', 'execution_completed', 'unknown'),
    ('failed', 'needs_review', 'needs_review'), ('running', 'not_observed', 'not_observed'),
    ('passed', 'published', 'unknown'), ('passed', {}, 'unknown'), ('passed', None, 'unknown'),
])
def test_execution_is_allowlisted_and_never_promoted_by_delivery(status, evidence, want):
    row = row_with(evidence=[attachment(status='verified')], outcome_evidence=evidence)
    row['status'] = status
    record, _ = export(row)
    assert record['execution_evidence'] == want


@pytest.mark.parametrize('reviewed_at', [0, 12.5])
def test_review_stays_operator_claim_without_changing_clean_or_exporting_evidence(reviewed_at):
    row = row_with(resolution={'kind': 'operator_confirmed_complete', 'reviewed_at': reviewed_at,
                               'evidence': '=secret-review'})
    record, raw = export(row)
    assert record['review_state'] == 'operator_confirmed_complete'
    assert float(record['reviewed_at']) == reviewed_at
    assert record['status'] == 'unknown' and record['clean'] == 'false'
    assert 'secret-review' not in raw


@pytest.mark.parametrize('resolution', [{}, [], '=secret-review',
    {'kind': 'future', 'reviewed_at': 10},
    *[{'kind': 'operator_confirmed_complete', 'reviewed_at': v}
      for v in [True, -1, float('nan'), float('inf'), '12', None, 10 ** 400]]])
def test_invalid_review_is_unknown_and_does_not_export_timestamp(resolution):
    record, _ = export(row_with(resolution=resolution))
    assert record['review_state'] == 'unknown' and record['reviewed_at'] == ''


def test_review_on_non_unknown_row_is_not_confirmed():
    row = row_with(resolution={'kind': 'operator_confirmed_complete', 'reviewed_at': 10})
    row['status'] = 'passed'
    record, _ = export(row)
    assert record['review_state'] == 'unknown' and record['reviewed_at'] == ''


def test_export_excludes_private_payload_and_guards_formulas_in_old_fields():
    row = row_with(evidence=[attachment(status='verified', error='secret-error')],
                   outcome_evidence='=secret-outcome',
                   resolution={'kind': '=secret-kind', 'reviewed_at': '=secret-time', 'evidence': 'secret-review'})
    row.update(row_id='=1', serial='\u200b=2', account_id='secret-account', params={'text': 'secret-param'})
    record, raw = export(row)
    assert record['row'] == "'=1" and record['serial'] == "'\u200b=2"
    assert record['execution_evidence'] == record['review_state'] == 'unknown'
    assert record['reviewed_at'] == '' and 'secret-' not in raw and '/private/' not in raw


@pytest.mark.parametrize('terminal_status', [None, 'failed'])
def test_staged_delivery_survives_restart_and_export_is_read_only(terminal_status, tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    upload = svc.assets.begin('media.txt'); upload.write(b'accepted'); meta = upload.finish()
    preview = svc.preview({'scenario': 'sample', 'csv': 'phone;file\nA;media.txt', 'delimiter': ';',
                           'mapping': {'phone': 'serial', 'file': 'file:text'}, 'assets': {'media.txt': meta['id']}})
    accepted = accept(svc, preview); pid = accepted['package_id']
    # Replace only device transport. Real before_scenario persists frozen identity.
    monkeypatch.setattr(svc.assets, 'stage', lambda serial, item, cancel: dict(item, status='verified'))
    job = runner.get(accepted['jobs'][0]['id'])
    svc.before_job(job); svc.before_scenario(job)
    if terminal_status:
        job.status = terminal_status; svc.job_done(job)
    from farm.devices.runner import Runner
    from farm.task_package_store import TaskPackageStore
    fresh_runner = Runner()
    recovered = module.TaskPackages(TaskPackageStore(tmp_path / 'packages.sqlite3'), fresh_runner)
    before = recovered.store.get(pid)
    detail = recovered.get(pid)
    record, _ = export(detail['rows'][0])
    assert counts(record) == (1, 1, 0, 0)
    assert record['status'] == (terminal_status or 'unknown')
    assert record['execution_evidence'] == 'needs_review'
    assert record['clean'] == 'false' and record['file_delivery_state'] == 'verified'
    assert not detail['can_start'] and not detail['can_retry']
    assert recovered.get(pid) == detail and recovered.store.get(pid) == before
    assert recovered.store.command_count(pid) == 1 and not fresh_runner.jobs


def test_recorded_operator_review_survives_restart_without_becoming_clean(tmp_path, monkeypatch):
    from test_task_package_reconciliation import interrupted
    from test_task_package_restart import reopen
    svc, _, module, pid, request = interrupted(tmp_path, monkeypatch)
    request['evidence'] = '=secret-review'
    receipt = svc.reconcile(pid, request)
    svc, runner = reopen(tmp_path, module, monkeypatch)
    before = svc.store.get(pid)
    detail = svc.get(pid)
    record, raw = export(detail['rows'][0])
    assert record['review_state'] == 'operator_confirmed_complete'
    assert float(record['reviewed_at']) == receipt['resolution']['reviewed_at']
    assert record['status'] == 'unknown' and record['clean'] == 'false'
    assert record['execution_evidence'] == 'needs_review'
    assert detail['execution_summary']['clean_rows'] == 0
    assert detail['can_start'] and not detail['can_retry']
    assert '=secret-review' not in raw
    assert svc.store.get(pid) == before and not runner.jobs


def test_retry_after_staging_failure_exports_only_latest_attempt(tmp_path, monkeypatch):
    svc, runner, _, module = service(tmp_path, monkeypatch)
    upload = svc.assets.begin('media.txt'); upload.write(b'accepted'); meta = upload.finish()
    accepted = accept(svc, svc.preview({'scenario': 'sample', 'csv': 'phone;file\nA;media.txt',
        'delimiter': ';', 'mapping': {'phone': 'serial', 'file': 'file:text'},
        'assets': {'media.txt': meta['id']}}))
    from farm import accounts
    def stage_then_binding_changes(serial, item, cancel):
        accounts._items = [{'id': 'changed', 'serial': 'A', 'platform': 'vk', 'status': 'active'}]
        return dict(item, status='verified')
    monkeypatch.setattr(svc.assets, 'stage', stage_then_binding_changes)
    job = runner.get(accepted['jobs'][0]['id'])
    svc.before_job(job)
    with pytest.raises(module.PackageError):
        svc.before_scenario(job)
    job.status = 'failed'; svc.job_done(job)
    record, _ = export(svc.get(accepted['package_id'])['rows'][0])
    assert counts(record) == (1, 1, 0, 0)
    monkeypatch.setattr(accounts, '_items', [])
    svc.command(accepted['package_id'], 'retry-failed', {
        'manifest_revision': accepted['manifest_revision'], 'command_id': 'retry'})
    from farm.devices.runner import Runner
    from farm.task_package_store import TaskPackageStore
    fresh_runner = Runner()
    recovered = module.TaskPackages(TaskPackageStore(tmp_path / 'packages.sqlite3'), fresh_runner)
    before = recovered.store.get(accepted['package_id'])
    detail = recovered.get(accepted['package_id'])
    record, _ = export(detail['rows'][0])
    assert record['attempts'] == '2' and record['status'] == 'unknown'
    assert counts(record) == (1, 0, 0, 1)
    assert record['file_delivery_state'] == 'unknown'
    assert not detail['can_retry'] and not detail['can_start']
    assert recovered.store.get(accepted['package_id']) == before and not fresh_runner.jobs
