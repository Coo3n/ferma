"""Bounded, non-publishing Telegram channel navigation; never fuzzy/coordinate fallback.

RU/EN accessibility shapes from Telegram Android ProfileSearchCell and
ChatAvatarContainer. Unknown layouts stop; this is not a Telegram API client.
"""
from __future__ import annotations

import re
import time

from .ui import tree

PACKAGE = 'org.telegram.messenger'
SEARCH = {'search', 'поиск', 'search chats', 'поиск чатов'}
COMPOSE = {'new message', 'новое сообщение'}
CHANNEL = re.compile(r'(?:[\d\s.,\u00a0]+[kкmм]?\s*(?:subscribers?|подписчик(?:а|ов)?)|'
                     r'public channel|private channel|публичный канал|частный канал)', re.I)


def _target(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 160:
        raise ValueError('Укажите точное название или @имя канала.')
    value = value.strip()
    link = re.fullmatch(r'(?:https?://)?t\.me/([a-zA-Z0-9_]{1,32})/?', value)
    if link:
        value = '@' + link[1]
    if any(ord(c) < 32 for c in value) or ('://' in value) or value.startswith('t.me/'):
        raise ValueError('Используйте @имя канала или t.me/имя без параметров ссылки.')
    if value.startswith('@') and not re.fullmatch(r'@[a-zA-Z0-9_]{1,32}', value):
        raise ValueError('Проверьте @имя канала: допустимы латинские буквы, цифры и _.')
    return value


def _labels(node):
    return [s.strip() for s in (node.text, node.description) if s.strip()]


def _search_field(nodes):
    return [n for n in nodes if n.cls == 'android.widget.EditText' and n.bounds[1] < .2
            and any(s.lower() in SEARCH for s in _labels(n) + [n.hint])]


def _header(nodes):
    # Telegram exposes title + newline + subtitle on the profile container.
    # A message mentioning subscribers, or a search row, is not a toolbar.
    titles = set()
    for n in nodes:
        if n.bounds[1] >= .18 or n.bounds[3] > .25:
            continue
        for label in _labels(n):
            parts = label.split('\n')
            if len(parts) == 2 and CHANNEL.fullmatch(parts[1].strip()):
                title = re.sub(r', (?:Verified|Подтверждён|Проверено)$', '', parts[0]).strip()
                titles.add(title)
    return next(iter(titles)) if len(titles) == 1 else None


def _candidates(nodes, target):
    found = {}
    for n in nodes:
        if not n.clickable or not n.enabled or n.cls == 'android.widget.EditText':
            continue
        if n.bounds[1] < .15 or n.bounds[3] - n.bounds[1] > .2:
            continue
        for label in _labels(n):
            # ProfileSearchCell: exact title, comma, status/username.
            title, sep, status = label.partition(', ')
            if not sep or not title.strip():
                continue
            status = re.sub(r'^(?:Verified|Подтверждён|Проверено)\s*,\s*', '', status.strip())
            # A username mentioned inside message text is not a result identity.
            user = re.fullmatch(r'(@[a-zA-Z0-9_]{1,32})(?:\s*[,·•]\s*(.+))?', status)
            username = user[1] if user and (not user[2] or CHANNEL.fullmatch(user[2])) else None
            match = (target.lower() == (username or '').lower() if target.startswith('@')
                     else title.strip() == target and (bool(username) or bool(CHANNEL.fullmatch(status))))
            if match:
                found[n.bounds] = (n, title.strip())
    return list(found.values())


def open_channel(ctx, channel):
    """Select one exact visible result, then require matching channel toolbar.

    No swipes, subscriptions, messages, external intents or automatic tap retry.
    Navigation itself may mark posts read. At most two observed Back operations
    reach the chat list; all polling is bounded by both count and elapsed time.
    """
    def fail(message, kind='telegram_channel_unconfirmed'):
        # Only known navigation branches get an app-specific diagnosis.
        # Transport, cancellation and XML parsing exceptions pass through.
        ctx.fail(message, failure_kind=kind)

    try:
        target = _target(channel)
    except ValueError as exc:
        fail(str(exc), 'telegram_channel_input')

    def snapshot():
        ctx.check_cancel()
        if ctx.current_app() != PACKAGE:
            fail('Telegram не на экране. Откройте приложение и повторите запуск.')
        xml = ctx.dump_hierarchy()
        if len(xml) > 2_000_000:
            fail('Не удалось проверить экран Telegram: слишком большой ответ.')
        nodes = tree.parse(xml, *ctx.size)
        if len(nodes) > 4096:
            fail('Не удалось проверить экран Telegram: слишком много элементов.')
        return [n for n in nodes if n.package == PACKAGE and n.enabled]

    def poll(test, message, kind='telegram_channel_unconfirmed'):
        deadline = time.monotonic() + 12
        for _ in range(25):
            result = test(snapshot())
            if result:
                return result
            if time.monotonic() >= deadline:
                break
            ctx.sleep(.5)
        fail(message, kind)

    def tap(node):
        x1, y1, x2, y2 = node.bounds
        ctx.tap((x1 + x2) / 2, (y1 + y2) / 2)

    nodes = snapshot()
    for back in range(3):
        if any(s.lower() in COMPOSE for n in nodes for s in _labels(n)):
            break
        if back == 2 or not (_header(nodes) or _search_field(nodes)):
            fail('Откройте список чатов Telegram: текущий экран не распознан.')
        ctx.back()
        ctx.sleep(.5)
        nodes = snapshot()
    search = [n for n in nodes if n.bounds[1] < .2 and
              any(s.lower() in SEARCH for s in _labels(n) + [n.hint])]
    if len(search) != 1:
        fail('Не удалось найти единственную кнопку поиска Telegram. Откройте список чатов.')
    tap(search[0])
    poll(lambda ns: len(_search_field(ns)) == 1, 'Поиск Telegram не открылся. Проверьте экран телефона.')
    ctx.type(target, clear=True)
    ctx.sleep(1)

    def result(ns):
        if not _search_field(ns):
            fail('Экран поиска изменился. Откройте список чатов и повторите запуск.')
        matches = _candidates(ns, target)
        if len(matches) > 1:
            fail('Найдено несколько совпадений. Укажите точное @имя канала.',
                 'telegram_channel_ambiguous')
        return matches[0] if matches else None

    candidate, title = poll(result, 'Канал не найден точно. Проверьте @имя и доступ к каналу в Telegram.',
                            'telegram_channel_not_found')
    # Re-read before the only result tap: a late second result must not win.
    ctx.sleep(.5)
    current = result(snapshot())
    if current is None or current[0].bounds != candidate.bounds or current[1] != title:
        fail('Результаты поиска изменились. Проверьте @имя канала и повторите запуск.')
    tap(current[0])
    poll(lambda ns: not _search_field(ns) and _header(ns) == title,
         'Открытие нужного канала не подтверждено. Проверьте экран; прокрутка не начата.')
