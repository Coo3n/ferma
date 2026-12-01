"""Find previously trialled repairs; reuse starts a new, unverified rollout.

Private signed evidence survives historical job/artifact retention and is rechecked,
not promoted into permission to execute or proof of acceptance by a service.
Suggestions never read devices, call a model, or expose scenario parameters.
"""
from __future__ import annotations

import copy
import math
import os
import re
import time
from types import SimpleNamespace

from . import config, repair_rollout, repair_evidence
from .block_catalog import _full_clean
from .failure_clusters import _evidence
from .failure_replay import ReplayError, Unavailable, _json, _selector
from .repair_rollout import RolloutError, _version

MAX_SCAN = 256
MAX_SUGGESTIONS = 5
RETENTION_SECONDS = 30 * 86400
_RECORD = re.compile(r'[0-9a-f]{32}\.json\Z')
_UNAVAILABLE = (RolloutError, ReplayError, Unavailable, OSError, ValueError,
                KeyError, TypeError, AttributeError, RecursionError, OverflowError)


class RepairMemory:
    def __init__(self, rollouts):
        self.rollouts = rollouts

    def _failed(self, job_id):
        job = self.rollouts._job(job_id)
        if job.status != 'failed':
            raise Unavailable('Память исправлений доступна для завершившегося сбоя.')
        return job

    def _get(self, identity):
        path = self.rollouts._path(identity)
        if path.is_symlink() or path.parent.is_symlink() or (path.exists() and not path.is_file()):
            raise Unavailable('История исправления недоступна.')
        return self.rollouts.get(identity)

    def _trial(self, c, facts, accepted, report):
        """The same clean-run/report contract for live and archived evidence."""
        finished = facts['finished_at']
        if (type(finished) not in (int, float) or not math.isfinite(finished)
                or not 0 <= time.time() - finished <= RETENTION_SECONDS
                or finished != c['trial']['finished_at']
                or facts['id'] != c['trial']['job_id']
                or facts['scenario_key'] != c['copy']['key']
                or facts['created_at'] < c['copy']['staged_at']
                or facts['execution_revision'] != c['copy']['revision']
                or not _full_clean(facts, c['copy']['bundle'], accepted)):
            raise Unavailable('Проба больше не подтверждает это исправление.')
        if (report.get('job') != facts['id'] or report.get('serial') != facts['serial']
                or report.get('status') != 'passed'
                or report.get('execution_revision') != c['copy']['revision']
                or report.get('execution_bundle_revision') != c['copy']['bundle']
                or _version(report.get('app_version')) != c['context']['version']
                or report['app_version'].get('package') != c['context']['package']):
            raise Unavailable('Сохранённый отчёт пробы не подтверждает исправление.')

    def _original(self, c, original, artifacts=True):
        if (original.status != 'failed' or original.scenario_key != c['scenario_key']
                or getattr(original._scenario, 'execution_revision', '') != c['source_revision']
                or getattr(original._scenario, 'execution_bundle_revision', '') != c['source_bundle']):
            raise Unavailable('Исходные факты исправления изменились.')
        if artifacts:
            family, evidence, context = self.rollouts._saved(original, _selector(c['selector']), c['context'])
            if (family != c['family'] or context != c['context']
                    or evidence['step_index'] != c['step_index']):
                raise Unavailable('Исходные факты исправления изменились.')
        else:
            digest = (repair_evidence.params_digest(original.params)
                      if c['context']['params_digest'].startswith('hmac-v1:')
                      else repair_rollout._digest(original.params))
            if digest != c['context']['params_digest']:
                raise Unavailable('Исходные параметры исправления изменились.')

    def _live(self, c):
        original = self._failed(c['representative'])
        self._original(c, original)
        trial = self.rollouts._job(c['trial']['job_id'])
        accepted = getattr(trial, '_scenario', None)
        if (trial.serial != original.serial or trial.params != original.params
                or getattr(accepted, 'execution_revision', '') != c['copy']['revision']
                or getattr(accepted, 'execution_bundle_revision', '') != c['copy']['bundle']):
            raise Unavailable('Проба не соответствует исходному запуску.')
        facts = trial.to_dict(with_log=True)
        report = _json(self.rollouts.root / trial.id, 'report.json')
        self._trial(c, facts, accepted, report)
        return trial, facts, report

    def _archive(self, c):
        """Never issue proof from state=clean alone, including legacy migration."""
        with repair_rollout._lock:
            self.rollouts._source(c); self.rollouts._copy(c)
            trial, facts, report = self._live(c)
            repair_evidence.save(c, facts, report,
                                 repair_evidence.artifacts(self.rollouts.root, c))
            c['evidence_schema'] = 1
            return trial

    def _verified(self, c):
        with repair_rollout._lock:
            if c['state'] not in ('staged', 'applied') or c['trial']['state'] != 'clean':
                raise Unavailable('Нет полной чистой пробы исправления.')
            self.rollouts._source(c)
            accepted = self.rollouts._copy(c)
            _selector(c['selector'])
            path = repair_evidence.path_for(c['id'])
            if 'evidence_schema' not in c and not path.exists() and not path.is_symlink():
                trial = self._archive(c)
                self.rollouts._write(c)
                return trial
            if c.get('evidence_schema') != 1:
                raise Unavailable('Версия доказательства не поддерживается.')
            proof = repair_evidence.load(c)
            facts, report = proof['trial'], proof['report']
            self._trial(c, facts, accepted, report)
            repair_evidence.check_artifacts(self.rollouts.root, c, proof['artifacts'])
            # Available live facts remain authoritative; archival fallback is only
            # for missing historical objects or whole retained artifact folders.
            original = self.rollouts.lookup(c['representative'])
            if original is not None:
                self._original(c, original, (self.rollouts.root / original.id).exists())
                if facts['serial'] != original.serial:
                    raise Unavailable('Представитель исправления изменился.')
            trial = self.rollouts.lookup(c['trial']['job_id'])
            if trial is not None:
                live_report = (_json(self.rollouts.root / trial.id, 'report.json')
                               if (self.rollouts.root / trial.id).exists() else report)
                self._trial(c, trial.to_dict(with_log=True), trial._scenario, live_report)
                digest = (repair_evidence.params_digest(trial.params)
                          if c['context']['params_digest'].startswith('hmac-v1:')
                          else repair_rollout._digest(trial.params))
                if (trial.serial != facts['serial'] or digest != c['context']['params_digest']
                        or getattr(trial._scenario, 'execution_revision', '') != c['copy']['revision']
                        or getattr(trial._scenario, 'execution_bundle_revision', '') != c['copy']['bundle']):
                    raise Unavailable('Факты пробы изменились.')
            return SimpleNamespace(id=facts['id'], finished_at=facts['finished_at'])

    def _match(self, candidate, job):
        family, _, context = self.rollouts._saved(job, _selector(candidate['selector']), candidate['context'])
        if family != candidate['family'] or context != candidate['context']:
            raise Unavailable('Исправление относится к другому сценарию, шагу, приложению, экрану или параметрам.')

    @staticmethod
    def _public(candidate, trial):
        # Deliberate allowlist: no params/digest, selectors, UI text, errors,
        # hierarchy, screenshots or remote-operation identifiers are returned.
        return {'id': candidate['id'], 'scenario_key': candidate['scenario_key'],
                'copy_scenario_key': candidate['copy']['key'], 'step_index': candidate['step_index'],
                'trial_job_id': trial.id, 'verified_at': trial.finished_at,
                'evidence': 'local_clean_trial', 'remote_outcome': 'not_checked'}

    def suggestions(self, job_id):
        job = self._failed(job_id)
        family, _ = _evidence(job, self.rollouts.root)
        directory = config.DATA_DIR / 'repair_rollouts'
        result = {'suggestions': [], 'scanned': 0, 'truncated': False, 'read_only': True}
        if directory.is_symlink():
            raise Unavailable('История исправлений недоступна.')
        try:
            iterator = os.scandir(directory)
        except FileNotFoundError:
            return result
        with iterator:
            for entry in iterator:
                # Count all directory entries so junk cannot make the scan unbounded.
                if result['scanned'] >= MAX_SCAN:
                    result['truncated'] = True
                    break
                result['scanned'] += 1
                if not _RECORD.fullmatch(entry.name) or not entry.is_file(follow_symlinks=False):
                    continue
                try:
                    c = self._get(entry.name[:-5])
                    if c.get('family') != family:
                        continue
                    trial = self._verified(c)
                    self._match(c, job)
                    result['suggestions'].append(self._public(c, trial))
                except _UNAVAILABLE:
                    # Corrupt, stale, removed or incomplete evidence is never a hit.
                    continue
        result['suggestions'].sort(key=lambda row: row['verified_at'], reverse=True)
        result['truncated'] |= len(result['suggestions']) > MAX_SUGGESTIONS
        result['suggestions'] = result['suggestions'][:MAX_SUGGESTIONS]
        return result

    def reuse(self, identity, representative, job_ids):
        """Fresh read-only probe, then ordinary candidate creation; no execution."""
        if (not isinstance(job_ids, list) or not 1 <= len(job_ids) <= repair_rollout.MAX_CASES
                or any(not isinstance(jid, str) for jid in job_ids)
                or len(set(job_ids)) != len(job_ids) or representative not in job_ids):
            raise RolloutError('Выберите от 1 до 16 разных случаев с представителем.', 400)
        with repair_rollout._lock:
            job = self._failed(representative)
            origin = self._get(identity)
            try:
                trial = self._verified(origin)
                self._match(origin, job)
            except _UNAVAILABLE:
                raise RolloutError('Сохранённое исправление больше не подтверждено для этого сбоя. Выберите цель заново.') from None
            probe = {'job_id': representative}
            self.rollouts._probe(origin, probe)
            if probe['state'] != 'compatible':
                raise RolloutError(probe['reason'])
            # A device read may take time: recheck the evidence before writing.
            try:
                self._verified(origin)
            except _UNAVAILABLE:
                raise RolloutError('Доказательства исправления изменились во время проверки.') from None
            if not 0 <= time.time() - probe['checked_at'] <= repair_rollout.FRESH_SECONDS:
                raise RolloutError('Проверка экрана устарела. Проверьте исправление ещё раз.')
            candidate = self.rollouts.create(representative, job_ids, copy.deepcopy(origin['selector']))
            row = next(r for r in candidate['cases'] if r['job_id'] == representative)
            row.update(probe)
            candidate['reused_from'] = {'rollout_id': origin['id'], 'trial_job_id': trial.id}
            return self.rollouts._write(candidate)
