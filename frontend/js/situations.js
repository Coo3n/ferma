'use strict';

/* A teaching session owns the existing recorder, never a second phone viewer.
   Saving memory and continuing the exact held episode have separate receipts. */
window.SITUATION = {session: null, rule: null, rules: [], context: null, phase: '', seq: 0,
    busy: false, pendingAction: null, finishCommand: null, continueCommand: null,
    form: null, editor: null, error: '', request: 0};
const SITUATION = window.SITUATION;
const SITUATION_KEY = 'farm.situation.teaching';
const SITUATION_BEGIN_KEY = 'farm.situation.begin';

function situationCommand() {
    if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID().replace(/-/g, '');
    return Array.from({length: 32}, () => Math.floor(Math.random() * 16).toString(16)).join('');
}

function situationCopy(value) { return JSON.parse(JSON.stringify(value)); }
function situationDraftStamp() {
    return JSON.stringify([REC.steps, REC.params, REC.edit, REC.situations,
        REC.on, !!REC.teach, REC.situationRuleEdit]);
}
function situationEntry(options) {
    if (options?.mode !== 'hold' || !options.jobId || !Number.isFinite(options.heldAt)) return '';
    return `<button type="button" class="sm" onclick="closeModal();situationTeach('${esc(options.jobId)}',${options.heldAt})">${esc(t('situations.show_actions'))}</button>`;
}
function situationActive() { return !!SITUATION.session && !['continued', 'cancelled'].includes(SITUATION.session.state); }
function situationUrl(tail) { return '/api/situations/teaching/' + encodeURIComponent(SITUATION.session.id) + '/' + tail; }
function situationError(error) {
    SITUATION.error = error.message || String(error);
    situationPanel();
    toast(SITUATION.error, 'bad');
}

function situationRemember() {
    if (!SITUATION.session) return true;
    const steps = (window.REC?.steps || []).map(({shot, ...step}) => step);
    try { localStorage.setItem(SITUATION_KEY, JSON.stringify({id: SITUATION.session.id,
        steps, params: REC.params, form: SITUATION.form, finishCommand: SITUATION.finishCommand,
        continueCommand: SITUATION.continueCommand, pendingAction: SITUATION.pendingAction, returnBatch: SITUATION.returnBatch,
        stash: REC.stash ? {...REC.stash, steps: REC.stash.steps.map(({shot, ...step}) => step)} : null}));
        return true;
    } catch (e) { return false; }
}

async function situationAbandon(session) {
    try {
        await post('/api/situations/teaching/' + encodeURIComponent(session.id) + '/cancel', {command_id: situationCommand()});
        if (SITUATION.orphanSession?.id === session.id) SITUATION.orphanSession = null;
        return true;
    } catch (e) {
        SITUATION.orphanSession = session;
        try { localStorage.setItem(SITUATION_KEY, JSON.stringify({id: session.id, abandoned: true})); } catch (ignored) { /* Keep the receipt in memory. */ }
        return false;
    }
}

async function situationTeach(jobId, heldAt) {
    if (SITUATION.busy) return;
    if (SITUATION.orphanSession && !await situationAbandon(SITUATION.orphanSession)) return situationError(new Error(t('situations.restore_failed')));
    if (situationActive()) {
        if (SITUATION.session.job_id === jobId && SITUATION.session.held_at === heldAt) {
            openDevice(SITUATION.session.serial); recOpen(true); situationPanel(); return;
        }
        return situationPending();
    }
    const job = (S.jobs || []).find(j => j.id === jobId && j.status === 'held' && j.held_at === heldAt);
    if (!job) return situationError(new Error(t('situations.stale_hold')));
    const seq = ++SITUATION.seq, originalPhone = S.active, originalSteps = REC.steps;
    const originalDraft = situationDraftStamp(), originalView = S.view;
    const episode = jobId + '|' + heldAt;
    let begin = SITUATION.begin;
    if (!begin) { try { begin = JSON.parse(localStorage.getItem(SITUATION_BEGIN_KEY) || 'null'); } catch (e) { /* no saved command */ } }
    if (!begin || begin.episode !== episode) begin = {episode, command_id: situationCommand()};
    SITUATION.begin = begin;
    try { localStorage.setItem(SITUATION_BEGIN_KEY, JSON.stringify(begin)); } catch (e) { /* An unsaved draft will fail closed below. */ }
    let created = null;
    SITUATION.busy = true;
    try {
        const session = created = await post('/api/situations/teaching', {job_id: jobId, held_at: heldAt, command_id: begin.command_id});
        SITUATION.begin = null;
        try { localStorage.removeItem(SITUATION_BEGIN_KEY); } catch (e) { /* storage disabled */ }
        if (seq !== SITUATION.seq || S.view !== originalView || S.active !== originalPhone || REC.steps !== originalSteps
            || situationDraftStamp() !== originalDraft) { await situationAbandon(session); return; }
        recSave(); recStash();
        SITUATION.session = session; SITUATION.rule = null; SITUATION.editor = null;
        SITUATION.returnBatch = originalView === 'jobs' ? (S.runBatch || '') : null;
        SITUATION.phase = 'recording'; SITUATION.error = '';
        SITUATION.pendingAction = null; SITUATION.finishCommand = null; SITUATION.continueCommand = null;
        SITUATION.form = {scope: 'scenario', name: '', when: situationPredicate(session.before), expected: null, bindings: {}};
        REC.situationSession = session.id; REC.steps = []; REC.params = {}; REC.situations = [];
        REC.nextId = 1; REC.edit = null; REC.teach = null; REC.open = null;
        if (REC.sel) REC.sel.clear();
        if (!situationRemember()) throw new Error(t('situations.storage_full'));
        if (S.active !== session.serial) openDevice(session.serial);
        recOpen(true); await recStart();
        if (SITUATION.session !== session) return;
        situationRemember(); situationPanel();
    } catch (e) {
        if (created && SITUATION.session?.id === created.id) { await situationAbandon(created); situationRelease(); }
        if (!created && e.status === 409 && seq === SITUATION.seq && S.active === originalPhone
            && REC.steps === originalSteps && situationDraftStamp() === originalDraft) {
            try {
                const result = await api('/api/situations/teaching/active?job_id=' + encodeURIComponent(jobId) + '&held_at=' + heldAt);
                if (seq === SITUATION.seq && S.active === originalPhone && REC.steps === originalSteps
                    && situationDraftStamp() === originalDraft && result.session && !situationActive()) {
                    situationRemote(result.session); return;
                }
            } catch (ignored) { /* Keep the original error if recovery lookup fails. */ }
        }
        if (seq === SITUATION.seq || created) situationError(e);
    }
    finally { if (seq === SITUATION.seq) { SITUATION.busy = false; situationPanel(); } }
}

/* Return null outside teaching. A Promise, including a rejected one, owns the
   route before syncRoute so no teaching gesture can reach follower phones. */
function situationActionRoute(serial, action) {
    if (!situationActive()) return null;
    return situationAction(serial, action);
}

async function situationAction(serial, action) {
    const session = SITUATION.session;
    const owner = REC.steps;
    if (serial !== session.serial || S.active !== session.serial) throw new Error(t('situations.wrong_phone'));
    if (SITUATION.phase !== 'recording' || SITUATION.pendingAction) throw new Error(t('situations.action_wait'));
    if (!REC.on) throw new Error(t('situations.resume_recording'));
    const pending = {command_id: situationCommand(), action: situationCopy(action)};
    SITUATION.pendingAction = pending; situationRemember(); situationPanel();
    try {
        const receipt = await post(situationUrl('actions'), pending);
        if (SITUATION.session !== session || S.active !== serial) throw new Error(t('situations.stale_hold'));
        if (receipt.status !== 'completed') throw new Error(receipt.error || t('situations.action_unknown'));
        SITUATION.pendingAction = null;
        if (REC.steps === owner && REC.situationSession === session.id && typeof recNote === 'function') {
            const recording = REC.on;
            REC.on = true;
            try { recNote(action); receipt.situation_recorded = true; }
            finally { REC.on = recording; if (typeof recSync === 'function') recSync(); }
        }
        session.receipts = [...(session.receipts || []).filter(r => r.command_id !== receipt.command_id), receipt];
        SITUATION.error = ''; situationRemember(); situationPanel();
        return receipt;
    } catch (e) {
        // Keep the command until GET proves its outcome; a lost response is not a new gesture.
        if (SITUATION.session === session) { SITUATION.error = e.message; situationRemember(); situationPanel(); }
        throw e;
    }
}

async function situationRefresh() {
    if (!SITUATION.session || SITUATION.busy) return;
    const current = SITUATION.session, seq = SITUATION.seq;
    SITUATION.busy = true;
    try {
        const session = await api('/api/situations/teaching/' + encodeURIComponent(current.id));
        if (seq !== SITUATION.seq || SITUATION.session !== current) return;
        SITUATION.session = session;
        const pending = SITUATION.pendingAction;
        const receipt = (session.receipts || []).find(r => r.command_id === pending?.command_id);
        if (pending && receipt?.status === 'completed'
            && S.active === session.serial && REC.situationSession === session.id
            && typeof recNote === 'function') {
            const recording = REC.on;
            REC.on = true;
            try { recNote(pending.action); }
            finally { REC.on = recording; if (typeof recSync === 'function') recSync(); }
            SITUATION.pendingAction = null;
        }
        if (session.state === 'saved') { SITUATION.phase = 'saved'; SITUATION.rule = session.rule || SITUATION.rule; }
        if (session.state === 'continued' || session.state === 'cancelled') return situationRelease();
        SITUATION.error = SITUATION.pendingAction ? t('situations.action_unknown') : '';
        situationRemember(); situationPanel();
    } catch (e) { if (seq === SITUATION.seq) situationError(e); }
    finally { SITUATION.busy = false; situationPanel(); }
}

function situationPredicate(dump, exclude) {
    const nodes = dump?.nodes || [], previous = new Set((exclude?.nodes || []).map(n => n.text || n.description || n.resourceId));
    const choices = nodes.filter(n => !n.password && !n.textDynamic && !n.descriptionDynamic)
        .sort((a, b) => Number(previous.has(a.text || a.description || a.resourceId)) - Number(previous.has(b.text || b.description || b.resourceId)));
    const selected = [];
    for (const node of choices) {
        const options = typeof vpOptions === 'function' ? vpOptions(node, nodes) : (node.selectors || []);
        const stable = options.find(s => !s.fragile && !s.dynamic && !/(?:instance|index|Matches)=/.test(s.args || ''));
        let selector = stable && typeof repairParseSel === 'function' ? repairParseSel(stable.args) : null;
        if (!selector && node.text?.trim().length >= 3 && !/^\d+$/.test(node.text.trim())
            && nodes.filter(n => n.text === node.text).length === 1) selector = {text: node.text};
        if (!selector || selected.some(s => JSON.stringify(s) === JSON.stringify(selector))) continue;
        selected.push(selector);
        if (selected.length >= 2) break;
    }
    return selected.length ? {any: [{all: selected, none: []}]} : null;
}

function situationPredicateText(predicate) {
    const label = s => s.text || s.description || String(s.resourceId || '').split('/').pop() || situationSelectorText(s);
    return (predicate?.any || []).map(group => [...(group.all || []).map(label),
        ...(group.none || []).map(s => t('situations.absent', {what: label(s)}))].filter(Boolean).join(' · ')).join(' / ');
}

function situationSelectorText(selector) {
    const labels = {text:'Текст', textContains:'Текст содержит', textStartsWith:'Текст начинается с',
        description:'Описание', descriptionContains:'Описание содержит', descriptionStartsWith:'Описание начинается с',
        resourceId:'ID', className:'Класс', packageName:'Приложение'};
    return Object.entries(selector).map(([key, value]) => {
        if (key === 'clickable') return value ? 'можно нажать' : 'нельзя нажать';
        if (key === 'instance') return '№ ' + (value + 1);
        return (labels[key] || key) + ' «' + value + '»';
    }).join(' · ');
}

function situationCompareHtml(rule, result) {
    const notes = [];
    if (!result.application_ok) {
        const app = typeof recApp === 'function' ? recApp(rule.package) : rule.package;
        notes.push('Открыто другое приложение. Перейдите в ' + app + '.');
    }
    else if (!result.window_ok) notes.push('Сейчас открыто другое окно приложения.');
    else if (rule.app_version && result.version_ok !== true) notes.push(result.version_ok === false
        ? 'Версия приложения изменилась. Проверьте действия перед запуском.'
        : 'Не удалось проверить версию приложения.');
    if (rule.enabled === false) notes.push('Решение выключено и не сработает автоматически.');
    const groups = rule.when.any.map((group, i) => {
        const found = result.groups[i];
        const checks = ['all','none'].flatMap(key => (group[key] || []).map((selector, index) => {
            const present = found[key][index];
            const ok = key === 'all' ? present : !present;
            const status = key === 'all' ? (present ? 'Найдено' : 'Не найдено')
                : (present ? 'Мешает распознаванию' : 'Отсутствует, как ожидалось');
            return `<div class="sit-check ${ok ? 'is-match' : 'is-missing'}">${recIcon(ok ? 'check-circle' : 'alert-circle')}
                <span><b>${status}</b> · ${esc(situationSelectorText(selector))}</span></div>`;
        }));
        return `${result.groups.length > 1 ? `<strong>Вариант ${i+1}</strong>` : ''}${checks.join('')}`;
    });
    const title = result.recognized ? 'Окно распознано' : 'Окно не распознано';
    return `<strong>${title}</strong>${notes.map(text => `<p>${esc(text)}</p>`).join('')}
        ${groups.join('')}`;
}

function situationCompareOpen(panel) {
    const host = panel.querySelector('.sit-check-body');
    if (!panel.open) { host.replaceChildren(); return; }
    const devices = (S.devices || []).filter(d => d.online && !S.hidden?.has(d.serial));
    if (!devices.length) {
        host.innerHTML = '<p>Подключите телефон и снова откройте сравнение.</p>';
        host.scrollIntoView({block:'nearest'});
        return;
    }
    const active = devices.find(d => d.serial === S.active) || (devices.length === 1 ? devices[0] : null);
    host.innerHTML = `<p>Проверим только признаки окна. Действия не выполняются, экран не сохраняется.</p>
        <div class="sit-check-controls"><select aria-label="Телефон для сравнения" onchange="situationCompare(this)">
        ${active ? '' : '<option disabled selected value="">Выберите телефон</option>'}
        ${devices.map(d => `<option value="${esc(d.serial)}"${active === d ? ' selected' : ''}>${esc(d.name || d.label || d.serial)}</option>`).join('')}
        </select><button class="sm" type="button" ${active ? '' : 'disabled'} onclick="situationCompare(this)">Сверить ещё раз</button></div>
        <div class="sit-check-result" role="status"></div>`;
    if (active) situationCompare(host.querySelector('select'));
    else host.scrollIntoView({block:'nearest'});
}

async function situationCompare(control) {
    const panel = control.closest('.sit-compare');
    const rule = SITUATION.rules.find(r => r.revision === panel.dataset.revision && r.id === panel.dataset.id);
    const result = panel.querySelector('.sit-check-result'), button = panel.querySelector('button');
    const serial = panel.querySelector('select').value;
    if (!rule || !serial) return;
    const request = result.request = (result.request || 0) + 1;
    button.disabled = true;
    result.textContent = 'Проверяем окно…';
    const query = new URLSearchParams({serial, revision:rule.revision, package:rule.package,
        scenario:rule.scenario || ''});
    try {
        const data = await api('/api/situations/rules/' + encodeURIComponent(rule.id) + '/compare?' + query);
        if (result.isConnected && result.request === request) result.innerHTML = situationCompareHtml(rule, data);
    } catch (e) {
        if (result.isConnected && result.request === request) result.textContent = e.message || 'Не удалось проверить окно.';
    } finally {
        if (result.request === request) {
            button.disabled = false;
            if (panel.open && result.isConnected && (panel.contains(document.activeElement) || document.activeElement === document.body))
                result.scrollIntoView({block:'nearest'});
        }
    }
}

function situationRemote(session) {
    SITUATION.remote = session;
    $('mTitle').textContent = t('situations.remote_title');
    $('mBody').innerHTML = `<section id="situationRemote" class="dr-pending">${recIcon('phone')}<div><strong>${esc(typeof deviceLabel === 'function' ? deviceLabel(session.serial) : session.serial)}</strong><p>${esc(t('situations.remote_hint'))}</p><p id="situationRemoteError" class="situation-error" role="alert"></p></div></section>`;
    $('situationRemote')._session = session;
    $('mActs').innerHTML = `<button type="button" class="sm" onclick="closeModal()">${esc(t('rec.otmena'))}</button><span class="sp"></span><button type="button" onclick="situationCancelRemote(this)">${esc(t('situations.cancel_remote'))}</button>`;
    modalSheet('wide', 'situations-sheet'); openModal();
}
async function situationCancelRemote(button) {
    const panel = $('situationRemote'), session = SITUATION.remote;
    if (!session || panel?._session !== session || button.disabled) return;
    button.disabled = true;
    try {
        await post('/api/situations/teaching/' + encodeURIComponent(session.id) + '/cancel', {command_id:situationCommand()});
        if ($('situationRemote') !== panel || SITUATION.remote !== session) return;
        SITUATION.remote = null; SITUATION.begin = null;
        try { localStorage.removeItem(SITUATION_BEGIN_KEY); } catch (ignored) {}
        closeModal(); await situationTeach(session.job_id, session.held_at);
    } catch (error) {
        if ($('situationRemote') === panel) { $('situationRemoteError').textContent = error.message; button.disabled = false; }
    }
}
function situationPending() {
    if (!situationActive() && !SITUATION.editor) return;
    const session = SITUATION.session, owner = session || SITUATION.editor;
    const serial = session?.serial || S.active;
    $('mTitle').textContent = t('situations.pending_title');
    $('mBody').innerHTML = `<section id="situationPending" class="dr-pending">${recIcon('phone')}<div><strong>${esc(typeof deviceLabel === 'function' ? deviceLabel(serial) : serial)}</strong><p>${esc(t('situations.pending_hint'))}</p>${SITUATION.error ? `<p class="situation-error" role="alert">${esc(SITUATION.error)}</p>` : ''}</div></section>`;
    $('situationPending')._owner = owner;
    $('mActs').innerHTML = `<button type="button" class="danger" onclick="situationPendingAction('cancel')">${esc(t('situations.cancel_teaching'))}</button><span class="sp"></span><button type="button" class="primary" onclick="situationPendingAction('return')">${esc(t('situations.return_teaching'))}</button>`;
    modalSheet('wide', 'situations-sheet'); openModal();
}
async function situationPendingAction(action) {
    if (!$('situationPending') || $('situationPending')._owner !== (SITUATION.session || SITUATION.editor)) return;
    if (action === 'cancel') {
        await situationCancel();
        if (!situationActive() && !SITUATION.editor) closeModal();
        return;
    }
    if (action !== 'return') return;
    closeModal();
    if (SITUATION.session) openDevice(SITUATION.session.serial);
    recOpen(true); situationPanel();
    $('situationTeaching')?.scrollIntoView?.({block:'nearest'});
    if (SITUATION.editor) situationReview();
}
function situationPanel() {
    const host = $('situationTeaching');
    if (!host) return;
    const active = situationActive(); host.hidden = !active;
    if (!active) return;
    const waiting = !!SITUATION.pendingAction, saved = SITUATION.phase === 'saved';
    const elsewhere = S.active !== SITUATION.session.serial;
    host.innerHTML = `<p>${esc(elsewhere ? t('situations.other_phone') : saved ? t('situations.saved_continue') : t('situations.record_hint'))}</p>
      <div class="situation-actions">${elsewhere ? `<button type="button" class="primary sm" onclick="situationPending()">${esc(t('situations.return_teaching'))}</button>` : waiting ? `<button type="button" class="primary sm" onclick="situationRefresh()">${esc(t('situations.check_action'))}</button>`
        : saved ? `<button type="button" class="primary sm" onclick="situationContinue()" ${SITUATION.busy ? 'disabled' : ''}>${esc(t('situations.continue'))}</button>`
        : `<button type="button" class="primary sm" onclick="situationReview()" ${!REC.steps.length || SITUATION.busy ? 'disabled' : ''}>${esc(t('situations.done_showing'))}</button>`}
      <button type="button" class="sm ghost" onclick="situationCancel()" ${SITUATION.busy ? 'disabled' : ''}>${esc(t('situations.cancel_teaching'))}</button></div>
      ${SITUATION.error ? `<p class="situation-error" role="alert">${esc(SITUATION.error)}</p>` : ''}`;
}

async function situationReview() {
    if (SITUATION.pendingAction) return situationError(new Error(t('situations.action_wait')));
    if (!situationActive() && !SITUATION.editor) return;
    if (REC.on) recPause();
    if (!SITUATION.editor) SITUATION.phase = 'reviewing';
    if (!SITUATION.editor) {
        const session = SITUATION.session;
        try {
            const dump = await api('/api/devices/' + encodeURIComponent(session.serial) + '/inspect');
            if (SITUATION.session !== session || S.active !== session.serial) return;
            SITUATION.form.expected ||= {package: session.package, ...situationPredicate(dump, session.before)};
        } catch (e) { return situationError(e); }
    }
    situationReviewRender();
}

function situationSetScope(scope) { SITUATION.form.scope = scope; situationReviewRender(); }

function situationReviewRender() {
    const form = SITUATION.form, session = SITUATION.session;
    const package_ = session?.package || SITUATION.editor?.package || '';
    const app = typeof recApp === 'function' ? recApp(package_).replace(/[«»]/g, '') : package_;
    $('mTitle').textContent = t('situations.remember_title');
    $('mBody').innerHTML = `<form id="situationForm" onsubmit="event.preventDefault();situationFinish()">
      <fieldset class="situation-scope"><legend>${esc(t('situations.where'))}</legend>
      <label class="kb"><input type="radio" name="situationScopeChoice" value="scenario" ${form.scope === 'scenario' ? 'checked' : ''} onchange="window.situationSetScope(this.value)"><span>${esc(t('situations.only_scenario'))}</span></label>
      <label class="kb"><input type="radio" name="situationScopeChoice" value="application" ${form.scope === 'application' ? 'checked' : ''} onchange="window.situationSetScope(this.value)"><span>${esc(t('situations.whole_app'))}<small>${esc(app)}</small></span></label></fieldset>
      ${form.scope === 'application' ? `<p class="situation-note">${esc(t('situations.app_hint'))}</p>` : ''}
      <div class="situation-result"><strong>${esc(t('situations.result'))}</strong><span>${esc(situationPredicateText(form.expected) || t('situations.choose_result'))}</span>
        <button type="button" class="sm" onclick="situationPick('expected')">${esc(t('situations.pick_result'))}</button></div>
      <details class="situation-settings"><summary>${esc(t('situations.conditions'))}</summary>
        <label for="situationName">${esc(t('situations.name'))}</label><input id="situationName" value="${esc(form.name)}" oninput="SITUATION.form.name=this.value">
        <p>${esc(situationPredicateText(form.when) || t('situations.choose_when'))}</p>
        <button type="button" class="sm" onclick="situationPick('when')">${esc(t('situations.pick_when'))}</button>
        <div class="situation-actions"><button type="button" class="sm ghost" onclick="situationPick('when','all')">${esc(t('situations.also_present'))}</button>
          <button type="button" class="sm ghost" onclick="situationPick('when','none')">${esc(t('situations.must_be_absent'))}</button>
          <button type="button" class="sm ghost" onclick="situationPick('when','alternative')">${esc(t('situations.other_variant'))}</button></div>
        ${situationBindingFields()}
      </details><p class="situation-note">${esc(t('situations.manual_not_verified'))}</p>
      <p id="situationSaveError" class="situation-error" role="alert">${esc(SITUATION.error)}</p></form>`;
    $('mActs').innerHTML = `<button type="button" class="sm" onclick="situationResumeActions()">${esc(t('situations.back_actions'))}</button><span class="sp"></span>
      <button type="submit" form="situationForm" class="primary" ${SITUATION.busy ? 'disabled' : ''}>${esc(SITUATION.editor ? t('situations.save_rule') : t('situations.remember_continue'))}</button>`;
    modalSheet(''); openModal();
}

function situationBind(key, value) { SITUATION.form.bindings[key] = {source: 'literal', value}; }

function situationBindingKeys() {
    return [...new Set([...(REC.steps || []).map(step => step.param).filter(Boolean), ...Object.keys(REC.params || {})])];
}

function situationBindingFields() {
    const bindings = SITUATION.form.bindings;
    return situationBindingKeys().map(key => {
        const source = bindings[key]?.source || '';
        return `<label for="sitSource${esc(key)}">${esc(REC.params?.[key]?.label || key)}</label>
          <select id="sitSource${esc(key)}" onchange="situationBindingSource('${esc(key)}',this.value)">
            <option value="" ${!source ? 'selected' : ''}>${esc(t('situations.choose_source'))}</option>
            <option value="literal" ${source === 'literal' ? 'selected' : ''}>${esc(t('situations.fixed_value'))}</option>
            <option value="account" ${source === 'account' ? 'selected' : ''}>${esc(t('situations.current_account'))}</option></select>
          ${source === 'literal' ? `<input aria-label="${esc(key)}" value="${esc(bindings[key].value ?? '')}" oninput="situationBind('${esc(key)}',this.value)">` : ''}
          ${source === 'account' ? `<div class="situation-actions"><select aria-label="${esc(t('situations.account_platform'))}" onchange="SITUATION.form.bindings['${esc(key)}'].platform=this.value">
            ${[['tg', 'Telegram'], ['vk', 'VK'], ['inst', 'Instagram'], ['tiktok', 'TikTok']].map(([platform, label]) => `<option value="${platform}" ${bindings[key].platform === platform ? 'selected' : ''}>${label}</option>`).join('')}</select>
            <select aria-label="${esc(t('situations.account_field'))}" onchange="SITUATION.form.bindings['${esc(key)}'].field=this.value">
            ${[['login', t('accounts.login')], ['phone', t('accounts.phone_number')], ['password', t('accounts.parol')]].map(([field, label]) => `<option value="${field}" ${bindings[key].field === field ? 'selected' : ''}>${esc(label)}</option>`).join('')}</select></div>` : ''}`;
    }).join('');
}

function situationBindingSource(key, source) {
    if (source === 'account') SITUATION.form.bindings[key] = {source, platform: 'tg', field: 'login'};
    else if (source === 'literal') SITUATION.form.bindings[key] = {source, value: ''};
    else delete SITUATION.form.bindings[key];
    situationReviewRender();
}

function situationResumeActions() {
    closeModal();
    if (SITUATION.session) { SITUATION.phase = 'recording'; recStart(); }
}

function situationPick(which, operation) {
    const session = SITUATION.session, snapshot = which === 'when' ? session?.before : null;
    SITUATION.pickOperation = operation || 'replace';
    vpOpen({title: which === 'when' ? t('situations.pick_when') : t('situations.pick_result'), serial: session?.serial || S.active,
        snapshot, mode: 'element', side: () => vpChoiceHtml(t('situations.condition_element')),
        acts: v => `<button class="sm" onclick="situationReviewRender()">${esc(t('rec.otmena'))}</button><span class="sp"></span>
          <button class="primary" onclick="situationPickApply('${which}')" ${v.choice ? '' : 'disabled'}>${esc(t('situations.use_condition'))}</button>`});
}

function situationPickApply(which) {
    const selector = repairParseSel(VP.choice);
    if (!selector) return;
    const operation = SITUATION.pickOperation;
    const predicate = !operation || operation === 'replace' ? {any: [{all: [selector], none: []}]}
        : situationCopy(SITUATION.form[which] || {any: [{all: [], none: []}]});
    if (operation === 'alternative') predicate.any.push({all: [selector], none: []});
    if (operation === 'all' || operation === 'none') {
        const group = predicate.any[0];
        group[operation] ||= [];
        group[operation].push(selector);
    }
    if (which === 'expected') predicate.package = SITUATION.session?.package || SITUATION.editor.package;
    SITUATION.form[which] = predicate;
    situationReviewRender();
}

async function situationFinish(values) {
    if (SITUATION.busy) return;
    if (SITUATION.pendingAction) return situationError(new Error(t('situations.action_wait')));
    if (!SITUATION.session && !SITUATION.editor) return;
    const form = values || SITUATION.form;
    const ownerForm = $('situationForm');
    if (!form?.when?.any?.length || !form?.expected?.any?.length || !REC.steps.length) return situationError(new Error(t('situations.need_conditions')));
    const payload = recPayload({});
    const steps = payload.steps;
    const bindings = {...form.bindings};
    if (form.scope === 'application' && situationBindingKeys().some(key => !bindings[key])) {
        situationError(new Error(t('situations.need_binding')));
        if ($('situationForm')?.querySelector('details')) $('situationForm').querySelector('details').open = true;
        return;
    }
    const name = form.name?.trim() || situationPredicateText(form.when) || t('situations.default_name');
    SITUATION.busy = true; SITUATION.error = ''; situationPanel();
    try {
        if (SITUATION.editor) {
            const old = SITUATION.editor;
            const owner = SITUATION.editorOwner;
            await situationRuleUpdate(old, {...old, name, scope: form.scope, when: form.when, expected: form.expected, steps, bindings,
                assets: payload.assets || old.assets || {}, screen_width: payload.screen_width || old.screen_width || null});
            situationRelease(); closeModal();
            if (owner) await situationRulesLoad(owner.scenario, owner.package, S.view === 'device' ? 'recSituations' : owner.hostId);
            return;
        }
        const session = SITUATION.session;
        SITUATION.finishCommand ||= situationCommand();
        const result = await post(situationUrl('finish'), {command_id: SITUATION.finishCommand,
            scope: form.scope, name, when: form.when, expected: form.expected, steps, bindings,
            ...(payload.assets ? {assets: payload.assets, screen_width: payload.screen_width} : {})});
        if (SITUATION.session !== session || S.active !== session.serial) return;
        if (!result.saved) throw new Error(t('situations.not_saved'));
        SITUATION.session = result.session || {...session, state: 'saved'};
        SITUATION.rule = result.rule; SITUATION.phase = 'saved';
        situationRemember();
        if ($('situationForm') !== ownerForm) return;
        closeModal();
    } catch (e) { situationError(e); return; }
    finally { SITUATION.busy = false; situationPanel(); }
    await situationContinue();
}

async function situationContinue() {
    if (SITUATION.busy || !situationActive() || SITUATION.phase !== 'saved') return;
    SITUATION.busy = true; SITUATION.continueCommand ||= situationCommand();
    const session = SITUATION.session;
    situationRemember(); situationPanel();
    try {
        const result = await post(situationUrl('continue'), {command_id: SITUATION.continueCommand});
        if (SITUATION.session !== session) return;
        if (!result.continued) throw new Error(t('situations.not_continued'));
        const batch = SITUATION.returnBatch;
        situationRelease(); toast(t('situations.remembered_continued'), 'ok');
        if (typeof batch === 'string' && S.view === 'device' && S.active === session.serial
            && !$('modal')?.classList.contains('on')) showRuns(batch, session.job_id);
    } catch (e) { if (SITUATION.session === session) situationError(e); }
    finally { SITUATION.busy = false; situationPanel(); }
}

async function situationCancel() {
    if (SITUATION.busy) return;
    if (SITUATION.editor) { situationRelease(); return; }
    if (!SITUATION.session) return;
    SITUATION.busy = true;
    try { await post(situationUrl('cancel'), {command_id: situationCommand()}); situationRelease(); }
    catch (e) {
        const session = SITUATION.session;
        SITUATION.orphanSession = session;
        try { localStorage.setItem(SITUATION_KEY, JSON.stringify({id:session.id, abandoned:true})); } catch (ignored) {}
        situationRelease(); toast(t('situations.cancel_local'));
    }
    finally { SITUATION.busy = false; situationPanel(); }
}

function situationRelease() {
    if (REC.on) recPause();
    SITUATION.returnBatch = null;
    ++SITUATION.seq; SITUATION.session = null; SITUATION.editor = null; SITUATION.editorOwner = null; SITUATION.pendingAction = null;
    SITUATION.phase = ''; SITUATION.error = ''; SITUATION.busy = false; REC.situationSession = null; REC.situationRuleEdit = null;
    if (!SITUATION.orphanSession) { try { localStorage.removeItem(SITUATION_KEY); } catch (e) { /* storage disabled */ } }
    recUnstash(); recRender(); recSync(); situationPanel();
}

async function situationRestore() {
    let saved;
    try { saved = JSON.parse(localStorage.getItem(SITUATION_KEY) || 'null'); } catch (e) { return; }
    if (!saved?.id || situationActive()) return;
    const seq = SITUATION.seq, originalPhone = S.active, originalSteps = REC.steps;
    const originalDraft = situationDraftStamp();
    try {
        const session = await api('/api/situations/teaching/' + encodeURIComponent(saved.id));
        if (seq !== SITUATION.seq || situationActive() || SITUATION.editor
            || S.active !== originalPhone || REC.steps !== originalSteps
            || situationDraftStamp() !== originalDraft) return;
        if (saved.abandoned) { await situationAbandon(session); return; }
        if (['continued', 'cancelled'].includes(session.state)) { localStorage.removeItem(SITUATION_KEY); return; }
        recStash();
        if (saved.stash) REC.stash = saved.stash;
        REC.steps = saved.steps || []; REC.params = saved.params || {}; REC.edit = null;
        REC.nextId = Math.max(1, ...REC.steps.map(step => (step.id || 0) + 1));
        REC.situationSession = session.id; REC.situations = [];
        SITUATION.session = session; SITUATION.form = saved.form;
        SITUATION.returnBatch = saved.returnBatch;
        SITUATION.phase = session.state === 'saved' ? 'saved' : 'recording';
        SITUATION.finishCommand = saved.finishCommand; SITUATION.continueCommand = saved.continueCommand;
        SITUATION.pendingAction = saved.pendingAction;
        openDevice(session.serial); recOpen(true);
        if (SITUATION.phase === 'recording') await recStart();
        situationPanel();
    } catch (e) { toast(t('situations.restore_failed'), 'bad'); }
}

function situationRulesHtml(rules, heading = true) {
    const flow = (icon, label, value, kind) => `<div class="situation-flow-row ${kind}">${recIcon(icon)}<dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`;
    return `<section class="situation-rules">${heading ? `<h4>${recIcon('shield')}${esc(t('situations.known'))}</h4>` : ''}
      ${rules.length ? `<ol>${rules.map(rule => {
        const steps = rule.steps || [];
        const actions = typeof recLabel === 'function' && steps.length
            ? steps.slice(0, 2).map(step => recLabel({...step, args: step.args || {}})).join(' → ') + (steps.length > 2 ? ` · ${t('situations.actions_count', {n: steps.length})}` : '')
            : t('situations.actions_count', {n: steps.length});
        const scope = rule.scope === 'application' ? t('situations.whole_app') : t('situations.only_scenario');
        const app = rule.package && typeof recApp === 'function' ? recApp(rule.package).replace(/[«»]/g, '') : '';
        const appName = app && app !== rule.package ? app : '';
        return `<li class="situation-rule${rule.enabled === false ? ' is-disabled' : ''}"><div class="situation-rule-heading"><strong>${esc(rule.name)}</strong>
        ${rule.enabled === false ? `<span class="situation-disabled">${recIcon('pause')}${esc(t('situations.rule_disabled'))}</span>` : ''}<div class="situation-actions situation-rule-actions">
        <button class="sm icon" title="${esc(t('situations.edit'))}" aria-label="${esc(t('situations.edit'))}" onclick="situationRuleEdit('${esc(rule.id)}')">${recIcon('pencil')}</button>
        <button class="sm icon ghost" title="${esc(rule.enabled ? t('situations.disable') : t('situations.enable'))}" aria-label="${esc(rule.enabled ? t('situations.disable') : t('situations.enable'))}" onclick="situationRuleToggle('${esc(rule.id)}')">${recIcon(rule.enabled ? 'pause' : 'play')}</button>
        <button class="sm icon ghost danger" title="${esc(t('situations.delete'))}" aria-label="${esc(t('situations.delete'))}" onclick="situationRuleDelete('${esc(rule.id)}',false,this)">${recIcon('trash')}</button></div></div>
        <div class="situation-scope-label"${rule.package ? ` title="${esc(rule.package)}"` : ''}>${recIcon(rule.scope === 'application' ? 'app' : 'layers')}<span>${esc(scope)}${rule.scope === 'application' && appName ? ` · ${esc(appName)}` : ''}</span></div>
        <dl class="situation-flow">${flow('eye', t('situations.when_short'), situationPredicateText(rule.when), 'when')}${flow('play', t('situations.actions_short'), actions, 'actions')}${flow('check-circle', t('situations.result_short'), situationPredicateText(rule.expected), 'result')}</dl>
        <details class="sit-compare" data-id="${esc(rule.id)}" data-revision="${esc(rule.revision)}" ontoggle="situationCompareOpen(this)">
          <summary>Сравнить с экраном телефона</summary><div class="sit-check-body"></div></details>
        ${rule.last_outcome || rule.last_at ? `<details class="situation-history-disclosure" ontoggle="if(this.open)situationHistory('${esc(rule.id)}','sitHistory${esc(rule.id)}')"><summary>${esc(t('situations.result_history'))}</summary>
          <div id="sitHistory${esc(rule.id)}"></div></details>` : ''}</li>`;
      }).join('')}</ol>`
        : `<p class="situation-empty">${esc(t('situations.empty'))}</p>`}</section>`;
}

async function situationRulesLoad(scenario, package_, hostId) {
    if (SITUATION.editor) return;
    const context = scenario !== undefined ? {scenario, package: package_ || '', hostId: hostId || 'recSituations'} : SITUATION.context;
    if (!context) return;
    if (context.hostId === 'recSituations' && S.view !== 'device') return;
    if (context.hostId === 'scSituations' && S.view !== 'scen') return;
    SITUATION.context = context;
    const request = ++SITUATION.request, host = $(context.hostId);
    if (!host) return;
    try {
        const data = await api('/api/situations?scenario=' + encodeURIComponent(context.scenario || '') + '&package=' + encodeURIComponent(context.package));
        if (request !== SITUATION.request || $(context.hostId) !== host) return;
        SITUATION.rules = (data.rules || []).filter(rule => rule.scope === 'scenario'
            || (context.package && rule.package === context.package));
        if (REC.edit?.key === context.scenario && !SITUATION.editor) REC.situations = SITUATION.rules.filter(r => r.scope === 'scenario');
        host.innerHTML = situationRulesHtml(SITUATION.rules, context.hostId !== 'recSituations');
        const legacy = host.nextElementSibling;
        if (context.hostId === 'recSituations' && legacy?.classList.contains('pop')) {
            legacy.hidden = false;
            legacy.classList.toggle?.('has-situations', SITUATION.rules.length > 0);
            if (SITUATION.rules.length) { const add = legacy.querySelector?.('.pop-head > button'); if (add) add.innerHTML = recIcon('plus') + esc(t('situations.add_window_rule')); }
            if (!SITUATION.rules.length) host.innerHTML = '';
        }
    } catch (e) {
        if (request !== SITUATION.request) return;
        host.innerHTML = `<p class="situation-error" role="status">${esc(t('situations.rules_failed'))}</p><button class="sm" onclick="situationRulesLoad()">${esc(t('situations.retry'))}</button>`;
    }
}

async function situationHistory(id, hostId) {
    const host = $(hostId), rule = SITUATION.rules.find(r => r.id === id);
    if (!host || !rule) return;
    try {
        const data = await api('/api/situations/rules/' + encodeURIComponent(id) + '/history?revision=' + encodeURIComponent(rule.revision));
        if ($(hostId) !== host || !host.isConnected) return;
        host.innerHTML = (data.events || []).length ? `<ol class="situation-history">${data.events.map(event => {
            const label = event.outcome === 'verified' ? t('situations.auto_success')
                : event.outcome === 'result_failed' ? t('situations.result_failed') : t('situations.check_needed');
            return `<li><strong>${esc(label)}</strong><span>${esc(event.at ? new Date(event.at * 1000).toLocaleString() : '')}</span></li>`;
        }).join('')}</ol>` : `<p>${esc(t('situations.no_auto_run'))}</p>`;
    } catch (e) { if ($(hostId) === host) host.innerHTML = `<p class="situation-error">${esc(t('situations.history_failed'))}</p>`; }
}

async function situationRuleUpdate(old, rule) {
    const owner = old.scenario || SITUATION.editorOwner?.scenario || SITUATION.context?.scenario || '';
    rule = {...rule, scenario: rule.scope === 'application' ? '' : (rule.scenario || owner),
        step_uid: rule.scope === 'application' ? '' : (rule.step_uid || '')};
    const result = await api('/api/situations/rules/' + encodeURIComponent(old.id), {method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({rule, expected_revision: old.revision, command_id: situationCommand(), scenario: owner})});
    const saved = result.rule || rule;
    SITUATION.rules = SITUATION.rules.map(r => r.id === old.id ? saved : r);
    return result;
}

async function situationRuleToggle(id) {
    const rule = SITUATION.rules.find(r => r.id === id); if (!rule) return;
    try { await situationRuleUpdate(rule, {...rule, enabled: !rule.enabled}); await situationRulesLoad(); }
    catch (e) { situationError(e); }
}

async function situationRuleDelete(id, confirmed, button) {
    const rule = SITUATION.rules.find(r => r.id === id); if (!rule) return;
    if (!confirmed && !armConfirm(button, t('situations.delete_confirm'))) return;
    try {
        const query = Object.entries({scope: rule.scope, scenario: rule.scenario || '', package: rule.package, expected_revision: rule.revision})
            .map(([key, value]) => key + '=' + encodeURIComponent(value)).join('&');
        await api('/api/situations/rules/' + encodeURIComponent(id) + '?' + query, {method: 'DELETE'});
        SITUATION.rules = SITUATION.rules.filter(r => r.id !== id); await situationRulesLoad();
    } catch (e) { situationError(e); }
}

function situationRuleEdit(id) {
    const rule = SITUATION.rules.find(r => r.id === id); if (!rule) return;
    if (situationActive() || SITUATION.editor) return situationPending();
    if (!S.active) return pickPhone(t('situations.choose_phone'), serial => {openDevice(serial); situationRuleEdit(id);});
    SITUATION.editorOwner = {scenario: rule.scenario || SITUATION.context?.scenario || REC.edit?.key || '',
        package: rule.package, hostId: SITUATION.context?.hostId || 'recSituations'};
    recSave(); recStash(); SITUATION.editor = situationCopy(rule);
    SITUATION.form = {scope: rule.scope, name: rule.name, when: rule.when, expected: rule.expected, bindings: rule.bindings || {}};
    REC.situationRuleEdit = id; REC.edit = null; REC.situations = []; REC.params = {};
    REC.nextId = 1; REC.steps = rule.steps.map(s => recAdopt(s, rule.assets || {})); REC.baseWidth = rule.screen_width || null; REC.open = null;
    if (typeof recBlocksFromSpan === 'function') recBlocksFromSpan();
    recOpen(true); recBanner(t('situations.edit_hint'));
}

document.addEventListener('DOMContentLoaded', () => { if (localStorage.getItem(SITUATION_KEY)) situationRestore(); });
