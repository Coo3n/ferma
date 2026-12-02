"""CSV task packages: validate everything, trial one row, explicitly run the rest or staged waves.

Verified file staging and explicit continuation from durable accepted snapshots.
"""
from __future__ import annotations
import copy
import csv
import hashlib
import io
import math
import re
import time
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace

from . import accounts, config, execution, scenarios
from .devices.runner import Job, _account_platforms, _step_labels, verified_line_map, clean_trial, runner
from .devices.registry import registry
from .task_package_store import TaskPackageStore, RemainderConflict, encoded
from .package_bundles import BundleStore
from .task_assets import AssetStore, AssetError, remote_path
from .wave_selection import capture_environment, build_plan
from .environment_requirements import EnvironmentRequirements
from .readiness_receipts import ReceiptStore
from .package_insights import capture_measurement, execution_summary
from .package_failure_signature import confirmed_failure
from .package_series import PackageSeries
from .package_series_preflight import contract_for, check_row as series_check_row


MAX_LIVE_BUNDLES = 100
MAX_PACKAGES = 1000
MAX_ROW_ATTEMPTS = 20
MAX_PACKAGE_COMMANDS = 4003  # 200 rows × 20 attempts, plus accept/start/cancel.


class PackageError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def secret(name, spec=None):
    """Same schema exclusion as run-dialog presets; publication text stays allowed."""
    spec = spec if isinstance(spec, dict) else {}
    words = ' '.join(str(v) for v in (name, spec.get('type'), spec.get('label'), spec.get('help')) if v)
    return bool(spec.get('secret') or spec.get('sensitive') or spec.get('private') or spec.get('persist') is False
                or re.search(r'password|passwd|passphrase|secret|token|credential|api.?key|private.?key|cookie|session|auth|login|account|otp|парол|секрет|токен|ключ|аккаунт|логин|авторизац|(?:^|[\s_-])(?:pin|code|key|pass)(?:$|[\s_-])', words, re.I))


def package_clean_trial(job):
    """Full execution evidence, never inferred from PASSED alone."""
    from .block_catalog import _clean
    if not clean_trial(job) or not _clean(job.to_dict(with_log=True), job._scenario.execution_bundle_revision):
        return False
    if getattr(job._scenario, 'recorded', False):
        labels = _step_labels(job._scenario)
        line_map = verified_line_map(job._scenario)
        if not labels or not line_map or job.step_total != len(labels):
            return False
    return True


def normalized(name, raw, spec):
    spec = spec if isinstance(spec, dict) else {'default': spec}
    value = raw
    if value in ('', None):
        value = copy.deepcopy(spec.get('default'))
        if value in ('', None) and spec.get('required'):
            raise ValueError('Обязательное значение не задано.')
    if value is None:
        return None
    typ = spec.get('type') or ('bool' if isinstance(spec.get('default'), bool)
                              else 'number' if isinstance(spec.get('default'), (int,float)) else 'string')
    if typ in ('bool','boolean'):
        if isinstance(value,bool): pass
        elif isinstance(value,str) and value.lower() in ('true','false','1','0'):
            value = value.lower() in ('true','1')
        else: raise ValueError('Нужно true/false или 1/0.')
    elif typ in ('number','int','integer','float'):
        try:
            if isinstance(value,bool): raise ValueError()
            # Inspect the original decimal before float conversion can round a
            # fractional integer input or silently change an imported identifier.
            number = Decimal(str(value))
            if not number.is_finite(): raise ValueError()
            integral = number == number.to_integral_value()
            if typ in ('int','integer') and not integral: raise ValueError()
            value = float(number)
            if not math.isfinite(value): raise ValueError()
        except (ValueError,TypeError,OverflowError,InvalidOperation):
            raise ValueError('Нужно конечное число; для целого типа — без дробной части.') from None
        if integral:
            # Preview/result JSON is consumed by JavaScript: beyond this range
            # even an exact Python integer cannot be reviewed without rounding.
            if abs(number) > 9007199254740991:
                raise ValueError('Целое число вне точного диапазона ±9007199254740991. Для длинного идентификатора используйте строковый параметр.')
            value = int(number)
        if spec.get('min') is not None and value < spec['min']: raise ValueError('Число меньше допустимого минимума.')
        if spec.get('max') is not None and value > spec['max']: raise ValueError('Число больше допустимого максимума.')
    elif not isinstance(value,str):
        raise ValueError('Поддерживается только текстовый скалярный параметр.')
    if spec.get('options') and value not in spec['options']:
        raise ValueError('Значение отсутствует в списке допустимых вариантов.')
    return value


class TaskPackages:
    def __init__(self, store, runner_instance, asset_store=None):
        self.store, self.runner = store, runner_instance
        self.receipts = ReceiptStore(store.path.parent / "readiness-receipts.sqlite3")
        self.assets = asset_store or AssetStore(store.path.parent / "task-assets")
        self.bundle_store = BundleStore(store.path.parent / "task-bundles")
        # One ordering lock for commands, registration, cancellation and hooks.
        self.lock = runner_instance._lock
        self.previews = {}
        self.bundles = {}
        self.series = PackageSeries(self)
        self.series.hydrate()

    def _scenario(self, key):
        if not isinstance(key,str): raise PackageError('Выберите сценарий.')
        sc = scenarios.get(key)
        if sc is None or sc.error or sc.module is None:
            raise PackageError('Сценарий отсутствует или не загружается.')
        return sc

    def _check_row(self, sc, row, *, accepted=False):
        errors, warnings = [], []
        def error(column, message): errors.append({'column':column,'message':message})
        dev = registry.get(row['serial'])
        if dev is None or not dev.online: error('serial','Телефон не подключён.')
        elif not getattr(dev,'enabled',True): error('serial','Телефон отключён в ферме.')
        elif getattr(dev,'rest',''): error('serial','Телефон отдыхает: устраните причину перед запуском.')
        bindings = row['account_bindings']
        try:
            platforms = _account_platforms(sc)
            accounts.validate_binding(row['serial'], bindings, platforms)
            for platform in platforms or sc.needs_accounts or []:
                if not any(b['platform']==platform for b in bindings):
                    error('account_id',f'Нет привязанного аккаунта {platform}.')
            if row['account_id']:
                identity = next((b for b in bindings if b['id']==row['account_id']),None)
                if identity is None:
                    error('account_id','Этот аккаунт не привязан к указанному телефону.')
                elif platforms is None or len(platforms) != 1:
                    error('account_id','Нельзя подтвердить один аккаунт для этого сценария: выбор платформы отсутствует, динамический или использует несколько платформ. Оставьте account_id пустым или задайте в сценарии одну явную платформу.')
                elif identity['platform'] != platforms[0]:
                    error('account_id',f'Сценарий использует {platforms[0]}, а выбран аккаунт другой платформы.')
                elif len([b for b in bindings if b['platform']==identity['platform']]) != 1:
                    error('account_id','Несколько аккаунтов одной платформы: выбор сессии неоднозначен.')
                else:
                    current = accounts.bound_account(row['serial'],bindings,identity['platform'])
                    if current is None or current['id'] != row['account_id']:
                        error('account_id','Сценарий выберет другой аккаунт.')
            selected = [accounts.get(b['id']) for b in bindings if platforms is None or b['platform'] in platforms or b['id']==row['account_id']]
            if any(a and a.get('status')=='login' for a in selected):
                warnings.append('Аккаунту нужен вход. Привязка не подтверждает сессию в приложении.')
        except ValueError as exc:
            error('account_id',str(exc))
        return errors, warnings

    def prepare_remainder(self, package_id, payload):
        from .package_remainder import prepare_remainder
        return prepare_remainder(self, package_id, payload)

    def preview(self, payload, *, _persist=True):
        if not isinstance(payload,dict): raise PackageError('Нужен объект запроса.')
        raw = payload.get('csv')
        if not isinstance(raw,str) or len(raw.encode('utf-8')) > 1024*1024:
            raise PackageError('CSV должен быть текстом UTF-8 размером до 1 МиБ.')
        delimiter = payload.get('delimiter',',')
        if delimiter not in (',',';','\t'): raise PackageError('Выберите запятую, точку с запятой или TAB.')
        assets = payload.get('assets', {})
        if not isinstance(assets, dict) or len(assets) > 200 or any(not isinstance(k, str) or not isinstance(v, str) for k,v in assets.items()):
            raise PackageError('Материалы задаются как имя файла → идентификатор загрузки (до 200).')
        if payload.get('asset_ids'): raise PackageError('Используйте assets: имя файла → идентификатор загрузки.')
        namespace = uuid.uuid4().hex
        verified_assets = {}
        mapping = payload.get('mapping') or {}
        if not isinstance(mapping,dict): raise PackageError('Некорректное сопоставление столбцов.')
        sc = self._scenario(payload.get('scenario'))
        # Recipe and bundle identity are read under the same recorder lock.
        from .recorder import save
        with save._lock:
            bundle_info = execution.bundle_info(sc, memo={})
            recipe = copy.deepcopy(save.load_recipe(sc.key))
        preview_sc = copy.copy(sc)
        preview_sc.execution_scenarios = SimpleNamespace(paths=bundle_info['sources'])
        try:
            reader = csv.reader(io.StringIO(raw.lstrip('\ufeff')),delimiter=delimiter,strict=True)
            headers = next(reader)
            if not headers or len(headers)>64 or any(not h or len(h)>16384 for h in headers) or len(set(headers))!=len(headers):
                raise PackageError('Заголовки должны быть непустыми, уникальными; максимум 64 столбца.')
            mapped = {h:t for h,t in mapping.items() if t}
            if any(h not in headers for h in mapped) or any(not isinstance(t,str) for t in mapped.values()):
                raise PackageError('Сопоставление содержит неизвестный столбец.')
            if len(set(mapped.values()))!=len(mapped): raise PackageError('Поле назначено нескольким столбцам.')
            assigned = set()
            for target in mapped.values():
                if target in ('serial','account_id'): continue
                kind, sep, name = target.partition(':')
                if not sep or kind not in ('param', 'file') or name not in sc.params:
                    raise PackageError('Допустимы serial, account_id, param:<имя> и file:<имя> объявленного параметра.')
                if name in assigned: raise PackageError('Параметр назначен нескольким столбцам: текст и файл нельзя совместить.')
                assigned.add(name)
                if secret(name,sc.params[name]):
                    raise PackageError('Секретные параметры и учётные данные нельзя импортировать.')
                spec = sc.params[name] if isinstance(sc.params[name],dict) else {'default':sc.params[name]}
                if kind == 'file' and (spec.get('type', 'string') not in ('string','str','text')
                        or spec.get('options') or (spec.get('type') is None and spec.get('default') is not None and not isinstance(spec['default'],str))):
                    raise PackageError('Файл можно передать только в строковый параметр без списка допустимых значений.')
            errors = [] if 'serial' in mapped.values() else [{'column':'serial','message':'Назначьте столбец с serial телефона.'}]
            rows=[]
            previous_line=reader.line_num
            for index, values in enumerate(reader):
                if index>=200: raise PackageError('В пакете не более 200 строк.')
                if any(len(v.encode())>16384 for v in values): raise PackageError('Ячейка CSV превышает 16 КиБ.')
                row = {'row_id':str(index+1),'line':previous_line+1,'serial':'','account_id':'','params':{},'account_bindings':[],'errors':[],'warnings':[],'files':[]}
                previous_line=reader.line_num
                if len(values)!=len(headers):
                    row['errors'].append({'column':'','message':'Число ячеек не совпадает с заголовками.'})
                cells = {mapped[h]:v for h,v in zip(headers,values) if h in mapped}
                row['serial']=cells.get('serial','').strip(); row['account_id']=cells.get('account_id','').strip()
                row['account_bindings']=accounts.snapshot_bindings([row['serial']])[row['serial']]
                for name,spec in sc.params.items():
                    if secret(name,spec):
                        row['errors'].append({'column':'param:'+name,'message':'Сценарий содержит секретный параметр; используйте ctx.account.'})
                        continue
                    if 'file:'+name in mapped.values():
                        filename = cells.get('file:'+name, '')
                        try:
                            if filename not in assets: raise AssetError('Файл «'+filename+'» не загружен или не выбран. Сопоставьте точное имя из CSV.')
                            asset_id = assets[filename]
                            meta = verified_assets.get(asset_id) or self.assets.get(asset_id)
                            if meta['name'] != filename: raise AssetError('Имя загруженного файла не совпадает с CSV.')
                            if asset_id not in verified_assets:
                                with self.assets.verified(meta): pass
                                verified_assets[asset_id] = meta
                            attachment = dict(meta, parameter=name, remote_path=remote_path(namespace,row['row_id'],meta))
                            row['files'].append(attachment)
                            row['params'][name] = attachment['remote_path']
                        except AssetError as exc:
                            row['errors'].append({'column':'file:'+name,'message':str(exc)})
                        continue
                    try: row['params'][name]=normalized(name,cells.get('param:'+name),spec)
                    except ValueError as exc: row['errors'].append({'column':'param:'+name,'message':str(exc)})
                issues,warnings=self._check_row(preview_sc,row)
                row['errors'].extend(issues); row['warnings'].extend(warnings)
                rows.append(row)
            if not rows: errors.append({'column':'','message':'В CSV нет строк данных.'})
        except (csv.Error,StopIteration):
            raise PackageError('CSV не читается: проверьте заголовки, кавычки и разделитель.') from None
        # Retain only mapped normalized cells; never raw CSV or unselected data.
        captured_at = time.time()
        capture_environment(rows, recipe, captured_at)
        entry={'scenario':sc.key,'source_sha':sc.sha256,'bundle_revision':bundle_info['revision'],
               'rows':rows,'headers':headers,'errors':errors,'created_at':captured_at}
        with self.lock:
            if 'remainder_source' in payload:
                from .package_remainder import validate_remainder
                entry['source_lineage'] = validate_remainder(self, payload['remainder_source'], rows, preview_sc)
            entry['preview_revision']=digest(entry)
            reference = {}
            if _persist:
                self.previews={k:v for k,v in self.previews.items() if time.time()-v['created_at']<3600}
                if len(self.previews)>=100: self.previews.pop(next(iter(self.previews)))
                pid=uuid.uuid4().hex; self.previews[pid]=entry
                reference = {'preview_id':pid,'preview_revision':entry['preview_revision']}
        return {**reference,'headers':headers,'errors':errors,
                'rows':[self._public_row(r) for r in rows], 'valid':not errors and not any(r['errors'] for r in rows)}

    @staticmethod
    def _public_row(row):
        return {k:copy.deepcopy(row[k]) for k in ('row_id','source_row_id','line','serial','account_id','errors','warnings') if k in row} | {
            'params_preview':copy.deepcopy(row['params']),
            'files':copy.deepcopy(row.get('files', [])),
            'account':next((copy.deepcopy(b) for b in row['account_bindings'] if b['id']==row['account_id']),None)}

    def _command(self, payload, scope):
        cid=payload.get('command_id')
        if not isinstance(cid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',cid): raise PackageError('Нужен уникальный command_id (до 100 символов).')
        fingerprint=digest({'scope':scope,'payload':payload})
        try: prior=self.store.command(cid,fingerprint)
        except ValueError as exc: raise PackageError(str(exc),409) from None
        return cid,fingerprint,prior

    def _preview(self, payload):
        preview_id = payload.get('preview_id')
        if not isinstance(preview_id, str):
            raise PackageError('Нужен идентификатор предпросмотра.')
        p = self.previews.get(preview_id)
        if p is None or time.time()-p['created_at']>=3600 or p['preview_revision']!=payload.get('preview_revision'):
            raise PackageError('Предпросмотр устарел. Проверьте таблицу заново.',409)
        if p['errors'] or any(r['errors'] for r in p['rows']):
            raise PackageError('Исправьте все ошибки таблицы перед пробой.')
        return p

    @staticmethod
    def _plan(p, payload):
        if 'first_wave_row_ids' in payload or 'row_ids' in payload:
            raise PackageError('Состав волны определяет сервер по предпросмотру.')
        try:
            return build_plan(p, payload.get('trial_row_id'), payload.get('rollout_mode','all'),
                              payload.get('wave_size',5), payload.get('wave_selection','csv'))
        except ValueError as exc:
            raise PackageError(str(exc)) from None

    def plan(self, payload):
        with self.lock:
            p = self._preview(payload)
            return self._plan(p, payload)

    def accept(self,payload):
        with self.lock:
            cid,fp,prior=self._command(payload,'accept')
            if prior is not None: return prior
            try:
                failure_pause = self.series.policy(payload.get('failure_pause'))
            except ValueError as exc:
                raise PackageError(str(exc)) from None
            if len(self.bundles) >= MAX_LIVE_BUNDLES:
                raise PackageError(f'Достигнут лимит {MAX_LIVE_BUNDLES} исполняемых пакетов. Завершите или отмените текущие пакеты.',409)
            if self.store.package_count() >= MAX_PACKAGES:
                raise PackageError(f'Достигнут лимит истории: {MAX_PACKAGES} пакетов. Новые пакеты заблокированы; сохранённые данные не удалены.',409)
            p = self._preview(payload)
            if p.get('source_lineage'):
                from .package_remainder import validate_remainder
                validate_remainder(self, p['source_lineage'], p['rows'], self._scenario(p['scenario']))
                if any(r['errors'] for r in p['rows']):
                    raise PackageError('Исходные привязки или материалы изменились. Подготовьте остаток заново.',409)
            requirements = EnvironmentRequirements.model_validate(payload['requirements']) if payload.get('requirements') is not None else None
            plan = self._plan(p, payload)
            if payload.get('plan_revision') is not None and payload['plan_revision'] != plan['plan_revision']:
                raise PackageError('План первой волны изменился. Проверьте состав заново.',409)
            rollout_mode, wave_size = plan['rollout_mode'], plan['wave_size']
            sc=self._scenario(p['scenario'])
            if sc.sha256!=p['source_sha'] or execution.bundle_info(sc)['revision']!=p['bundle_revision']:
                raise PackageError('Сценарий изменился. Проверьте таблицу заново.',409)
            frozen=execution.freeze(sc)
            if frozen.execution_bundle_revision!=p['bundle_revision']:
                raise PackageError('Сценарий изменился во время проверки.',409)
            rows=copy.deepcopy(p['rows'])
            verified_assets = set()
            for row in rows:
                issues,_=self._check_row(frozen,row,accepted=True)
                if issues: raise PackageError(f"Строка {row['line']}: {issues[0]['message']}",409)
                for attachment in row.get('files', []):
                    if attachment['id'] in verified_assets: continue
                    try:
                        with self.assets.verified(attachment): pass
                        verified_assets.add(attachment['id'])
                    except AssetError as exc: raise PackageError(f"Строка {row['line']}: {exc}",409) from None
                row.pop('errors',None); row.pop('warnings',None)
            trial=next((r for r in rows if r['row_id']==payload.get('trial_row_id')),None)
            if trial is None: raise PackageError('Выберите строку для пробного запуска.')
            pid=uuid.uuid4().hex
            try:
                snapshot = self.bundle_store.save(pid, frozen)
            except (OSError, ValueError):
                # No claim can exist before save completes; cleanup is best effort.
                try: self.bundle_store.remove(pid)
                except (OSError, ValueError): pass
                raise PackageError('Не удалось сохранить точную версию сценария. Пакет не принят.',503) from None
            manifest={'schema':2,'execution_snapshot':snapshot,'package_id':pid,'created_at':time.time(),'scenario':sc.key,
                      'execution_revision':frozen.execution_revision,'execution_bundle_revision':frozen.execution_bundle_revision,
                      'trial_row_id':trial['row_id'],'rows':rows,'rollout_mode':rollout_mode,'wave_size':wave_size,
                      'wave_selection':plan['wave_selection'],'wave_plan':plan,'preview_revision':p['preview_revision'],
                      'requirements':requirements.model_dump(by_alias=True, exclude_none=True) if requirements else None,
                      'requirements_revision':requirements.revision if requirements else None}
            if failure_pause:
                manifest.update(failure_pause=failure_pause, series_contract=contract_for(frozen), scenario_name=frozen.name)
            if p.get('source_lineage'):
                manifest['source_lineage'] = copy.deepcopy(p['source_lineage'])
            revision=digest(manifest)
            self.bundles[pid]=frozen
            try:
                response = self._enqueue(manifest,revision,[trial],[],cid,fp,create=True, receipt_id=payload.get('readiness_receipt_id'), mode='accept')
                if manifest.get('source_lineage'):
                    # Claims are durable before the source can release its snapshot.
                    source_id = manifest['source_lineage']['package_id']
                    self._release_if_terminal(source_id, self.store.get(source_id))
                return response
            except BaseException:
                # A post-commit exception must retain the archive and attempt history.
                # If the database cannot answer, leave the archive intact as well.
                if self.store.get(pid) is None:
                    self.bundles.pop(pid,None)
                    self.bundle_store.remove(pid)
                raise

    @staticmethod
    def _descriptor_matches(manifest):
        descriptor=manifest.get('execution_snapshot')
        return (manifest.get('schema')==2 and isinstance(descriptor,dict)
                and descriptor.get('package_id')==manifest['package_id']
                and descriptor.get('root_key')==manifest['scenario']
                and descriptor.get('execution_revision')==manifest['execution_revision']
                and descriptor.get('bundle_revision')==manifest['execution_bundle_revision'])

    def _snapshot_status(self,manifest,*,completed=False):
        """Inspect bytes without importing any scenario or touching live sources."""
        if completed: return 'completed',''
        pid=manifest['package_id']
        frozen=self.bundles.get(pid)
        if frozen is not None and Path(frozen.path).is_file(): return 'available',''
        if not manifest.get('execution_snapshot'):
            return 'unavailable','Точная версия этого пакета не сохранена. После перезапуска продолжение недоступно; создайте новый пакет.'
        if self._descriptor_matches(manifest) and self.bundle_store.available(pid,manifest['execution_snapshot']):
            return 'restorable',''
        return 'unavailable','Сохранённая версия сценария отсутствует или повреждена. Продолжение заблокировано; создайте новый пакет.'

    def _execution_snapshot(self,manifest):
        """Restore only after an explicit new command has passed its rollout gates."""
        pid=manifest['package_id']
        frozen=self.bundles.get(pid)
        if frozen is not None and Path(frozen.path).is_file(): return frozen
        if len(self.bundles)>=MAX_LIVE_BUNDLES:
            raise PackageError(f'Достигнут лимит {MAX_LIVE_BUNDLES} исполняемых пакетов. Завершите или отмените текущие пакеты.',409)
        if not self._descriptor_matches(manifest):
            raise PackageError('Точная сохранённая версия этого пакета недоступна. Создайте новый пакет.',409)
        try:
            frozen=self.bundle_store.restore(pid,manifest['execution_snapshot'])
        except (OSError, ValueError):
            raise PackageError('Не удалось восстановить сохранённую версию сценария. Продолжение заблокировано; создайте новый пакет.',409) from None
        self.bundles[pid]=frozen
        return frozen

    def _enqueue(self,manifest,revision,rows,old_attempts,cid,fp,*,create=False,wave_index=None,receipt_id=None,mode=None):
        series_enabled = bool(manifest.get('failure_pause'))
        if series_enabled:
            self.series.enabled_packages.add(manifest['package_id'])
            if (not self._descriptor_matches(manifest)
                    or not self.bundle_store.available(manifest['package_id'], manifest['execution_snapshot'])):
                raise PackageError('Сохранённая версия сценария отсутствует или повреждена. Запуск заблокирован.',409)
            frozen = self.bundles.get(manifest['package_id'])
        else:
            frozen=self._execution_snapshot(manifest)
        batch=uuid.uuid4().hex[:10]; jobs=[]; attempts=[]
        verified_assets=set()
        for row in rows:
            issues,_=(series_check_row(manifest.get('series_contract'),row) if series_enabled
                      else self._check_row(frozen,row,accepted=True))
            if issues: raise PackageError(f"Строка {row['line']}: {issues[0]['message']}",409)
            for attachment in row.get('files', []):
                if attachment['id'] in verified_assets: continue
                try:
                    with self.assets.verified(attachment): pass
                    verified_assets.add(attachment['id'])
                except AssetError as exc:
                    raise PackageError(f"Строка {row['line']}: {exc}",409) from None
            num=1+max((a['attempt'] for a in old_attempts if a['row_id']==row['row_id']),default=0)
            if num > MAX_ROW_ATTEMPTS:
                raise PackageError(f'Строка {row["line"]}: достигнут лимит {MAX_ROW_ATTEMPTS} попыток.',409)
            job=Job(id=uuid.uuid4().hex[:12],scenario_key=manifest['scenario'],
                    scenario_name=frozen.name if frozen is not None else manifest.get('scenario_name',manifest['scenario']),
                    serial=row['serial'],device_name=registry.get(row['serial']).name,params=copy.deepcopy(row['params']),
                    batch=batch,_scenario=frozen,account_bindings=copy.deepcopy(row['account_bindings']),
                    account_platforms=copy.deepcopy(manifest['series_contract']['account_platforms']) if series_enabled else _account_platforms(frozen),
                    _package_execution_revision=manifest['execution_revision'],_package_bundle_revision=manifest['execution_bundle_revision'],
                    task_package_id=manifest['package_id'],task_row_id=row['row_id'],task_attempt=num,_package_service=self)
            jobs.append(job)
            attempts.append({'row_id':row['row_id'],'attempt':num,'job_id':job.id,'batch':batch,'phase':'queued','status':'queued',
                             'error':'','scenario_entered':False,'clean_trial':False,'outcome_evidence':'not_observed','file_delivery':[],
                             'wave_index':wave_index if wave_index is not None else max((a.get('wave_index',0) for a in old_attempts if a['row_id']==row['row_id']),default=0)})
        evidence_ref = {'command_id':cid, 'receipt_id':receipt_id if isinstance(receipt_id,str) and len(receipt_id)<=100 else None}
        for attempt in attempts:
            attempt['readiness_evidence'] = evidence_ref.copy()
        response={'package_id':manifest['package_id'],'manifest_revision':revision,'batch':batch,'jobs':[j.to_dict() for j in jobs],
                  'readiness_evidence':evidence_ref}
        def claim():
            scope_rows = manifest['rows'] if create else rows
            evidence = self.receipts.resolve(receipt_id, [row['serial'] for row in scope_rows], manifest.get('requirements_revision'))
            evidence.update(command_id=cid, mode=mode, manifest_revision=revision,
                            row_ids=[row['row_id'] for row in rows], serials=sorted({row['serial'] for row in rows}))
            try:
                self.store.claim(manifest,revision,attempts,cid,fp,response,create=create,readiness_evidence=evidence)
            except RemainderConflict as exc:
                raise PackageError(str(exc),409) from None
        # Durable evidence, command and ALL attempts precede worker registration.
        self.runner.submit_rows(jobs, claim)
        return response

    def get(self,pid,*,include_readiness_history=True):
        with self.lock:
            stored=self.store.get(pid)
            if stored is None: raise PackageError('Пакет не найден.',404)
            manifest,revision,cancelled,attempts=stored
            completed=self._terminal(pid,stored)
            snapshot_state,snapshot_error=self._snapshot_status(manifest, completed=completed)
            available=snapshot_state in ('available','restorable')
            transferred = self.store.remainder_claims(pid)
            rows=[]
            for row in manifest['rows']:
                history=[a for a in attempts if a['row_id']==row['row_id']]
                last=history[-1] if history else {}
                status=last.get('status','cancelled' if cancelled else 'pending')
                # Held/cancelling are live substates, not terminal evidence. Project
                # only this exact current attempt; leave durable history untouched
                # so an interrupted run still becomes unknown after a restart.
                if status in ('queued','running','preparing','executing','held','cancelling'):
                    live=self.runner.get(last.get('job_id'))
                    if (live is not None and live.id==last.get('job_id')
                            and live.task_package_id==pid and live.task_row_id==row['row_id']
                            and live.task_attempt==last.get('attempt')):
                        live_status=live.status
                        if live_status in ('held','cancelling','parked'):
                            status=live_status
                rows.append(self._public_row(row)|{'transferred_to_package_id':transferred.get(row['row_id']), 'status':status,'error':last.get('error',''),'job_id':last.get('job_id'),
                             'retry_eligible':not cancelled and available and status=='failed' and last.get('scenario_entered') is False and len(history)<MAX_ROW_ATTEMPTS,
                             'retry_limit_reached':len(history)>=MAX_ROW_ATTEMPTS,
                             'attempts':history,'outcome_evidence':last.get('outcome_evidence','not_observed'),
                             'resolution':copy.deepcopy(last.get('resolution')),
                             'can_reconcile':not cancelled and status=='unknown' and not last.get('resolution')
                                 and not any(j.task_package_id==pid and j.task_row_id==row['row_id']
                                             and j.status in ('queued','running','held','cancelling') for j in self.runner.jobs.values())})
            trial=next(r for r in rows if r['row_id']==manifest['trial_row_id'])
            clean=bool(trial['attempts'] and trial['attempts'][-1]['clean_trial'])
            staged=manifest.get('rollout_mode')=='waves'
            wave_index=max((a.get('wave_index',0) for a in attempts),default=0)
            pending=[r['row_id'] for r in rows if r['status']=='pending' and not r['transferred_to_package_id']]
            if staged and wave_index==0:
                first_ids = manifest.get('wave_plan', {}).get('first_wave_row_ids', pending[:manifest['wave_size']])
                next_ids = [row_id for row_id in first_ids if row_id in pending]
            else:
                next_ids = pending
            started=[r for r in rows if r['attempts']]
            trial_reviewed=bool(trial['attempts'] and self._reviewed(trial['attempts'][-1]))
            wave_clean=all((r['status']=='passed' and r['attempts'][-1].get('clean_trial') is True)
                           or self._reviewed(r['attempts'][-1]) for r in started)
            can_start=available and not cancelled and (clean or trial_reviewed) and bool(pending) and (not staged or wave_clean)
            blocked=''
            if staged and pending and not cancelled and available and not wave_clean:
                blocked=('Дождитесь завершения всех строк текущей волны.' if all(r['status'] in ('passed','queued','running') and (r['status']!='passed' or r['attempts'][-1].get('clean_trial')) for r in started)
                         else 'Продолжение остановлено: не все строки завершились без ошибок и вмешательства. Проверьте результаты; повтор доступен только для ошибок до начала сценария.')
            if transferred and not pending:
                can_start = False
                blocked = 'Оставшиеся строки переданы в новый пакет. Продолжайте работу в нём.'
            moved = [r for r in rows if r['transferred_to_package_id'] and not r['attempts']]
            transfer_summary = {'version': 1, 'total_rows': len(moved),
                                'pending_rows': sum(r['status']=='pending' for r in moved),
                                'attention_rows': sum(r['status']=='cancelled' for r in moved),
                                'successor_package_ids': sorted({r['transferred_to_package_id'] for r in moved})}
            return {'package_id':pid,'manifest_revision':revision,'scenario':manifest['scenario'],'created_at':manifest['created_at'],
                    'failure_pause':copy.deepcopy(manifest.get('failure_pause')),
                    'series':self.series.projection(manifest,attempts,cancelled,available,snapshot_error),
                    'source_lineage':copy.deepcopy(manifest.get('source_lineage')),
                    'trial_row_id':manifest['trial_row_id'],'trial_status':trial['status'],'trial_review_required':trial['status']=='passed' and not clean,'snapshot_available':available,
                    'snapshot_state':snapshot_state,'snapshot_error':snapshot_error,
                    'cancelled':cancelled,'can_start':can_start,
                    'continuation_basis':'operator_review' if any(r.get('resolution') for r in rows) else 'clean_execution',
                    'rollout_mode':manifest.get('rollout_mode','all'),'wave_size':manifest.get('wave_size',5),
                    'wave_selection':manifest.get('wave_selection','csv'),'wave_plan':copy.deepcopy(manifest.get('wave_plan')),
                    'next_wave_index':wave_index+1 if pending else None,'next_wave_count':len(next_ids),
                    'next_wave_row_ids':next_ids,'wave_block_reason':blocked,
                    'can_retry':any(r['retry_eligible'] for r in rows),'rows':rows,'total':len(rows),
                    'execution_summary':execution_summary(rows), 'transfer_summary':transfer_summary,
                    'requirements':copy.deepcopy(manifest.get('requirements')), 'requirements_revision':manifest.get('requirements_revision'),
                    'readiness_history':self.store.readiness_history(pid) if include_readiness_history else []}

    def list(self):
        with self.lock:
            return [{k:v for k,v in self.get(pid,include_readiness_history=False).items() if k not in ('rows', 'readiness_history')} for pid in self.store.ids()]

    def series_continue(self, pid, payload):
        return self.series.continue_(pid, payload)

    def series_command(self, pid, command_id):
        response = self.store.series.receipt(pid, command_id)
        return {'status':'accepted','response':response} if response is not None else {'status':'not_found'}

    @staticmethod
    def _reviewed(attempt):
        resolution = attempt.get('resolution')
        return (attempt.get('status') == 'unknown' and isinstance(resolution, dict)
                and resolution.get('kind') == 'operator_confirmed_complete')

    def reconcile(self, pid, payload):
        """Human observation permits only untouched rows; never replay this attempt."""
        with self.lock:
            cid, fp, prior = self._command(payload, pid + '/reconcile')
            if prior is not None: return prior
            stored = self.store.get(pid)
            # A second service may have committed between the first receipt read
            # and this snapshot. Its immutable receipt wins over stale prechecks.
            _, _, prior = self._command(payload, pid + '/reconcile')
            if prior is not None: return prior
            if stored is None: raise PackageError('Пакет не найден.', 404)
            manifest, revision, cancelled, attempts = stored
            if payload.get('manifest_revision') != revision or cancelled:
                raise PackageError('Пакет изменён или отменён. Обновите результаты.', 409)
            evidence = payload.get('evidence')
            if payload.get('confirmed_complete') is not True or not isinstance(evidence, str) or not 10 <= len(evidence.strip()) <= 2000:
                raise PackageError('Подтвердите результат и опишите, что именно проверили (10–2000 символов).')
            if self.store.command_count(pid) >= MAX_PACKAGE_COMMANDS - 1:
                raise PackageError('Достигнут лимит команд пакета.', 409)
            history = [a for a in attempts if a['row_id'] == payload.get('row_id')]
            last = history[-1] if history else {}
            if (last.get('job_id') != payload.get('job_id') or last.get('status') != 'unknown'
                    or last.get('resolution')):
                raise PackageError('Эта попытка уже изменена или не требует проверки. Обновите результаты.', 409)
            if any(j.task_package_id == pid and j.task_row_id == payload.get('row_id')
                   and j.status in ('queued', 'running', 'held', 'cancelling') for j in self.runner.jobs.values()):
                raise PackageError('Строка ещё выполняется. Дождитесь остановки.', 409)
            resolution = {'kind':'operator_confirmed_complete', 'evidence':evidence.strip(),
                          'reviewed_at':time.time(), 'command_id':cid}
            response = {'package_id':pid, 'manifest_revision':revision, 'row_id':last['row_id'],
                        'job_id':last['job_id'], 'resolution':resolution, 'jobs':[]}
            try:
                response = self.store.reconcile(pid, revision, last['row_id'], last['job_id'], resolution, cid, fp, response)
            except ValueError as exc:
                raise PackageError(str(exc), 409) from None
            self._release_if_terminal(pid, self.store.get(pid))
            return response

    def command(self,pid,mode,payload):
        with self.lock:
            cid,fp,prior=self._command(payload,pid+'/'+mode)
            if prior is not None: return prior
            detail=self.get(pid,include_readiness_history=False)
            if payload.get('manifest_revision')!=detail['manifest_revision']: raise PackageError('Версия пакета не совпадает.',409)
            command_limit=MAX_PACKAGE_COMMANDS if mode=='cancel' else MAX_PACKAGE_COMMANDS-1
            if self.store.command_count(pid)>=command_limit:
                raise PackageError('Достигнут лимит команд пакета. Новые запуски заблокированы; последняя команда зарезервирована для отмены.',409)
            manifest,revision,cancelled,attempts=self.store.get(pid)
            if mode=='cancel':
                if payload.get('row_ids') is not None: raise PackageError('Отмена применяется ко всему пакету.')
                response={'package_id':pid,'manifest_revision':revision,'batch':'','jobs':[]}
                self.store.claim(manifest,revision,[],cid,fp,response,cancel=True)
                for a in attempts:
                    self.runner.cancel(a['job_id'])
                self._release_if_terminal(pid,self.store.get(pid))
                return response
            if cancelled: raise PackageError('Пакет отменён.',409)
            if not detail['snapshot_available']:
                raise PackageError(detail['snapshot_error'] or 'Принятый снимок недоступен.',409)
            wave_index=None
            if mode=='start':
                if not detail['can_start']: raise PackageError(detail['wave_block_reason'] or 'Оставшиеся строки доступны только после чистой успешной пробы.',409)
                if payload.get('row_ids') is not None: raise PackageError('Строки следующего запуска определяет принятый пакет.')
                if manifest.get('rollout_mode')=='waves':
                    wave_index=payload.get('wave_index')
                    if type(wave_index) is not int or wave_index!=detail['next_wave_index']:
                        raise PackageError('Этап пакета изменился. Обновите результаты перед следующей волной.',409)
                ids=detail['next_wave_row_ids']
            elif mode=='retry-failed':
                eligible={r['row_id'] for r in detail['rows'] if r['retry_eligible']}
                ids=payload.get('row_ids',sorted(eligible))
                if not isinstance(ids,list) or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids) or not set(ids)<=eligible:
                    raise PackageError('Повтор разрешён только для ошибок до входа в сценарий.',409)
            else: raise PackageError('Неизвестная команда.')
            if not ids: raise PackageError('Нет подходящих строк.',409)
            rows=[r for r in manifest['rows'] if r['row_id'] in ids]
            return self._enqueue(manifest,revision,rows,attempts,cid,fp,wave_index=wave_index, receipt_id=payload.get('readiness_receipt_id'), mode=mode)

    def _terminal(self,pid,stored):
        """Read-only terminal check; interrupted outcomes remain unresolved."""
        manifest,_,cancelled,attempts=stored
        latest={a['row_id']:a for a in attempts}
        transferred = self.store.remainder_claims(pid)
        for row in manifest['rows']:
            last=latest.get(row['row_id'])
            if last is None:
                if not cancelled and row['row_id'] not in transferred: return False
                continue
            if last['status'] not in ('passed','failed','cancelled') and not self._reviewed(last): return False
            if (not cancelled and last['status']=='failed' and not last['scenario_entered']
                    and last['attempt']<MAX_ROW_ATTEMPTS): return False
        jobs=[j for j in self.runner.jobs.values() if j.task_package_id==pid]
        if any(j.status in ('queued','running','held','cancelling','parked') for j in jobs): return False
        return True

    def _release_if_terminal(self,pid,stored):
        """Release executable bytes only when no active/pending/retryable work remains."""
        if not self._terminal(pid,stored): return False
        manifest=stored[0]
        self.bundles.pop(pid,None)
        for job in self.runner.jobs.values():
            if job.task_package_id!=pid: continue
            job._package_execution_revision=manifest['execution_revision']
            job._package_bundle_revision=manifest['execution_bundle_revision']
            job._scenario=None
        try:
            self.bundle_store.remove(pid)
        except (OSError, ValueError):
            # Cleanup must not change a durable result or command receipt.
            pass
        return True

    def before_job(self,job):
        with self.lock:
            return self.series.before_job(job)

    def cancel_unstarted(self,job):
        with self.lock:
            stored = self.store.get(job.task_package_id)
            if stored and stored[0].get('failure_pause'):
                self.store.series.finish_attempt(job.id, lambda item: item.update(
                    status='cancelled',phase='terminal',error='',clean_trial=False,outcome_evidence='not_observed'))

    def before_scenario(self,job):
        with self.lock:
            if job._cancel.is_set(): raise PackageError('Строка отменена до сценария.',409)
            stored=self.store.get(job.task_package_id)
            if stored is None or stored[2]: raise PackageError('Пакет отменён.',409)
            row=next(r for r in stored[0]['rows'] if r['row_id']==job.task_row_id)
            issues,_=self._check_row(job._scenario,row,accepted=True)
            if issues: raise PackageError(issues[0]['message'],409)
            def staging(item):
                if item['phase']!='preparing': raise PackageError('Нет подтверждённой подготовки строки.',409)
                item.update(phase='staging')
            self.store.update_attempt(job.id,staging)
        # Device I/O must not hold the runner lock: cancellation stays responsive.
        for attachment in row.get('files', []):
            try:
                evidence = self.assets.stage(job.serial, attachment, job._cancel)
            except AssetError as exc:
                evidence = dict(attachment, status='failed', reused=False, media_scan='not_requested', error=str(exc))
                with self.lock:
                    self.store.update_attempt(job.id, lambda item: item['file_delivery'].append(evidence))
                raise PackageError(str(exc),409) from None
            with self.lock:
                self.store.update_attempt(job.id, lambda item: item['file_delivery'].append(evidence))
        with self.lock:
            stored=self.store.get(job.task_package_id)
            if job._cancel.is_set() or stored is None or stored[2]: raise PackageError('Строка отменена до сценария.',409)
            issues,_=self._check_row(job._scenario,row,accepted=True)
            if issues: raise PackageError(issues[0]['message'],409)
            def executing(item):
                if item['phase']!='staging': raise PackageError('Нет подтверждённой подготовки строки.',409)
                item.update(phase='executing',scenario_entered=True)
            self.store.update_attempt(job.id,executing)

    def job_done(self,job):
        with self.lock:
            if job.status not in ('passed','failed','cancelled','unknown'): return
            def finish(item):
                if item['status'] in ('passed','failed','cancelled','unknown'): return
                evidence='execution_completed' if job.status=='passed' else ('needs_review' if item['scenario_entered'] else 'not_observed')
                # Arbitrary exception messages can contain imported params or credentials.
                error=('Ошибка после начала сценария: проверьте результат перед любым повтором.' if item['scenario_entered']
                       else 'Ошибка до начала сценария. Проверьте телефон и привязку аккаунта.') if job.status=='failed' else ''
                if not item['scenario_entered'] and any(e.get('status')=='failed' for e in item.get('file_delivery', [])):
                    error=next(e['error'] for e in item['file_delivery'] if e.get('status')=='failed')
                item.update(status=job.status,phase='terminal',error=error,clean_trial=package_clean_trial(job),outcome_evidence=evidence,
                            measurement=capture_measurement(job))
            try:
                stored = self.store.get(job.task_package_id)
            except Exception:
                if job.task_package_id in self.series.enabled_packages:
                    self.series.block(job)
                raise
            if stored and stored[0].get('failure_pause'):
                try:
                    proof = confirmed_failure(job, config.ARTIFACTS_DIR)
                    result = self.store.series.finish_attempt(job.id,finish,proof)
                    self.series.project_parked(result['parked_job_ids'])
                except Exception:
                    self.series.block(job)
                    raise
            else:
                self.store.update_attempt(job.id,finish)
            self._release_if_terminal(job.task_package_id,self.store.get(job.task_package_id))


_service=None

def get_service():
    global _service
    if _service is None:
        with runner._lock:
            if _service is None:
                _service=TaskPackages(TaskPackageStore(config.DATA_DIR/'task-packages.sqlite3'),runner)
    return _service
