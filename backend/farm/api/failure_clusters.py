"""Read-only grouping of failures with proven common execution context."""
from fastapi import APIRouter, Query

from .. import config, failure_clusters
from ..devices.runner import runner

router = APIRouter(prefix='/api/failure-clusters')


@router.get('')
def list_failure_clusters(limit: int = Query(200, ge=10, le=500)):
    # list_jobs holds its own lock, and extra row makes truncation explicit.
    rows = runner.list_jobs(limit=limit + 1)
    jobs = [job for row in rows if (job := runner.get(row['id'])) is not None]
    return failure_clusters.summarize(jobs, config.ARTIFACTS_DIR, limit=limit)
