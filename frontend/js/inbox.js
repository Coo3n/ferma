'use strict';

/* Сначала показываем причину и шаг. Управление остановкой остаётся в
   отчёте запуска, где можно проверить актуальный кадр и состояние. */
const INBOX = {open: false, timer: null, sig: '', seenFailed: new Set(), query:'', limit:20};
const INBOX_FAILED_MS = 30 * 60 * 1000;

function inboxItems() {
    const jobs = S.jobs || [];
    const held = jobs.filter(j => j.status === 'held').sort((a,b) => (a.created_at || 0) - (b.created_at || 0));
    const since = Date.now() / 1000 - INBOX_FAILED_MS / 1000;
    const failed = jobs.filter(j => j.status === 'failed' && (j.finished_at || 0) >= since
        && !INBOX.seenFailed.has(j.id)).sort((a,b) => b.finished_at - a.finished_at);
    return {held, failed};
}

/* Счётчик для шапки: ждущие решения + свежие сбои, которые ещё не смотрели. */
function inboxCount() {
    const {held, failed} = inboxItems();
    return held.length + failed.length + (typeof labAlerts!=='undefined'?labAlerts.count():0) + (typeof checkAlertCount==='function'?checkAlertCount():0);
}

function inboxJobTitle(job) {
    return `${job.device_name || job.serial} · ${job.scenario_name || job.scenario_key}`;
}

function inboxReason(job) {
    if (job.held_kind === 'lost') return t('alerts.no_screen');
    if (job.held_kind === 'blind') return t('alerts.needs');
    if (['branch_unknown','situation'].includes(job.held_kind)) return t('held.unexpected');
    if (job.held_kind === 'miss' || /не найден|не наш[её]л|не появил/i.test(job.held_reason || '')) return t('alerts.step_missing');
    return t('alerts.needs');
}

function inboxHtml() {
    const all = inboxItems();
    const words = INBOX.query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const lab = typeof labAlerts!=='undefined' && (typeof CHECK_ALERTS==='undefined'||CHECK_ALERTS.filter==='all')
        ? labAlerts.html(words) : '';
    const checks=lab+(typeof checkAlertView==='function'?checkAlertView(words):'');
    if (typeof CHECK_ALERTS!=='undefined' && !['all','runs'].includes(CHECK_ALERTS.filter)) return checks;
    const matches = job => {
        if (!words.length) return true;
        const reason = job.status === 'held' ? inboxReason(job) : jobFailureInfo(job).title;
        const text = [inboxJobTitle(job),job.serial,job.step_label,job.held_reason,reason,
            Number.isInteger(job.step_index) ? job.step_index+1 : ''].join(' ').toLowerCase();
        return words.every(w=>text.includes(w));
    };
    const stops = all.held.filter(matches).sort((a,b)=>(a.held_at || 0)-(b.held_at || 0));
    const errors = all.failed.filter(matches);
    const held = stops.slice(0,INBOX.limit), failed = errors.slice(0,INBOX.limit-held.length);
    const count = stops.length + errors.length;
    const unread = S.alertUnseen ? `<button type="button" class="sm ghost" onclick="closeModal();showView('deviations')">${esc(t('alerts.unseen',{n:S.alertUnseen}))}</button>` : '';
    const warning = S.jobsRefreshFailed ? `<p class="warn" role="status">${esc(t('alerts.stale'))}</p>` : '';
    if (!count) {
        if (checks) return warning + checks + unread;
        if (warning) return warning + unread;
        if (!words.length && (S.alertHeld || S.jobsLoaded === false))
            return `<p class="dim" role="status">${esc(t('alerts.wait'))}</p>` + unread;
        const image = words.length ? 'farm-phone-search-empty.png' : S.alertUnseen ? 'popup-guide.png' : 'farm-shield.svg';
        const message = words.length ? t('alerts.not_found') : t('inbox.pusto');
        return `<div class="inbox-empty" role="status"><img class="dialog-art" alt="" width="120" height="120" src="assets/illustrations/${image}">
          <strong>${esc(message)}</strong>${unread}</div>`;
    }
    const heldHtml = held.map(job => {
        const step = Number.isInteger(job.step_index) && job.step_index >= 0 ? t('held.shag_n',{n:job.step_index+1}) : '';
        const where = [step,job.step_label].filter(Boolean).join(' · ');
        return `<button type="button" class="inbox-stop" data-id="${esc(job.id)}" onclick="inboxOpenRun(this.dataset.id)">
            <span><b>${esc(inboxJobTitle(job))}</b><small>${esc(inboxReason(job))}${where ? ' · ' + esc(where) : ''}</small></span>
            <span>${esc(t('alerts.open'))}<svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></span>
          </button>`;
    }).join('');
    const failedHtml = failed.map(job => {
        const info = jobFailureInfo(job);
        return `<section class="inbox-item inbox-failed" data-id="${esc(job.id)}">
          <button type="button" class="inbox-stop" onclick="inboxOpenRun('${esc(job.id)}')">
            <span><b>${esc(inboxJobTitle(job))}</b><small>${esc([info.title, Number.isInteger(job.step_index) && job.step_index >= 0
                ? t('held.shag_n',{n:job.step_index+1}) : '', job.step_label].filter(Boolean).join(' · '))}</small></span>
            <span>${esc(t('inbox.open_run'))}<svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></span>
          </button>
           ${runMoreHtml(`<button class="sm" onclick="inboxOpenPhone('${esc(job.serial)}')">${esc(t('inbox.otkryt_telefon'))}</button>
           ${inboxCanRerun(job) ? `<button class="sm" onclick="inboxRerun('${esc(job.id)}')">${esc(job.task_package_id ? 'Результаты строк' : t('inbox.zapustit_snova'))}</button>` : ''}
           <button class="sm ghost inbox-dismiss" title="${esc(t('inbox.dismiss_hint'))}" onclick="inboxSeen('${esc(job.id)}')">${esc(t('inbox.dismiss'))}</button>`)}
      </section>`;
    }).join('');
    const single = count === 1 && !checks;
    return warning + (held.length ? `${single ? '' : `<h3 class="inbox-h">${esc(t('inbox.zhdut_resheniya', {n: stops.length}))}</h3>`}${heldHtml}` : '') + checks
        + (failed.length ? `<h3 class="inbox-h">${esc(t('inbox.upali', {n: errors.length}))}</h3>${failedHtml}` : '')
        + (count > INBOX.limit ? `<button class="sm" onclick="inboxMore()">${esc(t('alerts.more',{n:Math.min(count-INBOX.limit,20)}))}</button>` : '') + unread;
}

function inboxMore() {
    INBOX.limit += 20;
    const from = INBOX.limit - 20;
    inboxRender();
    const item = $('inboxRows')?.querySelectorAll('.inbox > .inbox-stop[data-id],.inbox > .inbox-item[data-id]')[from];
    (item?.matches('button') ? item : item?.querySelector('button'))?.focus();
}

function inboxOpen() {
    INBOX.query = '';
    INBOX.limit = 20;
    INBOX.open = true;
    INBOX.sig = '';
    $('mTitle').textContent = t('inbox.title');
    const permission = window.Notification?.permission;
    if (typeof CHECK_ALERTS!=='undefined') CHECK_ALERTS.filter='all';
    $('mBody').innerHTML = `<div class="inbox-tools"><input type="search" id="inboxSearch" hidden placeholder="${esc(t('alerts.search'))}" aria-label="${esc(t('alerts.search'))}">
        <select id="inboxCheckFilter" aria-label="${esc(t('checks.filter'))}" hidden onchange="checkAlertSelect(this.value)"></select></div>
        <div id="inboxRows"></div>`;
    $('inboxSearch').oninput = e => {
        INBOX.query = e.target.value;
        INBOX.limit = 20;
        $('mBody').scrollTop = 0;
        inboxRender();
    };
    $('mActs').innerHTML = `<details class="inbox-preferences">
        <summary><svg class="ic" aria-hidden="true"><use href="#i-bell"/></svg>${esc(t('alerts.settings'))}</summary>
        <label><input type="checkbox" ${alertSoundOn()?'checked':''} onchange="alertSound(this.checked)">${esc(t('alerts.sound'))}</label>
        ${permission && permission !== 'denied' ? `<label id="alertDesktopLabel" ${permission === 'granted' ? '' : 'hidden'}><input type="checkbox" ${permission === 'default' || alertDesktopOn() ? 'checked' : ''} onchange="alertDesktop(this.checked)">${esc(t('alerts.allowed'))}</label>` : ''}
        ${permission === 'default' ? `<button type="button" class="sm" onclick="alertPermission(this)">${esc(t('alerts.enable'))}</button>`
           : permission === 'denied' ? `<small>${esc(t('alerts.blocked'))}</small>` : ''}
        </details><button onclick="closeModal()">${esc(t('inbox.zakryt'))}</button>`;
    if (typeof pollJobs === 'function') pollJobs();
    inboxRender();
    modalSheet('wide', 'inbox-sheet');
    openModal();
    if (typeof checkAlertsRefresh==='function') checkAlertsRefresh(true);
    if (typeof labAlerts!=='undefined') labAlerts.refresh(true);
    clearInterval(INBOX.timer);
    INBOX.timer = setInterval(() => {
        if (!$('modal').classList.contains('on') || $('mTitle').textContent !== t('inbox.title')) {
            INBOX.open = false;
            clearInterval(INBOX.timer);
            return;
        }
        inboxRender();
    }, 1500);
}

/* Перерисовка только при изменении: кнопки решения не должны пересоздаваться
   под курсором каждые полторы секунды. */
function inboxRender() {
    const {held, failed} = inboxItems();
    const rows = INBOX.open && $('inboxRows');
    const input = $('inboxSearch');
    const checks=typeof CHECK_ALERTS==='undefined'?[]:checkAlertRows(CHECK_ALERTS.items);
    if (typeof checkAlertFilter==='function') checkAlertFilter(checks);
    if (input) input.hidden = !INBOX.query && held.length+failed.length+checks.length+(typeof labAlerts!=='undefined'?labAlerts.count():0) < 6 && input !== document.activeElement;
    const html = `<div class="inbox">${inboxHtml()}</div>`;
    if (html === INBOX.sig) return;
    INBOX.sig = html;
    if (rows && typeof setHTML === 'function') {
        // keepUi restores runs by their action and job id. Check rows share an
        // action, so preserve the phone itself even if a newer report sorts first.
        const offsets = new Map([...rows.querySelectorAll('.check-alert[open]')]
            .map(card => [card.dataset.id,card.querySelector('.check-phones').scrollTop]));
        const active = document.activeElement;
        const section = active?.closest?.('.check-alert');
        const phone = active?.dataset?.phone;
        const top = section && phone ? active.getBoundingClientRect().top : null;
        setHTML(rows,html);
        for (const card of rows.querySelectorAll('.check-alert')) {
            if (!offsets.has(card.dataset.id)) continue;
            const list = card.querySelector('.check-phones');
            list.scrollTop = offsets.get(card.dataset.id);
            if (!phone || section?.dataset.id !== card.dataset.id) continue;
            const target = [...list.querySelectorAll('[data-phone]')].find(el=>el.dataset.phone===phone);
            (target || card.querySelector('summary')).focus({preventScroll:true});
            if (target) list.scrollTop += target.getBoundingClientRect().top - top;
        }
    } else $('mBody').innerHTML = html;
}

function inboxOpenPhone(serial) {
    closeModal();
    openDevice(serial);
}

function inboxCanRerun(job) {
    return job.status === 'failed' && (job.task_package_id || (typeof rerunFailedPlan === 'function'
        ? !!rerunFailedPlan([job]) : !job.resume?.enabled && !['operation_uncertain','operation_unavailable'].includes(job.error_info?.kind)
            && job.origin !== 'recorder_draft' && job.scenario_available !== false));
}

function inboxRerun(id) {
    const job = (S.jobs || []).find(j => j.id === id);
    if (!job) return;
    if (!job.task_package_id && Array.isArray(S.scenarios) && !S.scenarios.some(s => s.key === job.scenario_key)) {
        return toast('Сценарий недоступен. Обновите список сценариев перед повтором.', 'bad');
    }
    if (!inboxCanRerun(job)) return inboxOpenRun(id);
    closeModal();
    // Package attempts must use their own retry eligibility and frozen scenario.
    if (job.task_package_id) return tpShow(job.task_package_id);
    openRunDialog({scenario: job.scenario_key, serials: [job.serial], params: job.params});
}

function inboxOpenRun(id) {
    const job = (S.jobs || []).find(j => j.id === id);
    closeModal();
    showRuns(job && job.batch);
    pickJob(id, job?.status === 'held');
}

function inboxSeen(id) {
    INBOX.seenFailed.add(id);
    inboxRender();
    if (typeof syncAlertBadge === 'function') syncAlertBadge();
    else if (window.pollStatus) pollStatus();
}
