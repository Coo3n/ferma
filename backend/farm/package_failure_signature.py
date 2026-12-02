"""Read-only evidence for a future series guard; this module never pauses jobs."""
import math
from pathlib import Path
import re

from .failure_clusters import _evidence
from .failure_replay import ReplayError


def confirmed_failure(job, artifacts_root) -> dict | None:
    """Return only a private signature and safe classification of an exact failure.

    Missing/legacy evidence is unknown. Call before releasing the accepted
    execution snapshot; the caller owns terminal deduplication and streak state.
    """
    try:
        if (job.status != 'failed' or job.operator_actions != [] or job.review_flags != []
                or not isinstance(job.serial, str) or not job.serial
                or type(job.finished_at) not in (int, float)
                or not math.isfinite(job.finished_at) or job.finished_at <= 0):
            return None
        scenario = job._scenario
        for field in ('execution_revision', 'execution_bundle_revision'):
            value = getattr(scenario, field, None)
            if not isinstance(value, str) or re.fullmatch(r'[0-9a-f]{64}', value) is None:
                return None
        signature, evidence = _evidence(job, Path(artifacts_root).resolve(),
            expected_completion=(job.serial, job.finished_at), unassisted=True)
        return {'signature': signature, 'step_index': evidence['step_index'],
                'error_kind': evidence['error_kind']}
    except (ReplayError, OSError, TypeError, ValueError, AttributeError, RuntimeError, OverflowError):
        return None
