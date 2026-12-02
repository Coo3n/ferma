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
function startTaskOpen(origin = 'start', preferredSerial = '') {
    if (origin === 'fleet' && !fleetFirstTaskEligible()) return;
    const state = startState();
    if (state === 'connect') return deviceConnectOpen();
    if (state === 'loading' || state.endsWith('_error')) return;
    const resumeDraft = startHasDraft();
    showView('scen');
    const phones = S.devices.filter(d => d.online && d.enabled !== false && !S.hidden.has(d.serial));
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
        && S.devices.some(d => d.online && d.enabled !== false && !S.hidden?.has(d.serial));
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
    if (!S.scenariosLoaded || !S.devicesLoaded) return 'loading';
    if (S.devicesError) return 'devices_error';
    if (!S.devices.some(d => d.online && d.enabled !== false && !S.hidden.has(d.serial))) return 'connect';
    if (!S.scenarios.length) return 'choose_ready';
    return 'run';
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
    const hints = {loading: t('start.loading_hint'), devices_error: t('start.devices_error_hint'), scenarios_error: t('start.scenarios_error_hint'), choose_ready: t('start.task_hint'), connect: t('start.connect_hint'), run: t('start.task_hint')};
    const loading = state === 'loading';
    const unavailable = loading || state === 'devices_error' || state === 'scenarios_error';
    const labels = {connect: t('start.connect'), resume: t('start.resume_task'), continue: t('start.continue_task')};
    const primary = unavailable
        ? `<button class="primary" onclick="startRefresh()">${esc(t('common.retry'))}</button>`
        : `<button class="primary" onclick="startTaskOpen()">${esc(labels[state === 'connect' ? 'connect' : resume ? 'resume' : 'continue'])}</button>`;
    const status = S.startStatus;
    const held = status && Number.isFinite(status.held) ? status.held : null;
    const current = held > 0
        ? `<button class="ghost start-attention" onclick="showView('deviations')">${esc(t('start.held', {n: held}))}</button>` : '';
    const html = `<div class="start-workspace">
      <section class="start-entry" aria-labelledby="startTitle">
        <h2 id="startTitle">${esc(t('start.title'))}</h2>
        <p class="start-intro">${esc(t('start.intro'))}</p>
        <ol class="start-path" aria-label="${esc(t('start.path_label'))}">
          <li><span>1</span>${esc(t('start.step_describe'))}</li>
          <li><span>2</span>${esc(t('start.step_check'))}</li>
          <li><span>3</span>${esc(t('start.step_result'))}</li>
        </ol>
        <div class="start-next">
          <p ${state.endsWith('_error') ? 'role="alert"' : 'role="status"'}>${esc(hints[state])}</p>
          ${!unavailable && state !== 'connect' && !resume ? `<label class="start-task-label" for="startTask">${esc(t('start.task_label'))}</label>
            <textarea id="startTask" class="start-task-input" rows="3" oninput="startTaskInput(this.value)" placeholder="${esc(t('start.task_placeholder'))}">${esc(startTask)}</textarea>` : ''}
          <div class="start-actions">${primary}
            ${!unavailable ? `<button class="ghost" onclick="startRun()">${esc(t('start.existing_task'))}</button>` : ''}
          </div>
        </div>
      </section>
      ${current ? `<section class="start-current" aria-labelledby="startCurrentTitle">
        <h3 id="startCurrentTitle">${esc(t('start.current'))}</h3>
        <div class="start-current-content">${current}</div>
      </section>` : ''}
    </div>`;
    // Polls must preserve keyboard focus and the current DOM when unchanged.
    if (box._startHTML !== html) {
        const input = $('startTask');
        const focused = input && typeof document !== 'undefined' && document.activeElement === input;
        const selection = focused ? [input.selectionStart, input.selectionEnd] : null;
        setHTML(box, html);
        box._startHTML = html;
        if (focused && $('startTask')) {
            $('startTask').focus();
            $('startTask').setSelectionRange(...selection);
        }
    }
}
