/* Смены — запуск сценария по расписанию («Запуски» → «Расписание»).

   Каждому телефону сервер сам раздаёт свои моменты внутри окна, не ближе
   20 минут друг к другу, — телефоны не стартуют разом. Здесь список смен,
   форма и точное время по телефонам. */

const SCH = {items: [], loaded: false, open: new Set(), plans: {}, timer: null,
    loadSeq: 0, revision: 0, planSeq: {}};
const SCH_POLL_MS = 15000;
const SCH_DAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const SCH_STATUS = {wait: 'Ожидает', started: 'Запущен', skipped: 'Пропущен', unknown: 'Исход неизвестен'};

async function loadSchedules() {
    const seq = ++SCH.loadSeq, revision = SCH.revision;
    const current = () => seq === SCH.loadSeq && revision === SCH.revision;
    try {
        const items = await api('/api/schedules');
        if (!current()) return;
        SCH.items = items;
        SCH.loaded = true;
    } catch (e) {
        if (!current()) return;
        if (!SCH.loaded) setHTML($('schList'), emptyBig({
            art: 'job', title: t('common.load_error'), text: t('common.load_error_hint'),
            action: {label: t('common.retry'), icon: 'refresh', onClick: 'loadSchedules()'},
        }));
        return;
    }
    renderSchedules();
    /* Открытые планы освежаем вместе со списком: статусы «ждёт → запущен»
       меняются сами по себе. */
    SCH.open.forEach(id => schLoadPlan(id));
}

function schEnsurePolling() {
    if (SCH.timer) return;
    SCH.timer = setInterval(() => {
        if (S.view === 'schedule' && !document.hidden) loadSchedules();
    }, SCH_POLL_MS);
}

function schShow() {
    schEnsurePolling();
    loadSchedules();
}

/* До суток показываем длительность, дальше — дату сервера расписания. */
function schWhen(ts, serverLabel) {
    if (!ts) return '';
    const minutes = Math.max(0, Math.ceil((ts - Date.now() / 1000) / 60));
    if (minutes < 1) return 'вот-вот';
    if (minutes < 60) return `через ${minutes} мин`;
    if (minutes < 1440) {
        const hours = Math.floor(minutes / 60), rest = minutes % 60;
        return `через ${hours} ч${rest ? ` ${rest} мин` : ''}`;
    }
    return serverLabel || `через ${Math.ceil(minutes / 1440)} дн.`;
}

function schTargetText(t) {
    if (t.kind === 'group') return `группа «${esc(t.value)}»`;
    if (t.kind === 'tag') return `тег «${esc(t.value)}»`;
    if (t.kind === 'serials') return `${t.value.length} выбранных телефонов`;
    return 'все телефоны';
}

function schDaysText(days) {
    if (days.length === 7) return 'каждый день';
    if (days.join() === '0,1,2,3,4') return 'по будням';
    if (days.join() === '5,6') return 'по выходным';
    return days.map(d => SCH_DAYS[d]).join(', ');
}

function renderSchedules() {
    const box = $('schList');
    /* Пустой экран уже предлагает «Новая смена» по центру: вторая такая же
       кнопка в углу — просто повтор. */
    $('btnSchNew').hidden = !SCH.items.length;
    if (!SCH.loaded) return;
    if (!SCH.items.length) {
        setHTML(box, emptyBig({
            art: 'job',
            title: 'Расписаний пока нет',
            text: t('schedule.empty_hint'),
            action: {label: 'Добавить расписание', icon: 'plus', onClick: 'schEdit()'},
        }));
        return;
    }
    setHTML(box, `<div class="sch-layout">${schOverviewHtml(SCH.items)}<div class="sch-cards">${SCH.items.map(schCardHtml).join('')}</div></div>`);
    schRefreshWhen();
}

function schOverviewHtml(items) {
    if (!items.length) return '';
    const enabled = items.filter(s => s.enabled);
    const upcoming = enabled.filter(s => !s.scenario_missing && Number.isFinite(s.next_at) && s.next_at > 0)
        .sort((a, b) => a.next_at - b.next_at).slice(0, 4);
    const attention = enabled.filter(s => s.scenario_missing || !s.next_at);
    const paused = !enabled.length;
    const title = paused ? 'Все расписания выключены' : upcoming.length ? `Включено ${enabled.length} из ${items.length}` : 'Ближайших запусков пока нет';
    const recovery = attention[0] || items.find(s => !s.scenario_missing) || items[0];
    return `<aside class="sch-overview" aria-labelledby="schOverviewTitle" data-state="${paused ? 'paused' : upcoming.length ? 'planned' : 'attention'}">
      <div class="sch-overview-copy"><h3 id="schOverviewTitle">${title}</h3>
        ${upcoming.length ? `<p class="sch-overview-caption">${esc(schTimezoneLabel())}</p>`
            : `<p>${paused ? 'Откройте расписание, проверьте время и телефоны. Включить его можно после настройки.' : 'Проверьте сценарий и выбранные телефоны в настройках расписания.'}</p>`}
      </div>
      ${upcoming.length ? `<ol class="sch-upcoming">${upcoming.slice(0, 1).map(s => `<li>
        <button class="sch-upcoming-row" onclick="schViewPlan('${esc(s.id)}')">
          <span class="sch-upcoming-time">Ближайший: ${s.next_label ? `<time datetime="${new Date(s.next_at * 1000).toISOString()}">${esc(s.next_label)}</time>` : `<span class="sch-when" data-at="${s.next_at}" data-label=""></span>`}</span>
          <b>${esc(s.name)}</b>
        </button></li>`).join('')}</ol>`
        : paused ? '' : `<div class="sch-overview-recovery"><span>${esc(recovery.name)}</span><button class="sm" onclick="schEdit('${esc(recovery.id)}')"><svg class="ic" aria-hidden="true"><use href="#i-pencil"/></svg>Изменить расписание</button></div>`}
      ${upcoming.length && attention.length ? `<div class="sch-overview-attention"><p>Требуют настройки: ${attention.length}</p><button class="sm" onclick="schEdit('${esc(attention[0].id)}')">Проверить расписание</button></div>` : ''}
    </aside>`;
}

function schViewPlan(id) {
    if (!SCH.items.some(s => s.id === id)) return;
    if (!SCH.open.has(id)) schTogglePlan(id);
    const card = [...document.querySelectorAll('#schList .sch-card')].find(el => el.dataset.id === id);
    card?.scrollIntoView({block: 'nearest'});
    card?.querySelector('[aria-controls]')?.focus({preventScroll: true});
}

function schCalendarIcon() {
    return '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 11h18m-13 4h2m4 0h2m-8 3h2"/></svg>';
}

function schRefreshWhen() {
    document.querySelectorAll('#schList .sch-when[data-at]').forEach(node => {
        const when = schWhen(Number(node.dataset.at), node.dataset.label);
        setText(node, when);
        const date = node.parentElement.querySelector('.sch-date');
        if (date) setText(date, when === node.dataset.label ? '' : node.dataset.label);
    });
}

function schCardHtml(s) {
    const open = SCH.open.has(s.id);
    /* «через 12 мин» меняется сам по себе — в разметке только момент, текст
       вписывает schRefreshWhen(). Иначе список пересобирался бы каждый опрос
       и сбрасывал взведённое «Удалить» и фокус. */
    const hasNext = s.enabled && !s.scenario_missing && s.next_at;
    const next = s.scenario_missing
        ? t('schedule.choose_scenario') : t('schedule.no_phones');
    const hint = s.scenario_missing
        ? t('schedule.missing_hint') : t('schedule.no_phones_hint');
    const runs = `${s.runs_per_day} ${declOfNum(s.runs_per_day, ['запуск', 'запуска', 'запусков'])}`;
    return `<article class="sch-card" data-id="${esc(s.id)}" data-state="${s.scenario_missing ? 'attention' : s.enabled ? 'enabled' : 'paused'}">
      <div class="sch-head">
        <span class="sch-mark">${schCalendarIcon()}</span>
        <button type="button" class="sch-card-open" onclick="schTogglePlan('${esc(s.id)}')" aria-expanded="${open}" aria-controls="schPlan-${esc(s.id)}">
          <span class="sch-title"><b>${esc(s.name)}</b>
            <span class="dim">${esc(s.scenario_name)}${s.scenario_missing ? ' <em class="sch-bad">— сценарий удалён</em>' : ''}</span></span>
          <span class="sch-card-open-label">${open ? 'Скрыть план' : 'План и действия'} <svg class="ic" aria-hidden="true"><use href="#i-${open ? 'up' : 'down'}"/></svg></span>
        </button>
        <p class="sch-meta"><span>${schTargetText(s.target)}</span><span aria-hidden="true">·</span><span title="${esc(t('schedule.per_phone'))}">${runs} на телефон в день</span></p>
      </div>
      ${s.enabled || s.scenario_missing ? `<div class="sch-next${hasNext ? '' : ' dim'}${s.scenario_missing ? ' sch-needs-attention' : ''}">
        ${hasNext ? `<span>${esc(t('schedule.next_run'))}</span><b class="sch-when" data-at="${esc(s.next_at)}" data-label="${esc(s.next_label || '')}"></b>${s.next_label ? '<small class="sch-date"></small>' : ''}`
            : `<b>${esc(next)}</b><small>${esc(hint)}</small>`}
      </div>` : ''}
      <div class="sch-timing"><span class="sch-window" title="${esc(schTimezoneLabel())}">${esc(s.window.from)}–${esc(s.window.to)}</span><span>${schDaysText(s.days)}</span></div>
      <div class="sch-acts">
        <label class="sch-toggle" title="${s.enabled ? 'Выключить расписание' : 'Включить расписание'}">
          <span class="sch-switch"><input type="checkbox" ${s.enabled ? 'checked' : ''} onchange="schToggle('${esc(s.id)}', this)"
                 aria-label="Расписание «${esc(s.name)}»"><span></span></span>
          <span>${esc(s.enabled ? t('schedule.enabled') : t('schedule.disabled'))}</span></label>
      </div>
      <div class="sch-plan" id="schPlan-${esc(s.id)}"${open ? '' : ' hidden'}><div class="sch-detail-actions"><button class="sm" onclick="schEdit('${esc(s.id)}')"><svg class="ic" aria-hidden="true"><use href="#i-pencil"/></svg>Изменить расписание</button><button class="sm danger" onclick="schDelete('${esc(s.id)}', this)"><svg class="ic" aria-hidden="true"><use href="#i-trash"/></svg><span>Удалить расписание</span></button></div><div id="schPlanContent-${esc(s.id)}">${open ? (SCH.plans[s.id] ? schPlanHtml(SCH.plans[s.id], s.id) : '<div class="skel-list" aria-busy="true"><span class="sk sk-line" style="--w:70%"></span><span class="sk sk-line" style="--w:55%"></span><span class="sk sk-line" style="--w:62%"></span></div>') : ''}</div></div>
    </article>`;
}

async function schToggle(id, input) {
    input.disabled = true;
    SCH.revision++;
    try {
        const s = await post(`/api/schedules/${encodeURIComponent(id)}/toggle`, {enabled: input.checked});
        SCH.revision++;
        toast(s.enabled ? 'расписание включено' : 'расписание выключено', 'ok');
        await loadSchedules();
    } catch (e) {
        input.checked = !input.checked;
        toast(e.message, 'bad');
    } finally {
        input.disabled = false;
    }
}

async function schDelete(id, btn) {
    if (!armConfirm(btn, 'Точно удалить?')) return;
    btn.disabled = true;
    SCH.revision++;
    try {
        await api(`/api/schedules/${encodeURIComponent(id)}`, {method: 'DELETE'});
        SCH.revision++;
        SCH.open.delete(id);
        delete SCH.plans[id];
        toast('расписание удалено', 'ok');
        await loadSchedules();
    } catch (e) {
        btn.disabled = false;
        toast(e.message, 'bad');
    }
}

/* ------------------------------------------------------------- план дня */

function schTogglePlan(id) {
    const focused = document.activeElement?.closest?.('.sch-card')?.dataset.id === id;
    if (SCH.open.has(id)) SCH.open.delete(id);
    else {
        SCH.open.add(id);
        schLoadPlan(id);
    }
    renderSchedules();
    if (focused) [...document.querySelectorAll('#schList .sch-card')]
        .find(card => card.dataset.id === id)?.querySelector('.sch-card-open')?.focus({preventScroll: true});
}

async function schLoadPlan(id) {
    const seq = SCH.planSeq[id] = (SCH.planSeq[id] || 0) + 1, revision = SCH.revision;
    const current = () => seq === SCH.planSeq[id] && revision === SCH.revision
        && SCH.open.has(id) && SCH.items.some(s => s.id === id);
    try {
        const plan = await api(`/api/schedules/${encodeURIComponent(id)}/plan`);
        if (!current()) return;
        SCH.plans[id] = plan;
    } catch (e) {
        if (!current()) return;
        SCH.plans[id] = {error: e.message};
    }
    setHTML($('schPlanContent-' + id), schPlanHtml(SCH.plans[id], id));
}

function schReviewButton(id, item) {
    if (!id) return '';
    if (item.reviewed_at) return '<small>Следующие запуски разрешены. Прошлый исход не подтверждён.</small>';
    const ref = JSON.stringify({date:item.date, serial:item.serial, at:item.at});
    return `<div class="sch-review-action"><small>Этот запуск не повторится. Разрешение действует только на следующие запуски.</small>
      <button class="sm" data-review="${esc(ref)}" onclick="schReviewUnknown('${esc(id)}', this)">Разрешить следующие запуски</button>
      <small class="sch-bad" role="alert" hidden></small></div>`;
}

async function schReviewUnknown(id, btn) {
    if (!armConfirm(btn, 'Разрешить будущие запуски?')) return;
    btn.disabled = true;
    const error = btn.parentElement.querySelector('[role="alert"]');
    if (error) error.hidden = true;
    SCH.revision++;
    try {
        SCH.plans[id] = await post(`/api/schedules/${encodeURIComponent(id)}/unknown/review`, JSON.parse(btn.dataset.review));
        SCH.revision++;
        setHTML($('schPlanContent-' + id), schPlanHtml(SCH.plans[id], id));
        await loadSchedules();
    } catch (e) {
        btn.disabled = false;
        if (error) { error.textContent = e.message; error.hidden = false; }
    }
}

function schUnresolvedHtml(items, id) {
    if (!items?.length) return '';
    return `<section class="sch-unresolved" role="status" aria-label="Запуски с неизвестным исходом">
      <strong>Нужно проверить результат</strong>
      <p>До проверки новые запуски на этих телефонах приостановлены.</p>
      <ul>${items.map(item => `<li><b>${esc(item.name || item.serial)}</b>
        <time datetime="${esc(new Date(item.at * 1000).toISOString())}">${esc(new Date(item.at * 1000).toLocaleString('ru-RU', {day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit'}))}</time>
        <small>${esc(item.note || 'Исход передачи задачи неизвестен.')}</small>${schReviewButton(id,item)}</li>`).join('')}</ul>
      <button class="sm" onclick="showView('jobs')">Открыть историю запусков</button>
    </section>`;
}

function schPlanHtml(p, id) {
    if (p.error) return `<p class="sch-bad" role="alert">${esc(p.error)}</p>${id ? `<button class="sm" onclick="schLoadPlan('${esc(id)}')">${esc(t('common.retry'))}</button>` : ''}`;
    const unresolved = schUnresolvedHtml(p.unresolved, id);
    if (!p.working) return unresolved + '<p class="dim">Сегодня запусков по этому расписанию нет.</p>';
    if (!p.phones.length) return unresolved + '<p class="dim">В этом расписании сейчас нет телефонов.</p>';
    const paused = p.enabled === false;
    const statusText = status => paused && status === 'wait' ? 'Не запустится' : SCH_STATUS[status] || 'Нет данных';
    const total = p.phones.reduce((n, ph) => n + ph.slots.length, 0);
    const rows = p.phones.map(ph => `<li class="sch-plan-phone">
        <div class="sch-plan-device"><svg class="ic" aria-hidden="true"><use href="#i-phone"/></svg><strong>${esc(ph.name)}${ph.online ? '' : '<span class="sch-plan-offline">офлайн</span>'}</strong></div>
        <ul class="sch-plan-times">${ph.slots.map(sl => {
            const time = sl.time || new Date(sl.at * 1000).toLocaleTimeString('ru-RU', {hour: '2-digit', minute: '2-digit'});
            const icon = paused && sl.status === 'wait' ? 'pause' : ({wait:'timer', started:'play', skipped:'x', unknown:'alert'}[sl.status] || 'info');
            return `<li data-st="${esc(sl.status)}"><time datetime="${esc(new Date(sl.at * 1000).toISOString())}">${esc(time)}</time>
              <span class="sch-slot-status"><svg class="ic" aria-hidden="true"><use href="#i-${icon}"/></svg>${esc(statusText(sl.status))}</span>${sl.note ? `<small>${esc(sl.note)}</small>` : ''}${sl.status === 'unknown' ? schReviewButton(id, {...sl, date:p.date, serial:ph.serial}) : ''}${sl.job ? `<a class="sch-slot-report" href="/api/jobs/${encodeURIComponent(sl.job)}/report.html" target="_blank" rel="noopener" aria-label="Отчёт запуска: ${esc(ph.name)}">Отчёт запуска ↗</a>` : ''}</li>`;
        }).join('')}</ul>
      </li>`).join('');
    return `${unresolved}<div class="sch-plan-heading"><b><svg class="ic" aria-hidden="true"><use href="#i-timer"/></svg>${esc(t('schedule.plan_today'))}</b>
        ${paused ? '<span class="sch-plan-paused"><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5v14M15 5v14"/></svg>Выключено</span>' : ''}
        <span class="sch-plan-zone">${esc(schTimezoneLabel())}</span></div>
      <ul class="sch-plan-phones" aria-label="${esc(t('schedule.plan_hint'))} ${esc(t('schedule.plan_total', {n: total}))}">${rows}</ul>`;
}

/* ---------------------------------------------------------------- форма */

function schDeviceTags() {
    const all = new Set();
    S.devices.forEach(d => (d.tags || []).forEach(t => all.add(t)));
    return [...all].sort((a, b) => a.localeCompare(b, 'ru'));
}

function schDeviceGroups() {
    return [...new Set(S.devices.map(d => d.group).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'ru'));
}

function schTimezoneLabel() {
    return S.scheduleTimezone ? t('schedule.timezone', {zone: S.scheduleTimezone}) : t('schedule.server_time');
}

function schEdit(id, scenarioKey) {
    const s = id ? SCH.items.find(x => x.id === id) : null;
    if (!s && !S.scenarios.length) return toast('сначала создайте сценарий', 'bad');
    const cur = s || {name: '', scenario: scenarioKey || S.scenario || S.scenarios[0].key, params: {}, target: {kind: 'all', value: null},
        days: [0, 1, 2, 3, 4, 5, 6], window: {from: '10:00', to: '14:00'}, runs_per_day: 1};
    const groups = schDeviceGroups(), tags = schDeviceTags();
    const kind = cur.target.kind;
    const sel = cur.target.kind === 'serials' ? new Set(cur.target.value) : new Set();
    $('mTitle').textContent = s ? 'Изменить расписание' : 'Добавить расписание';
    $('mBody').innerHTML = `<div class="sch-form" id="schForm" data-id="${esc(id || '')}" oninput="schScopeRender()" onchange="schScopeRender()">
      <section class="sch-form-section sch-form-scenario"><h3>Что запускать</h3>
      <label class="bulk-row">Название <input id="schName" value="${esc(cur.name)}" placeholder="например, «Утренний прогрев»" autocomplete="off"></label>
      <label class="bulk-row">Сценарий <select id="schScen" onchange="schParamsRender()">${!S.scenarios.some(x => x.key === cur.scenario)
          ? `<option value="${esc(cur.scenario)}" selected disabled>${esc(t('schedule.scenario_missing', {name: cur.scenario_name || cur.scenario}))}</option>` : ''}${S.scenarios.map(x =>
          `<option value="${esc(x.key)}"${x.key === cur.scenario ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}</select></label>
      <div class="sch-params" id="schParams"></div></section>
      <section class="sch-form-section sch-form-target"><h3>На каких телефонах</h3>
      <div class="bulk-row">
        <div class="seg sch-kind" role="radiogroup" aria-label="На каких телефонах">
          ${[['all', 'Все'], ['group', 'Группа'], ['tag', 'Тег'], ['serials', 'Выбрать']].map(([k, w]) =>
              `<button type="button" class="sm${k === kind ? ' on' : ''}" role="radio" aria-checked="${k === kind}"
                       data-kind="${k}" onclick="schKind('${k}')">${w}</button>`).join('')}
        </div>
        <select id="schGroup" ${kind === 'group' ? '' : 'hidden'} aria-label="Группа">${kind === 'group' && !groups.includes(cur.target.value)
            ? `<option value="${esc(cur.target.value)}" selected>${esc(t('schedule.group_missing', {name: cur.target.value}))}</option>` : ''}${groups.length
            ? groups.map(g => `<option${kind === 'group' && cur.target.value === g ? ' selected' : ''}>${esc(g)}</option>`).join('')
            : '<option value="">групп пока нет</option>'}</select>
        <select id="schTag" ${kind === 'tag' ? '' : 'hidden'} aria-label="Тег">${kind === 'tag' && !tags.includes(cur.target.value)
            ? `<option value="${esc(cur.target.value)}" selected>${esc(t('schedule.tag_missing', {name: cur.target.value}))}</option>` : ''}${tags.length
            ? tags.map(t => `<option${kind === 'tag' && cur.target.value === t ? ' selected' : ''}>${esc(t)}</option>`).join('')
            : '<option value="">тегов пока нет</option>'}</select>
        <div class="sch-phones" id="schPhones" tabindex="-1" ${kind === 'serials' ? '' : 'hidden'}>${S.devices.map(d =>
            `<label class="sch-phone-choice"><input type="checkbox" value="${esc(d.serial)}"${sel.has(d.serial) ? ' checked' : ''}><svg class="ic" aria-hidden="true"><use href="#i-phone"/></svg><span><b>${esc(d.name || d.serial)}</b><small>${d.online ? 'В сети' : 'Не в сети'}${d.group ? ` · ${esc(d.group)}` : ''}</small></span></label>`).join('')
            || '<span class="dim">телефонов не видно</span>'}</div>
      </div></section>
      <section class="sch-form-section sch-form-timing"><div class="sch-form-timing-head"><h3>Когда запускать</h3><span class="sch-hint dim" id="schTimezone">${esc(schTimezoneLabel())}</span></div>
      <div class="bulk-row">Дни
        <div class="sch-days" id="schDays" tabindex="-1" role="group" aria-label="Дни недели">${SCH_DAYS.map((w, i) =>
            `<button type="button" class="sm${cur.days.includes(i) ? ' on' : ''}" aria-pressed="${cur.days.includes(i)}"
                     data-day="${i}" onclick="schDay(this)">${w}</button>`).join('')}</div>
      </div>
      <div class="sch-inline">
        <label class="bulk-row">С <input type="time" id="schFrom" value="${esc(cur.window.from)}"></label>
        <label class="bulk-row">До <input type="time" id="schTo" value="${esc(cur.window.to)}"></label>
        <label class="bulk-row">Раз в день <input type="number" id="schRuns" min="1" max="10" value="${cur.runs_per_day}"></label>
      </div>
      </section>
      <p class="sch-scope" id="schScope" role="status" aria-live="polite"></p>
      <details class="sch-explainer"><summary>${esc(t('schedule.how_it_runs'))}</summary>
        <ul>${[['dices', 'hint_timing'], ['timer', 'hint_interval'], ['phone', 'hint_targets'], ['info', 'hint_skips']].map(([icon, key]) =>
            `<li><svg class="ic" aria-hidden="true"><use href="#i-${icon}"/></svg><span>${esc(t('schedule.' + key))}</span></li>`).join('')}</ul>
      </details>
      <p class="sch-error" id="schFormError" role="alert" hidden></p>
    </div>`;
    $('mActs').innerHTML = `<button class="primary" id="schSave" onclick="schSave(this)">${s ? 'Сохранить' : 'Добавить расписание'}</button>`;
    SCH.formParams = {scenario: cur.scenario, values: cur.params || {}};
    schParamsRender();
    schScopeRender();
    openModal();
    $('schName').focus();
}

/* Настройки выбранного сценария. Сохранённые значения смены подставляем
   только для её же сценария: у другого сценария поля другие. */
function schParamsRender() {
    const key = $('schScen').value;
    const sc = S.scenarios.find(x => x.key === key);
    disableWithReason($('schSave'), !sc || $('schForm')?.dataset.saving === 'true', t('schedule.choose_scenario'));
    const values = SCH.formParams && SCH.formParams.scenario === key ? SCH.formParams.values : null;
    const html = paramsFormHtml(sc, values, 'schp_');
    $('schParams').innerHTML = html ? `<div class="sch-params-h">Настройки сценария</div>${html}` : '';
}

function schKind(kind) {
    document.querySelectorAll('#schForm .sch-kind button').forEach(b => {
        const on = b.dataset.kind === kind;
        b.classList.toggle('on', on);
        b.setAttribute('aria-checked', on);
    });
    $('schGroup').hidden = kind !== 'group';
    $('schTag').hidden = kind !== 'tag';
    $('schPhones').hidden = kind !== 'serials';
    schScopeRender();
}

function schDay(btn) {
    const on = !btn.classList.contains('on');
    btn.classList.toggle('on', on);
    btn.setAttribute('aria-pressed', on);
    schScopeRender();
}

function schScopeRender() {
    const box = $('schScope'), form = $('schForm');
    if (!box || !form) return;
    const kind = form.querySelector('.sch-kind .on')?.dataset.kind || 'all';
    const count = kind === 'serials' ? form.querySelectorAll('#schPhones input:checked').length
        : S.devices.filter(d => kind === 'group' ? d.group === $('schGroup').value
            : kind === 'tag' ? (d.tags || []).includes($('schTag').value) : true).length;
    const days = form.querySelectorAll('.sch-days .on').length;
    const runs = Number($('schRuns').value);
    box.textContent = t('schedule.scope', {n: count,
        runs: Number.isInteger(runs) && runs >= 1 && runs <= 10 && days ? count * runs : 0});
}

async function schSave(btn) {
    if (btn.disabled || $('schForm')?.dataset.saving === 'true') return;
    if (!S.scenarios.some(x => x.key === $('schScen').value)) {
        disableWithReason(btn, true, t('schedule.choose_scenario'));
        return toast(t('schedule.choose_scenario'), 'bad');
    }
    const form = $('schForm');
    const id = form.dataset.id;
    const kind = (form.querySelector('.sch-kind button.on') || {}).dataset?.kind || 'all';
    const value = kind === 'group' ? $('schGroup').value
        : kind === 'tag' ? $('schTag').value
        : kind === 'serials' ? [...form.querySelectorAll('#schPhones input:checked')].map(i => i.value)
        : null;
    const data = {
        name: $('schName').value.trim(),
        scenario: $('schScen').value,
        params: paramsRead(S.scenarios.find(x => x.key === $('schScen').value), 'schp_'),
        target: {kind, value},
        days: [...form.querySelectorAll('.sch-days button.on')].map(b => +b.dataset.day),
        window: {from: $('schFrom').value, to: $('schTo').value},
        runs_per_day: Number($('schRuns').value),
    };
    const errors = [
        [!data.name, 'schName', t('schedule.name_required')],
        [kind === 'group' && !value, 'schGroup', t('schedule.group_required')],
        [kind === 'tag' && !value, 'schTag', t('schedule.tag_required')],
        [kind === 'serials' && !value.length, 'schPhones', t('schedule.phones_required')],
        [!data.days.length, 'schDays', t('schedule.days_required')],
        [!data.window.from || !data.window.to || data.window.from >= data.window.to, 'schTo', t('schedule.window_invalid')],
        [!Number.isInteger(data.runs_per_day) || data.runs_per_day < 1 || data.runs_per_day > 10, 'schRuns', t('schedule.runs_invalid')],
    ];
    form.querySelectorAll('[aria-invalid="true"]').forEach(el => {
        el.removeAttribute('aria-invalid');
        el.removeAttribute('aria-describedby');
    });
    const errorBox = $('schFormError');
    if (errorBox) { errorBox.hidden = true; errorBox.textContent = ''; }
    const invalid = errors.find(([bad]) => bad);
    if (invalid) {
        const field = $(invalid[1]);
        field.setAttribute('aria-invalid', 'true');
        field.setAttribute('aria-describedby', 'schFormError');
        if (errorBox) {
            errorBox.hidden = false;
            errorBox.textContent = invalid[2];
            (field.closest('label') || field).insertAdjacentElement('afterend', errorBox);
        }
        field.focus();
        return;
    }
    btn.disabled = true;
    form.dataset.saving = 'true';
    SCH.revision++;
    try {
        if (id) {
            await api(`/api/schedules/${encodeURIComponent(id)}`, {
                method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
            });
        } else {
            await post('/api/schedules', data);
        }
        SCH.revision++;
        if ($('schForm') === form && $('modal').classList.contains('on')) closeModal();
        toast(id ? 'расписание сохранено' : 'расписание добавлено', 'ok');
        delete SCH.plans[id];
        await loadSchedules();
    } catch (e) {
        if ($('schForm') === form && errorBox) {
            errorBox.hidden = false;
            errorBox.textContent = e.message;
            form.appendChild(errorBox);
        } else toast(e.message, 'bad');
    } finally {
        delete form.dataset.saving;
        btn.disabled = false;
    }
}

window.schShow = schShow;
window.schEdit = schEdit;
