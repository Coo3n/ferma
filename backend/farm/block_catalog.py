"""On-demand block catalogue; a historical pass never verifies changed code."""
from __future__ import annotations

from . import block_verification, execution, scenarios
from .recorder import save, steps


def _clean(job, revision):
    required = ('operator_actions', 'review_flags', 'degraded', 'start_step', 'stop_step', 'timeline', 'step_total')
    if any(k not in job for k in required):
        return False
    if (job.get('status') != 'passed' or job.get('error') or not job.get('finished_at')
            or job.get('execution_bundle_revision') != revision
            or job['operator_actions'] or job['review_flags'] or job['degraded']
            or job['start_step'] != 0 or job['stop_step'] is not None):
        return False
    timeline = job['timeline']
    if not isinstance(timeline, list) or any(t.get('status') != 'ok' or t.get('degraded') for t in timeline):
        return False
    total = job['step_total']
    return isinstance(total, int) and total >= 0 and {t.get('i') for t in timeline} == set(range(total))


def _full_clean(job, revision, sc):
    """A missing recorded line map is not proof that a zero-step run was full."""
    if not revision or not _clean(job, revision):
        return False
    if getattr(sc, 'recorded', False):
        from .devices.runner import _step_labels, verified_line_map
        labels = _step_labels(sc)
        if not labels or not verified_line_map(sc) or job['step_total'] != len(labels):
            return False
    return True


def _accounts(key, sources):
    seen, required, complete = set(), set(), True
    pending = [key]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        path = sources.get(current)
        if path is None:
            complete = False
            continue
        raw = path.read_bytes()
        required.update(scenarios.needs_accounts(raw))
        children, dynamic = execution._blocks(raw)
        complete = complete and not dynamic and scenarios.is_recorded(path)
        pending.extend(children - seen)
    return sorted(required), complete


def catalog(jobs=()):
    result, memo = [], {}
    persisted = block_verification.load()
    jobs = list(jobs)
    discovered = scenarios.discover()
    with save._lock:
        for sc in discovered:
            if not steps.RUN_RE.fullmatch(sc.key):
                continue
            item = {k: sc.to_dict()[k] for k in ('key', 'name', 'description', 'params', 'command')}
            item.update(needs_accounts=list(sc.needs_accounts), accounts_complete=False,
                        dependencies=[], bundle_revision='', verification={'state': 'unverified'}, error=sc.error)
            if not sc.error:
                try:
                    info = execution.bundle_info(sc, memo)
                    item['bundle_revision'] = info['revision']
                    item['dependencies'] = sorted(k for k in info['sources'] if k != sc.key)
                    item['needs_accounts'], item['accounts_complete'] = _accounts(sc.key, info['sources'])
                    clean = [dict(r, id=r['job_id']) for r in persisted
                             if r['scenario_key'] == sc.key and r['execution_bundle_revision'] == info['revision']]
                    clean.extend(j for j in jobs if j.get('scenario_key') == sc.key
                                 and _full_clean(j, info['revision'], sc))
                    if clean:
                        last = max(clean, key=lambda j: j['finished_at'])
                        item['verification'] = {'state': 'verified', 'job_id': last['id'],
                                                'finished_at': last['finished_at'], 'serial': last.get('serial', '')}
                except (OSError, ValueError, SyntaxError, RecursionError) as error:
                    item['error'] = str(error)
            result.append(item)
    return result
