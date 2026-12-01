"""Pure requirements comparisons: no transport, device or application calls."""
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError
from farm.api.device_capabilities import ReadinessRequest

NOW = 1800000000.0
STAMP = datetime.fromtimestamp(NOW, timezone.utc).isoformat()


def evaluate(requirements, profile=None, apps=None, **kwargs):
    from farm.environment_requirements import EnvironmentRequirements, evaluate_requirements
    parsed = EnvironmentRequirements.model_validate(requirements) if requirements is not None else None
    return evaluate_requirements(parsed, profile, apps, now=NOW, **kwargs)


@pytest.mark.parametrize('bad', [
    {'schema': True}, {'schema': '1'}, {'schema': 2}, {'schema': 1, 'extra': 1},
    {'schema': 1, 'min_api': True}, {'schema': 1, 'min_api': '33'},
    {'schema': 1, 'min_api': 0}, {'schema': 1, 'min_api': 1000},
    {'schema': 1, 'min_api': 33.0}, {'schema': 1, 'emulator_policy': 'deny'},
    {'schema': 1, 'apps': [{'package': 'com.example', 'version_code': 42}]},
    {'schema': 1, 'apps': [{'package': 'com.example;id', 'version_code': '42'}]},
    {'schema': 1, 'apps': [{'package': 'com.example', 'version_code': '1' * 25}]},
    {'schema': 1, 'apps': [{'package': 'com.example', 'version_code': '１２'}]},
    {'schema': 1, 'apps': [{'package': 'com.example', 'version_code': '42', 'other': 1}]},
    {'schema': 1, 'apps': [{'package': 'com.example', 'version_code': '1'}] * 2},
    {'schema': 1, 'apps': [{'package': f'com.app{i}', 'version_code': '1'} for i in range(9)]},
])
def test_readiness_rejects_invalid_explicit_requirements(bad):
    with pytest.raises(ValidationError):
        ReadinessRequest(serials=['one'], requirements=bad)


def test_revision_normalizes_order_defaults_and_exact_large_numbers():
    first = evaluate({'schema': 1, 'apps': [
        {'package': 'com.z', 'version_code': '009007199254740993'},
        {'package': 'com.a', 'version_code': '00042'}]})
    second = evaluate({'schema': 1, 'emulator_policy': 'unspecified', 'apps': [
        {'package': 'com.a', 'version_code': '42'},
        {'package': 'com.z', 'version_code': '9007199254740993'}]})
    assert first['requirements_revision'] == second['requirements_revision']
    changed = evaluate({'schema': 1, 'apps': [{'package': 'com.z', 'version_code': '9007199254740992'}]})
    assert first['requirements_revision'] != changed['requirements_revision']


@pytest.mark.parametrize('sdk,status', [(32, 'mismatch'), (33, 'matched'), (34, 'matched'), (None, 'unknown'), (True, 'unknown')])
def test_min_api_compares_only_measured_positive_sdk(sdk, status):
    result = evaluate({'schema': 1, 'min_api': 33}, {'checked_at': STAMP, 'os': {'sdk': sdk}, 'status': 'partial'})
    assert result['status'] == status
    assert result['checks'][0]['expected'] == 33


@pytest.mark.parametrize('timestamp', [None, 'not-a-time', '2027-01-15', NOW + 1, NOW - 30, float('nan')])
def test_invalid_future_or_stale_app_timestamp_never_matches(timestamp):
    result = evaluate({'schema': 1, 'apps': [{'package': 'com.a', 'version_code': '42'}]}, apps={
        'com.a': {'version_code': '42', 'observed_at': timestamp}})
    assert result['status'] == 'unknown'


def test_exact_numeric_versions_and_partial_profile_are_independent():
    requirements = {'schema': 1, 'min_api': 33, 'apps': [{'package': 'com.a', 'version_code': '9007199254740993'}]}
    result = evaluate(requirements, apps={'com.a': {'version_code': '09007199254740993', 'observed_at': NOW, 'status': 'partial'}})
    assert result['status'] == 'unknown'
    assert [c['status'] for c in result['checks']] == ['unknown', 'matched']
    result = evaluate(requirements, {'checked_at': STAMP, 'os': {'sdk': 34}}, {'com.a': {'version_code': '9007199254740992', 'observed_at': NOW}})
    assert result['status'] == 'mismatch'
    assert result['checks'][1]['observed'] == '9007199254740992'


@pytest.mark.parametrize('state', ['hints_found', 'not_observed', 'unknown'])
@pytest.mark.parametrize('policy', ['unspecified', 'allow', 'physical_only'])
def test_emulator_policy_never_claims_physical_device(state, policy):
    result = evaluate({'schema': 1, 'emulator_policy': policy}, {'checked_at': STAMP, 'emulator': {'status': state}})
    expected = ('mismatch' if state == 'hints_found' else 'unknown') if policy == 'physical_only' else 'not_configured'
    assert result['status'] == expected
    if policy == 'allow':
        assert result['checks'][0]['status'] == 'not_applicable'
    if policy == 'unspecified':
        assert result['checks'] == []


def test_empty_and_omitted_requirements_and_stale_original_observation():
    assert evaluate(None) == {'status': 'not_configured', 'requirements_revision': None, 'checks': []}
    assert evaluate({'schema': 1})['status'] == 'not_configured'
    result = evaluate({'schema': 1, 'min_api': 33}, {'checked_at': STAMP, 'os': {'sdk': 34}}, observation_age_ms=30000)
    assert result['status'] == 'unknown'


def test_unknown_app_version_is_not_app_absence():
    result = evaluate({'schema': 1, 'apps': [{'package': 'com.a', 'version_code': '42'}]}, apps={'com.a': {'observed_at': NOW, 'version_code': None}})
    assert result['status'] == 'unknown'
    assert result['checks'][0]['reason'] == 'version_unavailable'
    assert result['checks'][0]['observed'] is None
