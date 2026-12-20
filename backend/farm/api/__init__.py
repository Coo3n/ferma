"""REST-слой фермы, собранный из роутеров по зонам ответственности."""
from fastapi import APIRouter

from . import lab_watch, lab_snapshots, rehearsal, backup, schedule, device_capabilities, task_packages, task_assets, failure_clusters, compatibility_matrix
from . import vlm as vlm_api
from . import device_diagnostics
from . import root_lab
from . import service_outcomes
from . import fleet_diagnostics
from . import scenario_comparison, queue_forecast, show_once, repair_rollout, diagnostic_followups
from . import (accounts, apks, budget, bulk, detours, deviations, devices, files, gallery, jobs, network, recorder,
               notifications, phrases, scenarios, screen, system)

router = APIRouter()
router.include_router(system.router)
router.include_router(accounts.router)
router.include_router(budget.router)
router.include_router(bulk.router)
router.include_router(apks.router)
router.include_router(devices.router)
router.include_router(lab_watch.router)
router.include_router(lab_snapshots.router)
router.include_router(root_lab.router)
router.include_router(rehearsal.router)
router.include_router(device_capabilities.router)
router.include_router(device_diagnostics.router)
router.include_router(service_outcomes.router)
router.include_router(fleet_diagnostics.router)
router.include_router(diagnostic_followups.router)
router.include_router(devices.tags_router)
router.include_router(network.router)
router.include_router(screen.router)
router.include_router(files.router)
router.include_router(screen.recordings_router)
router.include_router(scenarios.router)
router.include_router(jobs.router)
router.include_router(task_packages.router)
router.include_router(task_assets.router)
router.include_router(scenario_comparison.router)
router.include_router(queue_forecast.router)
router.include_router(queue_forecast.preview_router)
router.include_router(show_once.router)
router.include_router(repair_rollout.router)
router.include_router(failure_clusters.router)
router.include_router(compatibility_matrix.router)
router.include_router(jobs.batches_router)
router.include_router(recorder.router)
router.include_router(detours.router)
router.include_router(deviations.router)
router.include_router(vlm_api.router)
router.include_router(schedule.router)
router.include_router(gallery.router)
router.include_router(backup.router)
router.include_router(notifications.router)
router.include_router(phrases.router)
from . import ai_local; router.include_router(ai_local.router)  # noqa: E402
from . import ai as ai_api; router.include_router(ai_api.router)  # noqa: E402

__all__ = ["router"]

from . import journey
router.include_router(journey.router)

from . import situations
router.include_router(situations.router)
