'use strict';

/* A task-first entrance. Rendering is read-only; existing owners handle actions.
   Entry text stays in memory until the wizard takes ownership; the wizard can recover tab-local input. */
const START_TASK_KEY = 'farm.start.task.v1';
let startTask = (() => {
    try { return sessionStorage.getItem(START_TASK_KEY) || ''; }
    catch (_) { return ''; }
})();
function startTaskInput(value) {
    startTask = value;
    try {
        if (value) sessionStorage.setItem(START_TASK_KEY, value);
        else sessionStorage.removeItem(START_TASK_KEY);
    } catch (_) { /* The in-memory draft still survives polling. */ }
}
function startHasDraft() {
    if (typeof aiInputDraftRestore === 'function') aiInputDraftRestore();
    return typeof aiHasDraft === 'function' && aiHasDraft();
}
function startTaskShortcut(event) {
    if (event.key !== 'Enter' || !(event.ctrlKey || event.metaKey) || event.altKey || event.isComposing || event.repeat) return;
    event.preventDefault();
    startTaskOpen();
}

function startPhoneAvailable(d) {
    return d.online && d.enabled !== false && !d.lab_only && !d.lab_state_error && !S.hidden?.has(d.serial);
}

function startTaskOpen(origin = 'start', preferredSerial = '') {
    if (origin === 'fleet' && !fleetFirstTaskEligible()) return;
    const state = startState();
    if (state === 'connect') return deviceConnectOpen();
    if (state === 'review') return showView('fleet');
    if (state === 'loading' || state.endsWith('_error')) return;
    const resumeDraft = startHasDraft();
    showView('scen');
    const phones = S.devices.filter(startPhoneAvailable);
    const selected = phones.filter(d => S.selected?.has(d.serial));
    const candidates = selected.length ? selected : phones;
    const preferred = phones.find(d => d.serial === preferredSerial);
    let opened = false;
    try {
        const options = {serial: preferred?.serial || (candidates.length === 1 ? candidates[0].serial : ''),
            returnView: origin === 'fleet' ? 'fleet' : 'start'};
        if (!resumeDraft) options.task = startTask;
        opened = aiOpen(options);
    } catch (error) {
        if (typeof toast === 'function') toast(error.message || 'Не удалось открыть мастер сценария.', 'bad');
    }
    if (!opened) {
        showView(origin === 'fleet' ? 'fleet' : 'start');
        return;
    }
    startTaskInput(''); // The wizard now owns the text, including later edits or clearing it.
    if ($('fleetFirstTaskInput')) $('fleetFirstTaskInput').value = '';
}

function fleetFirstTaskEligible() {
    return S.devicesLoaded && S.scenariosLoaded && !S.devicesError && !S.scenariosError
        && S.devices.some(startPhoneAvailable);
}

function fleetFirstTaskRecord() {
    if (fleetFirstTaskEligible()) scenarioCreateChoose('record');
}

let fleetDraftDismissed = false;
function fleetFirstTaskDismiss() {
    fleetDraftDismissed = true;
    fleetFirstTaskRender();
    document.querySelector('#fleet .tile')?.focus();
}

function fleetFirstTaskRender() {
    const box = $('fleetFirstTask');
    if (!box) return;
    const eligible = fleetFirstTaskEligible();
    box.hidden = !eligible;
    if (!eligible) { delete box.dataset.mode; return; }
    const hasScenarios = S.scenarios.length > 0;
    const draft = startHasDraft();
    if (!draft) fleetDraftDismissed = false;
    const editingTask = box.dataset.mode === 'composer' && document.activeElement?.id === 'fleetFirstTaskInput';
    // Once scenarios exist, creation belongs in Scenarios; keep only resumable work here.
    if (hasScenarios && !draft && !startTask && !editingTask) { box.hidden = true; delete box.dataset.mode; return; }
    if (draft && fleetDraftDismissed) { box.hidden = true; return; }
    const mode = draft ? 'draft' : startTask || editingTask ? 'composer' : 'prompt';
    if (box.dataset.mode === mode) return; // A device poll must never replace a focused textarea.
    box.dataset.mode = mode;
    box.dataset.hasScenarios = String(hasScenarios);
    if (mode === 'prompt') {
        setHTML(box, `<p id="fleetFirstTaskTitle">Создайте первый сценарий</p>
          <button type="button" class="sm" onclick="scenarioCreateOpen()">Создать сценарий</button>`);
        return;
    }
    if (mode === 'draft') {
        setHTML(box, `<p id="fleetFirstTaskTitle">Есть незавершённый сценарий</p>
          <button type="button" class="sm" onclick="startTaskOpen('fleet')">Продолжить черновик</button>
          <button type="button" class="sm ghost fleet-first-task-dismiss" onclick="fleetFirstTaskDismiss()" aria-label="Скрыть подсказку о черновике" title="Скрыть подсказку. Черновик сохранится."><svg class="ic" aria-hidden="true"><use href="#i-x"/></svg></button>`);
        return;
    }
    setHTML(box, `<div class="fleet-first-task-body"><label id="fleetFirstTaskTitle" for="fleetFirstTaskInput">Новая задача</label>
        <textarea id="fleetFirstTaskInput" rows="1" oninput="startTaskInput(this.value)"
          placeholder="${esc(t('start.task_placeholder'))}">${esc(startTask)}</textarea></div>
      <div class="fleet-first-task-actions"><button type="button" class="sm" onclick="startTaskOpen('fleet')">Составить с ИИ</button>
        <button type="button" class="sm" onclick="fleetFirstTaskRecord()">Записать действия</button></div>`);
}

function startState() {
    if (S.scenariosError) return 'scenarios_error';
    if (S.devicesError) return 'devices_error';
    if (!S.scenariosLoaded || !S.devicesLoaded) return 'loading';
    if (!S.devices.some(startPhoneAvailable)) return S.devices.length ? 'review' : 'connect';
    if (!S.scenarios.length) return 'choose_ready';
    return 'run';
}

function startSummary() {
    const available = S.devices.filter(startPhoneAvailable).length;
    const stats = [[t('start.phones'), t('start.availability', {n:available, total:S.devices.length})]];
    if (S.startStatus) stats.push([t('start.running'), S.startStatus.running], [t('start.queued'), S.startStatus.queued]);
    return `<dl class="start-facts">${stats.map(([label, count]) =>
        `<div><dt>${esc(label)}</dt><dd>${esc(String(count ?? '—'))}</dd></div>`).join('')}</dl>`;
}

function startRun() {
    return showView(S.scenariosLoaded && !S.scenarios.length ? 'gallery' : 'scen');
}

async function startRefresh() {
    await Promise.allSettled([loadScenarios(), pollDevices(true), pollJobs()]);
    if (S.view === 'start') startRender();
}

function startRender() {
    const box = $('startContent');
    if (!box) return;
    const state = startState();
    const resume = startHasDraft();
    const connect = state === 'connect';
    const review = state === 'review';
    const loading = state === 'loading';
    const error = state.endsWith('_error');
    const available = !loading && !error;
    const actions = [];
    if (error) actions.push({label:t('common.retry'), icon:'refresh', onClick:'startRefresh()'});
    if (available) {
        actions.push({label:review ? t('start.review') : connect ? t('start.connect') : resume ? t('start.resume_task') : t('start.continue_task'),
            icon:connect || review ? 'phone' : 'sparkle', onClick:'startTaskOpen()'});
        if (!S.scenarios.length && !review && !resume) actions.push({label:t('start.templates'), icon:'grid', onClick:'startRun()'});
    }
    // User edits already live in the textarea; avoid rebuilding it on every poll.
    const active = typeof document !== 'undefined' && document.activeElement;
    const value = active?.id === 'startTask' && active.value === startTask ? active.defaultValue : startTask;
    const field = available && !connect && !review && !resume
        ? `${startSummary()}<label class="start-task-label" for="startTask">${esc(t('start.task_label'))}<kbd aria-hidden="true">${/Mac/.test(typeof navigator !== 'undefined' ? navigator.platform : '') ? '⌘' : 'Ctrl'} + Enter</kbd></label>
           <textarea id="startTask" class="start-task-input" aria-description="${esc(t('start.task_hint'))}" aria-keyshortcuts="Control+Enter Meta+Enter" onkeydown="startTaskShortcut(event)" rows="3" oninput="startTaskInput(this.value)" placeholder="${esc(t('start.task_placeholder'))}">${esc(value)}</textarea>` : '';
    const held = S.startStatus?.held;
    const html = startPanel({
        titleId:'startTitle',
        title:loading ? t('start.loading_title') : error ? t('common.load_error')
            : review ? t('start.review_title') : connect ? t('start.connect_title') : resume ? t('start.draft_title') : t('start.title'),
        text:loading ? t('start.loading_hint') : state === 'devices_error' ? t('start.devices_error_hint')
            : state === 'scenarios_error' ? t('start.scenarios_error_hint')
            : review ? t('start.review_hint') : connect ? t('start.connect_hint') : resume ? t('start.draft_hint') : '',
        role:error ? 'alert' : loading ? 'status' : '',
        image:connect || review || !available ? 'assets/illustrations/farm-connect.png' : 'assets/illustrations/farm-ready.png',
        actions, field,
        below:held > 0 ? `<div class="start-current">
            <button type="button" class="start-attention" onclick="inboxOpen()">
             <svg class="ic" aria-hidden="true"><use href="#i-bell"/></svg>${esc(t('start.held',{n:held}))}
             <svg class="ic" aria-hidden="true"><use href="#i-right"/></svg>
            </button></div>` : '',
    });
    // Polls must preserve keyboard focus and the current DOM when unchanged.
    if (box._startHTML !== html) {
        const input = $('startTask');
        const focused = input && typeof document !== 'undefined' && document.activeElement === input;
        const selection = focused ? [input.selectionStart, input.selectionEnd] : null;
        setHTML(box, html);
        box._startHTML = html;
        if (focused && $('startTask')) {
            $('startTask').value = startTask;
            $('startTask').focus({preventScroll:true});
            $('startTask').setSelectionRange(...selection);
        }
    }
}
