'use strict';

/* Инструменты конструктора поверх recorder.js: отмена/возврат, дубли,
   «необязательный шаг» и повторы, группы шагов, превью жестов на экране,
   дифф с сохранённой версией и проверка на устройстве (валидация, запуск
   с шага N, замедление, живая подсветка шага, отчёт).

   Файл грузится после recorder.js и не переопределяет его состояние: REC
   общий, а недостающее подключается обёртками (recSave, recRender, ...).
   Имена с префиксом st — внутренние, rec* — вызываются из разметки. */

const ST_FLEX = new Set(['click', 'tap', 'long_tap', 'swipe', 'type', 'key',
    'launch_app', 'open_url', 'stop_app', 'shell', 'screenshot', 'unlock', 'ensure_app']);
const ST_HIST_MAX = 60;
const ST_HIST_MERGE_MS = 700;   // правки внутри окна — одна запись отмены (набор текста)
const ST_POLL_MS = 700;
const ST_SPEEDS = [['1', 'Обычная скорость'], ['0.5', 'Вдвое медленнее'], ['0.25', 'В четыре раза медленнее']];

REC.sel = new Set();
REC.run = null;        // {id, job, active, hSig, timer}
REC.runOpen = false;
REC.runSettings = null;
REC.base = null;       // снимок сохранённой версии — для «Изменения»
REC.savedSig = null;   // подпись сохранённой версии — чтобы знать, «грязный» ли сценарий
REC.issues = new Map();
REC.runAfterAt = 0;
REC.runSpeed = '1';

/* --------------------------------------------------------------- история */

const stHist = {undo: [], redo: [], last: {steps: [], params: {}}, lastSig: '', at: 0, busy: false};

function stClone(step) {
    const {shot, crop, ...rest} = step;
    const out = JSON.parse(JSON.stringify(rest));
    out.shot = shot;   // тяжёлое — по ссылке, копировать десятки кадров на каждую правку дорого
    out.crop = crop;
    return out;
}

function stSnap() {
    return {steps: REC.steps.map(stClone), params: JSON.parse(JSON.stringify(REC.params || {})),
        situations: JSON.parse(JSON.stringify(REC.situations || []))};
}

function stSig(snap) {
    return JSON.stringify([snap.steps.map(step => {
        const {shot, crop, ...rest} = step;
        return [rest, !!crop];
    }), snap.params, snap.situations || []]);
}

stHist.lastSig = stSig(stHist.last);

function stHistReset() {
    stHist.undo = [];
    stHist.redo = [];
    stHist.last = stSnap();
    stHist.lastSig = stSig(stHist.last);
    stHist.at = 0;
    stSyncButtons();
}

function stHistNote() {
    if (stHist.busy) return;
    const now = stSnap();
    const sig = stSig(now);
    if (sig === stHist.lastSig) return;
    const time = Date.now();
    const structure = snap => JSON.stringify(snap.steps.map(s => [s.id, s.parent ?? null, s.stage?.id, s.stage?.title]));
    if (time - stHist.at > ST_HIST_MERGE_MS || structure(now) !== structure(stHist.last)) {
        stHist.undo.push(stHist.last);
        if (stHist.undo.length > ST_HIST_MAX) stHist.undo.shift();
    }
    stHist.at = time;
    stHist.redo = [];
    stHist.last = now;
    stHist.lastSig = sig;
    if (REC.run && REC.run.hSig !== sig) REC.run.stale = true;
    stSyncButtons();
}

function stApply(snap) {
    stHist.busy = true;
    try {
        REC.steps = snap.steps.map(stClone);
        REC.params = JSON.parse(JSON.stringify(snap.params));
        REC.situations = JSON.parse(JSON.stringify(snap.situations || []));
        REC.open = null;
        REC.sel.clear();
        stHist.last = stSnap();
        stHist.lastSig = stSig(stHist.last);
        stHist.at = 0;
        if (REC.run && REC.run.hSig !== stHist.lastSig) REC.run.stale = true;
        recRender();
        stOrigSave();
    } finally {
        stHist.busy = false;
    }
    stSyncButtons();
}

function recUndo() {
    if (!stHist.undo.length) return;
    stHist.redo.push(stHist.last);
    stApply(stHist.undo.pop());
    toast('отменено');
}

function recRedo() {
    if (!stHist.redo.length) return;
    stHist.undo.push(stHist.last);
    stApply(stHist.redo.pop());
    toast('возвращено');
}

function stSyncButtons() {
    const undo = $('btnRecUndo'), redo = $('btnRecRedo');
    if (undo) undo.disabled = !stHist.undo.length;
    if (redo) redo.disabled = !stHist.redo.length;
    const diff = $('btnRecDiff');
    if (diff) diff.hidden = !REC.base;
    const run = $('btnRecRun');
    if (run) {
        disableWithReason(run, !REC.steps.length || !!REC.teach,
            REC.teach ? 'В режиме обучения проверка недоступна'
                : 'Сначала запишите хотя бы один шаг');
    }
}

/* Ctrl/⌘+Z и Ctrl/⌘+Y действуют, пока открыт конструктор и фокус не в поле
   ввода: там своя, встроенная в браузер отмена набора текста. */
function stEditorShortcutAllowed(ev) {
    if (S.view !== 'device' || !REC.builder || REC.teach || ev.isComposing || ev.altKey
        || document.querySelector('#modal.on')) return false;
    const t = ev.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))
        && t.type !== 'checkbox') return false;
    return true;
}
document.addEventListener('keydown', ev => {
    if (!stEditorShortcutAllowed(ev)) return;
    const mod = ev.ctrlKey || ev.metaKey;
    const key = /^Key[ZYCV]$/.test(ev.code || '') ? ev.code.slice(3).toLowerCase() : ev.key.toLowerCase();
    if (!mod && !ev.shiftKey && (key === 'delete' || key === 'backspace') && stSelected().length) {
        ev.preventDefault(); recSelDelete(); return;
    }
    if (!mod) return;
    if ((key === 'c' || key === 'v') && !String(window.getSelection() || '').trim()) {
        if (key === 'c' && stSelected().length) { ev.preventDefault(); recStepsCopy(); }
        if (key === 'v' && stClipboard) { ev.preventDefault(); recStepsPaste(); }
        return;
    }
    if (key !== 'z' && key !== 'y') return;
    if (!stHist.undo.length && !stHist.redo.length) return;
    ev.preventDefault();
    if (key === 'y' || ev.shiftKey) recRedo();
    else recUndo();
});

document.addEventListener('keydown', ev => {
    if (ev.defaultPrevented || ev.key !== 'Escape' || S.view !== 'device' || !REC.sel.size) return;
    if (document.querySelector('#modal.on')) return;   // Esc закрывает модалку, не выбор
    ev.preventDefault();
    recSelClear();
});

/* Клик мимо выделенных шагов снимает выделение: по экрану телефона, по
   панели справа, по шапке. Не снимает — строки, панель выбранных, меню,
   окна (с ними и работают над выделенным). Пустое место самого списка
   решает рамка выделения (recMarquee). */
document.addEventListener('pointerdown', ev => {
    if (S.view !== 'device' || !REC.sel.size || ev.button !== 0) return;
    if (ev.shiftKey || ev.ctrlKey || ev.metaKey) return;
    if (ev.target.closest('#recSteps, #stepFinder, #recScheme, .selbar, .selbar-pop, .rs-menu, #modal, #tip, #toast')) return;
    recSelClear();
});

/* Выпадающие меню конструктора («Ещё», «В блок», «⋯» у шага) закрываются
   щелчком мимо — как любое меню. <details> сам по себе так не умеет, и меню
   висели открытыми, пока не нажмёшь на заголовок ещё раз. Фаза перехвата:
   экран телефона и холст схемы гасят всплытие своих нажатий. */
document.addEventListener('pointerdown', ev => {
    document.querySelectorAll('details.recmore[open], details.selbar-menu[open], details.dl-menu[open], details.held-more[open]').forEach(menu => {
        if (!menu.contains(ev.target)) menu.open = false;
    });
}, true);

/* Меню «⋯» карточки решения — поверх всего (fixed), а не внутри списка с
   прокруткой: там оно обрезалось краем, появлялась полоса прокрутки, и
   карточка съезжала вбок. Снизу мало места — открываем вверх. */
document.addEventListener('toggle', ev => {
    const menu = ev.target;
    if (!(menu instanceof HTMLDetailsElement) || !menu.classList.contains('held-more') || !menu.open) return;
    const pop = menu.querySelector('.held-pop');
    const r = menu.querySelector('summary').getBoundingClientRect();
    pop.style.position = 'fixed';
    pop.style.left = Math.min(r.left, window.innerWidth - pop.offsetWidth - 8) + 'px';
    const below = window.innerHeight - r.bottom - 8;
    if (below < pop.offsetHeight && r.top > pop.offsetHeight + 8) {
        pop.style.top = (r.top - pop.offsetHeight - 4) + 'px';
    } else {
        pop.style.top = (r.bottom + 4) + 'px';
    }
}, true);
document.addEventListener('scroll', () => {
    document.querySelectorAll('details.held-more[open]').forEach(menu => { menu.open = false; });
}, true);

/* ⌘/Ctrl+C при выделенных шагах — их подписи текстом, по строке на шаг:
   вставить в чат, в заметку, в задачу. Если выделен текст — обычное
   копирование браузера. */
document.addEventListener('copy', ev => {
    if (!stEditorShortcutAllowed(ev) || !REC.sel.size || !ev.clipboardData) return;
    if (String(window.getSelection() || '').trim()) return;
    const el = ev.target;
    if (el && /^(INPUT|TEXTAREA)$/.test(el.tagName)) return;
    const lines = REC.steps.map((st, i) => REC.sel.has(st.id) ? `${i + 1}. ${recLabel(st)}` : null).filter(Boolean);
    ev.clipboardData.setData('text/plain', lines.join('\n'));
    ev.preventDefault();
    toast(t('rec.skopirovano_shagov', {n: lines.length}));
});

/* Private tab-local step buffer: no system clipboard reads, external JSON or
   persistent copies of account parameters. Buttons and shortcuts use the same buffer. */
let stClipboard = null;
function stClipboardHasOrphanBreak(steps) {
    const byId = new Map(steps.map(step => [step.id, step]));
    return steps.some(step => step.kind === 'break' && !blockChain(step, byId)
        .some(id => ['loop', 'until'].includes(byId.get(id)?.kind)));
}
function recStepsCopy() {
    const ids = new Set(stSelected().map(s => s.id));
    REC.steps.forEach(step => {
        const head = ids.has(step.id) && typeof blockRepeatHead === 'function' && blockRepeatHead(step);
        if (head) ids.add(head.id);
    });
    REC.steps.forEach(s => { if (ids.has(s.id) && blockIsHead(s)) (s.args?.pair_id ? blockPairGroup(s) : blockInside(s)).forEach(c => ids.add(c.id)); });
    const chosen = REC.steps.filter(s => ids.has(s.id));
    if (!chosen.length || chosen.some(s => !Number.isSafeInteger(s.id) || typeof s.kind !== 'string')) return;
    if (stClipboardHasOrphanBreak(chosen)) {
        toast('Выход из повтора копируйте вместе с повтором. Буфер не изменён.', 'bad');
        return;
    }
    const params = Object.create(null);
    chosen.forEach(s => { if (s.param && Object.hasOwn(REC.params, s.param)) params[s.param] = REC.params[s.param]; });
    stClipboard = {steps: chosen.map(stClone), params: JSON.parse(JSON.stringify(params))};
    recRender();
    toast(`Шагов в буфере вкладки: ${chosen.length}. Вставить: Ctrl/⌘+V.`);
}
function recStepsPaste() {
    if (!stClipboard || S.view !== 'device' || !REC.builder || REC.teach) return;
    if (stClipboardHasOrphanBreak(stClipboard.steps)) {
        toast('Вставка отменена: выход из повтора нужен вместе с повтором.', 'bad');
        return;
    }
    const selected = REC.steps.filter(s => REC.sel.has(s.id));
    const last = selected.at(-1);
    const branch = last && blockIsHead(last) ? blockInside(last).at(-1) || last : last;
    const at = branch ? REC.steps.indexOf(branch) + 1 : REC.steps.length;
    const params = JSON.parse(JSON.stringify(REC.params || {})), names = new Map(), ids = new Map();
    for (const [name, spec] of Object.entries(stClipboard.params)) {
        let target = name, n = 2;
        while (Object.hasOwn(params, target) && JSON.stringify(params[target]) !== JSON.stringify(spec)) {
            const suffix = `_copy_${n++}`;
            target = name.slice(0, 32 - suffix.length) + suffix;
        }
        Object.defineProperty(params, target, {value: JSON.parse(JSON.stringify(spec)), enumerable: true, writable: true, configurable: true});
        names.set(name, target);
    }
    REC.nextId = Math.max(REC.nextId || 1, ...REC.steps.map(s => s.id + 1));
    const copies = stClipboard.steps.map(s => { const c = stCopyOf(s); ids.set(s.id, c.id); return c; });
    copies.forEach((c, i) => {
        c.parent = ids.get(stClipboard.steps[i].parent) ?? null;
        if (names.has(c.param)) c.param = names.get(c.param);
    });
    // Root-level insertion avoids silently adopting a different block's conditions.
    let insert = at;
    if (branch) {
        const chain = blockChain(branch);
        if (chain.length) { const outer = recFind(chain.at(-1)); insert = REC.steps.indexOf(blockInside(outer).at(-1) || outer) + 1; }
    }
    if (REC.steps[insert]?.args?.otherwise) insert += blockOf(REC.steps[insert]).length;
    const stages = new Map();
    for (const c of copies) if (c.stage) {
        if (!stages.has(c.stage.id)) stages.set(c.stage.id,recStepUid());
        c.stage = {...c.stage,id:stages.get(c.stage.id)};
    }
    REC.params = params;
    REC.steps.splice(insert, 0, ...copies);
    REC.sel = new Set(copies.map(s => s.id));
    REC.open = null;
    recRender(); recSave();
    toast(`Вставлено шагов: ${copies.length}`);
}

/* ----------------------------------------------------- обёртки recorder.js */

const stOrigSave = window.recSave;
window.recSave = function () {
    if ($('recValidation')) $('recValidation').hidden = true;
    stHistNote();
    return stOrigSave.apply(this, arguments);
};

const stOrigRender = window.recRender;
window.recRender = function () {
    stOrigRender.apply(this, arguments);
    if (!REC.steps.length && stClipboard) {
        $('recSteps')?.insertAdjacentHTML('afterbegin', recSelBar());
        const scheme = $('recSchemeSel');
        if (scheme) scheme.innerHTML = REC.view === 'scheme' ? recSelBar() : '';
    }
    stRunSyncOptions();
    stRunPaint();
    stSyncButtons();
};

const stOrigSync = window.recSync;
window.recSync = function () {
    stOrigSync.apply(this, arguments);
    stSyncButtons();
};

/* Открытие правки: снимок файла — точка отсчёта и для «Изменений», и для
   вопроса «сохранён ли сценарий»; история начинается с него. */
const stOrigEdit = window.editScenario;
window.editScenario = async function (key) {
    await stOrigEdit.apply(this, arguments);
    if (REC.edit && REC.edit.key === key) {
        REC.base = stSnap();
        REC.savedSig = stCurSig();
    }
    stHistReset();
    stSyncButtons();
};

function stAfterExit() {
    if (REC.steps.length || REC.edit) return;   // «остаться в конструкторе» — ничего не сбрасываем
    REC.base = null;
    REC.savedSig = null;
    REC.sel.clear();
    REC.issues = new Map();
    stRunReset();
    stHistReset();
}

for (const name of ['recSubmit', 'recModeOff', 'recTeachSubmit']) {
    const orig = window[name];
    if (typeof orig !== 'function') continue;
    window[name] = async function () {
        const result = await orig.apply(this, arguments);
        stAfterExit();
        return result;
    };
}

/* «Создать записью» всегда начинает НОВЫЙ сценарий. Раньше кнопка звала
   recOpen() как есть, и после правки (или «остаться в конструкторе») в
   конструкторе оставался прежний сценарий. Черновик правки лежит под ключом
   сценария и не теряется. */
function recNew(command) {
    if (REC.situationSession || REC.situationRuleEdit) return situationPending();
    if (typeof storyRelease === 'function') storyRelease();
    if (command !== undefined) REC.command = !!command;
    if (!S.active || !S.devices.some(d => d.serial === S.active && d.online && !d.busy_job && d.enabled !== false && !S.hidden.has(d.serial))) {
        return pickPhone('На каком телефоне записывать?', serial => {
            openDevice(serial);
            recNew(command);
        });
    }
    if (REC.edit || REC.teach) {
        REC.edit = null;
        REC.teach = null;
        REC.steps = [];
        REC.params = {};
        REC.situations = [];
        REC.open = null;
        REC.baseWidth = null;
        REC.base = null;
        REC.savedSig = null;
        REC.sel.clear();
        REC.issues = new Map();
        recBanner('');
        stRunReset();
        stHistReset();
    }
    recOpen();
}

/* -------------------------------------------- необязательность и повторы */

function recBadges(step) {
    if (!ST_FLEX.has(step.kind)) return '';
    const fail = stFailGet(step);
    let html = typeof recScrollBadge === 'function' ? recScrollBadge(step) : '';
    if (fail.skip) {
        html += `<span class="rs-badge opt" title="${esc(t('rec.badge_skip_hint'))}">${esc(t('rec.badge_skip'))}</span>`;
    }
    if (fail.tries > 1) {
        html += `<span class="rs-badge retry" title="${esc(t('rec.badge_tries_hint', {n: fail.tries}))}">×${fail.tries}</span>`;
    }
    return html;
}

/* «Если не нашёл» — одна фраза вместо «необязательный» + «повторов»:
   оператору нужен ответ «что будет, если не вышло», а не два флага. */
function recFlexEditor(step, compact = false) {
    if (!ST_FLEX.has(step.kind)) return '';
    const fail = stFailGet(step);
    const tries = stFailTriesOptions(fail.tries).map(n =>
        `<option value="${n}" ${fail.tries === n ? 'selected' : ''}>${n}</option>`).join('');
    if (compact) return `<div class="rec-recovery-row"><label for="recTries${step.id}">Всего попыток</label>
      <select id="recTries${step.id}" onchange="recSetFail(${step.id}, 'tries', this.value)">${tries}</select></div>
      <div class="rec-recovery-row"><label for="recAfterFail${step.id}">После последней попытки</label>
      <select id="recAfterFail${step.id}" onchange="recSetFail(${step.id}, 'skip', this.value === '1')">
        <option value="0" ${fail.skip ? '' : 'selected'}>Остановить и показать ошибку</option>
        <option value="1" ${fail.skip ? 'selected' : ''}>Пропустить шаг</option>
      </select></div>`;
    return `<div class="rs-flex rs-fail">
    <span class="rs-fail-h">${esc(t('rec.nenashel'))}</span>
    <label>${esc(t('rec.nenashel_probovat'))}
      <select onchange="recSetFail(${step.id}, 'tries', this.value)">${tries}</select>
      ${esc(t('rec.nenashel_raz'))}</label>
    <select onchange="recSetFail(${step.id}, 'skip', this.value === '1')"
            aria-label="${esc(t('rec.nenashel'))}">
      <option value="0" ${fail.skip ? '' : 'selected'}>${esc(t('rec.nenashel_stop'))}</option>
      <option value="1" ${fail.skip ? 'selected' : ''}>${esc(t('rec.nenashel_skip'))}</option>
    </select>
  </div>`;
}

function recSetFail(id, field, value) {
    const step = recFind(id);
    if (!step || !ST_FLEX.has(step.kind)) return;
    stFailSet(step, {[field]: value});
    recRender();
    recSave();
}

/* Предпросмотр строки зеркалит codegen._flexible. */
const stOrigCode = window.recCode;
window.recCode = function (step, index) {
    const code = stOrigCode.apply(this, arguments);
    if ((step.optional || step.retries) && ST_FLEX.has(step.kind) && !code.includes('\n')) {
        const extra = [];
        if (step.retries) extra.push(`retries=${step.retries}`);
        if (step.optional) extra.push('optional=True');
        extra.push(`what=${JSON.stringify('шаг ' + (index + 1))}`);
        return `ctx.attempt(lambda: ${code}, ${extra.join(', ')})`;
    }
    return code;
};

/* ----------------------------------------------------------------- дубли */

function stCopyOf(step) {
    const copy = stClone(step);
    copy.id = REC.nextId++;
    copy.uid = recStepUid();
    if (copy.pos) copy.pos = [copy.pos[0] + 24, copy.pos[1] + 24];
    copy.cropName = null;
    return copy;
}

function recDup(id) {
    const index = REC.steps.findIndex(step => step.id === id);
    if (index < 0) return;
    if (blockIsHead(REC.steps[index])) {
        const old = REC.sel;
        REC.sel = new Set([id]);
        try { recSelDup(); } finally { REC.sel = old; recRender(); }
        return;
    }
    const copy = stCopyOf(REC.steps[index]);
    REC.steps.splice(index + 1, 0, copy);
    REC.open = copy.id;
    recRender();
    recSave();
    toast(`шаг ${index + 1} продублирован`);
}

/* --------------------------------------------------------- группы шагов */

let stSelAnchor = null;

function recSelToggle(id, ev) {
    if (ev && ev.shiftKey && stSelAnchor != null && REC.steps.some(s => s.id === stSelAnchor)) {
        const a = REC.steps.findIndex(step => step.id === stSelAnchor);
        const b = REC.steps.findIndex(step => step.id === id);
        if (a >= 0 && b >= 0) {
            for (let i = Math.min(a, b); i <= Math.max(a, b); i++) REC.sel.add(REC.steps[i].id);
        }
    } else if (REC.sel.has(id)) {
        REC.sel.delete(id);
    } else {
        REC.sel.add(id);
    }
    stSelAnchor = id;
    recRender();
}

function recSelClear() {
    REC.sel.clear();
    stSelAnchor = null;
    recRender();
}

function recSelAll() {
    REC.steps.forEach(step => REC.sel.add(step.id));
    recRender();
}

// Keep the selection visible while scrolling, without covering the next steps.
function recSelBar() {
    if (!REC.sel.size) return stClipboard ? `<div class="selbar" role="toolbar" aria-label="Буфер шагов">
        <button class="sm" onclick="recStepsPaste()" title="Буфер шагов этой вкладки · Ctrl/⌘+V">Вставить шаги</button></div>` : '';
    return `<div class="selbar step-selection" role="toolbar" aria-label="${esc(t('rec.sel_aria'))}">
        <span class="selbar-n"><b>${REC.sel.size}</b> выбрано</span>
        ${typeof stageGroup === 'function' && !REC.teach && !REC.situationSession && !REC.situationRuleEdit
            ? `<button class="sm" onclick="stageGroup()" aria-haspopup="dialog">${recIcon('layers')} ${esc(t('stage.collect'))}</button>`
            : `<button class="sm ghost step-copy" onclick="recStepsCopy()">${recIcon('copy')} Копировать</button>`}
        <button class="sm" onclick="recSelActions()" aria-haspopup="dialog">${esc(t('rec.sel_esche'))} ${recIcon('right')}</button>
        <button class="sm ghost" onclick="recSelClear()" title="${esc(t('rec.sel_snyat_podskazka'))}" aria-label="${esc(t('rec.sel_snyat_podskazka'))}">${recIcon('x')}</button>
    </div>`;
}

function recSelActions() {
    const chosen = stSelected();
    if (!chosen.length) return;
    const flex = chosen.filter(step => ST_FLEX.has(step.kind));
    const optional = flex.length && flex.every(step => step.optional);
    const retries = [0, 1, 2, 3, 5].map(n =>
        `<option value="${n}">${n ? t('rec.sel_povtorov', {n}) : t('rec.sel_bez_povtorov')}</option>`).join('');
    $('mTitle').textContent = 'Действия · ' + recStepsCount(chosen.length);
    $('mActs').replaceChildren();
    $('mBody').innerHTML = `<div class="selection-sheet">
        <div class="selection-grid">
        <button onclick="recSelDup()">${recIcon('copy')} ${esc(t('rec.sel_dublirovat'))}</button>
        <button onclick="recStepsCopy()">${recIcon('clipboard')} Копировать</button>
        ${stClipboard && !REC.teach ? `<button onclick="recStepsPaste()">${recIcon('plus')} Вставить шаги</button>` : ''}
        ${REC.steps.length > chosen.length ? `<button onclick="recSelAll()">${recIcon('check-square')} ${esc(t('rec.sel_vse'))}</button>` : ''}
        </div>
        <details><summary>${recIcon('branch')} ${esc(t('rec.sel_obernut'))}</summary>
          <div class="selection-grid">
        <button class="sm ghost" onclick="recSelBlock('loop')" title="${esc(t('rec.blok_povtor_podskazka'))}">${recIcon('repeat')} ${esc(t('rec.blok_povtor'))}</button>
        <button class="sm ghost" onclick="recSelBlock('chance')" title="${esc(t('rec.blok_shans_podskazka'))}">${recIcon('dices')} ${esc(t('rec.blok_shans'))}</button>
        <button class="sm ghost" onclick="recSelBlock('until')" title="${esc(t('rec.blok_poka_podskazka'))}">${recIcon('search')} ${esc(t('rec.blok_poka'))}</button>
        <button class="sm ghost" onclick="recSelBlock('if_seen')" title="${esc(t('rec.blok_esli_podskazka'))}">${recIcon('eye')} ${esc(t('rec.blok_esli'))}</button>
          </div>
        </details>
        <details><summary>${recIcon('timer')} ${flex.length ? 'Паузы и обработка ошибок' : 'Пауза после шагов'}</summary>
          <div class="selbar-options">
        <div class="selbar-group" ${flex.length ? '' : 'hidden'}>
        <button class="sm ghost" onclick="recSelOptional()" title="${optional ? 'При ошибке остановить сценарий' : esc(t('rec.sel_neobyaz_podskazka'))}">${recIcon('shield')} ${optional ? 'Сделать обязательными' : esc(t('rec.sel_neobyaz'))}</button>
        <label class="selbar-field"><span>${recIcon('repeat')} ${esc(t('rec.sel_povtory'))}</span>
        <select class="sm" onchange="recSelRetries(this.value)" aria-label="${esc(t('rec.sel_povtory_aria'))}">
          <option value="">Оставить как есть</option>${retries}</select>
        </label></div>
        <div class="selbar-group">
        <label for="selPause" class="selbar-group-title">${recIcon('timer')} ${esc(t('rec.sel_pauza'))}</label>
        <div class="selbar-pause">
          <input type="number" id="selPause" min="0.1" step="0.1" value="1" aria-label="${esc(t('rec.sel_pauza_sek'))}"> ${esc(t('rec.sel_sek'))}
          <button class="sm" onclick="recSelPause()">${recIcon('plus')} ${esc(t('rec.sel_vstavit'))}</button></div>
        </div>
          </div>
        </details>
        <button class="sm ghost danger" onclick="recSelDelete()">${recIcon('trash')} ${esc(t('rec.sel_udalit'))} выбранные шаги</button>
    </div>`;
    const content = $('mBody').firstElementChild;
    const proceed = ev => {
        if (!ev.target.closest('button,select')) return;
        const now = stSelected();
        if (now.length !== chosen.length || chosen.some((s,i)=>s !== now[i])) {
            ev.stopImmediatePropagation();
            closeModal();
            return toast('Выбор изменился. Проверьте шаги повторно.', 'bad');
        }
        if (ev.type === 'change' || ev.target.closest('button')) closeModal();
    };
    content.addEventListener('click',proceed,true);
    content.addEventListener('change',proceed,true);
    openModal();
}

function stSelected() {
    return REC.steps.filter(step => REC.sel.has(step.id));
}

function recSelOptional() {
    const flex = stSelected().filter(step => ST_FLEX.has(step.kind));
    if (!flex.length) {
        toast('среди выбранных нет шагов, которым это применимо', 'bad');
        return;
    }
    const make = !flex.every(step => step.optional);
    flex.forEach(step => { step.optional = make; });
    recRender();
    recSave();
}

function recSelRetries(value) {
    if (value === '') return;
    const flex = stSelected().filter(step => ST_FLEX.has(step.kind));
    if (!flex.length) {
        toast('среди выбранных нет шагов, которым это применимо', 'bad');
        recRender();
        return;
    }
    flex.forEach(step => { step.retries = Number(value) || 0; });
    recRender();
    recSave();
}

function recSelPause() {
    const seconds = Math.max(0.1, Number(($('selPause') || {}).value) || 1);
    const chosen = new Set(REC.sel);
    /* У заголовка блока пауза встаёт после всего блока, а не первым шагом
       внутри: «пауза после каждого» — после выбранного целиком. */
    const after = new Map();   // id последнего шага → шаг, после которого пауза
    REC.steps.forEach(step => {
        if (!chosen.has(step.id)) return;
        const tail = step.args?.pair_id ? blockPairGroup(step) : blockOf(step);
        after.set(tail[tail.length - 1].id, step);
    });
    const out = [];
    for (const step of REC.steps) {
        out.push(step);
        const owner = after.get(step.id);
        if (owner) {
            out.push({id: REC.nextId++, kind: 'sleep', args: {seconds: seconds},
                param: null, note: '', warn: '', parent: owner.parent ?? null,
                ...(owner.stage ? {stage:{...owner.stage}} : {})});
        }
    }
    REC.steps = out;
    recRender();
    recSave();
    toast(`пауз добавлено: ${after.size}`);
}

function recSelDup() {
    /* Отмечен заголовок блока — копируем весь блок, иначе пустой заголовок
       вставал внутрь оригинала. Связи parent переводим на копии. */
    const ids = new Set(stSelected().map(s => s.id));
    REC.steps.forEach(s => { if (ids.has(s.id) && blockIsHead(s)) (s.args?.pair_id ? blockPairGroup(s) : blockInside(s)).forEach(c => ids.add(c.id)); });
    const chosen = REC.steps.filter(s => ids.has(s.id));
    if (!chosen.length) return;
    const last = REC.steps.indexOf(chosen[chosen.length - 1]);
    const map = new Map();
    const copies = chosen.map(s => {
        const c = stCopyOf(s);
        map.set(s.id, c.id);
        return c;
    });
    copies.forEach((c, k) => {
        const p = chosen[k].parent;
        c.parent = map.has(p) ? map.get(p) : (REC.steps[last].parent === p ? p : (chosen[0].parent ?? null));
    });
    REC.steps.splice(last + 1, 0, ...copies);
    REC.sel = new Set(copies.map(step => step.id));
    recRender();
    recSave();
    toast(`продублировано: ${copies.length}`);
}

function recSelDelete(confirmed = null) {
    const ids = new Set(REC.sel);
    for (const step of REC.steps) {
        if (ids.has(step.id) && blockIsHead(step)) {
            (step.args?.pair_id ? blockPairGroup(step) : blockInside(step)).forEach(c => ids.add(c.id));
        }
    }
    if (!recCanDelete(REC.steps.filter(step => ids.has(step.id)))) return;
    const count = ids.size;
    const deleting = REC.steps.filter(step => ids.has(step.id));
    if (confirmed && (confirmed.length !== deleting.length || deleting.some((s,i) => s !== confirmed[i])))
        return toast('Выделение изменилось. Проверьте шаги перед удалением.', 'bad');
    if (!confirmed && count > REC.sel.size) {
        return confirmModal('Удалить вложенные шаги?', '<p>Выбрано ' + REC.sel.size + '. Вместе с содержимым блоков будет удалено ' + count + '.</p>',
            'Удалить все ' + count, () => recSelDelete(deleting), true);
    }
    REC.steps = REC.steps.filter(step => !ids.has(step.id));
    REC.sel.clear();
    recPrune();
    recRender();
    recSave();
    toast(`удалено: ${count} (Ctrl/⌘+Z вернёт)`);
}

/* -------------------------------------------------- превью жеста на экране */

function stGestureSvg(step, width, height) {
    const a = step.args || {};
    const px = (x, y) => [x * width, y * height];
    const num = v => Number.isFinite(Number(v)) ? Number(v) : null;
    if (step.kind === 'swipe') {
        const v = [a.x1, a.y1, a.x2, a.y2].map(num);
        if (v.some(x => x === null)) return '';
        const [x1, y1] = px(v[0], v[1]);
        const [x2, y2] = px(v[2], v[3]);
        /* Живой режим гнёт свайп: показываем лёгкую дугу, а не линейку. */
        const dx = x2 - x1, dy = y2 - y1;
        const len = Math.hypot(dx, dy) || 1;
        const cx = (x1 + x2) / 2 - dy / len * len * 0.06;
        const cy = (y1 + y2) / 2 + dx / len * len * 0.06;
        const ang = Math.atan2(y2 - cy, x2 - cx);
        const head = [[0, 0], [-14, -7], [-14, 7]].map(([hx, hy]) =>
            `${(x2 + hx * Math.cos(ang) - hy * Math.sin(ang)).toFixed(1)},`
            + `${(y2 + hx * Math.sin(ang) + hy * Math.cos(ang)).toFixed(1)}`).join(' ');
        const secs = num(a.duration) || 0.25;
        return `<svg viewBox="0 0 ${width} ${height}" width="${width}" height="${height}">
      <path class="g-line" d="M${x1.toFixed(1)},${y1.toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${x2.toFixed(1)},${y2.toFixed(1)}"
            pathLength="1" style="animation-duration:${Math.max(0.5, secs * 2.5)}s"/>
      <circle class="g-dot" cx="${x1.toFixed(1)}" cy="${y1.toFixed(1)}" r="9"/>
      <polygon class="g-head" points="${head}"/>
      <text class="g-txt" x="${((x1 + x2) / 2 + 12).toFixed(1)}" y="${((y1 + y2) / 2).toFixed(1)}">${secs} с</text></svg>`;
    }
    let point = null, long = false;
    if (step.kind === 'tap' || step.kind === 'long_tap' || step.kind === 'double_tap') {
        const x = num(a.x), y = num(a.y);
        if (x !== null && y !== null) point = px(x, y);
        long = step.kind === 'long_tap';
    } else if (step.kind === 'click' && step.point) {
        point = px(step.point[0], step.point[1]);
    }
    if (point) {
        return `<svg viewBox="0 0 ${width} ${height}" width="${width}" height="${height}">
      <circle class="g-ring ${long ? 'long' : ''}" cx="${point[0].toFixed(1)}" cy="${point[1].toFixed(1)}" r="18"/>
      <circle class="g-dot" cx="${point[0].toFixed(1)}" cy="${point[1].toFixed(1)}" r="5"/></svg>`;
    }
    if (step.kind === 'click' && step.bounds) {
        const [x1, y1, x2, y2] = step.bounds;
        return `<svg viewBox="0 0 ${width} ${height}" width="${width}" height="${height}">
      <rect class="g-box" x="${x1 * width}" y="${y1 * height}" width="${(x2 - x1) * width}" height="${(y2 - y1) * height}" rx="4"/></svg>`;
    }
    return '';
}

function stGestureShow(id) {
    const step = recFind(id);
    const img = $('screen');
    if (!step || !img || !img.parentElement) return;
    const rect = img.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const svg = stGestureSvg(step, Math.round(rect.width), Math.round(rect.height));
    if (!svg) {
        stGestureHide();
        return;
    }
    const stage = img.parentElement;
    const at = stage.getBoundingClientRect();
    let box = $('recGest');
    if (!box) {
        box = document.createElement('div');
        box.id = 'recGest';
        box.className = 'rec-gest';
        stage.appendChild(box);
    }
    Object.assign(box.style, {
        left: (rect.left - at.left) + 'px', top: (rect.top - at.top) + 'px',
        width: rect.width + 'px', height: rect.height + 'px', display: 'block',
    });
    box.innerHTML = svg;
}

function stGestureHide() {
    const box = $('recGest');
    if (box) {
        box.style.display = 'none';
        box.innerHTML = '';
    }
}

document.addEventListener('mouseover', ev => {
    const el = ev.target.closest && ev.target.closest('.rs[data-id], .gr-node[data-id]');
    if (el) stGestureShow(Number(el.dataset.id));
});
document.addEventListener('mouseout', ev => {
    const el = ev.target.closest && ev.target.closest('.rs[data-id], .gr-node[data-id]');
    if (el && !(ev.relatedTarget && el.contains(ev.relatedTarget))) stGestureHide();
});

/* ---------------------------------------------------------------- дифф */

function stDiffKey(step) {
    const fallbacks = step.selector && window.recFallbacks ? recFallbacks(step) : [];
    return JSON.stringify({
        kind: step.kind, args: step.args, stage: step.stage,
        sel: step.selector ? [step.selector.args, ...fallbacks] : null,
        param: step.param || null, note: step.kind === 'click' ? step.note || '' : '',
        texts: step.texts || [], point: step.point || null, any: step.any || null,
        arms: step.arms || null, crop: !!step.crop, optional: !!step.optional,
        retries: step.retries || 0, report: step.report,
    });
}

/* Наибольшая общая подпоследовательность: ops вида {t: 'same'|'del'|'add', a, b}. */
function stLcs(a, b) {
    const n = a.length, m = b.length;
    const dp = Array.from({length: n + 1}, () => new Array(m + 1).fill(0));
    for (let i = n - 1; i >= 0; i--) {
        for (let j = m - 1; j >= 0; j--) {
            dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
        }
    }
    const ops = [];
    let i = 0, j = 0;
    while (i < n && j < m) {
        if (a[i] === b[j]) { ops.push({t: 'same', a: i, b: j}); i++; j++; }
        else if (dp[i + 1][j] >= dp[i][j + 1]) { ops.push({t: 'del', a: i}); i++; }
        else { ops.push({t: 'add', b: j}); j++; }
    }
    while (i < n) ops.push({t: 'del', a: i++});
    while (j < m) ops.push({t: 'add', b: j++});
    return ops;
}

function stFieldChanges(x, y) {
    const out = [];
    const same = (u, v) => JSON.stringify(u) === JSON.stringify(v);
    if (!same(x.stage,y.stage)) out.push('этап');
    const ax = x.args || {}, ay = y.args || {};
    for (const key of new Set([...Object.keys(ax), ...Object.keys(ay)])) {
        if (!same(ax[key], ay[key])) out.push(`${({value:"Текст",clear:"Очистить поле",seconds:"Секунды",times:"Повторы"})[key] || key}: «${ax[key] ?? ''}» → «${ay[key] ?? ''}»`);
    }
    const fb = s => (s.selector && window.recFallbacks ? [s.selector.args, ...recFallbacks(s)] : null);
    if (!same(fb(x), fb(y))) out.push('что искать');
    if (!same(x.param || null, y.param || null)) out.push(`параметр: ${x.param || '—'} → ${y.param || '—'}`);
    if ((x.note || '') !== (y.note || '')) out.push('заметка');
    if (!same(x.texts || [], y.texts || []) || !same(x.point || null, y.point || null)
        || !!x.crop !== !!y.crop) out.push('запасные слои цели');
    if (!same(x.any || null, y.any || null)) out.push('признаки экрана');
    if (!same(x.arms || null, y.arms || null)) out.push('ветки развилки');
    if (!!x.optional !== !!y.optional) out.push(y.optional ? 'стал необязательным' : 'стал обязательным');
    if ((x.retries || 0) !== (y.retries || 0)) out.push(`повторов: ${x.retries || 0} → ${y.retries || 0}`);
    return out;
}

/* Список изменений: {kind: 'add'|'del'|'chg', index, label, details}. Соседние
   удаление и добавление шага одного вида склеиваются в «изменён». */
function stDiffSteps(before, after, label) {
    const ops = stLcs(before.map(stDiffKey), after.map(stDiffKey));
    const out = [];
    let dels = [], adds = [];
    const flush = () => {
        const pairs = Math.min(dels.length, adds.length);
        let k = 0;
        for (; k < pairs; k++) {
            const x = before[dels[k]], y = after[adds[k]];
            if (x.kind !== y.kind) break;
            out.push({kind: 'chg', index: adds[k], label: label(y), details: stFieldChanges(x, y)});
        }
        dels.slice(k).forEach(i => out.push({kind: 'del', index: i, label: label(before[i]), details: []}));
        adds.slice(k).forEach(i => out.push({kind: 'add', index: i, label: label(after[i]), details: []}));
        dels = [];
        adds = [];
    };
    for (const op of ops) {
        if (op.t === 'same') flush();
        else if (op.t === 'del') dels.push(op.a);
        else adds.push(op.b);
    }
    flush();
    return out;
}

function stDiffParams(before, after) {
    const out = [];
    for (const name of new Set([...Object.keys(before), ...Object.keys(after)])) {
        if (!(name in before)) out.push(`+ параметр ${name}`);
        else if (!(name in after)) out.push(`− параметр ${name}`);
        else if (JSON.stringify(before[name]) !== JSON.stringify(after[name])) out.push(`~ параметр ${name}`);
    }
    return out;
}

function recDiff() {
    if (!REC.base) return;
    const cur = stSnap();
    const changes = stDiffSteps(REC.base.steps, cur.steps, recLabel);
    const params = stDiffParams(REC.base.params, cur.params);
    const mark = {add: '+', del: '−', chg: '~'};
    const word = {add: 'добавлен', del: 'удалён', chg: 'изменён'};
    const rows = changes.map(c => `<div class="df ${c.kind}">
      <span class="df-m">${mark[c.kind]}</span>
      <span><b>${word[c.kind]}</b> · ${c.kind === 'del' ? 'был' : ''} шаг ${c.index + 1}: ${esc(c.label)}
      ${c.details.length ? `<span class="df-d">${c.details.map(esc).join('; ')}</span>` : ''}</span></div>`)
        .concat(params.map(p => `<div class="df chg"><span class="df-m">${p[0]}</span><span>${esc(p.slice(2))}</span></div>`));
    $('mTitle').textContent = 'Изменения с последнего сохранения';
    $('mBody').innerHTML = rows.length ? `<div class="dflist">${rows.join('')}</div>`
        : '<p style="color:var(--dim)">Ничего не изменилось.</p>';
    $('mActs').innerHTML = '<span class="sp"></span><button class="sm" onclick="closeModal()">Закрыть</button>';
    openModal();
}

/* ----------------------------------------------------- проверка и запуск */

function stCurSig() {
    const meta = REC.edit ? REC.edit.meta : recMeta();
    return JSON.stringify([recPayload(meta).steps, REC.params]);
}

/* A validation/save belongs to the editor and phone that requested it.
   Compare the payload too: typing does not replace the steps array. */
function stEditorCurrent() {
    const edit = REC.edit, teach = REC.teach, steps = REC.steps, params = REC.params;
    const serial = S.active, view = S.view, builder = REC.builder, request = REC.editRequest;
    const signature = () => JSON.stringify(recPayload(REC.edit?.meta || {}));
    const revision = signature();
    return () => REC.edit === edit && REC.teach === teach && REC.steps === steps
        && REC.params === params && S.active === serial && S.view === view
        && REC.builder === builder && REC.editRequest === request && signature() === revision;
}

function recRunAfterPending() {
    return REC.runAfterAt && Date.now() - REC.runAfterAt < 300000;
}

function stStepLabel(step, index) {
    return `${index + 1}. ${recLabel(step)}`;
}

function stRunSettingsCurrent(settings = REC.runSettings) {
    return settings && settings.edit === REC.edit && settings.teach === REC.teach
        && settings.request === REC.editRequest && settings.serial === S.active;
}

function recRunOpen() {
    if ($('recValidation')) $('recValidation').hidden = true;
    if (!S.active) {
        toast('сначала откройте телефон', 'bad');
        return;
    }
    if (!REC.steps.length) {
        toast('ещё нет ни одного шага', 'bad');
        return;
    }
    if (!REC.runOpen || !stRunSettingsCurrent()) {
        REC.runOpen = true;
        stRunBuild();
    }
    if (typeof recStepControlsSync === 'function') recStepControlsSync();
}

/* Проба из тулбара использует выбранные настройки. Активную пробу только показываем. */
function recRunQuick() {
    if (REC.run && REC.run.active) {
        recRunOpen();
        return;
    }
    recRunOpen();
    if (!REC.runOpen) return;
    recRunGo();
}

function recRunClose() {
    const from = $('runFrom');
    if (REC.runOpen && from) {
        REC.runSettings = {...REC.runSettings,
            stepId: from.value === '' ? REC.runSettings?.stepId : REC.steps[Number(from.value)]?.id,
            only: !!$('runOnly')?.checked, shots: !!$('runShots')?.checked,
            expanded: !!$('runSettings')?.open};
    }
    REC.runOpen = false;
    if (typeof recStepControlsSync === 'function') recStepControlsSync();
    const box = $('recRun');
    if (box) {
        box.hidden = true;
        box.innerHTML = '';
    }
}

function stRunBuild() {
    const box = $('recRun');
    if (!box) return;
    box.hidden = false;
    box.setAttribute('role', 'region');
    box.setAttribute('aria-label', 'Пробный запуск');
    const previous = REC.runSettings;
    const settings = stRunSettingsCurrent(previous) ? previous : null;
    REC.runSettings = {edit: REC.edit, teach: REC.teach, request: REC.editRequest, serial: S.active,
        stepId: settings?.stepId};
    box.innerHTML = `
    <div class="run-main">
      <div id="runStatus" role="status" aria-live="polite"></div>
      <div class="run-ctl">
        <div class="run-note" id="runNote" hidden></div>
        <button class="sm run-validate" onclick="recValidate(true)">${recIcon('check')} Проверить без запуска</button>
        <button class="primary" id="btnRunGo" onclick="recRunGo()" aria-describedby="runNote"
                aria-label="Запустить на телефоне · ${esc((S.devices || []).find(d => d.serial === S.active)?.name || S.active)}"
                title="Выполнить действия на телефоне без сохранения сценария">${recIcon('play')} Запустить на телефоне</button>
      </div>
      <button class="sm ghost run-close" onclick="recRunClose()" aria-label="Закрыть панель пробы">${recIcon('x')}</button>
    </div>
    <div id="runIssues" role="status"></div>
    <details class="run-settings" id="runSettings" ${settings?.expanded ? 'open' : ''}>
      <summary>Настройки пробы</summary>
      <div class="run-settings-body">
      <label class="run-opt run-from"><span class="run-lbl">Начать с</span>
        <select id="runFrom" onchange="stRunNote()"></select></label>
      <label class="run-opt inline-check run-single" title="Только этот шаг — с текущего экрана">
        <input type="checkbox" id="runOnly" onchange="stRunNote()"> Остановиться после этого шага</label>
      <label class="run-opt inline-check run-shots" title="${esc(t('rec.snimki_shagov_title'))}">
        <input type="checkbox" id="runShots" ${store.get(ST_SHOTS_KEY, true) ? 'checked' : ''}
               onchange="store.set(ST_SHOTS_KEY, this.checked);stRunNote()"> ${esc(t('rec.snimki_shagov'))}</label>
      <span class="run-opt run-speed"><span class="run-lbl">Скорость</span>
        <span class="seg" role="group" aria-label="Скорость">${ST_SPEEDS.map(([v, t]) =>
        `<button type="button" class="${REC.runSpeed === v ? 'on' : ''}" aria-pressed="${REC.runSpeed === v}"
          data-speed="${v}" onclick="stSetSpeed('${v}')" title="${esc(t)}">${v}×</button>`).join('')}</span></span>
      </div>
    </details>`;
    stRunSyncOptions();
    if (settings) {
        const index = REC.steps.findIndex(step => String(step.id) === String(settings.stepId));
        if (index >= 0) $('runFrom').value = String(index);
        $('runOnly').checked = index >= 0 && !!settings.only;
        $('runShots').checked = settings.shots;
        if (settings.stepId != null && index < 0 && $('runFrom').value !== '')
            stRunMissingStep($('runFrom'), settings.stepId);
        stRunNote();
    }
    stRunRenderStatus();
    stRenderIssues();
}

function stSetSpeed(value) {
    REC.runSpeed = value;
    document.querySelectorAll('.seg [data-speed]').forEach(btn => {
        const on = btn.dataset.speed === value;
        btn.classList.toggle('on', on);
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    stRunNote();
}

function stRunRepeatHeadAt(index) {
    const head = REC.steps[index], child = REC.steps[index + 1];
    if (typeof blockRepeatHead !== 'function') return null;
    return blockRepeatHead(head) || (head && child && blockRepeatHead(child) === head ? head : null);
}

/* Подсказка появляется только когда она нужна: запуск не с начала. */
function stRunNote() {
    const note = $('runNote'), from = Number(($('runFrom') || {}).value) || 0;
    const only = ($('runOnly') || {}).checked;
    if (!note) return;
    const missing = $('runFrom')?.value === '';
    const go = $('btnRunGo');
    if (go) go.disabled = !!(missing || REC.runStarting || REC.run?.active);
    if (missing) {
        note.hidden = false;
        note.textContent = 'Предыдущий шаг удалён. Выберите шаг в настройках пробы.';
        return;
    }
    const parts = [];
    const repeat = only && stRunRepeatHeadAt(from);
    if (repeat) parts.push(`Повторить команду ${repeat.args.times} раз · с текущего экрана`);
    else if (only) parts.push(`Только шаг ${from + 1} · с текущего экрана`);
    else if (from) parts.push(`С шага ${from + 1} · с текущего экрана`);
    if ((only || from) && REC.steps.length > 1 && typeof recLabel === 'function') {
        const first = REC.steps[from];
        const unit = only && first && blockIsHead(first) ? (first.args?.pair_id && !first.args.otherwise ? blockPairGroup(first) : blockOf(first)) : [first];
        const last = only ? unit.at(-1) : REC.steps.at(-1);
        if (last && last !== first) parts.push('До шага ' + (REC.steps.indexOf(last) + 1) + ' включительно');
    }
    if (!from && !only) parts.push(REC.steps.length === 1 ? 'Один шаг' : `Шаги 1–${REC.steps.length}`);
    if (REC.runSpeed !== '1') parts.push(`Скорость ${REC.runSpeed}×`);
    if ($('runShots') && !$('runShots').checked) parts.push('Без снимков');
    note.hidden = !parts.length;
    note.textContent = parts.join(' · ');
}

function stRunMissingStep(select, id) {
    select.innerHTML = '<option value="" disabled>Выберите шаг</option>' + select.innerHTML;
    select.value = '';
    if ($('runOnly')) $('runOnly').checked = false;
    if ($('runSettings')) $('runSettings').open = true;
    if (REC.runSettings) REC.runSettings.stepId = id;
}

function stRunSyncOptions() {
    const select = $('runFrom');
    if (!select) return;
    /* Помним шаг, а не позицию: вставили шаг выше — выбор не должен
       молча переехать на соседний. */
    const keepId = select.selectedOptions[0]?.dataset.id
        || (select.value === '' && stRunSettingsCurrent() && REC.runSettings.stepId != null
            ? String(REC.runSettings.stepId) : null);
    select.innerHTML = REC.steps.map((step, i) =>
        `<option value="${i}" data-id="${step.id}">${esc(stStepLabel(step, i))}</option>`).join('');
    const at = keepId ? REC.steps.findIndex(s => String(s.id) === keepId) : -1;
    if (at >= 0) select.value = String(at);
    else if (keepId) stRunMissingStep(select, keepId);
    stRunNote();
    if (REC.run?.stale && REC.runOpen) stRunRenderStatus();
    if (REC.issuesCurrent && !REC.issuesCurrent()) stClearOldIssues();
}

function stClearOldIssues() {
    REC.issuesCurrent = null;
    REC.issues.clear();
    if ($('runIssues')) $('runIssues').innerHTML = '';
    if ($('recValidation')) $('recValidation').hidden = true;
}

/* Валидация: ошибки и предупреждения по шагам. Ошибка останавливает запуск,
   предупреждение — нет. */
async function recValidate(structureOnly = false) {
    if (!REC.steps.length) {
        toast('ещё нет ни одного шага', 'bad');
        return null;
    }
    if (!structureOnly && !REC.runOpen) recRunOpen();
    const standalone = structureOnly && !REC.runOpen && $('recValidation');
    if (standalone) {
        standalone.hidden = false;
        standalone.textContent = 'Проверяем структуру без действий на телефоне…';
    }
    const current = stEditorCurrent();
    const body = recPayload(REC.edit ? REC.edit.meta : recMeta());
    if (S.active && !structureOnly) body.serial = S.active;
    let result;
    try {
        result = await post('/api/recorder/validate', body);
    } catch (e) {
        if (current() && standalone) standalone.textContent = 'Не удалось проверить шаги. ' + e.message;
        else if (current()) toast(e.message, 'bad');
        return null;
    }
    if (!current()) return null;
    REC.issues = new Map();
    REC.issuesCurrent = current;
    for (const item of result.errors.concat(result.warnings)) {
        const list = REC.issues.get(item.step) || [];
        list.push(item);
        REC.issues.set(item.step, list);
    }
    if (standalone) {
        standalone.innerHTML = `<div class="stage-bar"><b>${result.ok && !result.warnings.length ? 'Структура проверена' : 'Проверьте замечания'} · без запуска</b>
            <button class="sm ghost" onclick="$('recValidation').hidden=true" aria-label="Закрыть результат проверки">×</button></div><div id="recValidationIssues"></div>`;
        stRenderIssues('recValidationIssues');
        return result;
    }
    stRenderIssues();
    stRunPaint();
    if (structureOnly && $('runIssues') && result.ok && !result.warnings.length) {
        $('runIssues').innerHTML = `<div class="run-ok-txt">${recIcon('check')} Структура проверена без запуска.</div>`;
    }
    if ((structureOnly || !result.ok) && $('recRun')) $('recRun').scrollTop = 0;
    return result;
}

function stRenderIssues(target = 'runIssues') {
    const box = $(target);
    if (!box) return;
    if (REC.issuesCurrent && !REC.issuesCurrent()) return stClearOldIssues();
    const errors = [], warnings = [];
    for (const [step,list] of REC.issues) {
        for (const item of list) {
            const error = item.level === 'error';
            const valid = Number.isInteger(step) && step >= 0 && !!REC.steps[step];
            const reason = `<span><b>${valid ? 'Шаг ' + (step + 1) : 'Сценарий'}</b> · ${esc(item.text)}</span>`;
            const cls = `iss ${error ? 'error' : 'warning'}`;
            (error ? errors : warnings).push(valid
                ? `<button type="button" class="${cls}" onclick="stIssueOpen(${step})">${reason}${recIcon('right')}</button>`
                : `<div class="${cls}">${reason}</div>`);
        }
    }
    const rows = errors.concat(warnings);
    if (!rows.length) {
        box.innerHTML = '';
        return;
    }
    const title = errors.length ? 'Исправьте перед запуском' : 'Можно запустить с замечаниями';
    const counts = [errors.length ? 'Ошибок · ' + errors.length : '', warnings.length ? 'Замечаний · ' + warnings.length : ''].filter(Boolean).join('  /  ');
    const more = rows.length > 1 ? `<details><summary>${counts}</summary>${rows.slice(1).join('')}</details>` : '';
    box.innerHTML = `<div class="run-feedback ${errors.length ? 'blocking' : ''}">
        <strong>${recIcon(errors.length ? 'alert' : 'info')} ${title}</strong>${rows[0]}${more}</div>`;
}

function stIssueOpen(index) {
    if (REC.issuesCurrent && !REC.issuesCurrent()) {
        stClearOldIssues();
        return toast('Шаги изменились. Проверьте их ещё раз.');
    }
    recRunShow(index);
}

/* Вернуть весь экран редактированию и раскрыть свёрнутых родителей. */
function recRunShow(index) {
    const step = REC.steps[index];
    if (!step) return;
    if (REC.runOpen && !REC.run?.active && !REC.runStarting) recRunClose();
    if ($('recValidation')) $('recValidation').hidden = true;
    if (typeof stepSearchReset === 'function') stepSearchReset();
    if (REC.fold?.size) for (const id of blockChain(step)) REC.fold.delete(id);
    REC.open = step.id;
    recSetView('list');
    recRender();
    const row = document.querySelector(`#recSteps .rs[data-id="${step.id}"]`);
    if (row) {
        const list = $('recSteps');
        if (list) list.scrollTop += row.getBoundingClientRect().top - list.getBoundingClientRect().top;
        row.querySelector('.rs-text')?.focus({preventScroll:true});
    }
}

async function stEnsureSaved() {
    if (!REC.edit) {
        REC.runAfterAt = Date.now();
        /* Панель пересоберётся после сохранения и сбросит «с шага» и «только
           этот» — запоминаем, что именно просили запустить. */
        REC.runAfterSel = {from: ($('runFrom') || {}).value, only: !!($('runOnly') || {}).checked};
        recSaveForm();
        toast('сохраните сценарий — проверка начнётся сама', 'ok');
        return false;
    }
    const sig = stCurSig();
    if (sig === REC.savedSig) return true;
    const current = stEditorCurrent();
    const body = recPayload(REC.edit.meta);
    body.key = REC.edit.key;
    body.overwrite = true;
    try {
        await post('/api/recorder/save', body);
    } catch (e) {
        if (current()) toast('не удалось сохранить перед запуском: ' + e.message, 'bad');
        return false;
    }
    if (!current()) return false;
    REC.savedSig = sig;
    REC.base = stSnap();
    localStorage.removeItem(recDraftKey());
    stSyncButtons();
    await loadScenarios(true);
    return current();
}

/* Сохранение из формы с галкой «остаться»: сценарий становится правкой
   собственного файла, конструктор не закрывается. */
async function recStayAfterSave(key, meta, wasEdit) {
    closeModal();
    localStorage.removeItem(recDraftKey());
    REC.edit = {key: key, meta: meta};
    REC.command = !!meta.command;
    REC.savedSig = stCurSig();
    REC.base = stSnap();
    recBanner(`Правка «${meta.name}»`, 'info');
    recSync();
    recRender();
    await loadScenarios(true);
    toast(wasEdit ? 'изменения сохранены' : 'сценарий сохранён, конструктор остался открытым', 'ok');
    if (recRunAfterPending()) {
        REC.runAfterAt = 0;
        recRunOpen();
        const want = REC.runAfterSel;
        REC.runAfterSel = null;
        if (want) {
            if ($('runFrom') && want.from != null) $('runFrom').value = want.from;
            if ($('runOnly')) $('runOnly').checked = want.only;
            stRunNote();
        }
        recRunGo();
    }
}

function recRunFrom(index) {
    recRunOpen();
    const select = $('runFrom');
    if (select) select.value = String(index);
    const only = $('runOnly');
    if (only) only.checked = false;
    stRunNote();
    recRunGo();
}

/* Проверить один шаг: телефон уже на нужном экране — выполняем только
   этот шаг и видим, попал ли он, не прогоняя сценарий с начала. */
function recRunStep(index) {
    const repeat = typeof blockRepeatHead === 'function' && blockRepeatHead(REC.steps[index]);
    if (repeat) index = REC.steps.indexOf(repeat);
    recRunOpen();
    const select = $('runFrom');
    if (select) select.value = String(index);
    const only = $('runOnly');
    if (only) only.checked = true;
    stRunNote();
    recRunGo();
}

/* Keep the local identity after another tab clears durable storage. Only an
   authoritative receipt/rejection can release this editor's uncertain send. */
function stRunPendingCommand() {
    const recovery = REC.runRecovery;
    if (recovery && (recovery.select._rdAccepted
        || recovery.select._rdRecoveryCommand === null)) {
        if (REC.runPending?.command_id === recovery.commandId) REC.runPending = null;
        REC.runRecovery = null;
    }
    return REC.runPending || (typeof rdPendingCommand === 'function' && rdPendingCommand());
}

async function stRunRecoverCommand(pending) {
    REC.runPending = pending;
    const ownerCurrent = stEditorCurrent();
    const select = rdOpenCommandRecovery(pending);
    if (!select) return;
    select._rdRecoveryOwnerCurrent = ownerCurrent;
    REC.runRecovery = {select, commandId: pending.command_id};
    await rdRecoverCommand(pending, select);
    stRunPendingCommand();
}

async function recRunGo() {
    /* runStarting — пока идут проверка и отправка: второй клик в это
       время ставил на телефон вторую проверку следом за первой. */
    if ((REC.run && REC.run.active) || REC.runStarting) {
        toast('проверка ещё идёт', 'bad');
        return;
    }
    if (!S.active) {
        toast('сначала откройте телефон', 'bad');
        return;
    }
    REC.runStarting = true;
    stRunRenderStatus();
    try {
        await recRunStart();
    } finally {
        REC.runStarting = false;
        stRunRenderStatus();
    }
}

async function recRunStart() {
    if (REC.runOpen && REC.runSettings && !stRunSettingsCurrent()) {
        recRunOpen();
        toast('Телефон или сценарий изменился. Проверьте цель пробы.', 'bad');
        return;
    }
    const pending = stRunPendingCommand();
    if (pending) return stRunRecoverCommand(pending);
    if (!blockEmptyCheck()) return;
    // Open before taking ownership: recValidate normally opens this panel too.
    if (!REC.runOpen) recRunOpen();
    const panel = $('recRun'), fromInput = $('runFrom'), onlyInput = $('runOnly'), shotsInput = $('runShots');
    if (!REC.runOpen || !panel || !fromInput || !onlyInput || !shotsInput) return;
    const fromValue = fromInput.value, from = Number(fromValue), only = !!onlyInput.checked;
    const repeat = only && stRunRepeatHeadAt(from), start = repeat ? REC.steps.indexOf(repeat) : from;
    const speed = Number(REC.runSpeed), shots = !!shotsInput.checked;
    if (fromInput.value === '' || !Number.isInteger(from) || from < 0 || from >= REC.steps.length
        || !Number.isFinite(speed) || speed <= 0) return;
    const editorCurrent = stEditorCurrent();
    const current = () => editorCurrent() && REC.runOpen && $('recRun') === panel
        && $('runFrom') === fromInput && $('runOnly') === onlyInput && $('runShots') === shotsInput
        && fromInput.value === fromValue && !!onlyInput.checked === only
        && Number(REC.runSpeed) === speed && !!shotsInput.checked === shots;
    const check = await recValidate();
    if (!current()) return;
    if (!check || !check.ok) {
        if (check) toast('в сценарии есть ошибки — запуск отменён', 'bad');
        return;
    }
    const draftRecipe = JSON.parse(JSON.stringify(recPayload(REC.edit?.meta || {
        name: 'Проверка черновика', command: !!REC.command, watch_popups: true, human: true,
    })));
    const edit = REC.edit, teach = REC.teach, serial = S.active, request = REC.editRequest;
    const hSig = stHist.lastSig;
    const ownsRun = () => REC.edit === edit && REC.teach === teach
        && S.active === serial && REC.editRequest === request;
    let result, commandId = null;
    try {
        const reservation = await rdReserveCommand({isCurrent: current,
            pending: stRunPendingCommand(), source: 'builder'});
        if (!reservation) return;
        if (!current()) {
            // No POST has happened: release only this cancelled reservation.
            if (reservation.commandId) await rdCommandClear(reservation.commandId);
            return;
        }
        if (reservation.pending) return await stRunRecoverCommand(reservation.pending);
        commandId = reservation.commandId;
        REC.runPending = {command_id: commandId, source: 'builder'};
        result = await post('/api/run', {draft_recipe: draftRecipe, serials: [serial],
            ...(edit?.key ? {source_scenario: edit.key} : {}),
            start_step: start, stop_step: only ? start + (repeat ? 2 : 1) : null, speed: speed,
            step_shots: shots, command_id: commandId});
        if (!rdCommandReceipt(result, commandId)) {
            throw Error('Сервер не подтвердил результат проверки. Проверьте отправленный запуск.');
        }
        await rdCommandClear(commandId);
        if (REC.runPending?.command_id === commandId) REC.runPending = null;
    } catch (e) {
        if (commandId && rdCommandRejected(e)) {
            await rdCommandClear(commandId);
            if (REC.runPending?.command_id === commandId) REC.runPending = null;
        }
        if (current()) toast(commandId && REC.runPending
            ? 'Результат отправки неизвестен. Нажмите «Пробный запуск», чтобы найти отправленный запуск без повторной отправки.'
            : rdCommandErrorMessage(e), 'bad');
        return;
    }
    // The scope was already sent. Edits or a closed panel must not forget the
    // accepted job and unlock another launch. A different editor owns no status.
    if (!ownsRun()) {
        if (window.pollJobs) pollJobs();
        return;
    }
    const job = result.jobs[0];
    REC.run = {id: job.id, job: job, active: true, stale: !editorCurrent(), from: start, only: only,
        hSig: hSig, timer: null};
    stRunRenderStatus();
    stRunPoll();
    if (window.pollJobs) pollJobs();
}

function stRunPoll() {
    const run = REC.run;
    if (!run) return;
    clearTimeout(run.timer);
    run.timer = setTimeout(async () => {
        if (REC.run !== run) return;
        try {
            const job = await api('/api/jobs/' + run.id);
            if (REC.run !== run) return;
            run.job = job;
        } catch (e) {
            if (REC.run !== run) return;
            run.job = {...run.job, retry_progress: null};
            stRunRenderStatus();
            stRunPoll();
            return;
        }
        run.active = isActive(run.job.status);
        if (window.syncInteractive) syncInteractive();
        stRunRenderStatus();
        stRunPaint();
        if (run.active) stRunPoll();
        else if (window.pollJobs) pollJobs();
    }, ST_POLL_MS);
}

function stRunReset() {
    if (REC.run) clearTimeout(REC.run.timer);
    REC.run = null;
    stRunPaint();
    recRunClose();
    REC.runSettings = null;
}

const ST_RUN_CLASSES = ['run-ok', 'run-now', 'run-fail', 'run-skip', 'run-retry', 'run-blind', 'run-todo', 'has-issue', 'has-warn'];

function stRunPaint() {
    document.querySelectorAll('[data-id]').forEach(el => {
        if (el.classList.contains('rs') || el.classList.contains('gr-node')) {
            el.classList.remove(...ST_RUN_CLASSES);
        }
    });
    const mark = (index, cls) => {
        const step = REC.steps[index];
        if (!step) return;
        document.querySelectorAll(`.rs[data-id="${step.id}"], .gr-node[data-id="${step.id}"]`)
            .forEach(el => el.classList.add(cls));
    };
    for (const [index, list] of REC.issues) {
        if (index < 0) continue;
        mark(index, list.some(item => item.level === 'error') ? 'has-issue' : 'has-warn');
    }
    const run = REC.run;
    if (!run || run.stale || !run.job) return;
    const timeline = run.job.timeline || [];
    timeline.forEach((entry, k) => {
        const current = run.active && k === timeline.length - 1;
        mark(entry.i, current ? 'run-now'
            : {failed: 'run-fail', skipped: 'run-skip', retried: 'run-retry', blind: 'run-blind'}[entry.status] || 'run-ok');
    });
    if (run.active && timeline.length) {
        const last = timeline[timeline.length - 1];
        /* ещё не дошедшие шаги притушены: видно, где идёт проверка и сколько осталось */
        for (let i = last.i + 1; i < REC.steps.length; i++) {
            if (!run.only) mark(i, 'run-todo');
        }
        if (last.i !== run.followed) {
            run.followed = last.i;
            const step = REC.steps[last.i];
            const cur = step && document.querySelector(
                REC.view === 'list' ? `#recSteps .rs[data-id="${step.id}"]` : `.gr-node[data-id="${step.id}"]`);
            if (cur) cur.scrollIntoView({block: 'nearest', inline: 'nearest', behavior: 'smooth'});
        }
    }
}

function stRunRenderStatus() {
    const box = $('runStatus');
    if (!box) return;
    const run = REC.run;
    const go = $('btnRunGo');
    if (go) {
        go.hidden = !!(REC.runStarting || run?.active);
        go.disabled = go.hidden || $('runFrom')?.value === '';
    }
    if (REC.runStarting && !run?.active) {
        setHTML(box, '<span class="run-step">Подготовка пробы…</span>');
        return;
    }
    if (!run) {
        if (go) go.classList.toggle('primary', true);
        setHTML(box, '');
        return;
    }
    const job = run.job;
    const total = job.step_total || REC.steps.length;
    const done = Math.max(0, Number(job.step_index) || 0);
    const pct = job.status === 'passed' ? 100 : total ? Math.min(100, Math.round(done / total * 100)) : 0;
    const stale = run.stale
        ? '<div class="run-note">Сценарий изменён после запуска — подсветка шагов скрыта.</div>' : '';
    let head = '';
    if (job.status === 'held') {
        /* Кнопки решения — только в полосе над рабочим местом
           (#deviceHeldBar, decisionBar): второй набор здесь же давал два
           разных блока с разными кнопками на одну задачу. */
        head = `<span class="run-step held-note"><svg class="ic"><use href="#i-alert"/></svg>
      ждёт вашего решения — полоса вверху</span>`;
    } else if (run.active) {
        head = `<span class="run-step">${job.step_index >= 0 && !run.stale
            ? `шаг ${job.step_index + 1}/${total} · ${esc(job.step_label)}` : 'запуск…'}</span>
      <button class="sm ghost" onclick="cancelJob('${job.id}')">остановить</button>`;
    } else {
        head = stRunResult(job);
    }
    /* Опрос каждые 700 мс: без сравнения «остановить» пересоздавалась под
       курсором, и нажатие, попавшее между mousedown и mouseup, терялось. */
    setHTML(box, `${stale}<div class="runprog ${run.active ? 'on' : job.status}">
      <div class="runprog-bar"><i style="width:${pct}%"></i></div>
      <div class="runprog-row">${head}</div>${typeof jobRetryHtml === 'function' ? jobRetryHtml(job) : ''}${stRunChips(run)}</div>`);
    /* Одна главная кнопка на панель: когда в итоге уже есть «Повторить…» или
       «Следующий шаг», «Запустить на телефоне» становится обычной. */
    if (go) go.classList.toggle('primary', !box.querySelector('.primary'));
}

/* Ленты шагов: видно весь ход одним взглядом, клик — к шагу. */
function stRunChips(run) {
    const timeline = (run.job && run.job.timeline) || [];
    if (timeline.length < 2 || run.stale || !run.active || timeline.length > 10) return '';
    return '<div class="jchips run-chips">' + timeline.map((t, k) => {
        const now = run.active && k === timeline.length - 1;
        return `<button class="jchip ${now ? 'now' : t.status}" onclick="recRunShow(${t.i})"
          title="${esc(t.label || '')}${t.secs != null ? ' · ' + t.secs + ' с' : ''}">${t.i + 1}</button>`;
    }).join('') + '</div>';
}

function stRunResult(job) {
    const timeline = job.timeline || [];
    const skipped = timeline.filter(t => t.status === 'skipped').length;
    const retried = timeline.filter(t => t.status === 'retried').length;
    const blind = timeline.filter(t => t.status === 'blind').length;
    const extra = [skipped ? `пропущено: ${skipped}` : '', retried ? `с повторами: ${retried}` : '',
        blind ? `вслепую: ${blind}` : '']
        .filter(Boolean).join(' · ');
    if (job.status === 'passed' && blind) {
        return `<div class="run-fail-box"><b class="warnb">Дошёл до конца, но ${blind} ${declOfNum(blind, ['шаг', 'шага', 'шагов'])} — без проверки экрана</b>
      <p>Эти шаги (жёлтый пунктир) засчитаны, даже если экран не тот — уточните, что искать.</p>
      <div class="runprog-acts"><span>${extra}</span> ${stReportLink(job)}</div></div>`;
    }
    /* Шаг за шагом: проверили один шаг — сразу предлагаем следующий, не
       заставляя искать его в списке. Так сюжет проходят с паузой после
       каждого шага, как отладчик. */
    const run = REC.run;
    const fromStep = run && REC.steps[run.from];
    /* Проверка заголовка блока прогоняет и шаги внутри — «следующий» идёт
       за блоком, а не внутрь него (иначе те же шаги шли бы второй раз). */
    const next = run ? run.from + (fromStep && blockIsHead(fromStep) ? (fromStep.args?.pair_id && !fromStep.args.otherwise ? blockPairGroup(fromStep) : blockOf(fromStep)).length : 1) : 0;
    if (job.status === 'passed' && run && run.only && !run.stale && next < REC.steps.length) {
        return `<span class="run-ok-txt">✓ шаг ${run.from + 1} прошёл</span>
      <button class="sm primary" onclick="recRunStep(${next})">Следующий шаг: ${esc(recLabel(REC.steps[next]))}</button>`;
    }
    if (job.status === 'passed') {
        return `<span class="run-ok-txt">✓ прошёл за ${job.duration} с${extra ? ' · ' + extra : ''}</span>
      ${stReportLink(job)}`;
    }
    if (job.status === 'cancelled') return '<span>остановлен</span>';
    const info = job.error_info || {};
    /* Журнал отсортирован по номеру шага (повторы в цикле сведены), поэтому
       «последний» — это самый дальний шаг, а не упавший. Ищем упавший. После
       правки списка номера из запуска уже не те — кнопки не показываем. */
    const last = run && run.stale ? null
        : (timeline.find(t => t.status === 'failed')
            || (job.step_index >= 0 ? {i: job.step_index} : null));
    const step = Number.isInteger(last?.i) && REC.steps[last.i] ? last.i : null;
    const shot = (job.artifacts || []).includes('99_failure.jpg')
        ? `<a target="_blank" rel="noopener" href="/api/jobs/${encodeURIComponent(job.id)}/artifacts/99_failure.jpg">Снимок</a>` : '';
    const uncertain = ['operation_uncertain', 'operation_unavailable', 'account_screen_check'].includes(info.kind);
    const edit = step == null ? '' : `<button class="sm primary" onclick="recRunShow(${step})">Открыть шаг ${step + 1}</button>`;
    const retry = step == null || uncertain ? '' : run?.only
        ? `<button class="sm ghost" onclick="recRunStep(${run.from})">Повторить пробу шага</button>`
        : `<button class="sm ghost" onclick="recRunFrom(${step})">Повторить с шага ${step+1}</button>`;
    const hint = info.hint || (uncertain ? 'Сначала проверьте результат действия на телефоне.'
        : step != null ? 'Сверьте шаг с экраном телефона.' : '');
    return `<div class="run-fail-box${edit ? ' can-edit' : ''}">
      <b>${info.timeout ? 'Время ожидания истекло' : 'Сбой'}${step != null ? ` на шаге ${step+1}` : ''} · ${esc(info.title || job.error || 'Проба не завершена')}</b>
      ${hint ? `<p>${esc(hint)}</p>` : ''}
      <div class="runprog-acts">${edit}${retry}${shot} ${stReportLink(job)}</div></div>`;
}

function stReportLink(job) {
    /* Не сырой JSON, а карточка запуска: там шаги, снимок и точка нажатия. */
    return (job.artifacts || []).includes('report.json')
        ? `<a href="#" onclick="showView('jobs');pickJob('${job.id}');return false">Отчёт</a>` : '';
}

/* ------------------------------------------------- журнал задач (jobs.js) */

function jobProgressHtml(job) {
    if (!job.step_total || job.step_index < 0 || (job.status !== 'running' && job.status !== 'held')) return '';
    return ` <span class="jp">шаг ${Math.max(0, job.step_index) + 1}/${job.step_total}</span>`;
}

function jobStepsHtml(job) {
    const timeline = job.timeline || [];
    const info = job.status === 'failed' ? jobFailureInfo(job) : job.error_info;
    const assisted = (job.operator_actions || []).length;
    if (!timeline.length && !info && !assisted) return '';
    const chips = timeline.map(t => `<span class="jchip ${t.status}" title="${esc(t.label || '')}${t.secs != null ? ' · ' + t.secs + ' с' : ''}">${t.i + 1}</span>`).join('');
    const from = job.start_step ? `<span class="jnote">запуск с шага ${job.start_step + 1}</span>` : '';
    const speed = job.speed && job.speed < 1 ? `<span class="jnote">замедление ×${job.speed}</span>` : '';
    const err = info ? `<div class="jerr ${info.timeout ? 'timeout' : ''}">
      <b>${info.timeout ? 'Не дождались' : 'Сбой'}: ${esc(info.title)}</b>${info.hint ? `<p>${esc(info.hint)}</p>` : ''}</div>` : '';
    /* Есть лента шагов — полоска номеров её только повторяет. */
    const list = jobStepListHtml(job);
    const strip = list ? (from || speed ? `<div class="jchips">${from}${speed}</div>` : '')
        : `<div class="jchips">${chips}${from}${speed}</div>`;
    return `<div class="jsteps">${assisted ? `<p class="jnote">${esc(t('jobs.assisted', {n: assisted}))}</p>` : ''}${strip}${err}${list}${job.status === 'failed' ? jobErrorDetails(job) : ''}</div>`;
}

/* Снимок экрана после каждого шага при проверке — по умолчанию да: на
   одном телефоне это ~0.3 с на шаг, зато в «Запусках» видно, что вышло. */
const ST_SHOTS_KEY = 'farm.rec.shots';

/* «Запуск приложения: com.vkontakte.android» → «… «VK»»: пакет знакомого
   приложения человеку ничего не говорит. */
function jobLabelWords(label) {
    // Older recorded runs may have saved the same caption as both label and note.
    label = String(label || '').replace(/^Нажать («[^»]+») — \1$/, 'Нажать $1');
    /* Старая серверная подпись «Тап по элементу: pkg:id/iv_likes — «iv_likes»»
       → «Нажать «iv_likes»»: человеку не нужен ни пакет, ни слово «элемент». */
    const tap = /^Тап по элементу(?::\s*(?:[\w.]+:id\/)?([^\s—]+))?(?:\s+—\s+«?([^»]+)»?)?$/.exec(String(label || ''));
    /* «iv_likes», «btn_login» — имена из кода приложения: приставка вида и
       подчёркивания человеку ни к чему, как и в подписи шага в конструкторе. */
    const clean = x => String(x).replace(/^(?:iv|tv|btn|ib|et|ll|rl|fl|cl|rv|vp|img|txt)_/, '').replace(/_/g, ' ');
    if (tap) return tap[2] || tap[1] ? t('job.nazhat_x', {x: clean(tap[2] || tap[1])}) : t('job.nazhat');
    label = String(label || '').replace(/«((?:iv|tv|btn|ib|et|ll|rl|fl|cl|rv|vp|img|txt)_[\w]+)»/g, (m, x) => `«${clean(x)}»`);
    return String(label || '').replace(/\b[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+\b/gi,
        m => (window.REC_APPS && REC_APPS[m]) ? recApp(m) : m);
}

const JSTEP_WORDS = {ok: 'ок', retried: 'с повтором', blind: 'вслепую', skipped: 'пропущен', failed: 'упал'};

/* Шаги списком с временем; у упавшего — снимок экрана и красная точка, куда
   нажимали. Снимок один на запуск (см. _mark_failed_step), поэтому диск не
   забивается. Раскрыт сразу, только если запуск упал. */
function jobStepListHtml(job) {
    const timeline = job.timeline || [];
    if (!timeline.length || job.status === 'running' || job.status === 'queued') return '';
    const rows = timeline.map(st => {
        const img = name => `/api/jobs/${esc(job.id)}/artifacts/${encodeURIComponent(name)}`;
        const expected = st.expected ? `<figure class="jshot exp"><figcaption>${esc(t('job.shot_expected'))}</figcaption>
            <div class="jimg"><img src="${img(st.expected)}" alt="" loading="lazy"></div></figure>` : '';
        const failedStep = st.status === 'failed';
        const failed = st.shot && failedStep ? `<figure class="jshot fail"><figcaption>${esc(t('job.shot_fail'))}</figcaption>
            <div class="jimg"><img src="${img(st.shot)}" alt="" loading="lazy">
            ${st.tap ? `<i class="jtap" style="left:${st.tap[0] * 100}%;top:${st.tap[1] * 100}%"></i>` : ''}</div>
            ${st.tap ? `<span class="jlegend"><i></i>${esc(t('job.kuda_nazhali'))}</span>` : ''}</figure>` : '';
        const shot = expected + failed;
        /* Снимок после обычного шага — миниатюрой справа, по щелчку крупно. */
        const thumb = st.shot && !failedStep ? `<a class="jthumb" href="${img(st.shot)}" target="_blank"
            title="${esc(t('job.shot_after'))}"><img src="${img(st.shot)}" alt="" loading="lazy"></a>` : '';
        return `<li class="jstep ${esc(st.status)}"><div class="jhead"><span class="jn">${st.i + 1}</span>
            <span class="jl">${esc(jobLabelWords(st.label))}</span>
            <small>${esc(JSTEP_WORDS[st.status] || st.status)}</small><span class="jtime">${st.secs != null ? st.secs + ' с' : '—'}${st.n > 1 ? ' · ×' + st.n : ''}</span>${thumb}</div>${shot ? `<div class="jshots">${shot}</div>` : ''}</li>`;
    }).join('');
    return `<details class="jlist"${job.status === 'failed' ? ' open' : ''}>
        <summary>${esc(t('job.shagi_spiskom'))}</summary><ol>${rows}</ol></details>`;
}

window.jobStepsHtml = jobStepsHtml;
window.jobProgressHtml = jobProgressHtml;


/* ------------------------------------------------- новые виды шагов */

/* «Пауза»: от и до. Пустое «до» — ровно столько секунд, как раньше. */
function recSleepEditor(step) {
    const a = step.args;
    return `<div class="rec-sleep-fields">
        <label>${esc(t('rec.sleep_ot'))}, ${esc(t('rec.sleep_sek'))}
            <input type="number" min="0" step="any" value="${esc(a.seconds ?? '')}" oninput="recEditValue(${step.id}, this.value)">
        </label>
        <label>${esc(t('rec.sleep_max'))}, ${esc(t('rec.sleep_sek'))}
            <input type="number" min="0" step="any" value="${esc(a.seconds_max ?? '')}" oninput="recSleepMax(${step.id}, this.value)">
        </label>
        <button class="sm" onclick="recParam(${step.id})">${esc(t('rec.sleep_param'))}</button>
      </div>
      <p class="blk-ed-hint">${esc(t('rec.sleep_do_hint'))}</p>`;
}

function recSleepMax(id, value) {
    const step = recFind(id);
    if (!step || step.kind !== 'sleep') return;
    const n = Number(value);
    if (value === '' || !(n > 0)) delete step.args.seconds_max;
    else step.args.seconds_max = n;
    recSave();
}

/* «Ждать, пока появится / исчезнет»: цель выбирают на экране тем же
   «Указать на экране», что и в «Если на экране». */
function recWaitNew(kind) {
    const step = recPush({kind, args: {timeout: 10, on_fail: 'fail'}});
    step.any = [];
    REC.open = step.id;
    closeModal();
    recRender();
    recSave();
    if (S.active) recBlockPickToggle(step.id);
}

function recNewSet(id, field, value) {
    const step = recFind(id);
    if (!step) return;
    if (field === 'timeout') step.args.timeout = Math.max(1, Number(value) || 10);
    else if (field === 'on_fail') step.args.on_fail = ['skip', 'ask'].includes(value) ? value : 'fail';
    else if (field === 'proxy') step.args = value === 'off' ? {off: true} : {account: value};
    recRender();
    recSave();
}

function recNewKindEditor(step) {
    const a = step.args || {};
    if (step.kind === 'wait' || step.kind === 'wait_gone') {
        const onFail = [['fail', t('rec.wait_fail_stop')], ['skip', t('rec.wait_fail_skip')], ['ask', t('rec.wait_fail_ask')]]
            .map(([v, label]) => `<option value="${v}" ${(a.on_fail || 'fail') === v ? 'selected' : ''}>${esc(label)}</option>`).join('');
        return `<div class="blk-ed">${blockFeatsEditor(step, null)}
          <div class="blk-ed-row">
            <span class="blk-ed-k">${esc(t('rec.wait_timeout'))}</span>
            <input type="number" class="blk-ed-n" min="1" step="1" value="${recNum(a.timeout ?? 10)}"
                   aria-label="${esc(t('rec.wait_timeout'))}" onchange="recNewSet(${step.id}, 'timeout', this.value)">
          </div>
          <div class="blk-ed-row">
            <span class="blk-ed-k">${esc(t('rec.wait_onfail'))}</span>
            <select aria-label="${esc(t('rec.wait_onfail'))}" onchange="recNewSet(${step.id}, 'on_fail', this.value)">${onFail}</select>
          </div></div>`;
    }
    if (step.kind === 'proxy') {
        const cur = a.off ? 'off' : (a.account || '');
        const opts = Object.entries(PLATFORM_NAMES).map(([k, name]) =>
            `<option value="${k}" ${cur === k ? 'selected' : ''}>${esc(name)}</option>`).join('')
            + `<option value="off" ${cur === 'off' ? 'selected' : ''}>${esc(t('rec.proxy_snyat'))}</option>`;
        return `<div class="blk-ed"><div class="blk-ed-row">
            <span class="blk-ed-k">${esc(t('rec.proxy_net'))}</span>
            <select aria-label="${esc(t('rec.proxy_net'))}" onchange="recNewSet(${step.id}, 'proxy', this.value)">${opts}</select>
          </div></div>`;
    }
    return '';
}
