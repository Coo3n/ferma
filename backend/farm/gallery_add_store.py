"""Durable gallery commands for the app's single server process.

Prepare the complete snapshot and receipt before publishing any scenario. Hard
links publish without overwriting and prove ownership on recovery; identical
bytes in an unrelated file are not evidence of this command having completed.
The staging directory is on the scenario filesystem. Filesystems without hard
links fail explicitly; there is no unsafe copy/overwrite fallback.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading

from . import config, scenarios
from .recorder import save as saver

lock = threading.RLock()
COMMAND_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def _write(path, data):
    temporary = path.with_suffix('.tmp')
    with temporary.open('wb') as output:
        output.write(data)
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, path)


def _receipt(path, value):
    _write(path, json.dumps(value, ensure_ascii=False).encode('utf-8'))


def _read_receipt(path):
    try:
        value = json.loads(path.read_text('utf-8'))
        if (not isinstance(value, dict) or not isinstance(value.get('key'), str)
                or not isinstance(value.get('target'), str)
                or not re.fullmatch(r'[a-z][a-z0-9_]*', value['target'])
                or not isinstance(value.get('done'), bool)
                or not isinstance(value.get('files'), dict)
                or set(value['files']) not in ({'code'}, {'code', 'recipe'})
                or any(not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest)
                       for digest in value['files'].values())):
            raise ValueError('invalid receipt')
        return value
    except (ValueError, TypeError) as exc:
        raise saver.SaveIOError('Не удалось прочитать результат добавления.', rolled_back=False) from exc


def reserved_targets():
    reserved = set()
    for path in (config.SCENARIOS_DIR / '.gallery-add').glob('*/receipt.json'):
        previous = _read_receipt(path)
        if not previous['done']:
            reserved.add(previous['target'])
    return reserved


def _check_publication(source, target, digest):
    if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
        raise saver.Conflict('Копия изменилась во время добавления. Проверьте её в «Моих».')
    if target.is_symlink() or (target.exists() and not os.path.samefile(source, target)):
        raise saver.Conflict('Имя копии занято другим файлом. Проверьте сценарий в «Моих».')


def _publish(source, target, digest):
    _check_publication(source, target, digest)
    try:
        os.link(source, target)
    except FileExistsError:
        _check_publication(source, target, digest)


def add(key, command_id, prepare):
    if not isinstance(command_id, str) or not COMMAND_RE.fullmatch(command_id):
        raise saver.SaveError('Некорректный идентификатор команды добавления.')
    root = config.SCENARIOS_DIR / '.gallery-add'
    directory = root / command_id
    receipt_path = directory / 'receipt.json'
    # The same lock order is used by gallery.add's legacy path. saver._lock
    # also excludes editor saves/deletes while choosing and publishing a name.
    with lock, saver._lock:
        try:
            if receipt_path.exists():
                receipt = _read_receipt(receipt_path)
                if receipt['key'] != key:
                    raise saver.Conflict('Этот идентификатор команды уже использован для другого сюжета.')
                if receipt['done']:
                    return receipt['target']
            else:
                files = prepare()
                directory.mkdir(parents=True, exist_ok=True)
                # A prepared command reserves its name even before publication.
                reserved = reserved_targets()
                target, number = key, 1
                while (target in reserved or (config.SCENARIOS_DIR / f'{target}.py').exists()
                       or (config.SCENARIOS_DIR / f'{target}_assets').exists()):
                    number += 1
                    target = f'{key}_{number}'
                if 'recipe' in files:
                    saver.target_path(target)  # preserve recorder key constraints
                digests = {}
                for name, data in files.items():
                    _write(directory / name, data)
                    digests[name] = hashlib.sha256(data).hexdigest()
                receipt = {'key': key, 'target': target, 'done': False, 'files': digests}
                _receipt(receipt_path, receipt)
            target = receipt['target']
            plan = []
            if 'recipe' in receipt['files']:
                assets = config.SCENARIOS_DIR / f'{target}_assets'
                if assets.is_symlink():
                    raise saver.Conflict('Папка копии изменилась. Проверьте сценарий в «Моих».')
                plan.append(('recipe', assets / saver.RECIPE))
            plan.append(('code', config.SCENARIOS_DIR / f'{target}.py'))
            # Check every companion first: do not attach our recipe to a code
            # file claimed by a different writer during an interrupted command.
            for name, destination in plan:
                _check_publication(directory / name, destination, receipt['files'][name])
            for name, destination in plan:
                destination.parent.mkdir(exist_ok=True)
                _publish(directory / name, destination, receipt['files'][name])
            scenarios.invalidate(target)
            receipt['done'] = True
            _receipt(receipt_path, receipt)
            return target
        except OSError as exc:
            # Keep the prepared receipt and snapshot: retry resumes the same
            # publication, including a failed final receipt write after commit.
            raise saver.SaveIOError('Не удалось завершить запись копии. Повторите добавление.',
                                    rolled_back=False) from exc
