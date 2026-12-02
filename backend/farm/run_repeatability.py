"""Read-only summaries of retained attempts in the displayed run's cohort.

A cohort shares device, exact bundle and observed environment, not parameters
or account state. Mixed outcomes are observations, never a flakiness verdict.
"""
from collections import Counter

MAX_ATTEMPTS = 20
OUTCOMES = ('clean', 'failed', 'intervened', 'cancelled', 'unknown')


def attach(rows, scenario_key, bundle_revision, snapshot):
    """Use one validated ledger snapshot; return no raw attempt or device data."""
    storage = snapshot.get('storage_status')
    retention = snapshot.get('retention') or {}
    retained = {'truncated': retention.get('truncated') is True,
                'history_reset': retention.get('history_reset') is True}
    by_id, conflicts, groups = {}, set(), {}
    if storage == 'available':
        for attempt in snapshot.get('attempts', []):
            if (attempt.get('scenario_key') != scenario_key
                    or attempt.get('execution_bundle_revision') != bundle_revision):
                continue
            job_id = attempt['job_id']
            if job_id in by_id and by_id[job_id] != attempt:
                conflicts.add(job_id)
            else:
                by_id[job_id] = attempt
        for job_id, attempt in by_id.items():
            if (job_id in conflicts or attempt.get('conflicting_delivery')
                    or not attempt.get('grouping_key') or not attempt.get('environment_key')):
                continue
            key = (attempt['serial'], attempt['grouping_key'], attempt['environment_key'])
            groups.setdefault(key, []).append(attempt)

    result = []
    for row in rows:
        summary = {'state': 'not_recorded', 'counts': None, 'total': None,
                   'first_at': None, 'last_at': None, 'mixed': None, 'limited': False,
                   'max_attempts': MAX_ATTEMPTS, 'retention': dict(retained),
                   'scope': 'same_device_bundle_observed_environment'}
        anchor_id = (row.get('evidence') or {}).get('job_id')
        anchor = by_id.get(anchor_id)
        if storage not in {'available', 'missing'}:
            summary['state'] = 'unavailable'
        elif anchor is not None and anchor['serial'] == row['serial']:
            if (anchor_id in conflicts or anchor.get('conflicting_delivery')
                    or anchor.get('outcome') == 'unknown'
                    or not anchor.get('grouping_key') or not anchor.get('environment_key')):
                summary['state'] = 'uncomparable'
            else:
                key = (anchor['serial'], anchor['grouping_key'], anchor['environment_key'])
                candidates = sorted(groups[key], key=lambda item: (item['finished_at'], item['job_id']), reverse=True)
                selected = candidates[:MAX_ATTEMPTS]
                counts = Counter(item['outcome'] if item['outcome'] in OUTCOMES else 'unknown' for item in selected)
                summary.update(state='available', counts={key: counts[key] for key in OUTCOMES},
                               total=len(selected), first_at=min(item['finished_at'] for item in selected),
                               last_at=max(item['finished_at'] for item in selected),
                               mixed=counts['clean'] > 0 and counts['failed'] > 0,
                               limited=len(candidates) > MAX_ATTEMPTS)
        result.append({**row, 'repeatability': summary})
    return result
