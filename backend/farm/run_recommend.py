"""Read-only ordering for an explicitly confirmed ordinary fleet run."""

RUNNABLE = {'ready', 'busy', 'login'}
UNSAFE_QUEUE = {'offline', 'blocked', 'held', 'cancelling', 'unknown'}


def recommend(serials: list[str], check: dict, queue: dict, count: int) -> dict:
    """Prefer free ready phones; never infer a new run duration from queue ETA."""
    queue_by_serial = {row['serial']: row for row in queue.get('devices', [])
                       if isinstance(row, dict) and isinstance(row.get('serial'), str)}
    rows = []
    for position, serial in enumerate(dict.fromkeys(serials)):
        info = check.get('devices', {}).get(serial, {})
        status = info.get('status')
        if status not in RUNNABLE:
            continue
        current = queue_by_serial.get(serial, {})
        if current.get('blocked') or current.get('state') in UNSAFE_QUEUE:
            continue
        state = current.get('state', 'idle')
        seconds = (current.get('eta') or {}).get('seconds')
        if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds < 0:
            seconds = None
        warning = ('Нужен вход в аккаунт' if status == 'login' else
                   'Сначала завершится очередь' if state in ('busy', 'queued') else '')
        tier = (2 if status == 'login' else 1 if state in ('busy', 'queued') else 0)
        # Unknown queue duration is shown as unknown and sorted after a known
        # duration in the same tier. No claim is made about the new run.
        rows.append((tier, seconds is None if tier else False,
                     seconds if seconds is not None else 0, position,
                     {'serial': serial, 'status': status, 'queue_state': state,
                      'queue_seconds': seconds, 'warning': warning}))
    rows.sort(key=lambda row: row[:4])
    selected = [row[4] for row in rows[:count]]
    shortfall = len(selected) < count
    return {'serials': [row['serial'] for row in selected],
            'devices': selected, 'new_run_eta': None,
            'message': (f'Подходят {len(selected)} из {count}. ' if shortfall else '')
                       + 'Длительность нового запуска пока неизвестна.'}
