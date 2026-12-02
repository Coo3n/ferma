"""Checks of immutable accepted requirements; never restores a scenario.

Capture the contract once from the accepted frozen scenario. Later checks use
only that data and current registry/account state, without device commands.
"""
from copy import deepcopy

from . import accounts
from .devices.registry import registry
from .devices.runner import _account_platforms


def contract_for(sc):
    return {'version': 1, 'account_platforms': deepcopy(_account_platforms(sc)),
            'needs_accounts': deepcopy(getattr(sc, 'needs_accounts', None) or [])}


def _valid(contract):
    if not isinstance(contract, dict) or type(contract.get('version')) is not int or contract['version'] != 1:
        return False
    for field in ('account_platforms', 'needs_accounts'):
        value = contract.get(field)
        if field == 'account_platforms' and field in contract and value is None:
            continue
        if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
            return False
    return True


def check_row(contract, row):
    errors, warnings = [], []
    def error(column, message):
        errors.append({'column': column, 'message': message})
    if not _valid(contract):
        error('scenario', 'Сохранённые требования сценария отсутствуют или повреждены. Продолжение недоступно.')
        return errors, warnings
    dev = registry.get(row['serial'])
    if dev is None or not dev.online:
        error('serial', 'Телефон не подключён.')
    elif not getattr(dev, 'enabled', True):
        error('serial', 'Телефон отключён в ферме.')
    elif getattr(dev, 'rest', ''):
        error('serial', 'Телефон отдыхает: устраните причину перед запуском.')
    elif getattr(dev, 'start_block_reason', ''):
        error('serial', dev.start_block_reason)
    bindings = row['account_bindings']
    try:
        platforms = contract['account_platforms']
        accounts.validate_binding(row['serial'], bindings, platforms)
        for platform in platforms or contract['needs_accounts'] or []:
            if not any(b['platform'] == platform for b in bindings):
                error('account_id', f'Нет привязанного аккаунта {platform}.')
        if row['account_id']:
            identity = next((b for b in bindings if b['id'] == row['account_id']), None)
            if identity is None:
                error('account_id', 'Этот аккаунт не привязан к указанному телефону.')
            elif platforms is None or len(platforms) != 1:
                error('account_id', 'Нельзя подтвердить один аккаунт для этого сценария: выбор платформы отсутствует, динамический или использует несколько платформ. Оставьте account_id пустым или задайте в сценарии одну явную платформу.')
            elif identity['platform'] != platforms[0]:
                error('account_id', f'Сценарий использует {platforms[0]}, а выбран аккаунт другой платформы.')
            elif len([b for b in bindings if b['platform'] == identity['platform']]) != 1:
                error('account_id', 'Несколько аккаунтов одной платформы: выбор сессии неоднозначен.')
            else:
                current = accounts.bound_account(row['serial'], bindings, identity['platform'])
                if current is None or current['id'] != row['account_id']:
                    error('account_id', 'Сценарий выберет другой аккаунт.')
        selected = [accounts.get(b['id']) for b in bindings if platforms is None or b['platform'] in platforms or b['id'] == row['account_id']]
        if any(a and a.get('status') == 'login' for a in selected):
            warnings.append('Аккаунту нужен вход. Привязка не подтверждает сессию в приложении.')
    except ValueError as exc:
        error('account_id', str(exc))
    return errors, warnings
