'use strict';

/* Advisory only: opening this disclosure cannot submit or change a run. */
let queueForecastSeq = 0;
let queueForecastPending = false;
let queueForecastChecked = 0;

function queueForecastEnsure() {
    if (!$('queueForecast') && $('jobBatch')) {
        ($('jobFilters') || $('jobBatch')).insertAdjacentHTML($('jobFilters') ? 'beforeend' : 'beforebegin', `<details id="queueForecast" class="queue-forecast" ontoggle="queueForecastToggle(this)">
          <summary><svg class="ic" aria-hidden="true"><use href="#i-phone"/></svg>Очередь по телефонам</summary>
          <div class="queue-forecast-content"><div class="queue-forecast-tools"><p id="queueForecastStatus" role="status" aria-live="polite"></p>
            <button id="queueForecastRefresh" type="button" class="sm ghost" onclick="queueForecastRefresh(true)">Обновить очередь</button></div>
          <div id="queueForecastBody"></div></div>
        </details>`);
    }
    if ($('queueForecast')?.open) queueForecastRefresh(false);
}

function queueForecastToggle(panel) {
    if (panel.open) queueForecastRefresh(true);
    else {
        queueForecastSeq += 1;
        queueForecastPending = false;
    }
}

function queueForecastDismiss(event) {
    const panel = $('queueForecast');
    if (!panel?.open || S.view !== 'jobs') return;
    if (event.type === 'keydown') {
        if (event.key !== 'Escape') return;
        event.preventDefault();
        panel.open = false;
        panel.querySelector('summary')?.focus();
    } else if (!panel.contains(event.target)) panel.open = false;
}
if (typeof document !== 'undefined') {
    document.addEventListener('pointerdown', queueForecastDismiss);
    document.addEventListener('keydown', queueForecastDismiss);
}

function queueForecastDuration(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) return '—';
    if (seconds < 60) return Math.ceil(seconds) + ' с';
    if (seconds < 3600) return Math.ceil(seconds / 60) + ' мин';
    return (seconds / 3600).toFixed(1).replace('.', ',') + ' ч';
}

function queueForecastEta(eta) {
    if (!eta) return 'Пока нет оценки';
    return `около ${queueForecastDuration(eta.seconds)} (диапазон ${queueForecastDuration(eta.low_seconds)}–${queueForecastDuration(eta.high_seconds)})`;
}

function queueForecastDetail(job, phone) {
    const help = {
        held: 'В «Запусках» откройте «Нужна помощь» и выберите этот сценарий.',
        parked: 'Запуск ещё не начался. Чтобы он попал в очередь, продолжите серию.',
        cancelling: 'Дождитесь завершения остановки перед повторным запуском.',
    };
    const hints = [];
    if (help[job.status]) hints.push(help[job.status]);
    else if (job.reason && job.reason !== phone.reason) hints.push(job.reason + '.');
    else if (job.status === 'queued') hints.push('Запуск начнётся, когда телефон будет готов.');
    else if (job.status === 'running') hints.push('Текущий шаг виден в карточке запуска.');
    if (job.sample_count > 0) hints.push('Выборка: ' + job.sample_count + '.');
    if (job.observed_duration) {
        const {low_seconds,high_seconds} = job.observed_duration;
        hints.push('Длительности: ' + queueForecastDuration(low_seconds) + '–' + queueForecastDuration(high_seconds) + '.');
    }
    return esc(hints.join(' ') || 'Нет данных о ходе запуска.');
}

function queueForecastHtml(data) {
    const states = {idle:'Свободен', busy:'Занят', queued:'Есть очередь', held:'Ждёт решения', parked:'Серия на паузе',
        cancelling:'Останавливается', offline:'Недоступен', unknown:'Состояние неизвестно', blocked:'Заблокирован'};
    const jobs = {queued:'ожидает', running:'выполняется', held:'ждёт решения', parked:'на паузе · не начинался', cancelling:'останавливается'};
    const isFree = d => d.state === 'idle' && !d.blocked && !d.jobs.length;
    const free = data.devices.filter(isFree);
    // Jobs first, then blockers/unknown phones. Only confirmed idle phones fold away.
    const visible = data.devices.filter(d => !isFree(d)).sort((a, b) =>
        Number(Boolean(b.jobs.length)) - Number(Boolean(a.jobs.length))
        || Number(Boolean(b.blocked)) - Number(Boolean(a.blocked)));
    const icons = {idle:'check-circle', busy:'play', queued:'timer', held:'pause', parked:'pause',
        cancelling:'stop', offline:'alert-circle', unknown:'info', blocked:'alert-circle'};
    const icon = name => `<svg class="ic" aria-hidden="true"><use href="#i-${name}"/></svg>`;
    // These reasons only repeat the badge. Keep specific blockers visible.
    const repeatedReasons = {held:['Ждёт решения', 'Запуск ждёт решения оператора'],
        cancelling:['Остановка ещё не завершена'], offline:['Телефон недоступен'],
        unknown:['Состояние телефона неизвестно']};
    const sameStatus = {busy:'running', queued:'queued', held:'held', cancelling:'cancelling', parked:'parked'};
    const rows = visible.map(d => {
        const reason = d.reason && !(repeatedReasons[d.state] || []).includes(d.reason)
            && d.reason !== states[d.state] ? d.reason : '';
        return `<li class="queue-phone">
        <div class="queue-phone-heading"><strong>${esc(d.name)}</strong><span class="queue-phone-state">${icon(icons[d.state] || icons.unknown)}${esc(states[d.state] || states.unknown)}</span></div>
        ${reason ? `<p class="queue-phone-reason">${esc(reason)}</p>` : ''}
        ${d.jobs.length ? `<ul class="queue-run-evidence">${d.jobs.map(j => `<li data-id="queue-${esc(j.id)}">
          <details><summary class="queue-run-heading"><span>${esc(j.scenario_name)}</span>${j.status !== sameStatus[d.state] ? `<small>${esc(jobs[j.status] || 'состояние неизвестно')}</small>` : ''}<svg class="ic queue-disclosure-chevron" aria-hidden="true"><use href="#i-right"/></svg></summary>
          <small>${queueForecastDetail(j,d)}</small></details></li>`).join('')}</ul>` : ''}
        ${d.jobs.length && d.eta ? `<p class="queue-phone-estimate">${icon('timer')}${d.parked ? 'Без заданий на паузе' : 'До завершения'}: ${esc(queueForecastEta(d.eta))}</p>` : ''}
      </li>`;
    }).join('');
    const hasCalculation = Boolean(data.eta) || data.devices.some(d => d.eta || d.jobs.some(j => j.observed_duration || j.sample_count > 0));
    const incomplete = !data.eta && data.devices.some(d => d.jobs.some(j => j.status !== 'parked'));
    return `<div class="queue-forecast-overview">
        <span>${icon('timer')}<strong>${esc(data.waiting)}</strong> ожидают</span>
        <span>${icon('play')}<strong>${esc(data.active)}</strong> в работе</span>
        ${data.parked ? `<span>${icon('pause')}<strong>${esc(data.parked)}</strong> на паузе</span>` : ''}
        <span>${icon('alert-circle')}<strong>${esc(data.blocked_devices)}</strong> не готовы</span></div>
      ${data.parked ? '<p class="queue-forecast-note">На паузе: задания ещё не начинались и не учтены в оценке времени.</p>' : ''}
      ${data.eta ? `<p class="queue-forecast-total">${data.parked ? 'Без заданий на паузе' : 'До завершения очереди'}: ${esc(queueForecastEta(data.eta))}</p>`
          : incomplete ? '<p class="queue-forecast-total">Пока нет оценки времени для всей очереди.</p>'
          : data.parked ? '' : '<p class="queue-forecast-total">Запусков в очереди нет.</p>'}
      ${rows ? `<ul class="queue-phone-list">${rows}</ul>` : ''}
      ${free.length ? `<details class="queue-free"><summary>${icon('check-circle')}<span>${esc(t('queue.free_phones'))}</span><strong>${esc(free.length)}</strong><svg class="ic queue-disclosure-chevron" aria-hidden="true"><use href="#i-right"/></svg></summary><ul class="queue-free-phones">${free.map(d => `<li><svg class="ic" aria-hidden="true"><use href="#i-phone"/></svg>${esc(d.name)}</li>`).join('')}</ul></details>` : ''}
      ${!data.devices.length ? '<p>Телефонов пока нет. Подключите устройство в разделе «Ферма».</p>' : ''}
      ${hasCalculation ? `<details class="queue-forecast-method"><summary>${icon('info')}<span>${esc(t('queue.calculation'))}</span><svg class="ic queue-disclosure-chevron" aria-hidden="true"><use href="#i-right"/></svg></summary><ul class="queue-forecast-note"><li>Оценка по 3–30 сопоставимым успешным запускам без вмешательства.</li><li>Показана вся текущая очередь, независимо от фильтров истории.</li><li>Будущие волны и расписания не учтены. Время ориентировочное.</li></ul></details>` : ''}`;
}

async function queueForecastRefresh(force = false) {
    const panel = $('queueForecast'), body = $('queueForecastBody');
    if (!panel?.open || !body || S.view !== 'jobs') return;
    if (queueForecastPending || (!force && Date.now() - queueForecastChecked < 15000)) return;
    const seq = ++queueForecastSeq;
    queueForecastPending = true;
    const status = $('queueForecastStatus'), button = $('queueForecastRefresh');
    status.setAttribute('role', 'status');
    panel.dataset.state = 'loading';
    if (!body.innerHTML) status.textContent = 'Обновляем очередь…';
    // Native disabled blurs the focused control on every refresh.
    button.setAttribute?.('aria-disabled','true');
    const current = () => seq === queueForecastSeq && panel === $('queueForecast')
        && body === $('queueForecastBody') && panel.open && S.view === 'jobs';
    try {
        const data = await api('/api/queue-forecast');
        if (!current()) return;
        if (data?.basis !== 'retained_clean_runs' || !Array.isArray(data.devices)) throw Error('invalid response');
        panel.dataset.state = 'ready';
        setHTML(body, queueForecastHtml(data));
        status.textContent = `Снимок на ${new Date(data.checked_at * 1000).toLocaleTimeString('ru-RU')}`;
    } catch (e) {
        if (current()) {
            panel.dataset.state = 'error';
            setHTML(body, '');
            status.textContent = t('queue.load_error');
            status.setAttribute('role', 'alert');
        }
    } finally {
        if (seq === queueForecastSeq) {
            queueForecastPending = false;
            queueForecastChecked = Date.now();
            if (button === $('queueForecastRefresh')) button.removeAttribute?.('aria-disabled');
        }
    }
}
