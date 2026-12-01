"""Explicit advisory requirements; pure comparison of bounded raw observations."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints, field_validator

from .compatibility_environment import valid_package

FRESH_SECONDS = 30
VersionCode = Annotated[str, StringConstraints(strict=True, pattern=r'^[0-9]{1,24}$')]


class AppRequirement(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    package: str
    version_code: VersionCode

    @field_validator('package')
    @classmethod
    def explicit_package(cls, value):
        if not valid_package(value):
            raise ValueError('Укажите корректный package приложения.')
        return value

    @field_validator('version_code')
    @classmethod
    def normalize_version(cls, value):
        return str(int(value))


class EnvironmentRequirements(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    schema_version: Annotated[StrictInt, Field(alias='schema', ge=1, le=1)]
    min_api: Annotated[StrictInt, Field(ge=1, le=999)] | None = None
    apps: list[AppRequirement] = Field(default_factory=list, max_length=8)
    emulator_policy: Literal['unspecified', 'allow', 'physical_only'] = 'unspecified'

    @field_validator('apps')
    @classmethod
    def unique_packages(cls, values):
        if len({app.package for app in values}) != len(values):
            raise ValueError('Каждый package укажите один раз.')
        return sorted(values, key=lambda app: app.package)

    @property
    def packages(self) -> tuple[str, ...]:
        return tuple(app.package for app in self.apps)

    @property
    def revision(self) -> str:
        canonical = json.dumps(self.model_dump(by_alias=True, exclude_none=True), sort_keys=True, separators=(',', ':'))
        return hashlib.sha256(canonical.encode()).hexdigest()


def _timestamp(value):
    if type(value) in (float, int):
        return float(value) if math.isfinite(value) and value > 0 else None
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
            return parsed.timestamp() if parsed.tzinfo is not None else None
        except (ValueError, OverflowError, OSError):
            pass
    return None


def _freshness(value, now, observation_age_ms):
    timestamp = _timestamp(value)
    if timestamp is None or timestamp > now:
        return None, 'invalid_observation_time'
    try:
        stamp = datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        return None, 'invalid_observation_time'
    if now - timestamp >= FRESH_SECONDS or (observation_age_ms is not None and observation_age_ms >= FRESH_SECONDS * 1000):
        return stamp, 'stale_observation'
    return stamp, None


def _check(id, status, expected, observed, observed_at, method, reason, action):
    return dict(id=id, status=status, expected=expected, observed=observed,
                observed_at=observed_at, method=method, reason=reason, action=action)


def evaluate_requirements(requirements: EnvironmentRequirements | None, profile: dict | None = None,
                          apps: dict | None = None, *, now: float,
                          observation_age_ms: int | None = None, app_error: str | None = None) -> dict:
    """No I/O or clock reads. Missing/old evidence never means an absent app."""
    if requirements is None:
        return {'status': 'not_configured', 'requirements_revision': None, 'checks': []}
    profile, apps = profile or {}, apps or {}
    stamp, time_error = _freshness(profile.get('checked_at'), now, observation_age_ms)
    checks = []
    if requirements.min_api is not None:
        sdk = (profile.get('os') or {}).get('sdk')
        valid = type(sdk) is int and 0 < sdk < 1000
        status = 'unknown' if time_error or not valid else 'matched' if sdk >= requirements.min_api else 'mismatch'
        reason = time_error or ('api_unavailable' if not valid else 'below_required_api' if status == 'mismatch' else 'minimum_api_met')
        checks.append(_check('min_api', status, requirements.min_api, sdk if valid else None, stamp,
                             'getprop ro.build.version.sdk', reason,
                             f'Выберите устройство с API {requirements.min_api} или выше для этого теста.' if status == 'mismatch'
                             else 'Повторите измерение API устройства.' if status == 'unknown'
                             else 'Выбранное условие API совпало; допуск приложения не проверен.'))
    for app in requirements.apps:
        observed = apps.get(app.package) or {}
        app_stamp, app_time_error = _freshness(observed.get('observed_at'), now, observation_age_ms)
        version = observed.get('version_code')
        valid = isinstance(version, str) and re.fullmatch(r'[0-9]{1,24}', version) is not None
        version = str(int(version)) if valid else None
        status = 'unknown' if app_time_error or version is None else 'matched' if version == app.version_code else 'mismatch'
        reason = (app_error if not observed else None) or app_time_error or ('version_unavailable' if version is None else 'version_differs' if status == 'mismatch' else 'exact_version_matched')
        checks.append(_check('app:' + app.package, status, app.version_code, version, app_stamp,
                             'dumpsys package ' + app.package, reason,
                             'Проверьте установку приложения и повторите измерение.' if status == 'unknown'
                             else f'Выберите окружение с versionCode {app.version_code} для {app.package}.' if status == 'mismatch'
                             else 'Версия совпала; подпись, авторизация и допуск приложения не проверены.'))
    policy = requirements.emulator_policy
    if policy != 'unspecified':
        state = (profile.get('emulator') or {}).get('status')
        state = state if state in {'hints_found', 'not_observed', 'unknown'} else 'unknown'
        status = 'not_applicable' if policy == 'allow' else 'mismatch' if not time_error and state == 'hints_found' else 'unknown'
        reason = 'emulators_allowed' if policy == 'allow' else time_error or ('emulator_hints_found' if state == 'hints_found' else 'physical_device_not_confirmed')
        checks.append(_check('emulator_policy', status, policy, state, stamp,
                             'allowlisted getprop emulator hints', reason,
                             'Эмуляторы разрешены для этой проверки; Play Integrity не проверен.' if policy == 'allow'
                             else 'Найдены признаки эмулятора. Выберите другое окружение для этого теста.' if status == 'mismatch'
                             else 'Подтвердите тип устройства отдельно: отсутствие признаков не доказывает физическое устройство.'))
    applicable = [check['status'] for check in checks if check['status'] != 'not_applicable']
    status = 'mismatch' if 'mismatch' in applicable else 'unknown' if 'unknown' in applicable else 'matched' if applicable else 'not_configured'
    return {'status': status, 'requirements_revision': requirements.revision, 'checks': checks}
