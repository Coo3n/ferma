'use strict';

/* ИИ-мастер сюжетов: Описание → Шаги и ревью → Проверка на телефоне → Улучшения.
   Справочник API — docs/public-api.md (/api/ai/*).
   Редактор не дублируем: сохранение — POST /api/recorder/save, глубокая правка —
   editScenario() из recorder.js. Чистые функции (aiApplyFix, aiAccept, ...) проверяет
   backend/tests/test_ai_wizard_js.py; UI ниже них трогает DOM только внутри функций. */

const AI_STAGES = ['Описание', 'Шаги', 'Проверка', 'Улучшения'];
const AI_MASK = '********';
const AI_ACTIVE = ['queued', 'running', 'held', 'cancelling'];
const AI_STATUS = {
    queued: 'в очереди', running: 'идёт', held: 'ждёт человека', cancelling: 'останавливается',
    passed: 'прошёл', failed: 'упал', cancelled: 'остановлен', canceled: 'остановлен',
    unknown: 'исход неизвестен', rejected: 'не запущено: очередь заполнена',
};
const AI_BASIS = {analysis: 'по анализу', result: 'по результату запуска', assumption: 'предположение'};
const AI_SEV = {high: 'важно', med: 'средне', low: 'мелочь'};
const AI_KIND = {
    click: 'Нажать', tap: 'Нажать на экран', type: 'Ввести текст', swipe: 'Смахнуть',
    wait: 'Пауза', key: 'Клавиша', back: 'Назад', home: 'Домой', launch: 'Открыть приложение',
    app: 'Открыть приложение', ensure_app: 'Приложение готово', expect: 'Проверить экран',
};

/* ------------------------------------------------------------ чистые функции */

function aiIsActive(status) {
    return AI_ACTIVE.includes(status);
}

function aiStepLabel(step) {
    if (!step || typeof step !== 'object') return 'Шаг';
    const a = step.args && typeof step.args === 'object' ? step.args : {};
    // Use the builder's human labels for recipe kinds (sleep, launch_app, blocks…).
    // Older AI responses used args.text instead of the recipe's args.value.
    if (typeof recLabel === 'function' && !(step.kind === 'type' && typeof a.text === 'string' && a.value === undefined)) {
        return recLabel(Object.assign({}, step, {args: a}));
    }
    const head = AI_KIND[step.kind] || String(step.kind || 'Шаг');
    let tail = '';
    const sel = step.selector && typeof step.selector.args === 'string'
        ? /(?:text|description)="([^"]+)"/.exec(step.selector.args) : null;
    if (sel) tail = '«' + sel[1] + '»';
    else {
        const v = ['text', 'name', 'label', 'package', 'app', 'key', 'seconds', 'value']
            .map(k => a[k]).find(x => typeof x === 'string' || typeof x === 'number');
        if (v !== undefined) tail = '«' + String(v).slice(0, 60) + '»';
    }
    return tail ? head + ' ' + tail : head;
}

function aiTextArg(step) {
    if (!step || step.kind !== 'type' || !step.args) return null;
    if (typeof step.args.value === 'string') return 'value';
    return typeof step.args.text === 'string' ? 'text' : null;
}

/* A simple final assertion is stored as an ordinary recorder wait. Only this
   exact shape is editable here; arbitrary user assertions stay untouched. */
function aiExpectedRead(steps) {
    const index = steps.length - 1, step = steps[index];
    if (!step || step.kind !== 'wait' || step.args?.timeout !== 20 || step.args?.on_fail !== 'fail'
        || step.optional || step.retries || step.param || step.any?.length !== 1) return null;
    if (steps.some((s, i) => i < index && Number.isInteger(s.args?.span) && i + s.args.span >= index)) return null;
    const match = /^(text|packageName)=("(?:[^"\\]|\\.)*"), (text|packageName)=("(?:[^"\\]|\\.)*")$/.exec(step.any[0]);
    if (!match || match[1] === match[3]) return null;
    try {
        const value = {[match[1]]: JSON.parse(match[2]), [match[3]]: JSON.parse(match[4])};
        if (!value.text.trim() || !/^[A-Za-z]\w*(\.[A-Za-z]\w*)+$/.test(value.packageName)) return null;
        return {text: value.text, package: value.packageName};
    } catch (_) { return null; }
}

function aiExpectedForm() {
    if (!W.expectedForm) {
        const app = [...W.steps].reverse().find(s => s.kind === 'launch_app' && !s.param && s.args?.package);
        W.expectedForm = aiExpectedRead(W.steps) || {text: '', package: app?.args.package || ''};
    }
    return W.expectedForm;
}

function aiExpectedApps() {
    const seen = new Set();
    return W.steps.filter(step => step.kind === 'launch_app' && !step.param)
        .map(step => String(step.args?.package || '').trim())
        .filter(pkg => {
            if (!/^[A-Za-z]\w*(\.[A-Za-z]\w*)+$/.test(pkg) || seen.has(pkg)) return false;
            seen.add(pkg);
            return true;
        });
}

function aiExpectedError(form = aiExpectedForm()) {
    if (!form.text.trim()) return '';
    return /^[A-Za-z]\w*(\.[A-Za-z]\w*)+$/.test(form.package.trim()) ? '' : t('ai.expected_app_error');
}

function aiExpectedInput(field, value) {
    const form = aiExpectedForm(), previous = aiExpectedRead(W.steps);
    if (form[field] === value) return;
    form[field] = value;
    if (!aiExpectedError(form)) {
        const next = previous ? W.steps.slice(0, -1) : W.steps.slice();
        if (form.text.trim()) next.push({kind: 'wait', args: {timeout: 20, on_fail: 'fail'},
            // Put text first so the existing runner's timeout error names it.
            any: [`text=${JSON.stringify(form.text.trim())}, packageName=${JSON.stringify(form.package.trim())}`]});
        W.steps = next;
    }
    aiTouch(true);
    aiRender();
}

function aiExpectedStatus(run) {
    const pending = {kind: 'need', text: t('ai.expected_pending')};
    if (!run || W.dirty || run.is_current !== true || !W.version || run.version !== W.version
        || !run.serial || run.serial !== W.serial) return pending;
    if (run.trial_finalizing) return {kind: 'need', text: W.trialPollCount >= 30
        ? 'Подтверждение задержалось. Откройте эту проверку позже.'
        : 'Сохраняем подтверждение результата…'};
    const index = W.steps.length - 1;
    const last = (run.timeline || []).find((s, i) => (s.i ?? s.index ?? i) === index);
    if (run.status === 'failed' && last && ['failed', 'error'].includes(last.status)) {
        return {kind: 'bad', text: t('ai.expected_failed')};
    }
    if (run.status === 'passed' && run.expected_outcome?.scope === 'screen'
        && run.expected_outcome.state === 'confirmed'
        && run.review_required === false && run.partial_run === false
        && !run.operator_actions?.length && !run.review_flags?.length && last && !last.degraded
        && ['ok', 'passed'].includes(last.status)) return {kind: 'ok', text: t('ai.expected_found')};
    return {kind: 'need', text: t('ai.expected_unconfirmed')};
}

/* Одна правка: replace/insert/delete по индексу (0-based). Не мутирует вход.
   -> {steps} или {error: 'причина'}. insert вставляет ПЕРЕД index (index == длине — в конец). */
function aiApplyFix(steps, fix) {
    if (!fix || typeof fix !== 'object') return {error: 'у замечания нет готовой правки'};
    const n = steps.length, i = fix.index;
    if (!Number.isInteger(i)) return {error: 'правка без номера шага'};
    const rows = aiStepLayout(steps), row = rows?.[i];
    // Single-step model suggestions cannot replace a frame, add a new
    // header that captures neighbours or splice between linked arms.
    if (!rows || row?.locked || AI_FRAME_KINDS.has(fix.step?.kind)
        || (fix.op !== 'insert' && row && row.end !== i + 1)
        || (fix.op === 'insert' && (row?.parent || (i === n && aiExpectedRead(steps))))) {
        return {error: 'Правка меняет границы блока. Измените его в конструкторе.'};
    }
    const out = steps.slice();
    if (fix.op === 'delete') {
        if (i < 0 || i >= n) return {error: 'шага с таким номером уже нет'};
        if (!aiCanRemove(row)) return {error: 'В блоке должен остаться хотя бы один шаг.'};
        return {steps: aiRemoveSteps(steps, row)};
    } else if (fix.op === 'replace') {
        if (i < 0 || i >= n) return {error: 'шага с таким номером уже нет'};
        if (!fix.step || !fix.step.kind) return {error: 'в правке нет нового шага'};
        out[i] = fix.step;
    } else if (fix.op === 'insert') {
        if (i < 0 || i > n) return {error: 'неверное место для вставки'};
        if (!fix.step || !fix.step.kind) return {error: 'в правке нет нового шага'};
        out.splice(i, 0, fix.step);
    } else {
        return {error: 'неизвестный тип правки'};
    }
    return {steps: out};
}

/* Замечание корректно для списка из n шагов (клиентская страховка к серверной проверке). */
function aiFindingValid(f, n) {
    if (!f || typeof f !== 'object' || !f.id || !f.title) return false;
    if (!Array.isArray(f.steps) || !f.steps.length) return false;
    if (!f.steps.every(i => Number.isInteger(i) && i >= 0 && i < n)) return false;
    if (f.fix) {
        if (!['replace', 'insert', 'delete'].includes(f.fix.op) || !Number.isInteger(f.fix.index)) return false;
        const lim = f.fix.op === 'insert' ? n : n - 1;
        if (f.fix.index < 0 || f.fix.index > lim) return false;
    }
    return true;
}

/* После принятой правки остальные замечания сдвигаются; задетые — устаревают. */
function aiShiftFindings(findings, fix, doneId) {
    const shift = fix.op === 'delete' ? -1 : (fix.op === 'insert' ? 1 : 0);
    return findings.map(f => {
        if (f.id === doneId) return f;
        const g = Object.assign({}, f);
        const hit = i => (fix.op === 'insert' ? false : i === fix.index);
        if (g.steps.some(hit) || (g.fix && g.fix.op !== 'insert' && hit(g.fix.index))) {
            if (g.state === undefined || g.state === 'pending') g.state = 'stale';
            return g;
        }
        const mv = i => (i > fix.index || (fix.op === 'insert' && i === fix.index)) ? i + shift : i;
        g.steps = g.steps.map(mv);
        if (g.fix) g.fix = Object.assign({}, g.fix, {index: mv(g.fix.index)});
        return g;
    });
}

/* Ответ принимается, только если он на последний запрос своего канала, шаги не менялись
   с момента запроса и (если версии известны) версия та же. cur = {req:{канал:n}, editSeq}. */
function aiAccept(cur, tok, reply) {
    if (!tok || !reply) return false;
    if (tok.session !== undefined && tok.session !== cur.session) return false;
    if ((cur.req[tok.ch] || 0) !== tok.n) return false;
    if (tok.seq !== undefined && tok.seq !== cur.editSeq) return false;
    if (tok.request_id && reply.request_id && reply.request_id !== tok.request_id) return false;
    if (tok.version && reply.version && reply.version !== tok.version) return false;
    return true;
}

/* Что говорит шапка про проверку на телефоне. */
function aiRunBadge(runs, dirty, hasSteps) {
    const last = (runs || [])[0];
    if (!hasSteps) return {kind: 'none', text: ''};
    if (!last) return {kind: 'need', text: 'Не проверен на телефоне'};
    if (dirty || !last.is_current) return {kind: 'need', text: 'Нужна новая проверка'};
    // PASSED means execution completed; it does not prove the intended business result.
    const s = last.status;
    if (s === 'passed') {
        if (last.partial_run) return {kind: 'need', text: t('ai.run_partial')};
        if (last.operator_actions && last.operator_actions.length) return {kind: 'need', text: t('ai.run_assisted')};
        if (last.review_required || (last.review_flags && last.review_flags.length)) {
            return {kind: 'need', text: t('ai.run_uncertain')};
        }
        return {kind: 'ok', text: t('ai.run_completed')};
    }
    if (s === 'failed' || s === 'error') return {kind: 'bad', text: 'Проверка не прошла'};
    if (s === 'cancelled' || s === 'canceled') return {kind: 'need', text: 'Проверка остановлена'};
    return {kind: 'need', text: aiIsActive(s) ? 'Идёт проверка' : 'Нужна новая проверка'};
}

function aiGroupObs(list) {
    const g = {confirmed: [], probable: [], unverified: []};
    (list || []).forEach(o => {
        if (!o || !o.text) return;
        (g[o.basis] || g.unverified).push(o);   // неизвестная основа — только «не проверено»
    });
    return g;
}

/* Прогресс локальной загрузки: число — только если сервер дал percent. */
function aiProgress(task) {
    if (!task) return {kind: 'none', text: ''};
    const stage = task.stage || '';
    if (task.state === 'error') return {kind: 'error', text: task.error || 'ошибка загрузки'};
    if (task.state === 'cancelled') return {kind: 'cancelled', text: 'загрузка отменена'};
    if (task.state === 'done') return {kind: 'done', text: 'готово'};
    if (typeof task.percent === 'number') return {kind: 'real', value: task.percent, text: stage + ' ' + Math.round(task.percent) + '%'};
    return {kind: 'indeterminate', text: stage || 'идёт подготовка'};
}

function aiVisionText(v) {
    if (v === 'yes') return 'Картинки понимает';
    if (v === 'no') return 'Картинки не понимает: скриншоты не анализируются';
    return 'Картинки: не удалось выяснить';
}

function aiRiskyText(risky) {
    return (risky || []).map(r => `Шаг ${Number(r.index) + 1}: ${r.reason || 'рискованное действие'}`);
}

function aiKeyFromName() {
    const d = new Date(), p = n => String(n).padStart(2, '0');
    return `ai_${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
}

function aiTitleFromTask(task) {
    const text = String(task || '').trim();
    // Sentence punctuation ends a title only at a boundary, not inside a package or URL.
    const first = (text.split(/[.!?](?=\s|$)|[\n,;]/, 1)[0].trim() || text).replace(/\s+/g, ' ');
    const points = Array.from(first);
    if (points.length <= 44) return first;
    let cut = points.slice(0, 43).join('');
    if (!/\s/.test(points[43]) && !/\s$/.test(cut) && cut.includes(' ')) {
        cut = cut.slice(0, cut.lastIndexOf(' '));
    }
    return cut.trimEnd() + '…';
}

/* ------------------------------------------------------------------- состояние */

const W = {
    open: false, stage: 0, key: null, name: '', steps: [], recipe: null,
    saved: false, dirty: false, version: null, editSeq: 0, req: {}, rid: 0, session: 0, phoneSeq: 0,
    task: '', serial: '', questions: null, answers: [], needsScreen: false, notes: [],
    draftInputSeq: 0, draftFailure: null, settingsRecovery: null,
    draftOperation: null, connectionSeq: 0, draftRecoveryWarning: '',
    findings: null, dropped: 0, reviewMsg: '',
    runs: [], run: null, runMsg: '', risky: null, poll: null,
    analysis: null, analysisMsg: '', busy: {},
    trialPollRunId: null, trialPollCount: 0,
    expectedForm: null,
    useBlocks: false, blocks: null, blockKeys: [], blocksMsg: '',
    set: null, setTimer: null, local: null, task2: null,
    connectionState: 'unchecked', connectionRead: 0, connectionPromise: null,
};

// Keep the v1 storage key so existing task-only drafts can migrate in place.
// This is an editable NEW scenario, never a saved recipe or execution receipt.
const AI_INPUT_DRAFT_KEY = 'ai-wizard-input-v1';
const AI_INPUT_DRAFT_BYTES = 512 * 1024;
let aiInputDraftRestored = false;
// Runtime-only ownership: newer edits can outlive the first save's reply.
// The key itself is never included in the reload scratch.
let aiInputDraftScratchKey = null;
let aiDraftReload = null;

function aiInputDraftClear() {
    aiInputDraftScratchKey = null;
    aiDraftReload = null;
    try { sessionStorage.removeItem(AI_INPUT_DRAFT_KEY); } catch (_) { /* storage may be disabled */ }
}

function aiInputDraftJSON(value, depth = 0, budget = {left: 10000}) {
    if (--budget.left < 0 || depth > 8) return false;
    if (value === null || typeof value === 'boolean') return true;
    if (typeof value === 'string') return value.length <= 20000;
    if (typeof value === 'number') return Number.isFinite(value);
    if (typeof value !== 'object') return false;
    const array = Array.isArray(value), proto = Object.getPrototypeOf(value);
    // Accept plain JSON objects from another realm as well as this window.
    if (!array && proto !== null && (Object.getPrototypeOf(proto) !== null
        || !Object.hasOwn(proto, 'constructor') || proto.constructor.name !== 'Object')) return false;
    const keys = Object.keys(value);
    if (keys.length > 200 || (array && (value.length > 200 || keys.length !== value.length))) return false;
    return keys.every(key => key.length <= 128 && !['__proto__', 'prototype', 'constructor'].includes(key)
        && Object.hasOwn(Object.getOwnPropertyDescriptor(value, key), 'value')
        && aiInputDraftJSON(value[key], depth + 1, budget));
}

function aiInputDraftSize(raw) {
    if (raw.length > AI_INPUT_DRAFT_BYTES) return false;
    let bytes = 0;
    for (const char of raw) {
        const point = char.codePointAt(0);
        bytes += point <= 0x7f ? 1 : point <= 0x7ff ? 2 : point <= 0xffff ? 3 : 4;
        if (bytes > AI_INPUT_DRAFT_BYTES) return false;
    }
    return true;
}

function aiInputDraftData(draft) {
    const str = (v, max) => typeof v === 'string' && v.length <= max;
    const strings = (v, max) => Array.isArray(v) && v.length <= max && v.every(x => str(x, 20000));
    if (!draft || !str(draft.task, 20000) || !str(draft.serial, 512)) return null;
    if (draft.version === 1) draft = {version: 2, task: draft.task, serial: draft.serial,
        name: '', steps: [], questions: null, answers: [], expectedForm: null, notes: [], needsScreen: false};
    if (draft.version !== 2 || draft.useBlocks || !str(draft.name, 512)
        || !Array.isArray(draft.steps) || draft.steps.length > 200
        || !draft.steps.every(step => step && !Array.isArray(step) && str(step.kind, 80) && step.kind
            && (step.args === undefined || (step.args && typeof step.args === 'object' && !Array.isArray(step.args))))
        || !(draft.questions === null || strings(draft.questions, 100)) || !strings(draft.answers, 100)
        || !strings(draft.notes, 100) || typeof draft.needsScreen !== 'boolean'
        || !(draft.expectedForm === null || (str(draft.expectedForm?.text, 20000) && str(draft.expectedForm?.package, 512)))) return null;
    // Explicit allowlist prevents untrusted extra fields from becoming wizard state.
    const clean = {version: 2, task: draft.task, serial: draft.serial, name: draft.name,
        steps: draft.steps, questions: draft.questions, answers: draft.answers,
        expectedForm: draft.expectedForm === null ? null : {text: draft.expectedForm.text, package: draft.expectedForm.package},
        notes: draft.notes, needsScreen: draft.needsScreen};
    const generation = aiDraftDescriptor(draft.generation);
    if (generation) clean.generation = generation;
    return aiInputDraftJSON(clean) ? clean : null;
}

function aiInputDraftSave() {
    if ((W.key && W.key !== aiInputDraftScratchKey) || W.useBlocks || W.answers.length > 100
        || !(W.task || W.name || W.steps.length || W.questions?.length)) return aiInputDraftClear();
    try {
        const draft = aiInputDraftData({version: 2, task: W.task, serial: W.serial, name: W.name,
            steps: W.steps, questions: W.questions, answers: Array.from(W.answers, answer => answer === undefined ? '' : answer), expectedForm: W.expectedForm,
            notes: W.notes, needsScreen: W.needsScreen, generation: aiDraftStoredDescriptor()});
        if (!draft) return aiInputDraftClear();
        const raw = JSON.stringify(draft);
        if (!aiInputDraftSize(raw)) return aiInputDraftClear();
        sessionStorage.setItem(AI_INPUT_DRAFT_KEY, raw);
    } catch (_) { aiInputDraftClear(); }
}

function aiInputDraftRestore() {
    if (aiInputDraftRestored) return;
    aiInputDraftRestored = true;
    if (aiHasDraft()) return;
    try {
        const raw = sessionStorage.getItem(AI_INPUT_DRAFT_KEY);
        if (!raw) return;
        if (!aiInputDraftSize(raw)) return aiInputDraftClear();
        const draft = aiInputDraftData(JSON.parse(raw));
        if (!draft) return aiInputDraftClear();
        W.task = draft.task; W.serial = draft.serial; W.name = draft.name;
        W.steps = draft.steps; W.questions = draft.questions; W.answers = draft.answers;
        W.expectedForm = draft.expectedForm; W.notes = draft.notes; W.needsScreen = draft.needsScreen;
        W.stage = W.steps.length ? 1 : 0;
        W.dirty = W.steps.length > 0;
        W.saved = false; W.key = null; W.recipe = null; W.version = null;
        W.run = null; W.runs = []; W.draftOperation = null;
        aiDraftReload = draft.generation ? {descriptor: draft.generation, scope: aiDraftReloadScope()} : null;
        W.draftInputSeq++;
        aiInputDraftSave();
    } catch (_) { aiInputDraftClear(); }
}

function aiDraftDescriptor(value) {
    if (!value || value.version !== 1 || typeof value.command_id !== 'string'
        || !/^[A-Za-z0-9_-]{1,128}$/.test(value.command_id)
        || typeof value.scope !== 'string' || !/^[a-f0-9]{64}$/.test(value.scope)
        || typeof value.withAnswers !== 'boolean') return null;
    // At most one small descriptor; never persist tokens, settings or input copies.
    return {version: 1, command_id: value.command_id, scope: value.scope, withAnswers: value.withAnswers};
}

function aiDraftReloadScope() {
    // Stable editable scope only: phoneSeq/session/editSeq are runtime counters.
    return JSON.stringify([W.task, W.serial, W.name, W.steps, W.questions,
        Array.from(W.answers, answer => answer === undefined ? '' : answer),
        W.expectedForm, W.notes, W.needsScreen]);
}

function aiDraftStoredDescriptor() {
    if (W.key || W.useBlocks) return null;
    const scope = aiDraftReloadScope(), op = W.draftOperation;
    if (op?.pending && op.reloadScope === scope && op.connection === W.connectionSeq)
        return op.descriptor;
    return aiDraftReload?.scope === scope ? aiDraftReload.descriptor : null;
}

async function aiDraftScopeHash(scope) {
    try {
        const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(scope));
        return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
    } catch (_) { return null; }
}

function aiDraftClearPrevious() {
    let previous;
    try { previous = aiDraftDescriptor(JSON.parse(sessionStorage.getItem(AI_INPUT_DRAFT_KEY))?.generation); }
    catch (_) { /* Unavailable storage still permits an in-memory operation. */ }
    aiInputDraftSave(); // New op has no descriptor yet: clear A before hashing B.
    if (!previous) return true;
    try {
        if (aiDraftDescriptor(JSON.parse(sessionStorage.getItem(AI_INPUT_DRAFT_KEY))?.generation))
            sessionStorage.removeItem(AI_INPUT_DRAFT_KEY);
        return !aiDraftDescriptor(JSON.parse(sessionStorage.getItem(AI_INPUT_DRAFT_KEY))?.generation);
    } catch (_) { return false; }
}

async function aiDraftPersist(op) {
    if (W.key || W.useBlocks) return false;
    const scope = await aiDraftScopeHash(op.reloadScope);
    if (!scope || !aiDraftOwned(op) || op.reloadScope !== aiDraftReloadScope()) return false;
    op.descriptor = {version: 1, command_id: op.id, scope, withAnswers: op.withAnswers};
    aiInputDraftSave();
    try {
        const saved = aiInputDraftData(JSON.parse(sessionStorage.getItem(AI_INPUT_DRAFT_KEY)));
        if (saved?.generation?.command_id === op.id && saved.generation.scope === scope) return true;
    } catch (_) { /* Editor and in-memory GET recovery remain usable. */ }
    op.descriptor = null;
    return false;
}

async function aiDraftRestoreOnOpen() {
    if (!W.open || W.key || W.useBlocks || W.busy.draft || aiDraftPending()) return;
    const scope = aiDraftReloadScope(), previous = W.draftOperation;
    const local = previous?.pending && previous.reloadScope === scope && previous.connection === W.connectionSeq;
    const descriptor = local ? previous.descriptor : aiDraftReload?.descriptor;
    if (!local && !descriptor) return;
    const tok = aiBegin('draft');
    const op = {id: local ? previous.id : descriptor.command_id, tok, input: aiDraftInputSnapshot(),
        inputSeq: W.draftInputSeq, connection: W.connectionSeq, task: W.task,
        withAnswers: local ? previous.withAnswers : descriptor.withAnswers,
        pending: true, reloadScope: scope, descriptor, restored: true};
    W.draftOperation = op;
    aiDraftReload = null;
    W.stage = 0; // Keep existing steps, but expose the pending generation's status.
    W.busy.draft = true;
    try {
        if (descriptor && await aiDraftScopeHash(scope) !== descriptor.scope) {
            if (aiDraftOwned(op)) {
                op.pending = false;
                W.draftMsg = 'Сохранённый запрос не соответствует текущему вводу. Старый ответ не применён.';
                aiInputDraftSave();
            }
            return;
        }
        if (!aiDraftOwned(op) || scope !== aiDraftReloadScope()) return;
        W.busy.draft = false;
        await aiRecoverDraft(); // One GET on opening; never dispatch a new draft.
    } finally {
        if (aiCurrent(tok)) { W.busy.draft = false; aiRender(); }
    }
}

function aiBegin(ch, extra) {
    W.req[ch] = (W.req[ch] || 0) + 1;
    return Object.assign({ch, n: W.req[ch], seq: W.editSeq, session: W.session,
        request_id: `${ch}-${W.req[ch]}-${Date.now().toString(36)}`}, extra || {});
}

function aiCurrent(tok) {
    return W.open && tok.session === W.session && W.req[tok.ch] === tok.n;
}

function aiInvalidate() {
    W.session++;
    aiPollStop();
    for (const ch of ['blocks', 'draft', 'load', 'save', 'snapshot', 'review', 'runs', 'run', 'openRun', 'poll', 'analyze', 'stop', 'builder']) {
        W.req[ch] = (W.req[ch] || 0) + 1;
    }
    W.busy = {};
    W.risky = null;
}

function aiSelectPhone(serial) {
    if (serial === W.serial) return;
    W.serial = serial;
    aiInputDraftSave();
    W.phoneSeq++;
    for (const ch of ['draft', 'run']) {
        W.req[ch] = (W.req[ch] || 0) + 1;
        W.busy[ch] = false;
    }
    W.risky = null;
}

/* fetch с телом ошибки: api() теряет верхнеуровневый {risky}. */
async function aiCall(method, path, body) {
    let res;
    try {
        res = await fetch('/api/ai' + path, {method, headers: {'Content-Type': 'application/json'},
            body: body === undefined ? undefined : JSON.stringify(body)});
    } catch (e) {
        throw Object.assign(new Error(t('ai.connection_error')), {status: 0});
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
        const d = data && data.detail;
        const msg = typeof d === 'string' ? d : d && typeof d.message === 'string' ? d.message
            : res.status === 404 ? t('ai.feature_missing')
            : res.status >= 500 ? 'ошибка на ферме или в модели, попробуйте ещё раз' : 'запрос отклонён';
        throw Object.assign(new Error(msg), {status: res.status, body: data});
    }
    try { window.journeyObserveResponse?.('/api/ai' + path, data); } catch (_) {}
    return data;
}

const aiGet = p => aiCall('GET', p);
const aiPost = (p, b) => aiCall('POST', p, b === undefined ? {} : b);

function aiDraftConnectionError(error) {
    const message = String(error?.message || '');
    // /draft wraps provider failures in 502; HTTP status alone also covers recipe errors.
    return /^(?:нейросеть не ответила:\s*)?нейросеть (?:ответила ошибкой (?:401|403|404)\b|недоступна:)/i.test(message)
        || /^(?:сначала укажите адрес нейросети в настройках|адрес нейросети должен начинаться с http)/i.test(message);
}

function aiDraftInputSnapshot() {
    return JSON.stringify([W.task, W.serial, W.phoneSeq, W.useBlocks, W.blockKeys,
        (W.blocks || []).filter(b => (W.blockKeys || []).includes(b.key)).map(b => [b.key, b.eligible, b.bundle_revision]),
        W.questions, W.answers]);
}

function aiRecoveryCurrent(failure) {
    return !!failure && W.open && W.stage === 0 && W.draftFailure === failure
        && W.session === failure.session && W.req.draft === failure.request
        && W.editSeq === failure.editSeq && W.draftInputSeq === failure.inputSeq
        && aiDraftInputSnapshot() === failure.input;
}

function aiRecoveryReset() { W.settingsRecovery = null; }
function aiRecoveryInvalidate() {
    W.connectionSeq++;
    const wasVerified = !!W.settingsRecovery?.verified;
    if (W.settingsRecovery) W.settingsRecovery.verified = null;
    return wasVerified;
}
function aiRecoveryOpen() {
    const failure = W.draftFailure;
    W.settingsRecovery = aiRecoveryCurrent(failure) && W.draftMsg === failure.message
        ? {failure, panel: $('aiSet'), verified: null, cleared: false} : null;
}
function aiRecoveryOwned(r) {
    return !!r && aiSetAlive() && $('aiSet') === r.panel && aiRecoveryCurrent(r.failure);
}
function aiRecoveryConfirm(probe, saved, fresh) {
    const r = W.settingsRecovery;
    if (!aiRecoveryOwned(r) || probe?.reachable !== true || probe?.text_ok !== true
        || !saved?.url || !saved?.model || saved.url !== fresh?.url || saved.model !== fresh?.model
        || (W.draftMsg !== r.failure.message && !(r.cleared && W.draftMsg === ''))) return;
    r.verified = {url: fresh.url, model: fresh.model};
    r.cleared = true;
    W.draftMsg = '';
    aiRender();
}
function aiRecoveryReady() {
    const r = W.settingsRecovery;
    return aiRecoveryOwned(r) && !!r.verified && W.draftMsg === ''
        && W.set?.url === r.verified.url && W.set?.model === r.verified.model;
}
async function aiRecoveryContinue() {
    if (!aiRecoveryReady() || W.busy.draft || W.busy.blocks) return;
    const withAnswers = W.settingsRecovery.failure.withAnswers;
    aiSettingsClose();
    return aiDraft(withAnswers, true);
}

const AI_TRIAL_STORAGE = 'farm.ai-trial-commands.v1';

function aiPendingTrials(strict = false) {
    try {
        const rows = JSON.parse(localStorage.getItem(AI_TRIAL_STORAGE) || '[]');
        if (!Array.isArray(rows) || rows.some(r => !r || typeof r.command_id !== 'string'
            || typeof r.scenario_key !== 'string' || typeof r.version !== 'string' || typeof r.serial !== 'string')) throw Error();
        return rows;
    } catch (_) {
        if (strict) throw Error('Не удалось прочитать сохранённые команды. Проверьте прежние запуски перед очисткой хранилища браузера.');
        return [];
    }
}

function aiRememberTrial(body, remove = false) {
    const rows = aiPendingTrials(true).filter(r => r.command_id !== body.command_id);
    if (!remove) rows.push(body);
    if (rows.length > 100) throw Error('Слишком много проверок без подтверждённого ответа. Сначала восстановите их.');
    try { localStorage.setItem(AI_TRIAL_STORAGE, JSON.stringify(rows)); }
    catch (_) { throw Error('Браузер не сохранил команду проверки. Разрешите локальное хранилище и повторите.'); }
    if (typeof scRenderTrialRecovery === 'function') scRenderTrialRecovery();
}

function aiTrialRecoveryPanel() {
    const pending = aiPendingTrials();
    const finishedCurrent = W.recoveredJob && W.run?.job_id === W.recoveredJob
        && !aiIsActive(W.run.status) && W.run.status !== 'queued';
    return (pending.length ? `<section class="ai-card" aria-label="Восстановление проверок">
      <h3>Проверки без подтверждённого ответа</h3>
      <p class="ai-note">Проверка могла начаться. Восстановление использует прежнюю команду и не создаёт дубликат принятого запуска.</p>
      ${pending.map(r => `<div class="ai-row"><span>${esc(r.scenario_key)} · ${esc(r.serial)} · версия ${esc(r.version)}</span>
        <button data-act="recover-trial" data-id="${esc(r.command_id)}" ${W.busy.run ? 'disabled' : ''}>Восстановить проверку</button></div>`).join('')}
      </section>` : '') + (W.recoveryMsg && !finishedCurrent ? `<div class="ai-card" role="status">${esc(W.recoveryMsg)}
        ${W.recoveredJob && !(W.stage === 2 && aiHeldTrialJob()?.job_id === W.recoveredJob) ? `<button data-act="trial-job" data-id="${esc(W.recoveredJob)}">Открыть запуск</button>` : ''}</div>` : '');
}

function aiApplyTrialReply(body, r, recovered = false) {
    if (!r.run_id || (r.state !== 'unknown' && !r.job_id)) throw Error('Ферма не подтвердила запуск. Восстановите эту проверку.');
    if (r.state === 'unknown') {
        W.recoveredJob = null;
        W.runMsg = W.recoveryMsg = 'Исход проверки неизвестен. Повторного запуска не будет. Проверьте телефон и журнал «Запуски»; затем при необходимости создайте новую проверку.';
        return;
    }
    aiRememberTrial(body, true);
    W.recoveredJob = r.job_id;
    W.recoveryMsg = recovered ? 'Проверка восстановлена. Следите за результатом ниже.'
        : 'Проверка отправлена на выбранный телефон.';
    if (W.key === body.scenario_key && W.serial === body.serial) {
        W.run = {run_id: r.run_id, job_id: r.job_id, status: 'queued', version: body.version,
            serial: body.serial, timeline: [], is_current: W.version === body.version && !W.dirty};
        W.runMsg = '';
        aiPollStart();
        aiRefreshRuns().then(() => W.open && aiRender());
    }
    aiLive(recovered ? 'Проверка восстановлена' : 'Проверка запущена');
}

function aiCapacityRefusal(error) {
    const detail = error.body?.detail;
    return error.status === 429 && detail?.code === 'queue_capacity_exceeded'
        && detail.submission_state === 'not_enqueued' && !detail.command_consumed;
}

async function aiRecoverTrial(commandId) {
    if (!W.open || W.busy.run) return;
    const body = aiPendingTrials().find(r => r.command_id === commandId);
    if (!body) return;
    const tok = aiBegin('run');
    W.req.openRun = (W.req.openRun || 0) + 1;
    W.busy.run = true;
    W.recoveryMsg = '';
    W.recoveredJob = null;
    aiRender();
    try {
        const r = await aiPost('/run', body);
        if (aiCurrent(tok)) aiApplyTrialReply(body, r, true);
    } catch (e) {
        if (aiCapacityRefusal(e)) aiRememberTrial(body, true);
        if (aiCurrent(tok)) W.runMsg = W.recoveryMsg = 'Не удалось восстановить проверку: ' + e.message;
    } finally {
        if (aiCurrent(tok)) { W.busy.run = false; aiRender(); }
    }
}

function aiTouch(clearFindings) {
    W.risky = null;
    W.editSeq++;
    W.dirty = true;
    W.version = null;
    W.analysis = null;
    if (clearFindings) {
        W.findings = null;
        W.reviewMsg = t('ai.steps_changed');
    }
    aiInputDraftSave();
}

function aiLive(text) {
    const box = $('aiLive');
    if (box) box.textContent = text;
}

/* ------------------------------------------------------------------- вход */

function aiHasDraft() {
    return !!(W.task || W.name || W.steps.length || W.key || W.dirty || W.questions?.length || W.answers.length || W.draftOperation || W.stage);
}

function aiConnectionApply(data) {
    W.connectionRead++;
    W.connectionState = data && typeof data.url === 'string' && data.url.trim()
        && typeof data.model === 'string' && data.model.trim() ? 'ready' : 'missing';
    if (W.open) aiRender();
}

function aiConnectionCheck() {
    const read = ++W.connectionRead;
    W.connectionState = 'loading';
    if (W.open) aiRender();
    // Scenario loads invalidate W.session, but do not change this settings read.
    // Close/reopen and applied settings each invalidate connectionRead instead.
    const current = () => W.open && W.connectionRead === read;
    W.connectionPromise = (async () => {
        try {
            const data = await api('/api/vlm');
            if (current()) aiConnectionApply(data);
        } catch (_) {
            if (current()) { W.connectionState = 'error'; aiRender(); }
        }
    })();
    return W.connectionPromise;
}

function aiConnectionPrompt() {
    if (W.connectionState === 'missing') return '<div class="ai-next"><div><b>ИИ ещё не подключён</b><p class="ai-note">Выберите модель на компьютере или в облаке. Описание задачи сохранится.</p></div><button class="primary" data-act="settings">Подключить ИИ</button></div>';
    if (W.connectionState === 'error') return '<p class="ai-note" role="status">Не удалось прочитать настройки ИИ. Задача сохранена.</p><div class="ai-row"><button class="primary" data-act="connection-check">Проверить подключение</button></div>';
    if (W.connectionState === 'loading') return '<div class="ai-row"><button class="primary" disabled>Проверяю настройки ИИ…</button></div>';
    return '';
}

function aiOpen(options = {}) {
    aiInputDraftRestore();
    // Entry may seed a blank task, but never overwrite an in-progress scenario.
    if (!aiHasDraft() && typeof options.task === 'string') {
        W.task = options.task;
        W.draftInputSeq++;
        if (!W.serial && options.serial) aiSelectPhone(options.serial);
        aiInputDraftSave();
    }
    W.returnView = ['start', 'fleet'].includes(options.returnView) ? options.returnView : null;
    W.open = true;
    const sec = $('view-scen');
    sec.classList.add('ai-on');
    $('aiWiz').hidden = false;
    if (!W.wired) {
        W.wired = true;
        $('aiWiz').addEventListener('click', aiClick);
        $('aiWiz').addEventListener('change', aiChange);
        $('aiWiz').addEventListener('input', aiInput);
        window.addEventListener?.('beforeunload', event => {
            // Closing the wizard keeps its unsaved steps in memory.
            if (!W.dirty) return;
            event.preventDefault();
            event.returnValue = '';
        });
        document.addEventListener('visibilitychange', () => {
            if (!document.hidden && W.open && W.run && aiIsActive(W.run.status)) aiPollStart();
        });
    }
    void aiDraftRestoreOnOpen();
    aiRender();
    void aiConnectionCheck();
    if (W.run && aiIsActive(W.run.status) && W.stage >= 2) aiPollStart();
    return W.open && !$('aiWiz').hidden;
}

function aiClose() {
    if (W.dirty && !confirm(t('ai.close_unsaved'))) return;
    aiInvalidate();
    W.connectionRead++;
    if (typeof scenarioComparisonClose === 'function') scenarioComparisonClose();
    W.open = false;
    $('view-scen').classList.remove('ai-on');
    $('aiWiz').hidden = true;
    if (W.returnView) {
        const target = W.returnView;
        W.returnView = null;
        showView(target);
    }
}

/* ------------------------------------------------------------------- рендер */

function aiIc(id) {
    return `<svg class="ic" aria-hidden="true"><use href="#i-${id}"/></svg>`;
}

function aiRender() {
    const box = $('aiWiz');
    if (!box || !W.open) return;
    const priorStage = box.querySelector('[aria-current="step"]')?.dataset?.i;
    const focused = document.activeElement && box.contains(document.activeElement) ? document.activeElement : null;
    const identity = focused && ['data-focus', 'data-in', 'data-in-phone', 'data-act'].find(k => focused.hasAttribute(k));
    const value = identity && focused.getAttribute(identity);
    const index = focused && focused.getAttribute('data-i');
    const selection = focused && typeof focused.selectionStart === 'number' ? [focused.selectionStart, focused.selectionEnd] : null;
    const phoneScroll = box.querySelector('.ai-phones')?.scrollTop || 0;
    const scenarioActionsOpen = box.querySelector('.ai-scenario-actions')?.open || false;
    const disclosures = [...box.querySelectorAll('details[data-ai-disclosure]')].map(el => [el.dataset.aiDisclosure, el.open]);
    const [body, side] = [aiStage0, aiStage1, aiStage2, aiStage3][W.stage]();
    box.innerHTML = aiHeader() + aiTrialRecoveryPanel() + aiStepper() + `<div class="ai-grid${side ? '' : ' ai-solo'}">
        <div class="ai-body">${body}</div>${side ? `<aside class="ai-side" aria-label="Сводка">${side}</aside>` : ''}</div>
        <div id="aiLive" class="ai-sr" role="status" aria-live="polite"></div>`;
    const phones = box.querySelector('.ai-phones');
    if (phones) phones.scrollTop = phoneScroll;
    const scenarioActions = box.querySelector('.ai-scenario-actions');
    if (scenarioActions) scenarioActions.open = scenarioActionsOpen;
    for (const [key, open] of disclosures) {
        const el = box.querySelector(`details[data-ai-disclosure="${key}"]`);
        if (el) el.open = open;
    }
    // Keep progress updates still, but open a different stage at its own heading.
    if (priorStage != null && Number(priorStage) !== W.stage) {
        box.scrollTop = 0;
        if (!$('modal')?.classList?.contains?.('on')) {
            box.querySelector('[aria-current="step"]')?.focus?.({preventScroll:true});
        }
        return;
    }
    if (identity) {
        const el = [...box.querySelectorAll(`[${identity}]`)].find(el => el.getAttribute(identity) === value
            && (index === null || el.getAttribute('data-i') === index)
            && (identity !== 'data-in-phone' || el.value === focused.value));
        if (el && !el.disabled) {
            el.focus({preventScroll: true});
            if (selection) el.setSelectionRange(...selection);
        } else box.querySelector('[aria-current="step"]')?.focus({preventScroll: true});
    }
}

function aiHeader() {
    const b = aiRunBadge(W.runs, W.dirty, W.steps.length > 0);
    const saved = W.saved && !W.dirty;
    // Две плашки вместо четырёх: «сохранено/черновик» и состояние проверки. Этап виден в степпере,
    // версия — в подсказке (она нужна, чтобы понимать, к чему относится проверка).
    const ver = W.version ? ` title="${esc(t('ai.version_hint', {version: W.version}))}"` : '';
    return `<header class="ai-head">
      <div class="ai-bar">
        <button class="sm ghost" data-act="close">${aiIc('back')}<span>${esc(W.returnView === 'start' ? t('start.back') : t('scen.stsenarii'))}</span></button>
        ${W.stage === 0 && (W.connectionState === 'missing' || aiDraftConnectionError({message: W.draftMsg})) ? '' : `<button class="sm ai-settings" data-act="settings" aria-label="Настройки ИИ" title="Настройки ИИ">${aiIc('sliders')}<span>${esc(t('ai.settings_short'))}</span></button>`}
      </div>
      <h2>${esc(W.name || t('ai.new_scenario'))}</h2>
      <div class="ai-meta"${ver}>
        <span class="ai-chip" data-kind="${saved ? 'ok' : 'warn'}">${saved ? 'Сохранён' : 'Черновик'}</span>
        ${b.kind === 'none' ? '' : `<span class="ai-chip" data-kind="${b.kind}">${esc(b.text)}</span>`}
      </div></header>`;
}

function aiStepper() {
    const can = [true, W.steps.length > 0, W.steps.length > 0, W.steps.length > 0];
    const stages = AI_STAGES.map((s, i) => i === 2 ? t('ai.check_phone') : s);
    return `<ol class="ai-stepper" aria-label="Этапы">${stages.map((s, i) => `
      <li><button class="sm" aria-label="${i + 1} ${esc(s)}" data-act="stage" data-i="${i}" data-focus="st${i}" ${can[i] ? '' : 'disabled title="Сначала нужны шаги"'}
        ${can[i] ? `title="${['Описание задачи', 'Шаги и замечания', 'Проверка на телефоне', 'Улучшения и повторная проверка'][i]}"` : ''}
        ${i === W.stage ? 'aria-current="step"' : ''}><b>${i + 1}</b><span>${esc(s)}</span></button></li>`).join('')}</ol>`;
}

function aiErr(msg) {
    return msg ? `<p class="ai-msg" data-kind="bad" role="alert">${esc(msg)}</p>` : '';
}

function aiBlocksForm() {
    const busy = W.busy.draft;
    const rows = W.blocks || [], chosen = W.blockKeys || [];
    const ready = rows.filter(b => b.eligible), unavailable = rows.filter(b => !b.eligible);
    const mode = `<fieldset class="ai-build-mode"><legend>Как составить сценарий</legend>
      <label><input type="radio" name="aiBuildMode" data-in="useBlocks" value="scratch" ${W.useBlocks ? '' : 'checked'} ${busy ? 'disabled' : ''}><span><b>С нуля</b><small>ИИ составит шаги по описанию задачи</small></span></label>
      <label><input type="radio" name="aiBuildMode" data-in="useBlocks" value="saved" ${W.useBlocks ? 'checked' : ''} ${busy ? 'disabled' : ''}><span><b>Из сохранённых действий${W.blocks ? ` · ${ready.length}` : ''}</b><small>Использовать сценарии, которые уже прошли проверку</small></span></label>
    </fieldset>`;
    if (!W.useBlocks) return mode;
    const list = ready.map(b => `<label class="ai-block-option">
      <input type="checkbox" data-in="block" data-key="${esc(b.key)}" ${chosen.includes(b.key) ? 'checked' : ''}
        ${busy || (chosen.length >= 12 && !chosen.includes(b.key)) ? 'disabled' : ''}>
      <span><b>${esc(b.name || b.key)}</b><small class="ai-dim">Шагов: ${esc(b.step_count ?? '—')}</small></span></label>`).join('');
    return `${mode}<div class="ai-block-picker">
      ${ready.length ? '<p class="ai-note">Выберите до 12 действий. ИИ подберёт порядок под вашу задачу.</p>' : ''}
      <p class="ai-note ai-block-loading" role="status"${W.busy.blocks ? '' : ' aria-hidden="true"'}>${W.busy.blocks ? esc(t('ai.refreshing_blocks')) : '&nbsp;'}</p>
      ${aiErr(W.blocksMsg)}
      ${W.blocks && !ready.length && !W.blocksMsg ? '<div class="ai-block-empty"><b>Проверенных действий пока нет</b><p class="ai-note">Составьте сценарий с нуля или сохраните и успешно проверьте его на телефоне. После этого его можно использовать повторно.</p><button class="sm" data-act="scratch">Составить с нуля</button></div>' : ''}
      ${list ? `<div class="ai-block-list" role="group" aria-label="Сохранённые действия">${list}</div>` : ''}
      <div class="ai-row"><button class="sm ai-block-refresh" data-act="blocks" ${busy || W.busy.blocks ? 'disabled' : ''}>${aiIc('refresh')}${esc(t('ai.refresh_blocks'))}</button>${ready.length ? `<span class="ai-dim">Выбрано: ${chosen.length} / 12</span>` : ''}</div>
      ${unavailable.length ? `<details class="ai-block-unavailable"><summary>Ещё не готовы к использованию · ${unavailable.length}</summary><ul>${unavailable.map(b => `<li><b>${esc(b.name || b.key)}</b><small>${esc(b.reason || 'Сохраните сценарий и проверьте его на телефоне.')}</small></li>`).join('')}</ul></details>` : ''}
      ${ready.length ? '<p class="ai-note">Новый сценарий нужно проверить отдельно. Модели передаются только выбранные названия и имена параметров.</p>' : ''}
    </div>`;
}

async function aiLoadBlocks() {
    const tok = aiBegin('blocks');
    W.busy.blocks = true; W.blocksMsg = ''; aiRender();
    try {
        const result = await aiGet('/blocks');
        if (!aiCurrent(tok)) return;
        W.blocks = result.blocks || [];
        W.blockKeys = (W.blockKeys || []).filter(key => W.blocks.some(b => b.key === key && b.eligible));
    } catch (e) {
        if (aiCurrent(tok)) W.blocksMsg = e.message;
    } finally {
        if (aiCurrent(tok)) { W.busy.blocks = false; aiRender(); }
    }
}

// Примеры только заполняют поле. Как только пользователь изменит текст,
// убираем выбор, чтобы другой пример не затёр его правки.
function aiTaskExamples() {
    return [
        ['phone', t('ai.example_settings'), t('ai.settings_prompt')],
        ['search', t('ai.example_search'), t('ai.search_prompt')],
        ['repeat', t('ai.example_repeat'), t('ai.repeat_prompt')],
    ];
}

function aiTaskCustom() {
    return !!W.task.trim() && !aiTaskExamples().some(([, , prompt]) => prompt === W.task);
}

function aiStage0() {
    const busy = W.busy.draft;
    const phones = (typeof S !== 'undefined' ? S.devices : []).filter(d => d.online && !d.lab_only && !d.lab_state_error);
    const scen = (typeof S !== 'undefined' ? S.scenarios : []) || [];
    const qs = W.questions ? `<div class="ai-card" aria-label="Вопросы модели">
        <h3>Уточните</h3>
        ${W.questions.map((q, i) => `<label>${esc(q)}<input data-in="ans${i}" data-i="${i}" value="${esc(W.answers[i] || '')}"></label>`).join('')}
        <div class="ai-row"><button class="primary" data-act="answer" ${busy || aiConnectionPrompt() ? 'disabled' : ''}>Ответить</button></div></div>` : '';
    const main = `<section class="ai-card ai-compose">
      ${W.parkedTask && !W.task.trim() ? `<div class="ai-row"><span class="ai-note">Предыдущая задача · ${esc(aiTitleFromTask(W.parkedTask))}</span><button class="sm" data-act="restore-task">Вернуть текст</button></div>` : ''}
      <label>Задача
        <textarea data-in="task" rows="4" placeholder="${esc(t('ai.task_hint'))}" ${busy ? 'disabled' : ''}>${esc(W.task)}</textarea></label>
      ${W.questions || busy || aiDraftPending() ? '' : `<div class="ai-examples" role="group" aria-label="${esc(t('ai.examples'))}" ${aiTaskCustom() ? 'hidden' : ''}>
        ${aiTaskExamples().map(([icon, label], i) => `<button type="button" class="sm" data-act="example" data-i="${i}">${aiIc(icon)}${esc(label)}</button>`).join('')}
      </div>`}
      ${phones.length || W.serial ? `<label>Телефон
        <select data-in="serial" title="${esc(t('ai.phone_context'))}">
          <option value="">Без телефона</option>
          ${phones.map(d => `<option value="${esc(d.serial)}" ${d.serial === W.serial ? 'selected' : ''}>${esc(d.name)}</option>`).join('')}
        </select></label>` : ''}
      ${W.useBlocks || W.connectionState !== 'missing' && scen.length ? `<details class="ai-disclosure" data-ai-disclosure="blocks" ${W.useBlocks ? 'open' : ''}>
        <summary data-focus="saved-actions">${esc(W.useBlocks ? t('ai.saved_actions_active') : t('ai.use_saved_actions'))}</summary>
        ${aiBlocksForm()}
      </details>` : ''}
      ${aiErr(W.draftMsg)}
      ${W.draftRecoveryWarning ? `<p class="ai-note" role="status">${esc(W.draftRecoveryWarning)}</p>` : ''}
      ${W.connectionState !== 'missing' && aiDraftConnectionError({message: W.draftMsg}) ? '<div class="ai-row"><button class="sm" data-act="settings">Настроить подключение</button><span class="ai-dim">Описание задачи останется здесь.</span></div>' : ''}

      ${aiDraftPending() && !busy ? '<p class="ai-note">Ответ можно получить без нового обращения к модели.</p><div class="ai-row"><button class="primary" data-act="draft-recover">Получить результат</button><button class="sm ghost" data-act="draft-new">Начать новую генерацию</button></div>' : aiConnectionPrompt() || ` ${W.questions ? '<details class="ai-disclosure" data-ai-disclosure="restart"><summary data-focus="restart-draft">' + esc(t('ai.restart_draft')) + '</summary>' : ''}<div class="ai-row"><button class="${W.questions ? 'sm' : 'primary'}" data-act="draft" data-focus="draft" ${busy ? 'disabled' : ''}>${busy ? 'Составляю…' : W.questions ? 'Составить заново' : 'Составить шаги'}</button></div>${W.questions ? '</details>' : ''}`}
    </section>${qs}`;
    const side = scen.length && W.returnView !== 'start' ? `<section class="ai-card">
      <label>Мои сценарии
        <span class="ai-row">
          <select data-in="pick">
            <option value="">Выберите…</option>
            ${scen.map(s => `<option value="${esc(s.key)}" ${s.key === W.pick ? 'selected' : ''}>${esc(s.name || s.title || s.key)}</option>`).join('')}
          </select>
          <button data-act="load" ${W.pick ? '' : 'disabled'}>Открыть</button>
        </span></label>
      ${W.task.trim() ? '<p class="ai-note">Текст задачи останется отдельно в этой вкладке. Его можно вернуть на шаге «Описание».</p>' : ''}
      ${aiErr(W.loadMsg)}
    </section>` : '';
    return [main, side];
}

function aiScenarioActions() {
    const cannotSave = W.busy.save || !W.steps.length || aiExpectedError();
    return `<details class="ai-scenario-actions">
      <summary data-focus="scenario-actions">Действия со сценарием</summary>
      <div class="ai-row">
        ${W.key ? '<button class="sm ghost" data-act="compareversions">Сравнить версии</button>' : ''}
        <button class="sm ghost" data-act="savecopy" title="Сохранить как новый сюжет" ${cannotSave ? 'disabled' : ''}>Сохранить копию</button>
        <button class="sm ghost" data-act="builder" ${W.saved && W.key && !W.busy.save ? '' : 'disabled title="Сначала сохраните"'}>Открыть в конструкторе</button>
      </div></details>`;
}

function aiStage1() {
    const steps = W.steps;
    const expected = aiExpectedRead(steps), expectedError = aiExpectedError();
    const layout = aiStepLayout(steps);
    const history = aiUndoAvailable() ? '<button class="sm" data-act="undo-edit">Отменить изменение</button>' : '';
    const invalid = layout ? '' : '<p role="alert" class="ai-msg" data-kind="bad">Проверьте границы блоков в конструкторе. Перемещение и удаление отключены.</p>';
    const list = steps.length ? `<ol class="ai-steps">${steps.map((s, i) => {
        const tx = aiTextArg(s), row = layout?.[i];
        const whole = row && row.end > i + 1;
        const scope = whole && !row.locked ? `блок с шага ${i + 1} по ${row.end}` : `шаг ${i + 1}`;
        const details = row?.locked ? 'Выполняется вместо первой ветки' : !whole ? ''
            : row.end === i + 2 ? `Вместе с шагом ${i + 2}` : `Вместе с шагами ${i + 2}–${row.end}`;
        return `<li class="ai-st${whole ? ' ai-frame' : ''}" style="--level:${row?.depth || 0}"><span class="ai-n">${i + 1}</span>
          <span class="ai-lab">${expected && i === steps.length - 1 ? esc(t('ai.expected_step', {text: expected.text})) : tx ? `<input data-in="st${i}" data-act-input="text" data-i="${i}" value="${esc(s.args[tx])}" aria-label="Текст шага ${i + 1}">` : esc(aiStepLabel(s))}${details ? `<small>${details}</small>` : ''}</span>
          <span class="ai-acts">
            <button class="sm ghost" data-act="up" data-i="${i}" aria-label="Выше" title="Переместить ${scope} выше" ${row?.prev ? '' : 'disabled'}>↑</button>
            <button class="sm ghost" data-act="down" data-i="${i}" aria-label="Ниже" title="Переместить ${scope} ниже" ${row?.next ? '' : 'disabled'}>↓</button>
            <button class="sm ghost danger" data-act="del" data-i="${i}" aria-label="Удалить ${scope}" title="${aiCanRemove(row) ? 'Удалить ' + scope : row?.locked ? 'Ветки связаны' : 'Блок не может быть пустым'}" ${aiCanRemove(row) ? '' : 'disabled'}>✕</button>
          </span></li>`;
    }).join('')}</ol>` : '<p class="ai-note">Шагов нет.</p>';
    const notes = (W.notes || []).length ? `<ul class="ai-notes">${W.notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>` : '';
    const screen = W.needsScreen ? '<p class="ai-msg" data-kind="warn">Без экрана телефона: это черновик.</p>' : '';
    const main = `<section class="ai-card">
      <label>Название<input data-in="name" value="${esc(W.name)}" placeholder="Обход настроек"></label>
      ${screen}${notes}${invalid}${history}${list}${aiExpectedEditor()}
      ${aiErr(W.saveMsg)}
      <div class="ai-row ai-stage-actions">
        <button data-act="save" ${W.busy.save || !steps.length || expectedError ? 'disabled' : ''} ${!steps.length ? `title="${esc(t('ai.need_steps'))}"` : ''} data-focus="save">${esc(aiRunBadge(W.runs, W.dirty, !!steps.length).kind === 'ok' ? t('apk.sohranit') : t('ai.save_draft'))}</button>
        <button class="primary" data-act="stage" data-i="2" ${steps.length ? '' : 'disabled'}>${esc(t('ai.check_phone'))}</button>
      </div>
      ${aiScenarioActions()}
    </section>`;
    const none = (W.findings === null || W.findings === undefined) && !W.reviewMsg;
    return [main, `<section class="ai-card"><div class="ai-findings-head"><h3>Замечания</h3>
      <button class="sm" data-act="review" ${W.busy.review || !steps.length || expectedError ? 'disabled' : ''}>${W.busy.review ? 'Проверяю…' : esc(t('ai.check_logic'))}</button></div>
      ${none ? '<p class="ai-note">Появятся после проверки логики шагов.</p>' : aiFindingsBlock(W.findings, W.reviewMsg, false)}</section>`];
}

function aiExpectedEditor() {
    const form = aiExpectedForm(), error = aiExpectedError(form);
    const apps = aiExpectedApps();
    const known = apps.includes(form.package);
    const trial = W.run?.status === 'passed' && W.run?.serial === W.serial
        && W.run?.scenario_key === W.key;
    const frame = aiFinalFrameUrl();
    const previous = W.dirty || W.run?.version !== W.version || W.run?.is_current !== true;
    return `<section class="ai-expected" aria-labelledby="aiExpectedTitle">
      <h3 id="aiExpectedTitle">Как понять, что задача выполнена?</h3>
      <p class="ai-note" id="aiExpectedHint">Необязательно. Без этого проверим только шаги.</p>
      ${trial ? `<div class="ai-outcome-picker"><h4>${previous ? 'Кадр предыдущей пробы' : 'Кадр пробного запуска'}</h4>
        ${frame ? `<div class="ai-outcome-content"><a href="${esc(frame)}" target="_blank" rel="noopener"><img loading="lazy" src="${esc(frame)}" alt="Экран в конце пробного запуска"></a><p class="ai-note">Посмотрите, какой текст означает успех. Кадр сам не подтверждает результат; после правки нужна новая проба.</p></div>`
            : '<p class="ai-note" role="status">Кадр пробы недоступен. Укажите ожидаемый текст вручную и проверьте снова.</p>'}</div>` : ''}
      <label>Что должно появиться в конце?<input data-in="expectedText" value="${esc(form.text)}" maxlength="500" placeholder="${esc(t('ai.expected_placeholder'))}" aria-describedby="aiExpectedHint"></label>
      ${form.text.trim() ? `${apps.length ? `<label>Где искать текст?<select data-in="expectedAppChoice" aria-describedby="aiExpectedAppHint">
        ${apps.map(pkg => `<option value="${esc(pkg)}" ${pkg === form.package ? 'selected' : ''}>${esc(typeof recApp === 'function' ? recApp(pkg) : pkg)}</option>`).join('')}
        <option value="__custom__" ${known ? '' : 'selected'}>Другое приложение…</option></select></label>` : ''}
      ${!known ? `<label>Код другого приложения<input data-in="expectedApp" value="${esc(form.package)}" placeholder="com.example.app" autocomplete="off" spellcheck="false" aria-invalid="${!!error}" aria-describedby="aiExpectedAppHint${error ? ' aiExpectedError' : ''}"></label>` : ''}
      <p class="ai-note" id="aiExpectedAppHint">${known ? `Проверим только в ${esc(form.package)}.` : 'Укажите код приложения, где должен появиться текст.'}</p>` : ''}
      ${error ? `<p class="ai-msg" data-kind="bad" role="alert" id="aiExpectedError">${esc(error)}</p>` : ''}
    </section>`;
}

function aiExpectedSummary() {
    const error = aiExpectedError(), expected = aiExpectedRead(W.steps);
    if (error) return aiErr(error);
    if (!expected) return aiFarmReadiness().stepsReady ? '' : `<p class="ai-note">${esc(t('ai.expected_unverified_hint'))}</p>`;
    const status = aiExpectedStatus(W.run);
    return `<section class="ai-expected-summary" aria-label="${esc(t('ai.expected_title'))}">
      <h3>${esc(t('ai.expected_title'))}</h3><p>${esc(t('ai.expected_step', {text: expected.text}))}</p>
      <p class="ai-note">${esc(expected.package)}</p><p class="ai-msg" data-kind="${status.kind}" role="status">${esc(status.text)}</p>
    </section>`;
}

function aiFindingsBlock(list, msg, stale) {
    if (list === null || list === undefined) return `<p class="ai-note">${esc(msg || 'Ещё не проверяли.')}</p>`;
    if (!list.length) return `<p class="ai-note">${esc(msg || 'Замечаний нет.')}${W.dropped ? ' Отброшено: ' + W.dropped + '.' : ''}</p>`;
    const open = list.filter(f => (f.state || 'pending') === 'pending').length;
    return `${msg ? `<p class="ai-note">${esc(msg)}</p>` : ''}
      <p class="ai-note" aria-live="polite">Осталось: ${open} из ${list.length}${W.dropped ? ' · отброшено: ' + W.dropped : ''}</p>
      <ul class="ai-finds">${list.map(f => aiFindingHtml(f, stale)).join('')}</ul>`;
}

function aiFindingHtml(f, stale) {
    const st = f.state || 'pending';
    const cur = i => W.steps[i] ? aiStepLabel(W.steps[i]) : '—';
    let diff = '';
    if (f.fix) {
        const was = f.fix.op === 'insert' ? '(новый шаг)' : cur(f.fix.index);
        const now = f.fix.op === 'delete' ? '(удалить)' : aiStepLabel(f.fix.step);
        diff = `<div class="ai-diff"><div class="was"><small>было</small>${f.fix.op === 'insert' ? esc(was) : esc(`${f.fix.index + 1}. ${was}`)}</div>
          <div class="now"><small>станет</small>${esc(now)}</div></div>`;
    }
    const states = {accepted: 'принято', rejected: 'отклонено', stale: 'устарело', failed: 'не применилось'};
    const acts = st === 'pending' ? `<div class="ai-row">
        ${f.fix ? `<button class="sm primary" data-act="accept" data-id="${esc(f.id)}" ${stale ? 'disabled title="Относится к другой версии шагов"' : ''}>Принять</button>` : ''}
        <button class="sm" data-act="reject" data-id="${esc(f.id)}">${f.fix ? 'Отклонить' : 'Понятно'}</button></div>`
        : `<p class="ai-note">${esc(f.note || states[st] || st)}</p>`;
    return `<li class="ai-find" data-st="${esc(st)}" data-sev="${esc(f.severity)}">
      <div class="ai-fh"><span class="ai-chip" data-kind="${f.severity === 'high' ? 'bad' : f.severity === 'med' ? 'warn' : ''}">${esc(AI_SEV[f.severity] || f.severity)}</span>
        <b>${esc(f.title)}</b></div>
      <p>${esc(f.why || '')}</p>
      <p class="ai-note">Шаги: ${f.steps.map(i => i + 1).join(', ')} · ${esc(AI_BASIS[f.basis] || 'предположение')}</p>
      ${diff}${acts}</li>`;
}

function aiPhoneMatches(d, query) {
    const words = String(query || '').toLocaleLowerCase('ru').trim().split(/\s+/).filter(Boolean);
    const text = [d.name, d.serial, d.group].filter(Boolean).join(' ').toLocaleLowerCase('ru');
    return words.every(word => text.includes(word));
}

function aiStage2() {
    const devs = (typeof S !== 'undefined' ? S.devices : []).filter(d => d.enabled !== false && !d.lab_only && !d.lab_state_error && !(S.hidden && S.hidden.has(d.serial)));
    const shown = devs.filter(d => aiPhoneMatches(d, W.phoneQuery));
    const selected = devs.find(d => d.serial === W.serial);
    const canRun = selected && selected.online && !aiExpectedError();
    const busy = W.busy.run;
    const needSave = !W.saved || W.dirty;
    const pending = aiPendingTrials().find(r => r.scenario_key === W.key && r.serial === W.serial);
    const showHandoff = aiFarmReadiness().stepsReady && !pending && !W.risky;
    const risky = W.risky ? `<div class="ai-card ai-risky" role="alertdialog" aria-labelledby="aiRiskT">
        <h3 id="aiRiskT">Есть рискованные шаги</h3>
        <ul>${aiRiskyText(W.risky).map(x => `<li>${esc(x)}</li>`).join('')}</ul>
        <p class="ai-note">Могут оплатить, удалить, отправить или ввести пароль. Запустить?</p>
        <div class="ai-row"><button data-act="risk-no" data-focus="riskno">Отмена</button>
        <button class="danger" data-act="risk-yes">Да, запустить</button></div></div>` : '';
    const phone = `<section class="ai-card">
      <h3>Телефон</h3>
      ${devs.length ? `<label>${esc(t('ai.phone_search'))}<input type="search" data-in="phoneQuery" value="${esc(W.phoneQuery || '')}" autocomplete="off"></label>` : ''}
      <div class="ai-phone-choice">
        <p class="ai-note" role="status">${esc(selected ? t('ai.phone_selected', {name: selected.name || selected.serial}) : t('ai.phone_choose'))}</p>
        ${selected?.busy_job ? `<p class="ai-msg" data-kind="warn">${esc(t('ai.phone_queued'))}</p>` : ''}
        ${selected && !selected.online ? `<p class="ai-msg" data-kind="warn">${esc(t('ai.phone_offline'))}</p>` : ''}
        ${showHandoff ? '' : aiErr(W.runMsg)}${aiExpectedSummary()}
        <div class="ai-row"><button class="${showHandoff ? 'sm' : 'primary'}" data-act="run" data-focus="run" ${busy || W.risky || (!canRun && !pending) ? 'disabled' : ''}>
          ${busy ? 'Проверяю…' : pending ? 'Восстановить проверку' : W.run ? 'Новая проверка' : needSave ? 'Сохранить и запустить' : esc(t('ai.check_phone'))}</button>
          ${pending ? `<button data-act="new-trial" ${busy || !canRun ? 'disabled' : ''}>Новая проверка</button>` : ''}</div>
      </div>
      ${devs.length ? `<div class="ai-phones" role="radiogroup" aria-label="Телефон для проверки">${shown.map(d => `
        <label class="ai-ph" data-off="${d.online ? 0 : 1}"><input type="radio" name="aiPhone" data-in-phone value="${esc(d.serial)}"
          ${W.serial === d.serial ? 'checked' : ''} ${d.online ? '' : 'disabled'}>
          <span><b>${esc(d.name)}</b><small>${d.online ? (d.busy_job ? t('run.zanyat') : 'в сети') : 'не в сети'}</small></span></label>`).join('')}</div>${shown.length ? '' : `<p class="ai-note" role="status">${esc(t('ai.phone_not_found'))}</p>`}`
        : '<p class="ai-msg" data-kind="warn">Нет телефонов. Подключите по USB.</p>'}
    </section>`;
    const main = showHandoff
        ? `${aiRunPanel()}<details class="ai-disclosure" data-ai-disclosure="repeat-trial"><summary data-focus="repeat-trial">Проверить ещё раз</summary>${phone}</details>`
        : `${risky}${W.run?.status === 'failed' ? aiRunPanel() + phone : phone + aiRunPanel()}`;
    return [main, aiSideSteps() + aiHistory()];
}

/* Правая колонка: шаги одним списком, во время проверки — с состоянием каждого. */
function aiSideSteps() {
    if (!W.steps.length) return '';
    const tl = W.run && Array.isArray(W.run.timeline) ? W.run.timeline : [];
    const st = i => { const x = tl.find((y, k) => (y.i != null ? y.i : (y.index != null ? y.index : k)) === i); return x ? (x.status || x.state || '') : ''; };
    return `<section class="ai-card"><h3>Шаги <span class="ai-dim">${W.steps.length}</span></h3>
      <ol class="ai-mini">${W.steps.map((s, i) => `<li data-st="${esc(st(i))}"><span class="ai-n">${i + 1}</span><span title="${esc(aiStepLabel(s))}">${esc(aiStepLabel(s))}</span></li>`).join('')}</ol></section>`;
}

/* A completed trial proves only its recorded actions. Keep the handoff tied
   to that exact saved version and phone; selecting recipients never runs them. */
function aiFarmReadiness() {
    const no = {ready: false, stepsReady: false, outcome: 'unconfirmed'};
    const r = W.run;
    if (!W.open || W.saved !== true || W.dirty || !W.key || !W.version || !W.steps.length
        || ['save', 'load', 'run', 'openRun', 'draft', 'snapshot'].some(k => W.busy[k])
        || aiExpectedError() || !r || !r.job_id || !r.execution_revision || r.status !== 'passed' || r.is_current !== true
        || r.version !== W.version || !r.serial || r.serial !== W.serial
        || r.trial_finalizing || r.partial_run !== false || r.review_required !== false
        || !Array.isArray(r.operator_actions) || r.operator_actions.length
        || !Array.isArray(r.review_flags) || r.review_flags.length
        || !Array.isArray(r.timeline)) return no;
    // Early Finished may also be PASSED. Every requested step needs evidence.
    if (!W.steps.every((_, index) => {
        const rows = r.timeline.filter((step, i) => (step.i ?? step.index ?? i) === index);
        return rows.length === 1 && ['ok', 'passed', 'retried'].includes(rows[0].status) && !rows[0].degraded;
    })) return no;
    const expected = aiExpectedRead(W.steps);
    if (expected && aiExpectedStatus(r).kind !== 'ok') return no;
    return {ready: !!expected, stepsReady: true, outcome: expected ? 'found' : 'unset'};
}

async function aiOpenFarmRun(allowUnverified = false) {
    const canHandoff = () => {
        const state = aiFarmReadiness();
        return state.ready || (allowUnverified && state.stepsReady && state.outcome === 'unset');
    };
    if (W.busy.farm || !canHandoff()) return;
    const {key, version, session, editSeq, run, serial} = W;
    const current = () => W.open && W.key === key && W.version === version
        && W.session === session && W.editSeq === editSeq && W.run === run && W.serial === serial;
    W.busy.farm = true;
    W.runMsg = '';
    aiRender();
    try {
        await loadScenarios(true);
        if (!current() || !canHandoff()) return;
        if (S.scenariosError || !S.scenarios.some(s => s.key === key)) {
            throw Error('Не удалось подтвердить сохранённый сценарий. Обновите список и повторите.');
        }
        // The catalogue has no revision. This endpoint compares the current
        // saved execution with the trial's accepted job under the saver lock.
        const recipe = await api('/api/recorder/recipe/' + encodeURIComponent(key)
            + '?job_id=' + encodeURIComponent(run.job_id));
        if (!current() || !canHandoff()) return;
        if (!recipe || recipe.revision !== run.execution_revision) {
            throw Error('Сценарий изменился после проверки. Загрузите его и проверьте снова.');
        }
        // Carry the accepted identity through the dialog to server-side freeze.
        const outcomeVerified = aiFarmReadiness().ready;
        aiClose();
        openRunDialog({scenario: key, serials: [], expected_revision: run.execution_revision,
            outcome_verified: outcomeVerified});
    } catch (e) {
        if (current()) W.runMsg = 'Не удалось открыть выбор телефонов: ' + e.message;
    } finally {
        if (W.session === session) {
            W.busy.farm = false;
            if (W.open) aiRender();
        }
    }
}

function aiHeldTrialJob() {
    const r = W.run;
    return W.open && !W.dirty && r?.status === 'held' && r.is_current === true
        && [r.run_id, r.job_id].every(id => typeof id === 'string' && id.trim()) ? r : null;
}

function aiRunPanel() {
    const r = W.run;
    if (!r) return '';
    if (r.status === 'rejected' && !r.job_id) return `<section class="ai-card" aria-label="Проверка не запущена">
      <p class="ai-msg" data-kind="warn" role="status">Не запущено: очередь заполнена.</p></section>`;
    const active = aiIsActive(r.status);
    const tl = Array.isArray(r.timeline) ? r.timeline : [];
    const total = r.step_total || W.steps.length;
    const off = r.phone_state === 'offline';
    const farm = aiFarmReadiness();
    return `<div class="ai-card" aria-label="Ход проверки">
      <h3>Пробный запуск <span class="ai-chip" data-kind="${r.status === 'passed' ? 'ok' : r.status === 'failed' ? 'bad' : ''}">${esc(AI_STATUS[r.status] || r.status)}</span></h3>
      ${off ? '<p class="ai-msg" data-kind="bad" role="alert">Телефон не в сети. Проверьте кабель и запустите снова.</p>' : ''}
      ${r.error ? `<p class="ai-msg" data-kind="bad">${esc(r.error)}</p>` : ''}
      ${r.status === 'held' ? `<p class="ai-msg" data-kind="warn">Ферма ждёт решения в «Запусках».</p>
        ${aiHeldTrialJob() ? `<div class="ai-row"><button class="primary" data-act="trial-job" data-id="${esc(r.job_id)}" data-run="${esc(r.run_id)}">Открыть запуск</button></div>` : ''}` : ''}
      ${r.trial_finalizing && !aiExpectedRead(W.steps) ? '<p class="ai-note" role="status">Завершаем пробу на телефоне…</p>' : ''}
      ${farm.stepsReady ? `<p class="ai-note">${farm.ready
        ? 'Итоговый экран подтверждён на этом телефоне. На остальных телефонах результат ещё не проверен.'
        : 'Шаги прошли, но итог не проверен. Укажите ожидаемый результат и повторите пробу.'}</p>` : ''}
      ${farm.stepsReady ? `${aiErr(W.runMsg)}${farm.ready
        ? `<div class="ai-row"><button class="primary" data-act="farm" data-focus="farm" ${W.busy.farm ? 'disabled' : ''}>${W.busy.farm ? 'Открываю…' : 'Выбрать телефоны'}</button></div>`
        : `<div class="ai-row"><button class="primary" data-act="expected-editor" data-focus="expected-editor">Указать результат</button></div>
          <details class="ai-disclosure" data-ai-disclosure="unverified-run"><summary>Запуск без проверки результата</summary>
            <button class="sm" data-act="farm-unverified" ${W.busy.farm ? 'disabled' : ''}>Выбрать телефоны без проверки</button></details>`}
        <details class="ai-disclosure" data-ai-disclosure="trial-evidence"><summary data-focus="trial-evidence">Ход проверки</summary>` : ''}
      <p class="ai-note">Шаг ${r.step_index == null ? '—' : Number(r.step_index) + 1} из ${total || '—'}${r.is_current === false ? ' · старая версия' : ''}</p>
      ${tl.length ? `<ol class="ai-tl">${tl.map((x, k) => {
        const idx = x.i != null ? x.i : (x.index != null ? x.index : k);
        const stt = x.status || x.state || '';
        const rawShot = typeof (x.shot || x.screenshot) === 'string' ? (x.shot || x.screenshot) : '';
        // backend отдаёт только имя файла; сама картинка — артефакт задачи
        const shot = !rawShot ? '' : (/^(\/|https?:)/.test(rawShot) ? rawShot
          : (r.job_id ? `/api/jobs/${encodeURIComponent(r.job_id)}/artifacts/${encodeURIComponent(rawShot)}` : ''));
        return `<li data-st="${esc(stt)}"><span class="ai-n">${Number(idx) + 1}</span>
          <span class="ai-lab">${esc(x.label || (W.steps[idx] ? aiStepLabel(W.steps[idx]) : 'Шаг'))}
            <small>${esc(AI_STATUS[stt] || stt)}${x.error ? ': ' + esc(x.error) : ''}</small></span>
          ${shot ? `<a href="${esc(shot)}" target="_blank" rel="noopener"><img loading="lazy" src="${esc(shot)}" alt="Экран после шага ${Number(idx) + 1}"></a>` : ''}</li>`;
      }).join('')}</ol>` : '<p class="ai-note">Пока без подробностей.</p>'}
      ${farm.stepsReady ? '</details>' : ''}

      <div class="ai-row">

        ${active ? '<button class="danger" data-act="stop">Остановить</button>' : ''}
        ${!active && !farm.stepsReady && !r.trial_finalizing ? '<button data-act="stage" data-i="3">Улучшения</button>' : ''}
      </div></div>`;
}

function aiFinalFrameUrl() {
    const run = W.run, artifact = run?.final_frame?.artifact;
    if (run?.status !== 'passed' || run?.serial !== W.serial || run?.scenario_key !== W.key
        || !/^[0-9a-f]{12}$/.test(run?.job_id || '')
        || typeof artifact !== 'string' || !/^step_\d{2,3}\.jpg$/.test(artifact)) return '';
    return `/api/jobs/${encodeURIComponent(run.job_id)}/artifacts/${encodeURIComponent(artifact)}`;
}

/* started_at приходит секундами (число) или строкой ISO — показываем «12 нояб., 14:05». */
function aiWhen(v) {
    if (v == null || v === '') return '';
    const d = typeof v === 'number' ? new Date(v * 1000) : new Date(v);
    if (isNaN(d)) return '';
    return d.toLocaleString('ru-RU', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
}

function aiHistory() {
    if (!W.key && !W.runs.length) return '';
    return `<div class="ai-card"><h3>История</h3>${W.key && W.stage !== 3 ? '<button class="sm" data-act="compareversions">Сравнить версии шагов</button>' : ''}<ul class="ai-hist">${W.runs.map(r => `
      <li><button class="sm ghost" data-act="openrun" data-id="${esc(r.run_id)}">
        <span>${esc(aiWhen(r.started_at) || r.run_id)}</span>
        <span class="ai-dim" title="Версия шагов">${esc(r.version)}</span>
        <span class="ai-chip" data-kind="${r.status === 'passed' ? 'ok' : r.status === 'failed' ? 'bad' : ''}">${esc(AI_STATUS[r.status] || r.status)}</span>
        <span class="ai-chip" data-kind="${r.is_current && !W.dirty ? 'ok' : 'warn'}">${r.is_current && !W.dirty ? 'текущая' : 'старая'}</span>
      </button></li>`).join('')}</ul></div>`;
}

function aiStage3() {
    const last = W.run && !aiIsActive(W.run.status) ? W.run : (W.runs.find(r => !aiIsActive(r.status)) || null);
    const a = W.analysis;
    const rejected = last?.status === 'rejected' && !last.job_id;
    const needsAnalysis = last && !rejected && (!a || a.stale);
    let body;
    if (!last) body = '<p class="ai-note">Сначала проверьте на телефоне.</p>';
    else if (rejected) body = '<p class="ai-msg" data-kind="warn" role="status">Не запущено: очередь заполнена.</p>';
    else {
        const stale = a && (a.stale);
        body = `<p class="ai-note">Последняя: ${esc([AI_STATUS[last.status] || last.status, aiWhen(last.started_at)].filter(Boolean).join(", "))}</p>
          <div class="ai-row"><button class="${needsAnalysis ? 'primary' : 'sm'}" data-act="analyze" data-id="${esc(last.run_id)}" data-focus="analyze" ${W.busy.analyze ? 'disabled' : ''}>${W.busy.analyze ? 'Анализирую…' : 'Разобрать запуск'}</button></div>`;
        if (a) {
            const g = aiGroupObs(a.observations);
            body += `${a.vision_used ? '' : `<p class="ai-msg" data-kind="warn">${esc(a.note || 'Модель не видит картинки: выводы только по тексту.')}</p>`}
              ${stale ? '<p class="ai-msg" data-kind="warn">Анализ для другой версии шагов. Проверьте заново.</p>' : ''}
              ${['confirmed', 'probable', 'unverified'].map(k => `<section class="ai-obs" data-k="${k}"><h4>${esc(k === 'confirmed' ? t('ai.log_facts') : k === 'probable' ? t('ai.assistant_inference') : t('ai.unverified_observations'))}</h4>
                ${g[k].length ? `<ul>${g[k].map(o => `<li>${esc(o.text)}</li>`).join('')}</ul>` : '<p class="ai-note">Ничего.</p>'}</section>`).join('')}
              <h4>Правки</h4>${a.suggestions?.length ? aiFindingsBlock(a.suggestions, '', stale) : '<p class="ai-note">Готовых правок нет. Проверьте шаги перед новой попыткой.</p>'}`;
        }
    }
    const main = `<section class="ai-card"><h3>Улучшения</h3>${rejected ? '' : aiErr(W.analysisMsg)}${aiErr(W.saveMsg)}${body}
      <div class="ai-row ai-stage-actions">
        <button data-act="save" ${W.dirty && !W.busy.save ? '' : 'disabled'}>Сохранить</button>
        <button class="${needsAnalysis ? '' : 'primary'}" data-act="stage" data-i="2">${esc(last ? t('ai.check_again') : t('ai.check_phone'))}</button>
      </div>${aiScenarioActions()}</section>`;
    return [main, aiSideSteps() + aiHistory()];
}

/* ------------------------------------------------------------------- события */

function aiInput(e) {
    const el = e.target, k = el.dataset.in;
    if (k === 'task') {
        W.task = el.value;
        W.draftInputSeq++;
        aiInputDraftSave();
        const examples = el.closest?.('.ai-compose')?.querySelector('.ai-examples');
        if (examples) examples.hidden = aiTaskCustom();
    }
    else if (k === 'expectedText' || k === 'expectedApp') aiExpectedInput(k === 'expectedText' ? 'text' : 'package', el.value);
    else if (k === 'phoneQuery') { W.phoneQuery = el.value; aiRender(); }
    else if (k === 'name') {
        W.risky = null;
        W.name = el.value;
        W.dirty = true;
        W.editSeq++;
        aiInputDraftSave();
        aiRefreshHead();
    }
    else if (k && k.startsWith('ans')) { W.answers[Number(el.dataset.i)] = el.value; W.draftInputSeq++; aiInputDraftSave(); }
    else if (el.dataset.actInput === 'text') {
        const s = W.steps[Number(el.dataset.i)];
        if (s) {
            s.args = Object.assign({}, s.args, {[aiTextArg(s) || 'value']: el.value});
            aiTouch(true);
            aiRefreshHead();
        }
    }
}

function aiRefreshHead() {
    const h = document.querySelector('#aiWiz .ai-head');
    if (h) h.outerHTML = aiHeader();
    if (!aiUndoAvailable()) document.querySelector('#aiWiz [data-act="undo-edit"]')?.remove?.();
}

function aiChange(e) {
    const el = e.target;
    if (el.dataset.in === 'expectedAppChoice') {
        aiExpectedInput('package', el.value === '__custom__' ? '' : el.value);
    } else if (el.dataset.in === 'useBlocks') {
        W.draftInputSeq++;
        W.useBlocks = el.value === 'saved';
        W.questions = null; W.answers = []; W.draftMsg = '';
        aiInputDraftSave();
        if (W.useBlocks) return aiLoadBlocks();
        W.req.blocks = (W.req.blocks || 0) + 1;
        W.busy.blocks = false;
        return aiRender();
    } else if (el.dataset.in === 'block') {
        W.draftInputSeq++;
        const key = el.dataset.key;
        W.blockKeys = (W.blockKeys || []).filter(k => k !== key);
        if (el.checked && W.blockKeys.length < 12 && (W.blocks || []).some(b => b.key === key && b.eligible)) W.blockKeys.push(key);
        W.questions = null; W.answers = []; W.draftMsg = '';
        return aiRender();
    } else if (el.dataset.in === 'serial') { aiSelectPhone(el.value); aiRender(); }
    else if (el.dataset.in === 'pick') {
        W.pick = el.value;
        aiRender();
    } else if (el.hasAttribute('data-in-phone')) {
        aiSelectPhone(el.value);
        aiRender();
    }
}

function aiClick(e) {
    const b = e.target.closest('[data-act]');
    if (!b || b.disabled) return;
    const i = Number(b.dataset.i), id = b.dataset.id;
    switch (b.dataset.act) {
        case 'close': return aiClose();
        case 'settings': return aiSettings();
        case 'connection-check': return aiConnectionCheck();
        case 'stage':
            W.stage = i;
            if (i === 2 && !W.serial) aiDefaultPhone();
            if (i >= 2 && W.run && aiIsActive(W.run.status) && !W.poll) aiPollStart();
            return aiRender();
        case 'blocks': return aiLoadBlocks();
        case 'scratch': return aiChange({target: {dataset: {in: 'useBlocks'}, value: 'scratch'}});
        case 'example': {
            if (W.stage !== 0 || W.busy.draft || aiTaskCustom() || aiDraftPending()) return;
            const input = b.closest('.ai-compose')?.querySelector('[data-in="task"]');
            const prompt = aiTaskExamples()[i]?.[2];
            if (!input || input.value !== W.task || !prompt) return;
            input.value = prompt;
            aiInput({target: input});
            input.focus();
            input.setSelectionRange(0, 0);
            return;
        }
        case 'draft': return aiDraft(false);
        case 'draft-recover': return aiRecoverDraft();
        case 'draft-new': return aiDraft(!!W.draftOperation?.withAnswers, true);
        case 'answer': return aiDraft(true);
        case 'load': return aiLoad(W.pick);
        case 'up': case 'down': return aiMove(i, b.dataset.act === 'up' ? -1 : 1);
        case 'del': return aiDeleteSteps(i);
        case 'undo-edit': return aiUndoEdit();
        case 'restore-task':
            if (!W.parkedTask || W.task.trim()) return;
            W.task = W.parkedTask;
            W.parkedTask = '';
            W.draftInputSeq++;
            aiRender();
            return;
        case 'save': return aiSave(false);
        case 'savecopy': return aiSave(true);
        case 'builder': return aiOpenBuilder();
        case 'review': return aiReview();
        case 'accept': return aiAcceptFinding(id);
        case 'reject': return aiMarkFinding(id, 'rejected');
        case 'run': if (!W.risky) return aiRun(false); return;
        case 'farm': return aiOpenFarmRun();
        case 'farm-unverified': return aiOpenFarmRun(true);
        case 'expected-editor':
            W.stage = 1;
            aiRender();
            document.querySelector?.('#aiWiz [data-in="expectedText"]')?.focus();
            return;
        case 'recover-trial': return aiRecoverTrial(id);
        case 'trial-job': {
            if (!W.open || typeof id !== 'string' || !id.trim()) return;
            if (b.dataset.run !== undefined) {
                const run = aiHeldTrialJob();
                if (!run || run.run_id !== b.dataset.run || run.job_id !== id) return;
            } else if (W.recoveredJob !== id) return;
            showRuns(); return pickJob(id);
        }
        case 'new-trial':
            if (!confirm('Предыдущая проверка могла выполниться. Создать отдельную новую проверку на телефоне?')) return;
            return aiRun(false, true);
        case 'risk-yes': if (!W.risky) return; W.risky = null; return aiRun(true, true);
        case 'risk-no': W.risky = null; return aiRender();
        case 'stop': return aiStop();
        case 'compareversions': return scenarioComparisonOpen(W.key, W.name);
        case 'openrun': return aiOpenRun(id);
        case 'analyze': return aiAnalyze(id);
    }
}

function aiDefaultPhone() {
    const d = (typeof S !== 'undefined' ? S.devices : []).filter(x => x.online && !x.lab_only && !x.lab_state_error);
    if (d.length === 1) aiSelectPhone(d[0].serial);
}

async function aiOpenBuilder() {
    if (W.busy.save || !W.key || typeof editScenario !== 'function') return;
    const tok = aiBegin('builder'), key = W.key;
    if (W.dirty && !await aiSave(false)) return;
    if (aiCurrent(tok) && W.key === key) return editScenario(key);
}

/* Each move swaps two complete siblings. Children of a block and the two
   arms of a linked condition cannot drift across their boundaries. */
const AI_FRAME_KINDS = new Set(['loop', 'until', 'chance', 'if_seen', 'if_phone']);
function aiStepLayout(steps) {
    const rows = [], expected = aiExpectedRead(steps);
    function branch(index, end, parent, depth, isElse = false) {
        const s = steps[index], args = s?.args || {};
        const span = AI_FRAME_KINDS.has(s?.kind) ? Number(args.span) : 0;
        if (!s || depth > 16 || !!args.otherwise !== isElse
            || (AI_FRAME_KINDS.has(s.kind) && (!Number.isInteger(span) || span < 1))
            || index + span >= end) throw Error('Нарушена граница блока');
        const row = {index, parent, depth, end: index + span + 1, locked: isElse};
        rows[index] = row;
        if (span) siblings(index + 1, row.end, row, depth + 1);
        return row;
    }
    function siblings(from, end, parent, depth) {
        let prev = null;
        for (let i = from; i < end;) {
            const row = branch(i, end, parent, depth), s = steps[i];
            if (s.args?.pair_id) {
                const other = steps[row.end];
                if (!['if_phone','if_seen'].includes(s.kind) || other?.kind !== s.kind
                    || other.args?.pair_id !== s.args.pair_id) throw Error('Ветка «Иначе» отделена от условия');
                row.end = branch(row.end, end, parent, depth, true).end;
            }
            if (!(expected && i === steps.length - 1)) {
                if (prev) { prev.next = row; row.prev = prev; }
                prev = row;
            }
            i = row.end;
        }
    }
    try { siblings(0, steps.length, null, 0); }
    catch (_) { return null; }
    return rows;
}

function aiCanRemove(row) {
    return !!row && !row.locked && (!row.parent || !!row.next || !!row.prev);
}

function aiRemoveSteps(steps, row) {
    const out = steps.slice(), count = row.end - row.index;
    out.splice(row.index, count);
    for (let parent = row.parent; parent; parent = parent.parent) {
        const head = out[parent.index];
        out[parent.index] = {...head, args: {...head.args, span: head.args.span - count}};
    }
    return out;
}

function aiUndoAvailable() {
    return W.stepUndo && W.stepUndo.seq === W.editSeq && W.stepUndo.session === W.session
        && W.stepUndo.key === W.key && !W.busy.save;
}

function aiCommitEdit(steps, message, resetExpected = false) {
    W.stepUndo = {steps: W.steps, form: W.expectedForm, seq: W.editSeq + 1, session: W.session,
        key: W.key, dirty: W.dirty, version: W.version, recipe: W.recipe};
    W.steps = steps;
    if (resetExpected) W.expectedForm = null;
    W.risky = null;
    aiTouch(true);
    aiRender();
    aiLive(message);
}

function aiUndoEdit() {
    if (!aiUndoAvailable()) return;
    const undo = W.stepUndo;
    W.steps = undo.steps;
    W.expectedForm = undo.form;
    W.stepUndo = null;
    aiTouch(true);
    if (W.recipe === undo.recipe) { W.dirty = undo.dirty; W.version = undo.version; }
    aiRender();
    aiLive('Изменение отменено');
}

function aiDeleteSteps(index) {
    const row = aiStepLayout(W.steps)?.[index];
    if (!aiCanRemove(row)) return;
    const count = row.end - index;
    if (count > 1 && !confirm(`Удалить весь блок с шага ${index + 1} по ${row.end} вместе с вложенными действиями?`)) return;
    const last = index === W.steps.length - 1 && !!aiExpectedRead(W.steps);
    aiCommitEdit(aiRemoveSteps(W.steps, row), count > 1 ? 'Блок удалён' : 'Шаг удалён', last);
}

function aiMove(i, dir) {
    const row = aiStepLayout(W.steps)?.[i], swap = dir < 0 ? row?.prev : row?.next;
    if (!swap || row.locked) return;
    const [left, right] = dir < 0 ? [swap, row] : [row, swap];
    const moved = W.steps.slice();
    moved.splice(left.index, right.end - left.index,
        ...W.steps.slice(right.index, right.end), ...W.steps.slice(left.index, left.end));
    const j = dir < 0 ? left.index : left.index + right.end - right.index;
    aiCommitEdit(moved, `${row.end > i + 1 ? 'Блок перемещён' : 'Шаг перемещён'} на позицию ${j + 1}`);
    document.querySelector(`#aiWiz [data-act="${dir < 0 ? 'down' : 'up'}"][data-i="${j}"]`)?.focus();
}

/* ------------------------------------------------------------------- шаг 0: черновик */

function aiDraftOwned(op) {
    return !!op && W.draftOperation === op && aiCurrent(op.tok)
        && op.tok.seq === W.editSeq && op.inputSeq === W.draftInputSeq && op.connection === W.connectionSeq
        && op.input === aiDraftInputSnapshot();
}
function aiDraftPending() { return aiDraftOwned(W.draftOperation) && W.draftOperation.pending; }
function aiDraftApply(op, r) {
    if (r.command_id && r.command_id !== op.id) return;
    if (r.connection_current === false) {
        op.pending = false;
        W.draftMsg = 'Подключение ИИ изменилось. Старый результат не применён; составьте новый черновик.';
        aiInputDraftSave();
        return;
    }
    if (r.state && r.state !== 'completed') {
        if (r.state === 'expired') { op.pending = false; aiInputDraftSave(); }
        W.draftMsg = r.state === 'inflight' ? 'Черновик ещё составляется. Получите результат позже.'
            : r.state === 'expired' ? 'Срок хранения результата истёк. Повторного запроса к модели не было.'
            : 'Исход генерации неизвестен. Получение результата не запускает модель повторно.';
        return;
    }
    const task = op.task;
    if (r.status === 'questions') {
        W.questions = r.questions || [];
        W.answers = [];
        aiLive('Модель задала уточняющие вопросы');
    } else if (r.status === 'steps' && Array.isArray(r.steps) && r.steps.length) {
        W.questions = null;
        W.steps = r.steps;
        W.expectedForm = null;
        W.notes = r.notes || [];
        W.needsScreen = !!r.needs_screen;
        W.key = null; W.recipe = null; W.saved = false; W.version = r.version || null;
        W.dirty = true; W.findings = null; W.reviewMsg = ''; W.analysis = null; W.runs = []; W.run = null;
        W.editSeq++;
        if (!W.name) {
          W.name = aiTitleFromTask(task);
        }
        W.stage = 1;
        aiLive('Шаги составлены');
    } else {
        W.draftMsg = t('ai.no_steps_reply');
    }

    if (r.status === 'questions' || r.status === 'steps') {
        op.pending = false;
        aiInputDraftSave();
    }
}

async function aiRecoverDraft() {
    const op = W.draftOperation;
    if (!aiDraftPending() || W.busy.draft) return;
    W.busy.draft = true;
    W.draftMsg = '';
    aiRender();
    try {
        const rec = await aiGet('/drafts/' + encodeURIComponent(op.id));
        if (!aiDraftOwned(op)) return;
        if (rec.command_id && rec.command_id !== op.id) return;
        if (op.restored && (rec.command_id !== op.id
            || (rec.state === 'completed' && typeof rec.connection_current !== 'boolean'))) {
            W.draftMsg = 'Не удалось подтвердить запрос и подключение. Ответ не применён; повторите получение результата.';
            return;
        }
        aiDraftApply(op, rec.state === 'completed'
            ? {...rec.result, connection_current: rec.connection_current} : rec);
    } catch (e) {
        if (aiDraftOwned(op)) W.draftMsg = e.message;
    } finally {
        if (aiCurrent(op.tok)) { W.busy.draft = false; aiRender(); }
    }
}

async function aiDraft(withAnswers, newGeneration = false) {
    if (!W.open || W.busy.draft || W.busy.blocks) return;
    if (!newGeneration && aiDraftPending()) return aiRecoverDraft();
    if (W.connectionState === 'loading') {
        const session = W.session, input = aiDraftInputSnapshot(), inputSeq = W.draftInputSeq;
        await W.connectionPromise;
        if (!W.open || W.session !== session || W.draftInputSeq !== inputSeq
            || aiDraftInputSnapshot() !== input || W.busy.draft) return;
    }
    if (['loading', 'missing', 'error'].includes(W.connectionState)) return aiRender();
    const task = (W.task || '').trim();
    if (!task) {
        W.draftMsg = 'Опишите, что должен делать сюжет.';
        return aiRender();
    }
    const chosen = (W.blocks || []).filter(b => b.eligible && (W.blockKeys || []).includes(b.key));
    if (W.useBlocks && !chosen.length) {
        W.draftMsg = 'Выберите сохранённое действие или переключитесь на «С нуля».';
        return aiRender();
    }
    aiInvalidate();
    const tok = aiBegin('draft');
    W.busy.draft = true;
    W.draftMsg = '';
    W.draftFailure = null;
    W.draftRecoveryWarning = '';
    aiRender();
    aiLive('Составляю шаги');
    const commandId = typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID()
        : `draft-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
    const body = {task, command_id: commandId};
    if (W.useBlocks) {
        body.use_blocks = true;
        body.blocks = chosen.map(b => ({key: b.key, bundle_revision: b.bundle_revision}));
    }
    if (W.serial) body.serial = W.serial;
    if (withAnswers) body.clarify_answers = (W.questions || []).map((_, i) => W.answers[i] || '');
    const attempted = {session: W.session, request: W.req.draft, editSeq: W.editSeq,
        inputSeq: W.draftInputSeq, input: aiDraftInputSnapshot(), withAnswers: !!withAnswers};
    const op = {id: commandId, tok, input: aiDraftInputSnapshot(), inputSeq: W.draftInputSeq, connection: W.connectionSeq, task, withAnswers: !!withAnswers, pending: true,
        reloadScope: aiDraftReloadScope(), descriptor: null};
    aiDraftReload = null;
    W.draftOperation = op;
    try {
        if (!aiDraftClearPrevious()) {
            op.pending = false;
            W.draftMsg = 'Не удалось очистить прежний запрос в хранилище; новая генерация не отправлена.';
            return;
        }
        const stored = await aiDraftPersist(op);
        if (!aiDraftOwned(op) || op.reloadScope !== aiDraftReloadScope()) return;
        if (!stored) {
            W.draftRecoveryWarning = 'После перезагрузки этот ответ восстановить не получится.';
            aiRender();
        }
        const r = await aiPost('/draft', body);
        if (!aiDraftOwned(op) || !aiAccept(W, tok, r)) return;
        aiDraftApply(op, r);
    } catch (e) {
        if (aiDraftOwned(op) && aiAccept(W, tok, {})) {
            W.draftMsg = e.message;
            if (aiDraftConnectionError(e)) W.draftFailure = {...attempted, message: e.message};
        }
    } finally {
        if (aiCurrent(tok)) { W.busy.draft = false; aiRender(); }
    }
}

async function aiLoad(key) {
    if (!W.open || !key) return;
    if (W.dirty && !confirm(t('ai.replace_unsaved'))) return;
    aiInvalidate();
    const tok = aiBegin('load');
    W.busy.load = true;
    W.loadMsg = '';
    try {
        const r = await api('/api/recorder/recipe/' + encodeURIComponent(key));
        if (!aiCurrent(tok) || !aiAccept(W, tok, {})) return;
        aiInputDraftClear();
        if (W.task.trim()) W.parkedTask = W.task;
        W.task = ''; W.questions = null; W.answers = []; W.draftOperation = null;
        W.draftFailure = null; W.draftInputSeq++; W.stepUndo = null;
        W.draftMsg = ''; W.draftRecoveryWarning = ''; W.useBlocks = false; W.blockKeys = [];
        W.recipe = r;
        W.key = key;
        W.name = (r.meta && r.meta.name) || key;
        W.steps = (r.steps || []).map(s => JSON.parse(JSON.stringify(s)));
        W.expectedForm = null;
        W.saved = true; W.dirty = false; W.version = null; W.editSeq++; W.findings = null; W.analysis = null;
        W.notes = []; W.needsScreen = false; W.stage = 1;
        W.run = null; W.runs = []; W.runMsg = '';
        await aiSnapshot();
        if (!aiCurrent(tok) || W.key !== key) return;
        await aiRefreshRuns();
    } catch (e) {
        if (!aiCurrent(tok)) return;
        if (W.stage === 1) W.saveMsg = e.message;
        else W.loadMsg = e.message;
    } finally {
        if (aiCurrent(tok)) { W.busy.load = false; aiRender(); }
    }
}

/* ------------------------------------------------------------------- сохранение */

async function aiSnapshot() {
    if (!W.open || !W.key) return null;
    const tok = aiBegin('snapshot'), key = W.key;
    const r = await aiPost('/versions', {scenario_key: key, steps: W.steps, label: W.name});
    if (!aiCurrent(tok) || !aiAccept(W, tok, r) || W.key !== key) return null;
    W.version = r.version;
    return r;
}

async function aiSave(copy) {
    if (!W.open || !W.steps.length || W.busy.save || W.busy.load) return false;
    if (aiExpectedError()) { W.saveMsg = aiExpectedError(); aiRender(); return false; }
    const tok = aiBegin('save'), originalKey = W.key;
    const seq = W.editSeq;
    const name = (W.name || '').trim() || 'Сюжет из ИИ-мастера';
    const newKey = copy || !W.key;
    const key = newKey ? aiKeyFromName() : W.key;
    const rec = W.recipe || {};
    const body = Object.assign({}, rec, {key, steps: W.steps, params: rec.params || {},
        meta: Object.assign({}, rec.meta || {}, {name: copy ? name + ' (копия)' : name}),
        overwrite: !newKey});
    W.busy.save = true;
    W.saveMsg = '';
    aiRender();
    try {
        await api('/api/recorder/save', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
        if (!aiCurrent(tok) || W.key !== originalKey) return false;
        const preserveScratch = W.editSeq !== seq && (!originalKey || aiInputDraftScratchKey === originalKey);
        W.key = key;
        if (key !== originalKey) {
            aiPollStop();
            W.run = null; W.runs = []; W.runMsg = ''; W.analysis = null; W.risky = null;
            for (const ch of ['poll', 'openRun', 'analyze']) {
                W.req[ch] = (W.req[ch] || 0) + 1;
                W.busy[ch] = false;
            }
        }
        if (W.editSeq === seq) W.name = body.meta.name;
        W.recipe = Object.assign({}, rec, {meta: body.meta, params: body.params});
        W.saved = true;
        W.dirty = W.editSeq !== seq;
        if (preserveScratch) {
            aiInputDraftScratchKey = key;
            aiInputDraftSave();
        } else aiInputDraftClear();
        if (!W.dirty && !await aiSnapshot()) return false;
        if (!aiCurrent(tok) || W.key !== key) return false;
        await aiRefreshRuns();
        if (!aiCurrent(tok) || W.key !== key) return false;
        toast(copy ? 'сохранено копией' : 'сюжет сохранён', 'ok');
        if (window.loadScenarios) loadScenarios(true);
    } catch (e) {
        if (!aiCurrent(tok) || (W.key !== originalKey && W.key !== key)) return false;
        W.saveMsg = 'Не удалось сохранить: ' + e.message;
        if (W.key === key) { W.dirty = true; W.version = null; }
    } finally {
        if (aiCurrent(tok)) { W.busy.save = false; aiRender(); }
    }
    return aiCurrent(tok) && W.key === key && W.saved && !W.dirty;
}

/* ------------------------------------------------------------------- ревью и замечания */

async function aiReview() {
    if (aiExpectedError()) { W.reviewMsg = aiExpectedError(); return aiRender(); }
    const tok = aiBegin('review', {version: W.version});
    W.busy.review = true;
    W.reviewMsg = '';
    aiRender();
    aiLive('Проверяю шаги');
    const body = {steps: W.steps, request_id: tok.request_id};
    if (W.saved && W.key) body.scenario = W.key;
    try {
        const r = await aiPost('/review', body);
        if (aiAccept(W, tok, r)) {
            const all = Array.isArray(r.findings) ? r.findings : [];
            const ok = all.filter(f => aiFindingValid(f, W.steps.length));
            W.findings = ok.map(f => Object.assign({}, f, {state: 'pending'}));
            W.dropped = (r.dropped || 0) + (all.length - ok.length);
            W.reviewMsg = ok.length ? '' : t('ai.no_findings');
            aiLive(t('ai.review_done', {n: ok.length}));
        }
    } catch (e) {
        if (aiAccept(W, tok, {})) W.reviewMsg = t('ai.review_failed', {reason: e.message});
    }
    if (W.req.review === tok.n) W.busy.review = false;
    aiRender();
}

function aiFindingList() {
    return W.stage === 3 && W.analysis ? W.analysis.suggestions : W.findings;
}

function aiMarkFinding(id, state, note) {
    const f = (aiFindingList() || []).find(x => x.id === id);
    if (f) { f.state = state; if (note) f.note = note; }
    aiRender();
}

function aiAcceptFinding(id) {
    const list = aiFindingList() || [];
    const f = list.find(x => x.id === id);
    if (!f || (f.state || 'pending') !== 'pending') return;
    if (W.stage === 3 && W.analysis && W.analysis.stale) return;
    const r = aiApplyFix(W.steps, f.fix);
    if (r.error) return aiMarkFinding(id, 'failed', r.error);
    const fix = f.fix;
    const replacesExpected = aiExpectedRead(W.steps) && fix.op !== 'insert' && fix.index === W.steps.length - 1;
    W.steps = r.steps;
    W.risky = null;
    if (replacesExpected) W.expectedForm = null;
    const shifted = aiShiftFindings(list, fix, id);
    shifted.forEach((g, k) => { list[k] = g; });
    f.state = 'accepted';
    W.editSeq++;
    W.dirty = true;
    W.version = null;
    aiInputDraftSave();
    aiRender();
    aiLive(t('ai.fix_applied'));
}

/* ------------------------------------------------------------------- запуск на телефоне */

async function aiRefreshRuns() {
    if (!W.key) { W.runs = []; return; }
    const tok = aiBegin('runs'), key = W.key;
    try {
        const r = await aiGet('/runs?scenario_key=' + encodeURIComponent(key));
        if (!aiCurrent(tok) || W.key !== key) return;
        W.runs = (Array.isArray(r) ? r : []).slice().sort((a, b) => String(b.started_at).localeCompare(String(a.started_at)));
    } catch (e) {
        if (aiCurrent(tok) && W.key === key) W.runs = [];
    }
}

async function aiRun(confirmRisky, newTrial = false) {
    const pending = aiPendingTrials().find(r => r.scenario_key === W.key && r.serial === W.serial);
    if (pending && !newTrial) return aiRecoverTrial(pending.command_id);
    if (!W.open || !W.serial || !W.steps.length || W.busy.run || W.busy.save || W.busy.load) return;
    if (aiExpectedError()) { W.runMsg = aiExpectedError(); return aiRender(); }
    const tok = aiBegin('run'), serial = W.serial, phoneSeq = W.phoneSeq;
    const current = () => aiCurrent(tok) && W.serial === serial && W.phoneSeq === phoneSeq && W.editSeq === tok.seq;
    W.runMsg = '';
    const dev = (typeof S !== 'undefined' ? S.devices : []).find(d => d.serial === serial);
    if (dev && (!dev.online || dev.lab_only || dev.lab_state_error)) {
        W.runMsg = t(dev.lab_state_error ? 'zone.failure' : dev.lab_only ? 'zone.isolated' : 'ai.phone_offline');
        return aiRender();
    }
    W.req.openRun = (W.req.openRun || 0) + 1;
    // Keep the visible previous run live until the new request is accepted.
    if (W.run && aiIsActive(W.run.status) && !W.poll) aiPollStart();
    W.busy.run = true;
    aiRender();
    try {
        if (!W.saved || W.dirty || !W.version) {
            const ok = await aiSave(false);
            if (!current()) return;
            if (!ok) throw new Error(W.saveMsg || 'сначала нужно сохранить сюжет');
        }
        if (!current() || !W.version) return;
        const key = W.key, version = W.version;
        const body = {scenario_key: key, version, serial, command_id:
            typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID()
                : 'ai-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2)};
        if (confirmRisky) body.confirm_risky = true;
        aiRememberTrial(body);
        let r;
        try { r = await aiPost('/run', body); }
        catch (error) {
            // These statuses are pre-enqueue validation failures. Transport and
            // server failures retain the exact body, including risky consent.
            if ([400, 404, 409].includes(error.status) || aiCapacityRefusal(error)) aiRememberTrial(body, true);
            throw error;
        }
        if (!current() || W.key !== key || W.version !== version || W.dirty) return;
        aiApplyTrialReply(body, r);
    } catch (e) {
        if (!current()) return;
        const risky = e.body && (e.body.risky || (e.body.detail && e.body.detail.risky));
        if (e.status === 409 && risky) {
            W.risky = risky;
        } else if (e.status === 409) {
            W.runMsg = (e.message || 'Сюжет изменился.') + ' Сохраните текущие шаги и запустите снова.';
        } else {
            W.runMsg = e.message;
        }
    } finally {
        if (aiCurrent(tok)) { W.busy.run = false; aiRender(); }
    }
    if (current() && W.risky) {
        const f = document.querySelector('#aiWiz [data-focus="riskno"]');
        if (f) f.focus();
    }
}

function aiPollStop() {
    if (W.poll) clearTimeout(W.poll);
    W.poll = null;
}

function aiPollStart() {
    aiPollStop();
    W.poll = setTimeout(aiPollTick, 1000);
}

function aiTrialShouldPoll(run) {
    if (!run?.trial_finalizing) return false;
    if (W.trialPollRunId !== run.run_id) {
        W.trialPollRunId = run.run_id;
        W.trialPollCount = 0;
    }
    if (W.trialPollCount >= 30) return false;
    W.trialPollCount++;
    return true;
}

async function aiPollTick() {
    W.poll = null;
    const run = W.run;
    if (!W.open || !run || document.hidden || W.stage < 2) return;   // вернёмся по visibilitychange / переходу на этап
    const tok = aiBegin('poll');
    try {
        const r = await aiGet('/runs/' + encodeURIComponent(run.run_id));
        if (!aiCurrent(tok) || !W.run || W.run.run_id !== run.run_id) return;
        W.run = r;
        const prev = W.runLast;
        W.runLast = r.status;
        if (prev !== r.status) aiLive('Статус проверки: ' + (AI_STATUS[r.status] || r.status));
        if (W.stage === 2) aiRender();
        if (aiIsActive(r.status) || aiTrialShouldPoll(r)) return aiPollStart();
        await aiRefreshRuns();
        if (W.open) aiRender();
    } catch (e) {
        if (!aiCurrent(tok) || !W.run || W.run.run_id !== run.run_id) return;
        W.runMsg = 'Не удаётся получить ход проверки: ' + e.message;
        if (W.stage === 2) aiRender();
        if (e.status !== 404) W.poll = setTimeout(aiPollTick, 3000);
    }
}

async function aiStop() {
    if (!W.run) return;
    const tok = aiBegin('stop'), runId = W.run.run_id;
    const current = () => aiCurrent(tok) && W.run && W.run.run_id === runId;
    try {
        await aiPost('/runs/' + encodeURIComponent(runId) + '/stop');
        if (!current()) return;
        aiLive('Останавливаю проверку');
        aiPollStart();   // статус покажем только реальный, из job
    } catch (e) {
        if (!current()) return;
        W.runMsg = 'Не удалось остановить: ' + e.message;
        aiRender();
    }
}

async function aiOpenRun(id) {
    const tok = aiBegin('openRun'), key = W.key, previous = W.run;
    const current = () => aiCurrent(tok) && W.key === key;
    aiPollStop();
    W.trialPollRunId = id;
    W.trialPollCount = 0;
    for (const ch of ['poll', 'run', 'analyze']) {
        W.req[ch] = (W.req[ch] || 0) + 1;
        W.busy[ch] = false;
    }
    try {
        const run = await aiGet('/runs/' + encodeURIComponent(id));
        if (!current()) return;
        W.run = run;
        W.runMsg = '';
        if (aiIsActive(W.run.status) || aiTrialShouldPoll(W.run)) aiPollStart();
    } catch (e) {
        if (!current()) return;
        W.runMsg = e.message;
        if (W.run === previous && previous && aiIsActive(previous.status)) aiPollStart();
    }
    aiRender();
}

/* ------------------------------------------------------------------- анализ */

async function aiAnalyze(runId) {
    const runInfo = (W.run && W.run.run_id === runId ? W.run : W.runs.find(r => r.run_id === runId)) || {};
    const tok = aiBegin('analyze', {version: runInfo.version});
    W.busy.analyze = true;
    W.analysisMsg = '';
    aiRender();
    aiLive('Анализирую запуск');
    try {
        const r = await aiPost('/analyze', {run_id: runId, request_id: tok.request_id});
        if (aiAccept(W, tok, r)) {
            const n = W.steps.length;
            const sug = (r.suggestions || []).filter(f => aiFindingValid(f, n));
            W.analysis = {observations: r.observations || [], vision_used: !!r.vision_used, note: r.note || '',
                suggestions: sug.map(f => Object.assign({}, f, {state: 'pending'})),
                stale: W.dirty || (runInfo.version && W.version && runInfo.version !== W.version)};
            W.dropped = (r.suggestions || []).length - sug.length;
            aiLive('Анализ готов');
        }
    } catch (e) {
        if (aiAccept(W, tok, {})) W.analysisMsg = e.message;
    }
    if (W.req.analyze === tok.n) W.busy.analyze = false;
    aiRender();
}

/* ------------------------------------------------------------------- настройки ИИ */

async function aiSettings(returnToAgent = null) {
    $('mTitle').textContent = 'Настройки ИИ';
    $('mBody').innerHTML = '<div class="ai-set" id="aiSet"><p class="ai-note">Загружаю…</p></div>';
    if (typeof returnToAgent === 'function') {
        $('mActs').innerHTML = '';
        $('mBody').insertAdjacentHTML('afterbegin','<button class="sm ghost" id="aiBackToAgent">← К агенту</button>');
        const panel = $('aiSet');
        $('aiBackToAgent').onclick = () => {
            if (!aiSetAlive() || panel !== $('aiSet')) return;
            clearTimeout(W.setTimer);
            W.setTimer = null;
            if (typeof apDialogReset === 'function') apDialogReset();
            return returnToAgent();
        };
    } else {
        $('mActs').innerHTML = '<button onclick="aiSettingsClose()">Закрыть</button>';
    }
    if (typeof modalSheet === 'function') modalSheet('wide');
    openModal();
    if (typeof apDialogReset === 'function') apDialogReset();
    aiRecoveryOpen();
    W.set = null;
    W.local = null; W.localErr = ''; W.localMsg = '';
    W.setErr = '';
    W.setEdits = {};
    await Promise.all([aiSetLoad(), aiLocalLoad()]);
    // Reopen a download for observation only. Connecting requires a live dialog.
    if (aiSetAlive() && ['queued','running'].includes(W.task2?.state) && !W.setTimer) void aiTaskPoll();
}

function aiSettingsClose() {
    clearTimeout(W.setTimer);
    W.setTimer = null;
    if (typeof apDialogReset === 'function') apDialogReset();
    closeModal();
    if (W.open) void aiConnectionCheck();
}

const aiSetAlive = () => !!$('aiSet') && !!$('modal')?.classList.contains('on');

async function aiSetLoad() {
    const panel = $('aiSet'), tok = aiBegin('settings');
    const ownsDialog = typeof apDialogOwner === 'function' ? apDialogOwner()
        : () => aiSetAlive() && $('aiSet') === panel;
    const current = () => ownsDialog() && W.req.settings === tok.n;
    try {
        const data = await api('/api/vlm');
        if (!current()) return;
        W.set = data;
        W.setErr = '';
        aiConnectionApply(data);
    } catch (e) {
        if (!current()) return;
        W.set = null;
        W.setErr = e.message;
    }
    aiSetPaint();
}

function aiSetPaint() {
    if (!aiSetAlive()) return;
    const box = $('aiSet');
    const d = W.set;
    const m = W.models;
    box.innerHTML = `<div class="ai-two">
      <section class="ai-card" aria-label="Свой сервер">${aiServerCard(d, m)}</section>
      <section class="ai-card" aria-label="Локальная модель">${aiLocalCard()}</section></div>`;
    box.querySelectorAll('[data-sact]').forEach(b => b.addEventListener('click', aiSetClick));
}

function aiServerCard(d, m) {
    if (!d) return `<h3>Свой сервер</h3>${aiErr(W.setErr || 'Настройки не загрузились')}<button data-sact="reload">Повторить</button>`;
    const pr = W.probe;
    const v = pr ? pr.vision : d.vision;
    return `<h3>Свой сервер</h3>
      <label>Адрес<input id="aiUrl" value="${esc(d.url || '')}" placeholder="http://127.0.0.1:1234/v1" autocomplete="off" title="Любой сервер с OpenAI-совместимым адресом: LM Studio, vLLM, Ollama"></label>
      <label>Ключ<input id="aiKey" type="password" value="${esc(d.key || '')}" autocomplete="off" placeholder="для локальных не нужен"></label>
      <label>Модель<input id="aiModel" list="aiModels" value="${esc(d.model || '')}" autocomplete="off">
        <datalist id="aiModels">${(m && m.models || []).map(x => `<option value="${esc(x.id)}">`).join('')}</datalist></label>
      ${m ? (m.error ? aiErr('Список моделей: ' + m.error) : `<p class="ai-note">Найдено моделей: ${(m.models || []).length}</p>`) : ''}
      ${W.probeBusy ? '<p class="ai-note" role="status">Проверяю связь и картинки…</p>' : ''}
      ${pr ? `<p class="ai-msg" data-kind="${pr.reachable && pr.text_ok ? 'ok' : 'bad'}" role="status">
        ${pr.reachable ? (pr.text_ok ? 'Сервер отвечает.' : 'Сервер доступен, но не ответил на текст.') : 'Сервер недоступен.'} ${esc(pr.detail || '')}</p>` : ''}
      ${(pr || d.vision) ? `<p class="ai-chip" data-kind="${v === 'yes' ? 'ok' : v === 'no' ? 'warn' : ''}">${esc(aiVisionText(v))}</p>` : ''}
      ${W.setMsg ? aiErr(W.setMsg) : ''}
      <div class="ai-row"><button class="primary" data-sact="probe">Сохранить и проверить</button>
        <button class="ghost" data-sact="models">Список моделей</button></div>
      <p class="ai-note">Шаги и скриншоты отправляются на этот сервер.</p>`;
}

function aiLocalCard() {
    const L = W.local;
    if (!L) return W.localErr ? aiErr(W.localErr) + '<button data-sact="localreload">Повторить</button>' : '<p class="ai-note" role="status">Ищу Ollama на компьютере фермы…</p>';
    const hw = W.hw;
    const o = L.ollama || {};
    const task = W.task2;
    const p = aiProgress(task);
    // Без сырого имени процессора («AMD64 Family 26…»): оператору важны память, диск и видеокарта.
    const hwParts = hw ? [hw.ram_gb != null ? `${Math.round(hw.ram_gb)} ГБ памяти` : '', hw.disk_free_gb != null ? `${Math.round(hw.disk_free_gb)} ГБ свободно`
        : '', ...(hw.gpus || []).map(g => g.name + (g.vram_gb ? ` (${Math.round(g.vram_gb)} ГБ)` : ''))].filter(Boolean) : [];
    const hwTxt = hwParts.join(' · ');
    let state;
    if (!o.installed) state = `<h3>Сначала установите Ollama</h3>
      <p class="ai-note">Скачайте программу на компьютер фермы и запустите её. Затем нажмите «Проверить снова», чтобы выбрать модель.</p>
      <div class="ai-row"><a class="btn sm primary ai-download" href="${esc(o.url || o.download_url || 'https://ollama.com/download')}" target="_blank" rel="noopener">Скачать Ollama</a>
      <button class="sm" data-sact="localreload">Проверить снова</button></div>`;
    else if (!o.running) state = `<p class="ai-msg" data-kind="warn">${esc(t('ai.ollama_stopped'))}</p><div class="ai-row"><button class="sm" data-sact="localreload">Проверить снова</button></div>`;
    else state = `<span class="ai-chip" data-kind="ok">Ollama работает</span>`;
    const have = (L.models || []).map(x => `<li>${esc(x.name)} <small>${x.size_gb} ГБ</small>
        <button class="sm" data-sact="connect" data-m="${esc(x.name)}">Подключить</button></li>`).join('');
    const recs = (L.recommended || []).map(r => {
        const asked = W.pullAsk === r.id;
        return `<li class="ai-rec" data-fits="${r.fits ? 1 : 0}">
          <div><b>${esc(r.title)}</b> <span class="ai-chip" data-kind="${r.vision ? 'ok' : ''}">${r.vision ? 'понимает картинки' : 'только текст'}</span>
            ${r.fits ? '' : '<span class="ai-chip" data-kind="warn">может не потянуть</span>'}</div>
          <p class="ai-note">${esc(r.why || '')}</p>
          <p class="ai-dim">≈ ${r.download_gb} ГБ загрузка · ≈ ${r.ram_gb_est} ГБ памяти</p>
          ${asked ? `<p class="ai-msg" data-kind="warn">${esc(t('ai.download_confirm', {gb: r.download_gb, path: L.install_path || 'Ollama'}))}</p>
            <div class="ai-row"><button class="primary" data-sact="pull" data-m="${esc(r.id)}" data-gb="${r.download_gb}">${esc(t('jobs.skachat'))}</button>
            <button data-sact="pullno">Отмена</button></div>`
          : `<button class="sm" data-sact="pullask" data-m="${esc(r.id)}" ${o.running && !(task && ['queued', 'running'].includes(task.state)) ? '' : 'disabled'}>${esc(t('jobs.skachat'))}</button>`}</li>`;
    }).join('');
    const prog = task ? `<div class="ai-prog" role="status" aria-live="polite">
        ${p.kind === 'real' ? `<progress max="100" value="${p.value}"></progress>` : p.kind === 'indeterminate' ? '<progress></progress>' : ''}
        <p class="${p.kind === 'error' ? 'ai-msg' : 'ai-note'}" ${p.kind === 'error' ? 'data-kind="bad"' : ''}>${esc(p.text)}</p>
        <div class="ai-row">${task.can_cancel ? '<button class="sm danger" data-sact="cancel">Отменить</button>' : ''}
        ${task.can_retry ? '<button class="sm" data-sact="retry">Повторить</button>' : ''}
        ${task.state === 'done' ? `<button class="sm primary" data-sact="connect" data-m="${esc(W.pullModel)}">Подключить модель</button>` : ''}</div></div>` : '';
    if (!o.running && !task) return state + (W.localMsg ? aiErr(W.localMsg) : '');
    return `${hwTxt ? `<p class="ai-note" title="Характеристики компьютера фермы">${esc(hwTxt)}</p>` : ''}${state}
      ${have ? `<h4>Скачано</h4><ul class="ai-recs">${have}</ul>` : ''}
      ${recs ? `<h4>Рекомендуем</h4><ul class="ai-recs">${recs}</ul><p class="ai-dim">Папка установки: ${esc(L.install_path || '—')}</p>` : ''}
      ${prog}${W.localMsg ? aiErr(W.localMsg) : ''}`;
}

async function aiLocalLoad() {
    const panel = $('aiSet'), request = aiBegin('localStatus');
    const current = () => aiSetAlive() && $('aiSet') === panel && W.req.localStatus === request.n;
    try {
        const [st, hw] = await Promise.all([aiGet('/local/status'), aiGet('/hardware').catch(() => null)]);
        if (!current()) return;
        W.local = st;
        W.hw = hw;
        W.localErr = '';
    } catch (e) {
        if (!current()) return;
        W.local = null;
        W.localErr = e.message;
    }
    // A late local status must not rebuild another provider's form under the cursor.
    if (typeof AP === 'undefined' || AP.sel === 'local' || (!AP.sel && !W.set?.url)) aiSetPaint();
}

function aiSetBody() {
    const url = $('aiUrl'), key = $('aiKey'), model = $('aiModel');
    return {url: url.value.trim(), key: key.value, model: model.value.trim()};
}

async function aiSetClick(e) {
    const b = e.currentTarget, a = b.dataset.sact;
    const panel = a === 'connect' ? $('aiSet') : null;
    const connectToken = a === 'connect' ? aiBegin('localConnect') : null;
    const ownsDialog = a === 'connect'
        ? (typeof apDialogOwner === 'function' ? apDialogOwner()
            : () => aiSetAlive() && $('aiSet') === panel) : null;
    const ownsConnection = ownsDialog ? () => ownsDialog() && W.req.localConnect === connectToken.n : null;
    W.setMsg = ''; W.localMsg = '';
    try {
        if (a === 'reload') return aiSetLoad();
        if (a === 'localreload') { W.local = null; aiSetPaint(); return aiLocalLoad(); }
        if (a === 'models') {
            const f = aiSetBody();
            const tok = aiBegin('models');
            const body = {url: f.url};
            if (f.key && f.key !== W.set.key && !/^\*+$/.test(f.key)) body.key = f.key;
            const r = await aiPost('/models', body);
            if (W.req.models !== tok.n) return;
            W.models = r;
            W.set = Object.assign({}, W.set, f, {key: W.set.key});
            return aiSetPaint();
        }
        if (a === 'probe') {
            aiRecoveryInvalidate();
            const f = aiSetBody();
            const tok = aiBegin('probe');
            W.probeBusy = true; W.probe = null; aiSetPaint();
            const d = W.set;
            await api('/api/vlm', {method: 'PUT', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({enabled: d.enabled !== false, url: f.url, model: f.model, key: f.key || d.key || '',
                    max_per_job: d.max_per_job, max_per_day: d.max_per_day})});
            const r = await aiPost('/probe', {url: f.url, model: f.model});
            if (W.req.probe !== tok.n) return;
            W.probe = r;
            W.probeBusy = false;
            await aiSetLoad();
            return;
        }
        if (a === 'pullask') { W.pullAsk = b.dataset.m; return aiSetPaint(); }
        if (a === 'pullno') { W.pullAsk = null; return aiSetPaint(); }
        if (a === 'pull' || a === 'retry') {
            const m = a === 'retry' ? W.pullModel : b.dataset.m;
            const rec = (W.local.recommended || []).find(x => x.id === m) || {};
            W.pullAsk = null;
            W.pullModel = m;
            const r = await aiPost('/local/pull', {model: m, confirm: true,
                download_gb: rec.download_gb, install_path: W.local.install_path});
            W.task2 = {state: 'queued', stage: 'ставлю в очередь', percent: null, can_cancel: true, id: r.task_id};
            aiSetPaint();
            return aiTaskPoll();
        }
        if (a === 'cancel' && W.task2) {
            await aiPost('/local/tasks/' + encodeURIComponent(W.task2.id) + '/cancel');
            return aiTaskPoll();
        }
        if (a === 'connect') {
            aiRecoveryInvalidate();
            const r = await aiPost('/local/connect', {model: b.dataset.m});
            if (!ownsConnection()) return;
            W.localMsg = '';
            await aiSetLoad();
            if (!ownsConnection()) return;
            W.probe = r && r.probe && W.set && r.url === W.set.url && r.model === W.set.model ? r.probe : null;
            W.setMsg = '';
            aiSetPaint();
            return;
        }
    } catch (err) {
        if (ownsConnection && !ownsConnection()) return;
        W.probeBusy = false;
        if (a === 'probe' || a === 'models') W.setMsg = err.message; else W.localMsg = err.message;
        aiSetPaint();
    }
}

async function aiTaskPoll(onEnd) {
    clearTimeout(W.setTimer);
    W.setTimer = null;
    const t0 = W.task2;
    if (!t0 || !aiSetAlive()) return;
    const tok = aiBegin('task');
    try {
        const r = await aiGet('/local/tasks/' + encodeURIComponent(t0.id));
        if (W.req.task !== tok.n || !aiSetAlive()) return;
        if (typeof onEnd === 'function' && (r.model !== t0.model || !['queued','running','done','error','cancelled'].includes(r.state)))
            throw Error(t('ai.local_bad'));
        W.task2 = Object.assign({}, r, {id: t0.id});
        if (typeof onEnd === 'function' && ['done','error','cancelled'].includes(r.state)) return onEnd(W.task2);
        aiSetPaint();
        if (!['done', 'error', 'cancelled'].includes(r.state)) {
            if (!document.hidden) W.setTimer = setTimeout(() => aiTaskPoll(onEnd), 1000);
            else document.addEventListener('visibilitychange', function f() {
                document.removeEventListener('visibilitychange', f);
                if (W.req.task === tok.n && W.task2?.id === t0.id) aiTaskPoll(onEnd);
            });
        } else if (r.state === 'done') {
            aiLocalLoad();
        }
    } catch (e) {
        if (W.req.task !== tok.n) return;
        W.task2 = Object.assign({}, t0, {state: 'error', error: e.message, can_cancel: false, can_retry: true});
        if (typeof onEnd === 'function') return onEnd(W.task2);
        aiSetPaint();
    }
}
