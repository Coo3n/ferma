"""Bounded read-only environment observations tied to an exact running job.

Android's per-app locale is a configuration observation, not an assertion about
translated screen content. System locale never substitutes for unknown override.
"""
from __future__ import annotations

from copy import deepcopy
import math
import re
import threading
import time

from . import adb

MAX_APPS = 8
PROBE_TIMEOUT = 3.0
RUN_BUDGET = 6.0
FRESH_SECONDS = 300
_PACKAGE = re.compile(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+')
_LOCALE = re.compile(r'[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*(?:,[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*)*')
_VALUES = ('android', 'api', 'version_name', 'version_code', 'system_locale',
           'app_locale_override', 'language', 'language_source')
_cache = {}
_cache_lock = threading.Lock()


def valid_package(value):
    return isinstance(value, str) and len(value) <= 200 and bool(_PACKAGE.fullmatch(value))


def packages_for(scenario, params=None):
    """Only explicit frozen recipe intent; never infer a package from names/params."""
    from .ui.scope import parse_args, ScopeError
    found = []
    params = params if isinstance(params, dict) else {}
    recipe = getattr(scenario, 'execution_recipe', {})
    steps = recipe.get('steps', []) if isinstance(recipe, dict) else []
    if not isinstance(steps, list):
        return found
    for step in steps[:10000]:
        if not isinstance(step, dict):
            continue
        args = step.get('args', {})
        if not isinstance(args, dict):
            continue
        candidates = []
        if step.get('kind') == 'launch_app':
            param = step.get('param')
            if param and not isinstance(param, str):
                continue
            candidates = [params.get(param) if param else args.get('package')]
        elif step.get('kind') == 'wait' and args.get('on_fail', 'fail') == 'fail':
            selectors = step.get('any', [])
            if not isinstance(selectors, list):
                continue
            for selector in selectors[:64]:
                if isinstance(selector, str) and len(selector) < 4096:
                    try:
                        selector = parse_args(selector)
                    except ScopeError:
                        continue
                if isinstance(selector, dict):
                    candidates.append(selector.get('packageName'))
        for package in candidates:
            if valid_package(package) and package not in found:
                found.append(package)
            if len(found) == MAX_APPS:
                return found
    return found


def _blank():
    return {**dict.fromkeys(_VALUES), 'observed_at': time.time(), 'status': 'partial'}


def probe_many(serial, packages, *, timeout=PROBE_TIMEOUT):
    """One ADB round trip, one total deadline, bounded filtered output per app."""
    packages = list(dict.fromkeys(packages))
    if len(packages) > MAX_APPS or not all(valid_package(p) for p in packages):
        raise ValueError('Укажите корректный package приложения (не больше 8).')
    if not packages:
        return {}
    # All interpolations have passed the restrictive package allowlist above.
    commands = ['getprop ro.build.version.release', 'getprop ro.build.version.sdk',
                'getprop persist.sys.locale', 'echo __CM_APPS__']
    for package in packages:
        commands.extend([f'echo __CM_PACKAGE__{package}',
                         f"dumpsys package {package} | grep -E 'versionCode=|versionName=' | head -n 4",
                         f'cmd locale get-app-locales {package}', 'echo __CM_END__'])
    try:
        raw = adb.shell(serial, '\n'.join(commands), timeout=min(PROBE_TIMEOUT, max(0.05, timeout)))
        if not isinstance(raw, str) or len(raw) > 16384:
            raw = ''
    except Exception:
        raw = ''
    raw = raw.replace('\r\n', '\n')
    head, _, body = raw.partition('__CM_APPS__')
    props = head.splitlines()
    android = props[0].strip() if props and re.fullmatch(r'[0-9A-Za-z._-]{1,64}', props[0].strip()) else None
    api = int(props[1]) if len(props) > 1 and re.fullmatch(r'[0-9]{1,3}', props[1].strip()) and 0 < int(props[1]) < 1000 else None
    locale = props[2].strip() if len(props) > 2 and _LOCALE.fullmatch(props[2].strip()) else None
    results = {}
    for package in packages:
        snapshot = _blank()
        snapshot.update(android=android, api=api, system_locale=locale)
        section, end_marker, _ = body.partition('__CM_PACKAGE__' + package + '\n')[2].partition('__CM_END__')
        if not end_marker or '__CM_PACKAGE__' in section:
            section = ''
        version = re.search(r'^\s*versionName=([^\r\n]{1,128})', section, re.M)
        code = re.search(r'(?<!\S)versionCode=([0-9]{1,24})(?=\s|$)', section)
        override = re.search(r'Locales for ' + re.escape(package) + r' for user \d+ are \[([^\]\r\n]{0,160})\]', section)
        snapshot['version_name'] = version.group(1).strip() if version and version.group(1).strip() not in {'null', 'unknown'} else None
        snapshot['version_code'] = code.group(1) if code else None
        if override and (not override.group(1) or _LOCALE.fullmatch(override.group(1))):
            snapshot['app_locale_override'] = override.group(1)
            if override.group(1):
                snapshot['language'] = override.group(1)
                snapshot['language_source'] = 'android_app_override'
        if all(snapshot[key] is not None for key in ('android', 'api', 'version_name', 'version_code', 'language')):
            snapshot['status'] = 'measured'
        results[package] = snapshot
    with _cache_lock:
        if len(_cache) >= 1024:
            _cache.clear()
        for package, snapshot in results.items():
            _cache[(serial, package)] = deepcopy(snapshot)
    return results


def probe(serial, package):
    return probe_many(serial, [package])[package]


def current(serial):
    with _cache_lock:
        return {p: deepcopy(value) for (s, p), value in _cache.items() if s == serial}


def _revision(job):
    return getattr(getattr(job, '_scenario', None), 'execution_bundle_revision', '')


def capture_run_environment(job, package=None):
    """Called outside runner locks before execution/explicit dynamic launch. Never raises."""
    try:
        environment = getattr(job, 'compatibility_environment', None)
        if not environment:
            environment = {'schema': 1, 'job_id': job.id, 'serial': job.serial,
                           'bundle_revision': _revision(job), 'apps': []}
            job.compatibility_environment = environment
            job._compatibility_budget = RUN_BUDGET
        packages = [package] if package is not None else packages_for(job._scenario, job.params)
        known = {app['package'] for app in environment['apps']}
        packages = [p for p in packages if valid_package(p) and p not in known][:MAX_APPS - len(known)]
        if not packages:
            return
        budget = getattr(job, '_compatibility_budget', 0)
        started = time.monotonic()
        snapshots = probe_many(job.serial, packages, timeout=min(PROBE_TIMEOUT, budget / 2)) if budget > .1 else {}
        job._compatibility_budget = max(0, budget - (time.monotonic() - started))
        for p in packages:
            environment['apps'].append({'package': p, 'before': snapshots.get(p, _blank()),
                                        'after': None, 'status': 'unknown'})
    except Exception:
        return


def seal_run_environment(job):
    """One batched end observation. A changed/partial environment is not verified."""
    try:
        environment = getattr(job, 'compatibility_environment', None)
        if not environment or not environment['apps'] or getattr(job, '_compatibility_sealed', False):
            return
        job._compatibility_sealed = True
        budget = getattr(job, '_compatibility_budget', 0)
        snapshots = probe_many(job.serial, [a['package'] for a in environment['apps']], timeout=budget) if budget > .05 else {}
        for app in environment['apps']:
            app['after'] = snapshots.get(app['package'], _blank())
            before, after = app['before'], app['after']
            changed = any(before[k] is not None and after[k] is not None and before[k] != after[k] for k in _VALUES)
            app['status'] = 'changed' if changed else ('verified' if before['status'] == after['status'] == 'measured' else 'unknown')
    except Exception:
        return


def _time(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def valid_snapshot(value):
    if not isinstance(value, dict) or set(value) != set(_VALUES) | {'observed_at', 'status'}:
        return False
    if not _time(value['observed_at']) or value['status'] not in {'partial', 'measured'}:
        return False
    if value['api'] is not None and (type(value['api']) is not int or not 0 < value['api'] < 1000):
        return False
    if any(value[k] is not None and (not isinstance(value[k], str) or len(value[k]) > 160) for k in _VALUES if k != 'api'):
        return False
    if value['language'] is not None and (not _LOCALE.fullmatch(value['language']) or value['language'] != value['app_locale_override'] or value['language_source'] != 'android_app_override'):
        return False
    return value['status'] != 'measured' or all(value[k] is not None for k in ('android', 'api', 'version_name', 'version_code', 'language'))


def bound(value, *, job_id, serial, revision):
    """Strictly validate before durable storage or presentation; never return arbitrary keys."""
    if not isinstance(value, dict) or set(value) != {'schema', 'job_id', 'serial', 'bundle_revision', 'apps'}:
        return None
    if value['schema'] != 1 or (value['job_id'], value['serial'], value['bundle_revision']) != (job_id, serial, revision):
        return None
    apps = value['apps']
    if not isinstance(apps, list) or len(apps) > MAX_APPS:
        return None
    seen = set()
    for app in apps:
        if not isinstance(app, dict) or set(app) != {'package', 'before', 'after', 'status'} or not valid_package(app['package']) or app['package'] in seen:
            return None
        seen.add(app['package'])
        if not valid_snapshot(app['before']) or (app['after'] is not None and not valid_snapshot(app['after'])) or app['status'] not in {'unknown', 'changed', 'verified'}:
            return None
        if app['after'] and app['after']['observed_at'] < app['before']['observed_at']:
            return None
        if app['status'] == 'verified' and (not app['after'] or app['before']['status'] != 'measured' or app['after']['status'] != 'measured' or any(app['before'][k] != app['after'][k] for k in _VALUES)):
            return None
    return deepcopy(value)


def for_job(job):
    return bound(getattr(job, 'compatibility_environment', None), job_id=job.id, serial=job.serial, revision=_revision(job))


def comparison(app, latest, now=None):
    if app['status'] != 'verified':
        return app['status']
    if not latest or latest.get('status') != 'measured':
        return 'unknown'
    age = (time.time() if now is None else now) - latest['observed_at']
    if age < 0:
        return 'unknown'
    if age > FRESH_SECONDS:
        return 'stale'
    return 'changed' if any(app['after'][k] != latest[k] for k in _VALUES) else 'verified'


def version_comparison(app, latest, *, finished_at, now=None):
    """Version evidence only: unknown locale cannot conceal a measured update.

    Compare stable before/after versions with a fresh post-run observation.
    Matching versions do not establish full environment compatibility.
    """
    before, after = app['before'], app.get('after')
    keys = ('version_name', 'version_code')
    if (not after or not _time(finished_at) or after['observed_at'] > finished_at
            or any(not before.get(k) or before[k] != after.get(k) for k in keys)):
        return 'unknown'
    if not valid_snapshot(latest) or any(not latest.get(k) for k in keys):
        return 'unknown'
    now = time.time() if now is None else now
    if latest['observed_at'] < finished_at or latest['observed_at'] > now:
        return 'unknown'
    if now - latest['observed_at'] > FRESH_SECONDS:
        return 'stale'
    return 'changed' if any(after[k] != latest[k] for k in keys) else 'same'
