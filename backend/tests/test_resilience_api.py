import pytest
from fastapi import HTTPException
from farm.api import fleet_diagnostics as api
from farm import config,diagnostic_resilience as dr


def test_resilience_routes_work_without_devices_and_keep_history(monkeypatch,tmp_path):
    monkeypatch.setattr(config,'DATA_DIR',tmp_path)
    paths=[r.path for r in api.router.routes]
    assert paths.index('/api/diagnostics/fleet/resilience')<paths.index('/api/diagnostics/fleet/{job_id}')
    assert api.resilience_history()['items']==[]
    report=api.resilience_run()
    assert report['summary']['missed']==3
    assert api.resilience_history()['items'][0]['id']==report['id']


def test_run_conflict_and_storage_error_are_not_success(monkeypatch,tmp_path):
    monkeypatch.setattr(config,'DATA_DIR',tmp_path)
    def busy(*a):raise dr.ResilienceBusy()
    monkeypatch.setattr(dr,'run',busy)
    with pytest.raises(HTTPException) as e:api.resilience_run()
    assert e.value.status_code==409
    def fail(*a):raise dr.ResilienceStorageError()
    monkeypatch.setattr(dr,'run',fail)
    with pytest.raises(HTTPException) as e:api.resilience_run()
    assert e.value.status_code==503
