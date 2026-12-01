"""Strict, literal account observation. No text/OCR fallbacks or credentials in results."""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET

PACKAGE = re.compile(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+')


def validate_target(platform, package, resource_id, timeout):
    from .accounts import PLATFORMS
    if platform not in PLATFORMS:
        raise ValueError('Выберите платформу аккаунта')
    if not isinstance(package, str) or not PACKAGE.fullmatch(package):
        raise ValueError('Нужно точное имя приложения')
    if (not isinstance(resource_id, str) or not resource_id.startswith(package + ':id/')
            or not re.fullmatch(r'[A-Za-z0-9_.]+', resource_id[len(package + ':id/'):])):
        raise ValueError('Нужен устойчивый resourceId выбранного приложения')
    if isinstance(timeout, bool) or not isinstance(timeout, (float, int)) or not math.isfinite(timeout) or not 0 <= timeout <= 60:
        raise ValueError('Ожидание проверки аккаунта: от 0 до 60 секунд')


def observe(xml, package, resource_id):
    """Returns a reason and transient raw text; caller must never log the latter."""
    root = ET.fromstring(xml)
    if root.tag != 'hierarchy':
        return 'unreadable', None
    nodes = [node for node in root.iter('node') if node.get('resource-id') == resource_id]
    if not nodes:
        return 'absent', None
    if len(nodes) != 1:
        return 'ambiguous', None
    node = nodes[0]
    if node.get('package') != package:
        return 'wrong_package', None
    parents = {child: parent for parent in root.iter() for child in parent}
    ancestor = node
    while ancestor is not None:
        if ancestor.get('visible-to-user') == 'false':
            return 'unreadable', None
        ancestor = parents.get(ancestor)
    bounds = re.fullmatch(r'\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]', node.get('bounds', ''))
    if not bounds or node.get('visible-to-user') == 'false':
        return 'unreadable', None
    x1, y1, x2, y2 = map(int, bounds.groups())
    text = node.get('text')
    if (x2 <= x1 or y2 <= y1 or x2 <= 0 or y2 <= 0 or node.get('password') == 'true'
            or not text or not text.strip()):
        return 'unreadable', None
    return '', text


REASONS = {
    'match': 'Логин на экране совпал',
    'mismatch': 'Логин на экране не совпал — запуск остановлен',
    'absent': 'Элемент логина не появился — запуск остановлен',
    'ambiguous': 'Найдено несколько элементов логина — запуск остановлен',
    'wrong_package': 'Открыто другое приложение — запуск остановлен',
    'unreadable': 'Не удалось прочитать логин на экране — запуск остановлен',
    'binding_changed': 'Привязка аккаунта изменилась — нужен новый запуск',
    'no_binding': 'Нет однозначного принятого аккаунта — нужен новый запуск',
    'invalid_target': 'Некорректная цель проверки аккаунта — исправьте шаг',
    'no_login': 'В принятом аккаунте не задан логин — запуск остановлен',
}
