"""Synthetic, local-only checks for explicit service decision evidence."""
from datetime import datetime, timezone

import pytest

from farm.capability_history import HistoryStore
from farm.service_outcomes import OutcomeError, OutcomeEvent, OutcomeStore, correlate


def test_import_matches_only_prior_fresh_diagnostic_snapshot(tmp_path):
    diagnostics = HistoryStore(tmp_path / 'diagnostics.sqlite3')
    diagnostics.append('serial-a', {
        'checked_at': '2026-12-01T10:00:00+00:00', 'status': 'partial',
        'signals': [], 'checks': [],
        'summary': {'measured': 5, 'attention': 1, 'unknown': 2},
    })
    diagnostics.append('serial-a', {
        'checked_at': '2026-12-01T12:00:00+00:00', 'status': 'complete',
        'signals': [], 'checks': [],
        'summary': {'measured': 7, 'attention': 0, 'unknown': 0},
    })
    store = OutcomeStore(tmp_path / 'outcomes.sqlite3')
    now = datetime(2026, 12, 1, 13, tzinfo=timezone.utc)
    store.add('serial-a', [OutcomeEvent(outcome='challenge', decided_at='2026-12-01T10:15:00Z', job_id='job-1')], now=now)

    report = correlate(store.list('serial-a'), diagnostics.list('serial-a'), now=now)

    assert report['facts'][0]['diagnostic']['report_id'] == 1
    assert report['facts'][0]['diagnostic']['age_seconds'] == 900
    assert report['facts'][0]['diagnostic']['summary']['attention'] == 1
    assert report['facts'][0]['outcome'] == 'challenge'
    assert report['hypotheses'] == []
    assert report['coverage']['matched'] == 1


def test_future_or_stale_snapshot_is_not_matched(tmp_path):
    diagnostics = HistoryStore(tmp_path / 'diagnostics.sqlite3')
    diagnostics.append('serial-a', {
        'checked_at': '2026-11-29T10:00:00+00:00', 'status': 'partial',
        'signals': [], 'checks': [], 'summary': {'measured': 2, 'attention': 1, 'unknown': 1},
    })
    store = OutcomeStore(tmp_path / 'outcomes.sqlite3')
    now = datetime(2026, 12, 1, 13, tzinfo=timezone.utc)
    store.add('serial-a', [OutcomeEvent(outcome='deny', decided_at='2026-12-01T11:00:00Z')], now=now)
    report = correlate(store.list('serial-a'), diagnostics.list('serial-a'), now=now)
    assert report['facts'][0]['diagnostic'] is None
    assert report['facts'][0]['match_status'] == 'no_fresh_prior_snapshot'
    assert report['coverage']['matched'] == 0


def test_import_deduplicates_and_rejects_unexpected_sensitive_fields(tmp_path):
    store = OutcomeStore(tmp_path / 'outcomes.sqlite3')
    now = datetime(2026, 12, 1, 13, tzinfo=timezone.utc)
    event = OutcomeEvent(outcome='allow', decided_at='2026-12-01T11:00:00Z', job_id='job-1')
    first = store.add('serial-a', [event], now=now)
    second = store.add('serial-a', [event], now=now)
    assert first['inserted'] == 1 and second['inserted'] == 0
    assert len(store.list('serial-a')) == 1
    assert 'serial-a' not in (tmp_path / 'outcomes.sqlite3').read_bytes().decode('latin1')
    assert 'job-1' not in (tmp_path / 'outcomes.sqlite3').read_bytes().decode('latin1')
    with pytest.raises(ValueError):
        OutcomeEvent.model_validate({'outcome': 'allow', 'decided_at': '2026-12-01T11:00:00Z', 'token': 'secret'})
    with pytest.raises(ValueError):
        OutcomeEvent(outcome='deny', decided_at='2026-12-01T11:00:00')
    with pytest.raises(OutcomeError):
        store.add('serial-a', [OutcomeEvent(outcome='deny', decided_at='2026-12-01T13:06:00Z')], now=now)


def test_api_accepts_known_device_and_returns_fact_only_report(monkeypatch, tmp_path):
    from fastapi import HTTPException
    from farm.api import router
    from farm.api import service_outcomes as endpoint
    from farm import device_diagnostics, service_outcomes

    assert str(router.url_path_for('import_decisions', serial='known')) == '/api/devices/known/diagnostics/service-outcomes'
    monkeypatch.setattr(endpoint.registry, 'get', lambda serial: object() if serial == 'known' else None)
    monkeypatch.setattr(service_outcomes, 'outcome_store', lambda: OutcomeStore(tmp_path / 'outcomes.sqlite3'))
    monkeypatch.setattr(device_diagnostics, 'history_store', lambda: HistoryStore(tmp_path / 'diagnostics.sqlite3'))
    with pytest.raises(HTTPException) as error:
        endpoint.import_decisions('unknown', service_outcomes.OutcomeBatch(events=[
            OutcomeEvent(outcome='allow', decided_at='2026-12-01T11:00:00Z')]))
    assert error.value.status_code == 404
    result = endpoint.import_decisions('known', service_outcomes.OutcomeBatch(events=[
        OutcomeEvent(outcome='allow', decided_at='2026-12-01T11:00:00Z')]))
    assert result['inserted'] == 1
    report = endpoint.report('known')
    assert report['facts'][0]['outcome'] == 'allow'
    assert report['hypotheses'] == []
