'use strict';

/* «Ждёт вас» — одна очередь всего, что требует человека:

     • запуски, которые стоят и ждут решения (held) — с кадром экрана и
       кнопками решения (decisionBar из jobs.js, те же, что в «Запусках»);
     • запуски, упавшие за последние полчаса — «открыть телефон» /
       «запустить снова».

   Раньше на каждое решение уходило ~4 клика по двум вкладкам: найти пачку в
   «Запусках», раскрыть, открыть запуск, решить. Здесь — счётчик в шапке и
   всё на одном экране. Окно обновляется само, пока открыто. */

const INBOX = {open: false, timer: null, sig: '', seenFailed: new Set()};
const INBOX_FAILED_MS = 30 * 60 * 1000;

function inboxItems() {
    const jobs = S.jobs || [];
    const held = jobs.filter(j => j.status === 'held');
    const since = Date.now() / 1000 - INBOX_FAILED_MS / 1000;
    const failed = jobs.filter(j => j.status === 'failed' && (j.finished_at || 0) >= since
        && !INBOX.seenFailed.has(j.id));
    return {held, failed};
}

/* Счётчик для шапки: ждущие решения + свежие сбои, которые ещё не смотрели. */
function inboxCount() {
    const {held, failed} = inboxItems();
    return held.length + failed.length;
}

function inboxJobTitle(job) {
    return `${job.device_name || job.serial} · ${job.scenario_name || job.scenario_key}`;
}

function inboxHtml() {
    const {held, failed} = inboxItems();
    if (!held.length && !failed.length) {
        return `<p class="dim">${esc(t('inbox.pusto'))}</p>`;
    }
    const heldHtml = held.map(job => `<section class="inbox-item">
        <h4>${esc(inboxJobTitle(job))}</h4>
        ${decisionBar(job, {open: `inboxOpenPhone('${esc(job.serial)}')`})}
      </section>`).join('');
    const failedHtml = failed.map(job => {
        const info = jobFailureInfo(job);
        return `<section class="inbox-item inbox-failed">
        <h4>${esc(inboxJobTitle(job))}</h4>
        <p class="inbox-reason">${esc(info.title)}</p>
        <div class="inbox-acts">
          <button class="sm primary" onclick="inboxOpenRun('${esc(job.id)}')">${esc(t('inbox.open_run'))}</button>
          <button class="sm" onclick="inboxOpenPhone('${esc(job.serial)}')">${esc(t('inbox.otkryt_telefon'))}</button>
           ${runMoreHtml(`<button class="sm" onclick="inboxRerun('${esc(job.id)}')">${esc(job.task_package_id ? 'Результаты строк' : t('inbox.zapustit_snova'))}</button>
           <button class="sm ghost inbox-dismiss" title="${esc(t('inbox.dismiss_hint'))}" onclick="inboxSeen('${esc(job.id)}')">${esc(t('inbox.dismiss'))}</button>`)}
        </div>
      </section>`;
    }).join('');
    return (held.length ? `<h3 class="inbox-h">${esc(t('inbox.zhdut_resheniya', {n: held.length}))}</h3>${heldHtml}` : '')
        + (failed.length ? `<h3 class="inbox-h">${esc(t('inbox.upali', {n: failed.length}))}</h3>${failedHtml}` : '');
}

function inboxOpen() {
    INBOX.open = true;
    INBOX.sig = '';
    $('mTitle').textContent = t('inbox.title');
    $('mActs').innerHTML = `<span class="sp"></span><button onclick="closeModal()">${esc(t('inbox.zakryt'))}</button>`;
    inboxRender();
    modalSheet('wide', 'inbox-sheet');
    openModal();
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
    const sig = JSON.stringify([...held, ...failed].map(j => ({id:j.id, status:j.status, task_package_id:j.task_package_id,
        held_kind:j.held_kind, held_at:j.held_at, held_reason:j.held_reason, step_index:j.step_index,
        step_label:j.step_label, held_hint:j.held_hint, repairable:j.repairable,
        artifacts:j.artifacts, error_info:j.error_info, error:j.error})));
    if (sig === INBOX.sig) return;
    INBOX.sig = sig;
    const focused = document.activeElement;
    const restore = $('mBody').contains && $('mBody').contains(focused);
    const action = restore && focused.getAttribute('onclick');
    $('mBody').innerHTML = `<div class="inbox">${inboxHtml()}</div>`;
    if (restore) {
        const buttons = Array.from($('mBody').querySelectorAll('button, summary, a'));
        const next = buttons.find(b => b.getAttribute('onclick') === action) || buttons[0] || $('mActs').querySelector('button');
        if (next) next.focus({preventScroll:true});
    }
}

function inboxOpenPhone(serial) {
    closeModal();
    openDevice(serial);
}

function inboxRerun(id) {
    const job = (S.jobs || []).find(j => j.id === id);
    if (!job) return;
    closeModal();
    // Package attempts must use their own retry eligibility and frozen scenario.
    if (job.task_package_id) return tpShow(job.task_package_id);
    openRunDialog({scenario: job.scenario_key, serials: [job.serial], params: job.params});
}

function inboxOpenRun(id) {
    const job = (S.jobs || []).find(j => j.id === id);
    closeModal();
    showRuns(job && job.batch);
    pickJob(id);
}

function inboxSeen(id) {
    INBOX.seenFailed.add(id);
    inboxRender();
    if (window.pollStatus) pollStatus();
}
