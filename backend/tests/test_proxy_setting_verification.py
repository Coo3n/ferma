"""A successful settings write is not proof until the device reads it back."""
import traceback

import pytest

from farm import adb
from farm.context import Cancelled, DeviceContext, StepFailed


def context(monkeypatch, replies, cancel_after=None):
    commands, logs = [], []
    cancelled = [False]
    def shell(serial, command, **kwargs):
        commands.append((serial, command, kwargs))
        if cancel_after == len(commands):
            cancelled[0] = True
        result = replies[len(commands) - 1]
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(adb, 'shell', shell)
    ctx = DeviceContext(serial='fixture', logger=logs.append, cancel_check=lambda: cancelled[0])
    ctx.account = lambda platform: {'proxy': 'http://expected.example:8080'}
    return ctx, commands, logs, cancelled


@pytest.mark.parametrize('method,expected', [('use_proxy', 'expected.example:8080'), ('proxy_off', ':0')])
def test_proxy_setting_success_requires_readback(monkeypatch, method, expected):
    ctx, commands, logs, _ = context(monkeypatch, ['', f' {expected}\n'])
    getattr(ctx, method)(*(['vk'] if method == 'use_proxy' else []))
    assert [cmd for _, cmd, _ in commands] == [f'settings put global http_proxy {expected}', 'settings get global http_proxy']
    assert commands[1][2]['timeout'] <= 10
    assert len(logs) == 1 and 'подтвержден' in logs[0]
    assert 'приложения не проверен' in logs[0]
    assert 'expected.example' not in logs[0]


@pytest.mark.parametrize('method', ['use_proxy', 'proxy_off'])
@pytest.mark.parametrize('observed', ['unexpected.example:9999', 'user:SECRET@host:80', '', 'null', None, 'permission denied'])
def test_proxy_mismatch_never_reports_success_or_values(monkeypatch, method, observed):
    ctx, commands, logs, _ = context(monkeypatch, ['', observed])
    with pytest.raises(StepFailed) as error:
        getattr(ctx, method)(*(['vk'] if method == 'use_proxy' else []))
    assert 'не совпала' in str(error.value)
    assert not logs and len(commands) == 2
    assert all(value not in str(error.value) for value in ['expected.example', 'unexpected.example', 'SECRET'])


@pytest.mark.parametrize('method', ['use_proxy', 'proxy_off'])
@pytest.mark.parametrize('failure_at', [1, 2])
@pytest.mark.parametrize('error_type', [adb.AdbError, OSError])
def test_proxy_adb_errors_are_sanitized(monkeypatch, method, failure_at, error_type):
    failure = error_type('adb settings expected.example:8080 credentials=SECRET')
    replies = [failure] if failure_at == 1 else ['', failure]
    ctx, commands, logs, _ = context(monkeypatch, replies)
    with pytest.raises(StepFailed) as error:
        getattr(ctx, method)(*(['vk'] if method == 'use_proxy' else []))
    assert len(commands) == failure_at and not logs
    message = ''.join(traceback.format_exception(error.value))
    assert 'SECRET' not in message and 'expected.example' not in message
    assert 'не удалось' in str(error.value).lower()


@pytest.mark.parametrize('method', ['use_proxy', 'proxy_off'])
@pytest.mark.parametrize('cancel_after', [0, 1, 2])
def test_proxy_cancellation_is_never_reclassified_as_failure(monkeypatch, method, cancel_after):
    expected = 'expected.example:8080' if method == 'use_proxy' else ':0'
    ctx, commands, logs, cancelled = context(monkeypatch, ['', expected], cancel_after=cancel_after)
    if cancel_after == 0:
        cancelled[0] = True
    with pytest.raises(Cancelled):
        getattr(ctx, method)(*(['vk'] if method == 'use_proxy' else []))
    assert len(commands) == cancel_after and not logs


def test_cancel_during_read_error_stays_cancelled(monkeypatch):
    ctx, commands, logs, _ = context(monkeypatch, ['', adb.AdbError('SECRET')], cancel_after=2)
    with pytest.raises(Cancelled):
        ctx.use_proxy('vk')
    assert len(commands) == 2 and not logs


def test_binding_guard_between_write_and_read_keeps_original_failure(monkeypatch):
    ctx, commands, logs, _ = context(monkeypatch, ['', 'expected.example:8080'])
    failure = StepFailed('привязка аккаунта изменилась')
    def guard():
        if commands:
            raise failure
    ctx.check_cancel = guard
    with pytest.raises(StepFailed) as error:
        ctx.use_proxy('vk')
    assert error.value is failure
    assert len(commands) == 1 and not logs
