"""Prepare successor drafts from never-attempted rows; never submit work."""
from __future__ import annotations

import copy
import csv
import io


def _error(message, status=409):
    from .task_packages import PackageError
    return PackageError(message, status)


def _source(service, package_id, revision):
    if not isinstance(package_id, str) or not isinstance(revision, str):
        raise _error('Нужны исходный пакет и его точная версия.', 400)
    stored = service.store.get(package_id)
    if stored is None:
        raise _error('Исходный пакет не найден.', 404)
    if stored[1] != revision:
        raise _error('Версия исходного пакета изменилась. Подготовьте остаток заново.')
    return stored


def _selection(manifest, attempts, transferred=None):
    """The durable attempt ledger is authoritative, regardless of display status."""
    from .task_packages import digest
    transferred = transferred or {}
    ids = [row['row_id'] for row in manifest['rows']]
    if len(set(ids)) != len(ids) or any(a.get('row_id') not in ids for a in attempts):
        raise _error('История исходного пакета неоднозначна. Подготовка остатка недоступна.')
    included, excluded = [], []
    for row in manifest['rows']:
        history = [a for a in attempts if a['row_id'] == row['row_id']]
        reason = None
        if history:
            statuses = {a.get('status') for a in history}
            reason = 'unknown' if 'unknown' in statuses else 'completed' if 'passed' in statuses else 'attempted'
        elif row['row_id'] in transferred:
            reason = 'transferred'
        elif row.get('attempts') or row.get('status') not in (None, 'pending', 'cancelled'):
            # Older/imported shapes must not contradict a zero-attempt claim.
            reason = 'unproven_zero_attempts'
        item = {'source_row_id': row['row_id'], 'serial': row['serial'],
                'account_id': row['account_id'], 'attempt_count': len(history)}
        if reason == 'transferred':
            item['successor_package_id'] = transferred[row['row_id']]
        if reason:
            excluded.append(dict(item, reason=reason))
        else:
            included.append(row)
    # Status updates on already-excluded attempts do not change the remainder.
    revision = digest({'attempts': [{k: a.get(k) for k in ('row_id', 'attempt', 'job_id')} for a in attempts],
                       'transferred': transferred})
    return included, excluded, revision


def _csv_scalar(value):
    """Use exactly the scalar representation emitted into the successor CSV."""
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    return str(value)


def validate_remainder(service, source, rows, scenario):
    """Called under service.lock by preview and accept; source input is untrusted.

    Parameters may be edited for the repaired schema. Receiver identities, file
    assignments and the complete ordered source row set remain exact. A source
    attempt created since preparation invalidates both preview and acceptance.
    """
    if not isinstance(source, dict):
        raise _error('Некорректная связь с исходным пакетом.', 400)
    manifest, revision, cancelled, attempts = _source(service, source.get('package_id'), source.get('manifest_revision'))
    selected, _, attempts_revision = _selection(manifest, attempts, service.store.remainder_claims(manifest['package_id']))
    ids = [r['row_id'] for r in selected]
    if (source.get('cancelled') is not cancelled or source.get('attempts_revision') != attempts_revision or source.get('row_ids') != ids
            or not ids or len(rows) != len(ids)):
        raise _error('Состав или попытки исходного пакета изменились. Подготовьте остаток заново.')
    from .task_packages import normalized, secret
    for row, original in zip(rows, selected):
        if row['serial'] != original['serial'] or row['account_id'] != original['account_id']:
            raise _error('Получатель исходной строки изменён. Подготовьте отдельную задачу для другого телефона или аккаунта.')
        expected = {f['parameter']: f for f in original.get('files', [])}
        actual = {f['parameter']: f for f in row.get('files', [])}
        if any(name not in expected or any(f.get(k) != expected[name].get(k)
               for k in ('id', 'name', 'size', 'sha256')) for name, f in actual.items()):
            raise _error('Материалы исходной строки изменены. Подготовьте отдельную задачу с другими файлами.')
        row.setdefault('errors', [])
        for name in expected.keys() - actual.keys():
            row['errors'].append({'column': 'file:'+name, 'message': 'Исходный файл не подтверждён для нового сценария.'})
        for name, value in original['params'].items():
            if name not in scenario.params or secret(name, scenario.params[name]):
                row['errors'].append({'column': 'param:'+name,
                    'message': 'Параметр исходной строки отсутствует или запрещён в новой схеме. Исправьте схему сценария.'})
                continue
            if name in expected:
                continue
            # Compare the immutable source, never the editable submitted value.
            # This guard runs at prepare, preview and acceptance, so pressing
            # Check again (or resuming a draft) cannot approve an implicit cast.
            try:
                restored = normalized(name, _csv_scalar(value), scenario.params[name])
            except ValueError:
                # Explicitly invalid cells can still be repaired by the operator
                # (for example a newly required value or a tightened range).
                continue
            if type(restored) is not type(value) or restored != value:
                row['errors'].append({'column': 'param:'+name,
                    'message': 'Новая схема меняет пустое значение или тип исходного параметра «'+name+'». '
                               'Исправьте схему сценария и подготовьте оставшиеся задания заново.'})
        if row['account_bindings'] != original['account_bindings']:
            row['errors'].append({'column': 'account_id',
                'message': 'Привязки аккаунтов исходной строки изменились. Восстановите их перед подготовкой остатка.'})
        row['account_bindings'] = copy.deepcopy(original['account_bindings'])
        # Also recheck the original identities, including at the acceptance gate.
        issues, _ = service._check_row(scenario, row)
        row['errors'].extend(e for e in issues if e not in row['errors'])
        row['source_row_id'] = original['row_id']
    return {'package_id': manifest['package_id'], 'manifest_revision': revision,
            'attempts_revision': attempts_revision, 'row_ids': ids, 'scenario': manifest['scenario'], 'cancelled': cancelled}


def prepare_remainder(service, package_id, payload):
    from .task_packages import PackageError, secret
    if not isinstance(payload, dict):
        raise _error('Нужен объект запроса.', 400)
    with service.lock:
        manifest, revision, cancelled, attempts = _source(service, package_id, payload.get('manifest_revision'))
        scenario = service._scenario(payload.get('scenario'))
        selected, excluded, attempts_revision = _selection(manifest, attempts, service.store.remainder_claims(manifest['package_id']))
        source = {'package_id': package_id, 'manifest_revision': revision,
                  'attempts_revision': attempts_revision, 'row_ids': [r['row_id'] for r in selected],
                  'scenario': manifest['scenario'], 'cancelled': cancelled}
        draft_rows = [dict(copy.deepcopy({k: r[k] for k in
                      ('serial', 'account_id', 'account_bindings', 'params', 'files')}),
                      source_row_id=r['row_id']) for r in selected]
        names = list(dict.fromkeys(name for r in selected for name in r['params']))
        file_names = {f['parameter'] for r in selected for f in r.get('files', [])}
        columns = ['serial', 'account_id'] + [('file:' if name in file_names else 'param:')+name for name in names]
        mapping = {c: c for c in columns if c in ('serial', 'account_id') or
                   (c.partition(':')[2] in scenario.params and not secret(c.partition(':')[2], scenario.params[c.partition(':')[2]]))}
        assets, preparation_errors = {}, []
        output = io.StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(columns)
        for row in selected:
            files = {f['parameter']: f for f in row.get('files', [])}
            cells = [row['serial'], row['account_id']]
            for name in names:
                attachment = files.get(name)
                if attachment:
                    filename, asset_id = attachment['name'], attachment['id']
                    if filename in assets and assets[filename] != asset_id:
                        preparation_errors.append({'column': 'file:'+name,
                            'message': 'Одинаковое имя у разных исходных файлов. Автоматический перенос недоступен.'})
                    else:
                        assets[filename] = asset_id
                    value = filename
                else:
                    value = _csv_scalar(row['params'].get(name))
                    if name in file_names:
                        preparation_errors.append({'column': 'file:'+name,
                            'message': 'Назначения файла различаются между строками. Автоматический перенос недоступен.'})
                cells.append(value)
            writer.writerow(cells)
        draft = {'scenario': scenario.key, 'csv': output.getvalue(), 'delimiter': ',',
                 'mapping': mapping, 'assets': assets, 'rows': draft_rows,
                 'remainder_source': source, 'requirements': copy.deepcopy(manifest.get('requirements'))}
        validation = {'valid': False, 'errors': preparation_errors, 'rows': []}
        if not selected:
            validation['errors'].append({'column': '', 'message': 'В исходном пакете нет строк без попыток.'})
        elif not preparation_errors:
            try:
                # Validation only: no acceptance token, cache eviction or launch.
                validation = service.preview(draft, _persist=False)
            except PackageError as exc:
                validation = {'valid': False, 'errors': [{'column': '', 'message': str(exc)}], 'rows': []}
        return {'draft': draft, 'validation': validation, 'launched': False,
                'counts': {'total': len(manifest['rows']), 'included': len(selected), 'excluded': len(excluded)},
                'included': [{'source_row_id': r['row_id'], 'serial': r['serial'], 'account_id': r['account_id'],
                              'attempt_count': 0, 'reason': 'never_attempted'} for r in selected],
                'excluded': excluded}
