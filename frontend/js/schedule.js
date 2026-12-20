/* Смены — запуск сценария по расписанию («Запуски» → «Расписание»).

   Каждому телефону сервер сам раздаёт свои моменты внутри окна, не ближе
   20 минут друг к другу, — телефоны не стартуют разом. Здесь список смен,
   форма и точное время по телефонам. */

const SCH = {items: [], loaded: false, open: new Set(), grouped: new Set(), plans: {}, timer: null,
    loadSeq: 0, revision: 0, planSeq: {}, query: '', filter: 'all', page: 0, visible: new Set()};
const SCH_PAGE = 12;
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
    schShowPage(true);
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

function schState(s) {
    if (s.scenario_missing || (s.enabled && !(Number.isFinite(s.next_at) && s.next_at > 0))) return 'issues';
    return s.enabled ? 'active' : 'paused';
}

function schWords(query) {
    return query.toLowerCase().trim().split(/\s+/).filter(Boolean);
}

function schPhoneText(d) {
    return [d.name, d.serial, d.group, ...(d.tags || [])].join(' ').toLowerCase();
}

/* Оставшиеся после поиска по самой смене слова должны описывать один
   телефон. «Каталог Pixel» не склеивается из двух разных устройств. */
function schMatches(s, words, phones) {
    if (!words.length) return true;
    const {kind, value} = s.target;
    const text = [s.name, s.scenario_name, s.scenario, kind === 'serials' ? '' : value].join(' ').toLowerCase();
    const rest = words.filter(word => !text.includes(word));
    if (!rest.length) return true;
    const matches = text => rest.every(word => text.includes(word));
    if (kind === 'serials') return value.some(serial => matches(phones.get(serial)?.text || serial.toLowerCase()));
    for (const {d, text} of phones.values()) {
        if (kind === 'group' && d.group !== value) continue;
        if (kind === 'tag' && !d.tags?.includes(value)) continue;
        if (matches(text)) return true;
    }
    return false;
}

function schFiltered() {
    const words = schWords(SCH.query);
    const phones = words.length && new Map((S.devices || []).map(d => [d.serial, {d, text: schPhoneText(d)}]));
    const counts = {all:0, active:0, paused:0, issues:0};
    // The week graph and the day filters count the same schedules.
    const weekState = SCH.items.every(s => schState(s) === 'paused') ? 'paused' : 'active';
    const weekdays = Array(7).fill(0);
    const items = SCH.items.filter(s => {
        if (!schMatches(s, words, phones)) return false;
        const state = schState(s);
        counts.all++;
        counts[state]++;
        if (state === weekState) for (const day of s.days || []) weekdays[day]++;
        if (SCH.filter.startsWith('day')) return state === weekState && s.days?.includes(Number(SCH.filter.slice(3)));
        return SCH.filter === 'all' || SCH.filter === state;
    });
    return {items, counts, weekdays};
}

function schToolsRender(counts, n, weekdays) {
    const tools = $('schTools');
    if (!tools) return;
    tools.hidden = SCH.items.length <= 6 && !SCH.query && SCH.filter === 'all';
    if (tools.hidden) return;
    const labels = {all:t('schedule.filter_all'),active:t('schedule.filter_active'),
        paused:t('schedule.filter_paused'),issues:t('schedule.filter_issues')};
    SCH_DAYS.forEach((day,i) => { labels['day'+i] = day; });
    if (!$('schFind')) setHTML(tools, `<div class="sch-tools">
      <label class="sch-search"><svg class="ic" aria-hidden="true"><use href="#i-search"/></svg>
        <input id="schFind" autocomplete="off" spellcheck="false" type="search" aria-label="${esc(t('schedule.search'))}"
          placeholder="${esc(t('schedule.search_short'))}" oninput="schSetFilter(this.value, $('schFilter').value)"></label>
      <select id="schFilter" aria-label="${esc(t('schedule.status'))}" onchange="schSetFilter($('schFind').value,this.value)">
        ${Object.keys(labels).map(key => `<option value="${key}"></option>`).join('')}</select>
      <div class="sch-pagination">
        <span id="schCount" role="status"></span>
        <button type="button" class="sm" id="schPrev" aria-label="${esc(t('schedule.previous'))}" onclick="schPage(-1)"><svg class="ic" aria-hidden="true"><use href="#i-left"/></svg></button>
        <button type="button" class="sm" id="schNext" aria-label="${esc(t('schedule.forward'))}" onclick="schPage(1)"><svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></button>
      </div></div>`);
    if ($('schFind').value !== SCH.query) $('schFind').value = SCH.query;
    for (const o of $('schFilter').options)
        setText(o, `${labels[o.value]} · ${o.value.startsWith('day') ? weekdays[Number(o.value.slice(3))] : counts[o.value]}`);
    $('schFilter').value = SCH.filter;
    const first = SCH.page * SCH_PAGE + 1, last = Math.min(n, first + SCH_PAGE - 1);
    setText($('schCount'), n > SCH_PAGE ? t('schedule.range', {first,last,total:n}) : t('schedule.results',{n}));
    $('schPrev').hidden = $('schNext').hidden = n <= SCH_PAGE;
    $('schPrev').setAttribute('aria-disabled', String(!SCH.page));
    $('schNext').setAttribute('aria-disabled', String(last >= n));
}

function schSetFilter(query = '', filter = 'all') {
    Object.assign(SCH, {query, filter, page:0});
    schShowPage();
    $('schList').scrollTop = 0;
}

function schPage(delta) {
    const next = SCH.page + delta;
    if (next < 0 || next * SCH_PAGE >= schFiltered().items.length) return;
    SCH.page = next;
    schShowPage();
    $('schList').scrollTop = 0;
}

function schCurrentPage() {
    const {items, counts, weekdays} = schFiltered();
    SCH.page = Math.max(0, Math.min(SCH.page, Math.ceil(items.length / SCH_PAGE) - 1));
    const page = items.slice(SCH.page * SCH_PAGE, (SCH.page + 1) * SCH_PAGE);
    return {page, counts, weekdays, total:items.length};
}

function schShowPage(refresh = false) {
    const data = schCurrentPage();
    const previous = SCH.visible;
    SCH.visible = new Set(data.page.map(s => s.id));
    renderSchedules(data);
    // Обновляем только открытые планы текущей страницы.
    for (const id of SCH.visible) {
        if (SCH.open.has(id) && (refresh || !previous.has(id))) schLoadPlan(id);
    }
}

function renderSchedules({page, counts, weekdays, total} = schCurrentPage()) {
    const box = $('schList');
    /* Пустой экран уже предлагает «Новая смена» по центру: вторая такая же
       кнопка в углу — просто повтор. */
    $('btnSchNew').hidden = !SCH.items.length;
    if (!SCH.loaded) return;
    if (!SCH.items.length) {
        Object.assign(SCH, {query:'', filter:'all', page:0});
        SCH.visible.clear();
        if ($('schTools')) $('schTools').hidden = true;
        const ready = !!S.scenarios?.length;
        setHTML(box, emptyBig({
            intro: true, image: 'assets/illustrations/schedule-clock.png',
            title: t('schedule.first_title'),
            text: ready ? t('schedule.ready_help') : t('schedule.first_help'),
            action: {label: ready ? t('schedule.novaya_smena') : t('schedule.first_create'),
                icon: ready ? 'plus' : 'scroll', onClick: ready ? 'schEdit()' : "showView('scen')"},
        }));
        return;
    }
    schToolsRender(counts, total, weekdays);
    if (!page.length) {
        setHTML(box, `<div class="sch-no-results"><p>${esc(t('schedule.no_matches'))}</p>
          <button type="button" class="sm" onclick="schSetFilter(); $('schFind').focus()">${esc(t('schedule.reset'))}</button></div>`);
        return;
    }
    const overview = !SCH.query.trim() && SCH.filter === 'all' && !SCH.page ? schOverviewHtml(SCH.items) : '';
    const rows = page.map(s => [s.id, schCardHtml(s)]);
    if (typeof runRowsPaint === 'function' && box.insertAdjacentHTML) {
        setHTML(box, '<div class="sch-layout"><div id="schOverview"></div><div class="sch-cards" id="schCards"></div></div>');
        setHTML($('schOverview'), overview);
        runRowsPaint($('schCards'), rows);
    } else {
        setHTML(box, `<div class="sch-layout">${overview}<div class="sch-cards">${rows.map(row=>row[1]).join('')}</div></div>`);
    }
    schRefreshWhen();
    for (const {id} of page) {
        if (SCH.open.has(id) && SCH.plans[id]) schPaintPlan(id);
    }
}

function schOverviewHtml(items) {
    if (!items.length) return '';
    const enabled = items.filter(s => s.enabled);
    const upcoming = enabled.filter(s => !s.scenario_missing && Number.isFinite(s.next_at) && s.next_at > 0)
        .sort((a, b) => a.next_at - b.next_at).slice(0, 1);
    const attention = items.filter(s=>schState(s)==='issues');
    const paused = !enabled.length && !attention.length;
    const title = paused ? 'Все расписания выключены' : upcoming.length ? `Включено ${enabled.length} из ${items.length}` : 'Ближайших запусков пока нет';
    const recovery = attention[0] || items.find(s => !s.scenario_missing) || items[0];
    return `<aside class="sch-overview" aria-labelledby="schOverviewTitle" data-state="${paused ? 'paused' : upcoming.length ? 'planned' : 'attention'}">
      <div class="sch-overview-copy"><h3 id="schOverviewTitle">${title}</h3>
        ${upcoming.length ? `<p class="sch-overview-caption">${esc(schTimezoneLabel())}</p>`
            : `<p>${paused ? 'Откройте расписание, проверьте телефоны и включите запуск.' : 'Проверьте сценарий и телефоны.'}</p>`}
      </div>
      ${schWeek(paused ? items : enabled.filter(s=>schState(s)==='active'),paused)}
      ${upcoming.length ? `<ol class="sch-upcoming">${upcoming.map(s => `<li>
        <button class="sch-upcoming-row" onclick="schViewPlan('${esc(s.id)}')">
          <span class="sch-upcoming-time">${esc(t('schedule.next_run'))} · ${s.next_label ? `<time datetime="${new Date(s.next_at * 1000).toISOString()}">${esc(s.next_label)}</time>` : `<span class="sch-when" data-at="${s.next_at}" data-label=""></span>`}</span>
          <b>${esc(s.name)}</b>
        </button></li>`).join('')}</ol>`
        : paused ? '' : `<div class="sch-overview-recovery"><span>${esc(recovery.name)}</span><button class="sm" onclick="schEdit('${esc(recovery.id)}')"><svg class="ic" aria-hidden="true"><use href="#i-pencil"/></svg>${esc(t('schedule.edit_short'))}</button></div>`}
      ${upcoming.length && attention.length ? `<div class="sch-overview-attention"><svg class="ic" aria-hidden="true"><use href="#i-alert-circle"/></svg>
        <p>${esc(t('schedule.need_review',{n:attention.length}))}</p>
        <button class="sm" onclick="schSetFilter('', 'issues'); $('schFilter').focus()">${esc(t('schedule.review_list'))}</button></div>` : ''}
    </aside>`;
}

function schViewPlan(id) {
    if (!SCH.items.some(s => s.id === id)) return;
    let index = schFiltered().items.findIndex(s => s.id === id);
    if (index < 0) {
        SCH.query = '';
        SCH.filter = 'all';
        index = SCH.items.findIndex(s => s.id === id);
    }
    SCH.page = Math.floor(index / SCH_PAGE);
    SCH.open.add(id);
    schShowPage(true);
    const card = [...document.querySelectorAll('#schList .sch-card')].find(el => el.dataset.id === id);
    card?.scrollIntoView({block: 'nearest'});
    card?.querySelector('[aria-controls]')?.focus({preventScroll: true});
}

function schDial(window) {
    const minutes = value => { const [h,m] = value.split(':').map(Number); return h*60+m; };
    const start=minutes(window.from), length=(minutes(window.to)-start+1440)%1440||1440;
    const turn=(start/2)%360, sweep=Math.min(100,length/7.2);
    return `<svg viewBox="0 0 42 42" aria-hidden="true" fill="none" stroke="currentColor">
      <circle cx="21" cy="21" r="17" stroke-width="3" opacity=".19"/>
      <circle cx="21" cy="21" r="17" stroke-width="3" pathLength="100" stroke-dasharray="${sweep} 100"
        stroke-linecap="round" transform="rotate(${turn-90} 21 21)"/>
      <path d="M21 21V12" transform="rotate(${turn} 21 21)" stroke-width="2.4" stroke-linecap="round"/>
      <path d="M21 21V9" transform="rotate(${start%60*6} 21 21)" stroke-width="1.6" stroke-linecap="round"/>
      <circle cx="21" cy="21" r="1.6" fill="currentColor"/></svg>`;
}

function schWeek(items,paused){
    // Number of configured rules for each weekday, never a promise of dispatch.
    const counts=SCH_DAYS.map((_,day)=>items.filter(s=>s.days?.includes(day)).length);
    if(!counts.some(Boolean))return '';
    const max=Math.max(...counts);
    return `<div class="sch-week">
        <span>${esc(paused?t('schedule.week_config'):t('schedule.week_active'))}</span>
        <ol>${counts.map((n,i)=>`<li><button type="button" class="sch-day-filter" aria-label="${esc(t('schedule.filter_day',{day:SCH_DAYS[i],n}))}"
          ${n ? `onclick="schSetFilter('', 'day${i}'); $('schFilter').focus()"` : 'disabled'}>
          <b>${n}</b><i aria-hidden="true" style="--load:${Math.round(100*n/max)}%"></i>${SCH_DAYS[i]}</button></li>`).join('')}</ol>
    </div>`;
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
    const state = schState(s), hasNext = state === 'active';
    const empty = state === 'issues' && S.devices?.length && (s.target.kind === 'group'
        ? !S.devices.some(d => d.group === s.target.value)
        : s.target.kind === 'tag' && !S.devices.some(d => d.tags?.includes(s.target.value)));
    const next = s.scenario_missing ? t('schedule.choose_scenario')
        : empty ? t('schedule.no_phones') : t('schedule.no_next');
    const hint = s.scenario_missing ? t('schedule.missing_hint')
        : empty ? t('schedule.no_phones_hint') : t('schedule.check_plan');
    const runs = `${s.runs_per_day} ${declOfNum(s.runs_per_day, ['запуск', 'запуска', 'запусков'])}`;
    const status = state==='issues' ? t('schedule.filter_issues') : s.enabled ? t('schedule.enabled') : t('schedule.filter_paused');
    const period=Number(s.window.from.split(':')[0]);
    const tone=period<6?'night':period<12?'morning':period<18?'day':'evening';
    return `<article class="sch-card" data-id="${esc(s.id)}" data-state="${state === 'issues' ? 'attention' : s.enabled ? 'enabled' : 'paused'}" data-period="${tone}">
      <button type="button" class="sch-card-open" onclick="schTogglePlan('${esc(s.id)}')" aria-expanded="${open}" aria-controls="schPlan-${esc(s.id)}" title="${esc(t('schedule.plan_actions'))}">
        <span class="sch-mark">${schDial(s.window)}</span>
        <span class="sch-title"><b>${esc(s.name)}</b>
          ${s.scenario_name && s.scenario_name!==s.name ? `<span>${esc(s.scenario_name)}</span>` : ''}
          <span class="sch-target">${schTargetText(s.target)}</span>
        </span>
        <span class="sch-next">${hasNext ?
          `<b class="sch-when" data-at="${esc(s.next_at)}" data-label="${esc(s.next_label||'')}"></b><span class="sch-date"></span>`
          : state==='issues' ? `<b>${esc(next)}</b><span>${esc(hint)}</span>`
          : s.preview_label ? `<span>${esc(t('schedule.if_enabled'))}</span><b>${esc(s.preview_label)}</b>` : ''}</span>
        <span class="sch-timing" title="${esc(schTimezoneLabel())}">
          <b>${esc(s.window.from)}–${esc(s.window.to)}</b>
          <span>${esc(schDaysText(s.days))}</span>
          <span>${runs} ${esc(t('schedule.per_device'))}</span>
        </span>
        <span class="sch-status">${esc(status)}</span>
        <svg class="ic sch-chevron" aria-hidden="true"><use href="#i-${open?'up':'down'}"/></svg>
      </button>
      <div class="sch-plan" id="schPlan-${esc(s.id)}"${open ? '' : ' hidden'}>
      <div class="sch-detail-actions">
        <button class="sm" onclick="schEdit('${esc(s.id)}')"><svg class="ic" aria-hidden="true"><use href="#i-pencil"/></svg>${esc(t('schedule.edit_short'))}</button>
        <label class="sch-toggle" title="${s.enabled ? 'Выключить расписание' : 'Включить расписание'}">
          <span class="sch-switch"><input type="checkbox" ${s.enabled ? 'checked' : ''} onchange="schToggle('${esc(s.id)}', this)"
                 aria-label="Расписание «${esc(s.name)}»"><span></span></span>
          <span>${esc(s.enabled ? t('schedule.enabled') : t('schedule.disabled'))}</span></label>
        <button class="sm danger" onclick="schDelete('${esc(s.id)}', this)"><svg class="ic" aria-hidden="true"><use href="#i-trash"/></svg><span>${esc(t('schedule.delete_short'))}</span></button></div><div id="schPlanContent-${esc(s.id)}">${open ? '<div class="skel-list" aria-busy="true"><span class="sk sk-line" style="--w:70%"></span><span class="sk sk-line" style="--w:55%"></span><span class="sk sk-line" style="--w:62%"></span></div>' : ''}</div></div>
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
    schPaintPlan(id);
}

function schPaintPlan(id) {
    const box = $('schPlanContent-' + id);
    if (!box || !SCH.open.has(id)) return;
    const scroll = box.querySelector('.sch-plan-phones')?.scrollTop;
    setHTML(box, schPlanHtml(SCH.plans[id], id));
    const list = box.querySelector('.sch-plan-phones');
    if (list && scroll) list.scrollTop = scroll;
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

function schPlanGroup(id, grouped) {
    if (grouped) SCH.grouped.add(id);
    else SCH.grouped.delete(id);
    const plan = SCH.plans[id], box = $('schPlanContent-' + id);
    if (!plan || !box) return;
    setHTML(box, schPlanHtml(plan, id));
    box.querySelector('select')?.focus({preventScroll: true});
}

function schPlanHtml(p, id) {
    if (p.error) return `<p class="sch-bad" role="alert">${esc(p.error)}</p>${id ? `<button class="sm" onclick="schLoadPlan('${esc(id)}')">${esc(t('common.retry'))}</button>` : ''}`;
    const unresolved = schUnresolvedHtml(p.unresolved, id);
    if (!p.working) return unresolved + '<p class="dim">Сегодня запусков по этому расписанию нет.</p>';
    if (!p.phones.length) return unresolved + '<p class="dim">В этом расписании сейчас нет телефонов.</p>';
    const paused = p.enabled === false;
    const statusText = status => paused && status === 'wait' ? 'Не запустится' : SCH_STATUS[status] || 'Нет данных';
    const total = p.phones.reduce((n, ph) => n + ph.slots.length, 0);
    const grouped = SCH.grouped.has(id);
    const rowsByOrder = grouped ? p.phones : p.phones
        .flatMap(ph => ph.slots.map(sl => ({...ph, slots: [sl]})))
        .sort((a, b) => a.slots[0].at - b.slots[0].at);
    const rows = rowsByOrder.map(ph => `<li class="sch-plan-phone">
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
        ${id && total > 1 ? `<select aria-label="Порядок плана" onchange="schPlanGroup('${esc(id)}', this.value === 'phone')">
          <option value="time">По времени</option><option value="phone" ${grouped ? 'selected' : ''}>По телефону</option></select>` : ''}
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

function schPhoneChoices(selected) {
    const known = new Set(S.devices.map(d => d.serial));
    // Ручное расписание сохраняет даже временно отсутствующие телефоны.
    const absent = [...selected].filter(serial => !known.has(serial)).map(serial => ({serial, absent:true}));
    return [...absent, ...S.devices];
}

function schPhoneSearch() {
    const words = schWords($('schPhoneQuery').value);
    const list = $('schPhones');
    let shown = 0;
    for (const row of list.querySelectorAll('.sch-phone-choice')) {
        row.hidden = !words.every(word => row.dataset.search.includes(word));
        if (!row.hidden) shown++;
    }
    $('schPhoneEmpty').hidden = !!shown;
    list.scrollTop = 0;
    schPhoneCount(shown);
}

function schPhoneCount(shown) {
    const el = $('schPhoneCount');
    if (!el) return;
    const list = $('schPhones');
    const n = shown ?? list.querySelectorAll('.sch-phone-choice:not([hidden])').length;
    const picked = list.querySelectorAll('input:checked').length;
    setText(el, t('schedule.phone_count', {n,picked}));
}

function schEdit(id, scenarioKey) {
    const s = id ? SCH.items.find(x => x.id === id) : null;
    if (!s && !S.scenarios.length) {
        showView('scen');
        if (S.scenariosLoaded && !S.scenariosError) scenarioCreateOpen();
        return;
    }
    const cur = s || {name: '', scenario: scenarioKey || '', params: {}, target: {kind: 'serials', value: []},
        days: [0, 1, 2, 3, 4, 5, 6], window: {from: '10:00', to: '14:00'}, runs_per_day: 1};
    const groups = schDeviceGroups(), tags = schDeviceTags();
    const kind = cur.target.kind;
    const sel = cur.target.kind === 'serials' ? new Set(cur.target.value) : new Set();
    const phones = schPhoneChoices(sel);
    const preset = SCH_PRESETS.findIndex(days => days.join() === cur.days.join());
    const icon = key => `<svg class="ic" aria-hidden="true"><use href="#i-${key}"/></svg>`;
    $('mTitle').textContent = s ? 'Изменить расписание' : 'Добавить расписание';
    $('mBody').innerHTML = `<div class="sch-form" id="schForm" data-id="${esc(id || '')}" oninput="schScopeEdit(event)" onchange="schScopeEdit(event)">
      <section class="sch-form-section sch-form-scenario"><h3>${icon('play')}Что запускать</h3>
      <label class="bulk-row">${esc(t('schedule.name_label'))} <input id="schName" maxlength="80" value="${esc(cur.name)}" placeholder="${esc(t('schedule.example_name'))}" autocomplete="off"></label>
      <label class="bulk-row">${esc(t('schedule.subject'))} <select id="schScen" onchange="schParamsRender()">${!cur.scenario ? '<option value="" selected disabled>Выберите сценарий</option>' : !S.scenarios.some(x => x.key === cur.scenario)
          ? `<option value="${esc(cur.scenario)}" selected disabled>${esc(t('schedule.scenario_missing', {name: cur.scenario_name || cur.scenario}))}</option>` : ''}${S.scenarios.map(x =>
          `<option value="${esc(x.key)}"${x.key === cur.scenario ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}</select></label>
      <div class="sch-params" id="schParams"></div></section>
      <section class="sch-form-section sch-form-target"><h3>${icon('phone')}${esc(t('schedule.target'))}</h3>
      <div class="bulk-row">
        <select class="sch-kind-select" aria-label="${esc(t('schedule.target'))}" onchange="schKind(this.value)">
          ${[['serials', t('schedule.manual')], ['group', t('schedule.by_group')], ['tag', t('schedule.by_tag')], ['all', t('schedule.all_phones')]]
              .map(([k, label]) => `<option value="${k}" data-kind="${k}"${kind === k ? ' selected' : ''}>${esc(label)}</option>`).join('')}
        </select>
        <select id="schGroup" ${kind === 'group' ? '' : 'hidden'} aria-label="Группа">${kind === 'group' && !groups.includes(cur.target.value)
            ? `<option value="${esc(cur.target.value)}" selected>${esc(t('schedule.group_missing', {name: cur.target.value}))}</option>` : ''}${groups.length
            ? groups.map(g => `<option${kind === 'group' && cur.target.value === g ? ' selected' : ''}>${esc(g)}</option>`).join('')
            : `<option value="">${esc(t('schedule.group_none'))}</option>`}</select>
        <select id="schTag" ${kind === 'tag' ? '' : 'hidden'} aria-label="Тег">${kind === 'tag' && !tags.includes(cur.target.value)
            ? `<option value="${esc(cur.target.value)}" selected>${esc(t('schedule.tag_missing', {name: cur.target.value}))}</option>` : ''}${tags.length
            ? tags.map(t => `<option${kind === 'tag' && cur.target.value === t ? ' selected' : ''}>${esc(t)}</option>`).join('')
            : `<option value="">${esc(t('schedule.tag_none'))}</option>`}</select>
        ${phones.length > 6 ? `<div class="sch-phone-tools" id="schPhoneTools" ${kind === 'serials' ? '' : 'hidden'}>
          <input type="search" id="schPhoneQuery" placeholder="${esc(t('schedule.phone_search'))}" aria-label="${esc(t('schedule.phone_search'))}" oninput="schPhoneSearch()">
          <span id="schPhoneCount" role="status">${esc(t('schedule.phone_count', {n:phones.length,picked:sel.size}))}</span></div>` : ''}
        <div class="sch-phones" id="schPhones" tabindex="-1" ${kind === 'serials' ? '' : 'hidden'} onchange="schPhoneCount()">${phones.map(d =>
            `<label class="sch-phone-choice" data-search="${esc(schPhoneText(d))}"><input type="checkbox" value="${esc(d.serial)}"${sel.has(d.serial) ? ' checked' : ''}><svg class="ic" aria-hidden="true"><use href="#i-phone"/></svg><span><b>${esc(d.name || d.serial)}</b><small>${d.absent ? esc(t('schedule.phone_absent')) : d.online ? 'В сети' : 'Не в сети'}${d.group ? ` · ${esc(d.group)}` : ''}${d.name && d.name !== d.serial ? ` · ${esc(d.serial)}` : ''}</small></span></label>`).join('')
            || `<span class="dim">${esc(t('schedule.no_devices'))}</span>`}<span id="schPhoneEmpty" class="dim" hidden>${esc(t('schedule.phone_empty'))}</span></div>
        <div id="schMembers" hidden></div>
        <span id="schAvailability" hidden></span>
      </div></section>
      <section class="sch-form-section sch-form-timing">
      <div class="sch-form-timing-head"><h3>${icon('timer')}${esc(t('schedule.period'))}</h3><span class="sch-hint dim" id="schTimezone">${esc(schTimezoneLabel())}</span></div>
      <select class="sch-cycle" aria-label="${esc(t('schedule.day_group'))}" onchange="schPreset(this.selectedOptions[0])">
        ${[t('schedule.every_day'),t('schedule.week_days'),t('schedule.week_end'),t('schedule.custom_days')].map((label,i) =>
            `<option data-preset="${i}"${(preset < 0 ? 3 : preset) === i ? ' selected' : ''}>${esc(label)}</option>`).join('')}
      </select>
      <div class="sch-days" id="schDays" tabindex="-1" role="group" aria-label="Дни недели" ${preset >= 0 ? 'hidden' : ''}>${SCH_DAYS.map((w, i) =>
          `<button type="button" class="sm${cur.days.includes(i) ? ' on' : ''}" aria-pressed="${cur.days.includes(i)}"
                   data-day="${i}" onclick="schDay(this)">${w}</button>`).join('')}</div>
      <div class="sch-inline">
        <label class="bulk-row">${esc(t('schedule.start'))}<input type="time" id="schFrom" value="${esc(cur.window.from)}"></label>
        <label class="bulk-row">${esc(t('schedule.end'))}<input type="time" id="schTo" ${cur.window.to==='24:00'?'data-midnight="true"':''} value="${esc(cur.window.to === '24:00' ? '00:00' : cur.window.to)}"></label>
      </div>
      <label class="sch-frequency">${esc(t('schedule.frequency'))}<input type="number" id="schRuns" min="1" max="10" inputmode="numeric" value="${cur.runs_per_day}"></label>
      <p class="sch-cap" id="schCapacity" hidden></p>
      </section>
      <p class="sch-error" id="schFormError" role="alert" hidden></p>
    </div>`;
    $('mActs').innerHTML = `<div class="sch-summary">
        <strong id="schScope" role="status" aria-live="polite"></strong>
        <small>${esc(s?.enabled ? t('schedule.stays_on') : t('schedule.stays_off'))}</small>
      </div><button class="primary" id="schSave" onclick="schSave(this)">${s ? 'Сохранить' : esc(t('schedule.save_paused'))}</button>`;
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
    const html = sc ? paramsFormHtml(sc, values, 'schp_') : '';
    $('schParams').innerHTML = html ? `<div class="sch-params-h">Настройки сценария</div>${html}` : '';
}

function schKind(kind) {
    $('schGroup').hidden = kind !== 'group';
    $('schTag').hidden = kind !== 'tag';
    $('schPhones').hidden = kind !== 'serials';
    if ($('schPhoneTools')) $('schPhoneTools').hidden = kind !== 'serials';
    schScopeRender();
}

const SCH_PRESETS = [[0,1,2,3,4,5,6], [0,1,2,3,4], [5,6]];
function schPreset(button) {
    const days = SCH_PRESETS[Number(button.dataset.preset)];
    $('schDays').hidden = !!days;
    if (!days) return schScopeRender();
    for (const day of $('schDays').querySelectorAll('[data-day]')) {
        const on = days.includes(Number(day.dataset.day));
        day.classList.toggle('on', on);
        day.setAttribute('aria-pressed', String(on));
    }
    schScopeRender();
}

function schDay(btn) {
    const on = !btn.classList.contains('on');
    btn.classList.toggle('on', on);
    btn.setAttribute('aria-pressed', on);
    schScopeRender();
}

function schEndTime() {
    // HTML time inputs cannot display a stored 24:00. Preserve this boundary
    // when an existing server schedule is edited without changing its end.
    const end = $('schTo');
    return end.value === '00:00' && end.dataset.midnight ? '24:00' : end.value;
}

function schScopeEdit(event) {
    const field = event.target;
    if (field.id === 'schPhoneQuery') return;
    if (field.id === 'schTo' && field.value !== '00:00') delete field.dataset.midnight;
    const invalid = $('schForm').querySelector('[aria-invalid="true"]');
    if (!invalid || invalid.contains(field) || field.matches('.sch-kind-select,.sch-cycle')) {
        invalid?.removeAttribute('aria-invalid');
        invalid?.removeAttribute('aria-describedby');
        $('schFormError').hidden = true;
    }
    if (field.id !== 'schName' && !field.closest('#schParams')) schScopeRender();
}

function schMembers(kind, selected) {
    const box = $('schMembers');
    box.hidden = kind === 'serials';
    if (box.hidden) return;
    const list = selected.map(d => `<li><span>${esc(d.name || d.serial)}</span><small>${d.online ? 'В сети' : 'Не в сети'}</small></li>`).join('');
    setHTML(box, `<p>${esc(t('schedule.dynamic_scope'))}</p>${list ? `<ul>${list}</ul>` : ''}`);
}

function schScopeRender() {
    const box = $('schScope'), form = $('schForm');
    if (!box || !form) return;
    const kind = form.querySelector('.sch-kind-select option:checked')?.dataset.kind;
    const manual = kind === 'serials';
    const picked = manual ? new Set([...form.querySelectorAll('#schPhones input:checked')].map(i => i.value)) : null;
    const selected = S.devices.filter(d => manual ? picked.has(d.serial)
        : kind === 'group' ? !!$('schGroup').value && d.group === $('schGroup').value
        : kind === 'tag' ? d.tags?.includes($('schTag').value) : kind === 'all');
    schMembers(kind, selected);
    const count = manual ? picked.size : selected.length;
    const days = [...form.querySelectorAll('.sch-days .on')].map(btn => Number(btn.dataset.day));
    const from = $('schFrom').value, to = schEndTime(), runs = Number($('schRuns').value);
    const timeValid = !!from && !!to && from < to;
    const runsValid = Number.isInteger(runs) && runs >= 1 && runs <= 10;
    // Mirror plan_times: the end is exclusive and MIN_GAP_S is 20 minutes.
    const minutes = value => Number(value.slice(0, 2)) * 60 + Number(value.slice(-2));
    const possible = timeValid && runsValid ? Math.min(runs, Math.ceil((minutes(to) - minutes(from)) / 20)) : 0;
    const cap = $('schCapacity');
    cap.hidden = !possible || possible === runs;
    if (!cap.hidden) setText(cap, t('schedule.limited', {n: possible, total: runs}));
    const timing = days.length ? schDaysText(days) : t('schedule.days_required');
    const status = !S.scenarios.some(x => x.key === $('schScen').value) ? t('schedule.choose_scenario')
        : !days.length ? timing : !timeValid ? t('schedule.window_invalid') : !runsValid ? t('schedule.runs_invalid')
        : !count ? (manual ? t('schedule.pick_phones') : t('schedule.empty_selection'))
        : t('schedule.scope', {n: count, runs: count * possible});
    const label = days.length && timeValid ? timing.charAt(0).toUpperCase()+timing.slice(1)+' · '+from+'–'+to : '';
    const offline = count - selected.filter(d => d.online).length;
    const isolated = selected.filter(d => d.lab_only).length;
    setText(box, [label, status].filter(Boolean).join(' · '));
    const warning = $('schAvailability');
    const note = [offline ? t('schedule.offline_count', {n:offline}) : '',
        isolated ? t('schedule.lab_count', {n:isolated}) : ''].filter(Boolean).join(' · ');
    warning.hidden = !note;
    setText(warning, note);
}

async function schSave(btn) {
    if (btn.disabled || $('schForm')?.dataset.saving === 'true') return;
    if (!S.scenarios.some(x => x.key === $('schScen').value)) {
        disableWithReason(btn, true, t('schedule.choose_scenario'));
        return toast(t('schedule.choose_scenario'), 'bad');
    }
    const form = $('schForm');
    const id = form.dataset.id;
    const kind = form.querySelector('.sch-kind-select option:checked')?.dataset.kind;
    if (!['all', 'group', 'tag', 'serials'].includes(kind)) return toast('Выберите телефоны', 'bad');
    const value = kind === 'group' ? $('schGroup').value
        : kind === 'tag' ? $('schTag').value
        : kind === 'serials' ? [...form.querySelectorAll('#schPhones input:checked')].map(i => i.value)
        : null;
    const data = {
        ...(!id ? {enabled: false} : {}),
        name: $('schName').value.trim(),
        scenario: $('schScen').value,
        params: paramsRead(S.scenarios.find(x => x.key === $('schScen').value), 'schp_'),
        target: {kind, value},
        days: [...form.querySelectorAll('.sch-days button.on')].map(b => +b.dataset.day),
        window: {from: $('schFrom').value, to: schEndTime()},
        runs_per_day: Number($('schRuns').value),
    };
    const errors = [
        [!data.name, 'schName', t('schedule.name_required')],
        [kind === 'group' && !value, 'schGroup', t('schedule.group_required')],
        [kind === 'tag' && !value, 'schTag', t('schedule.tag_required')],
        [kind === 'serials' && !value.length, 'schPhones', t('schedule.phones_required')],
        [!data.days.length, 'schDays', t('schedule.days_required')],
        [!data.window.from || !data.window.to || data.window.from >= data.window.to, !data.window.from ? 'schFrom' : 'schTo', t('schedule.window_invalid')],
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
        let created;
        if (id) {
            await api(`/api/schedules/${encodeURIComponent(id)}`, {
                method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
            });
        } else {
            created = await post('/api/schedules', data);
        }
        SCH.revision++;
        if ($('schForm') === form && $('modal').classList.contains('on')) closeModal();
        toast(id ? 'Расписание сохранено' : 'Расписание сохранено выключенным', 'ok');
        delete SCH.plans[id];
        await loadSchedules();
        if (created?.id && S.view === 'schedule') schViewPlan(created.id);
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
