'use strict';

/* Починка шага: человек видит экран, на котором click не нашёл цель, тычет в
   нужный элемент — и шаг сценария переписывается.

   Точка входа одна: repairOpen({mode, scenarioKey, stepIndex, dumpUrl, jobId, title}).
     mode 'fail' — экран замороженный (/api/deviations/<id>/dump), правка идёт
                   только в рецепт;
     mode 'hold' — экран живой (/api/devices/<serial>/inspect), правка идёт в
                   рецепт И задача, ждущая на шаге, повторяет его с новой целью.
   Живая сессия рекордера не нужна: файл живёт отдельно от конструктора, а
   шаг строится теми же recBuildClickStep / recCropData, что при записи.

   Чистая логика (repairPlan, repairApply, repairPatchFromStep, repairStale,
   repairParseSel, repairBuildStep) ни к DOM, ни к сети не привязана — её
   гоняет tests/test_repair_js.py. */

/* ------------------------------------------------------------------ чистая логика */

/* Во что рендерится click: ctx.click_target(...) только при texts/crop/point,
   иначе ctx.click/click_any по исходному селектору (farm/recorder/codegen.py,
   _call). Условие зеркалит его; tests/test_repair_js.py сверяет с настоящим
   render_mapped. Патч цели на лету потребляет только click_target. */
function repairRendersClickTarget(step) {
    return !!(step && ((step.texts && step.texts.length) || step.crop
        || (step.point && step.point.length)));
}

const REPAIR_NOT_TARGET = 'Запуск ждёт на шаге, где нажатие записано по описанию элемента: '
    + 'исправьте сценарий вручную или повторите шаг.';

/* Можно ли чинить шаг кликом и что в нём было. Чинятся только click. В режиме
   'hold' ещё и только тот, что рендерится в click_target: иначе задача
   повторит шаг со старым селектором, а не с новой целью. В 'fail' шаг
   заменяется целиком (у нового есть texts/point/crop), так что можно любой.
   full: true — reason уже законченная фраза, без префикса. */
function repairPlan(recipe, stepIndex, mode) {
    const steps = (recipe && recipe.steps) || [];
    if (!Number.isInteger(stepIndex) || stepIndex < 0) {
        return {ok: false, reason: 'ферма не знает, какой шаг сценария упал'};
    }
    if (stepIndex >= steps.length) {
        return {ok: false, reason: `в сценарии нет шага ${stepIndex + 1}: его могли удалить`};
    }
    const step = steps[stepIndex];
    if (!step || step.kind !== 'click' || !step.selector) {
        return {ok: false, kind: step && step.kind,
            reason: `шаг ${stepIndex + 1} — «${(step && step.kind) || '?'}», а чинятся только клики`};
    }
    if (mode === 'hold' && !repairRendersClickTarget(step)) {
        return {ok: false, kind: 'click', full: true, reason: REPAIR_NOT_TARGET};
    }
    return {ok: true, kind: 'click', old: {
        label: step.note || '',
        selector: step.selector.args || '',
        texts: (step.texts || []).slice(),
    }};
}

/* Селекторы как множество нормализованных словарей (порядок ключей и
   цепочки не важен). Не разобравшийся селектор сравнивается строкой. */
function repairSelKey(d) {
    return JSON.stringify(Object.keys(d).sort().map(k => [k, d[k]]));
}

function repairSelKeys(step) {
    return [step.selector.args].concat(step.selector.fallbacks || []).map(a => {
        const d = repairParseSel(a);
        return d ? repairSelKey(d) : 'raw:' + a;
    }).sort();
}

/* Совпадает ли шаг в рецепте с тем, что записано об отклонении. true — шаг
   сменился и молча заменять его нельзя. expected: {kind, selector?, texts?,
   sel?, selCount?}; отсутствующие поля не сравниваются. */
function repairStale(recipe, stepIndex, expected) {
    const step = ((recipe && recipe.steps) || [])[stepIndex];
    if (!step) return true;
    if (!expected) return false;
    if (expected.kind && step.kind !== expected.kind) return true;
    if (expected.selector !== undefined && expected.selector !== null) {
        if (!step.selector || step.selector.args !== expected.selector) return true;
    }
    if (Array.isArray(expected.texts)) {
        const now = step.texts || [];
        if (now.length !== expected.texts.length
            || now.some((t, i) => t !== expected.texts[i])) return true;
    }
    if (Array.isArray(expected.sel) && step.selector) {
        const now = repairSelKeys(step);
        if (now.length !== expected.sel.length
            || now.some((k, i) => k !== expected.sel[i])) return true;
    }
    if (typeof expected.selCount === 'number' && step.selector) {
        if (1 + (step.selector.fallbacks || []).length !== expected.selCount) return true;
    }
    return false;
}

/* Что ожидаем увидеть в рецепте. С miss отклонения (JSON цели) сравниваем
   тексты и сами селекторы — ловится и сдвиг индекса на другой клик. Без miss
   (слабее) сверяемся с рецептом на момент открытия: ловится только правка,
   случившаяся, пока человек смотрел на скрин, но не сдвиг до открытия. */
function repairExpected(recipe, stepIndex, miss) {
    let parsed = null;
    if (miss) {
        try { parsed = typeof miss === 'string' ? JSON.parse(miss) : miss; } catch (e) { parsed = null; }
    }
    if (parsed && typeof parsed === 'object' && Array.isArray(parsed.text)) {
        const out = {kind: 'click', texts: parsed.text.map(String)};
        const sel = Array.isArray(parsed.sel) ? parsed.sel : [];
        if (sel.length && sel.every(d => d && typeof d === 'object' && !Array.isArray(d))) {
            out.sel = sel.map(repairSelKey).sort();
        } else if (sel.length) {
            out.selCount = sel.length;
        }
        return out;
    }
    const step = ((recipe && recipe.steps) || [])[stepIndex];
    if (!step) return null;
    return {kind: step.kind, selector: step.selector ? step.selector.args : null,
        texts: (step.texts || []).slice()};
}

/* Аргументы селектора рецепта (`resourceId="x", instance=1`) в словарь для
   sel=[{...}] у click_target. Грамматику пишет farm/ui/selectors.py: только
   ключ="строка" и ключ=целое. Не разобралось целиком — null: лучше не слать
   селектор, чем слать неверный. */
function repairParseSel(args) {
    if (typeof args !== 'string' || !args.trim()) return null;
    const re = /\s*(\w+)\s*=\s*("(?:[^"\\]|\\.)*"|-?\d+)\s*(,|$)/y;
    const out = {};
    let pos = 0;
    while (pos < args.length) {
        re.lastIndex = pos;
        const m = re.exec(args);
        if (!m) return null;
        const raw = m[2];
        out[m[1]] = raw[0] === '"' ? raw.slice(1, -1).replace(/\\(.)/g, '$1') : Number(raw);
        pos = re.lastIndex;
        if (m[3] === '' && pos < args.length) return null;
    }
    return Object.keys(out).length ? out : null;
}

/* Патч цели для POST /api/jobs/<id>/decide: то, что принимает
   farm.context.normalize_target. img: null исключает старый кроп из
   замороженного запуска: новая картинка сохранена для следующего запуска,
   а этот повтор ищет исправленную цель по sel/text/at. text: [] нужен, когда у
   нового шага текстов нет: click_target заменяет только присланные ключи, и
   без него остались бы тексты старого шага. */
function repairPatchFromStep(step) {
    const patch = {};
    const chain = [];
    if (step && step.selector) {
        [step.selector.args].concat(step.selector.fallbacks || []).forEach(args => {
            const one = repairParseSel(args);
            if (one) chain.push(one);
        });
    }
    if (chain.length) patch.sel = chain;
    const texts = ((step && step.texts) || []).filter(t => typeof t === 'string' && t);
    const at = step && step.point;
    if (Array.isArray(at) && at.length === 2 && at.every(
        c => typeof c === 'number' && isFinite(c) && c >= 0 && c <= 1)) {
        patch.at = [at[0], at[1]];
    }
    /* text: [] — только при другой непустой части: целиком пустую цель сервер
       отвергает (400 «пустая цель»), а патч без ключей вообще не шлётся */
    if (texts.length) patch.text = texts;
    else if (Object.keys(patch).length) patch.text = [];
    /* Место поиска: у шага оно есть (или снято — null) — шлём оба ключа, чтобы
       ждущий запуск не остался со старым ориентиром. */
    if (patch.sel && step && ('within' in step || 'near' in step)) {
        patch.within = step.within ? repairParseSel(step.within) : null;
        patch.near = step.near ? repairParseSel(step.near) : null;
        patch.at_rel = (step.within || step.near) && step.point_rel ? step.point_rel.slice() : null;
    }
    if (Object.keys(patch).length) patch.img = null;
    return patch;
}

/* Тело decide: пустой патч уходит без target (бэкенд принимает повтор без цели). */
function repairDecideBody(step) {
    const target = repairPatchFromStep(step);
    return Object.keys(target).length ? {decision: 'retry', target} : {decision: 'retry'};
}

/* Имя файла кропа для шага: как у рекордера, если оно не занято чужим шагом. */
function repairCropName(recipe, stepIndex) {
    const busy = (recipe.steps || []).map((s, i) => i === stepIndex ? null : s && s.crop);
    const base = String(stepIndex + 1).padStart(2, '0') + '_click.png';
    return busy.indexOf(base) < 0 ? base : 'repair_' + base;
}

/* Шаг для рецепта из шага, собранного recBuildClickStep. Точно так же, как это
   делает recPayload: кроме селектора/подписи/текстов/точки/кропа ничего не
   меняется. От старого шага переносятся param и pos — они про место шага в
   сценарии (параметр, позиция на «Схеме»), а не про цель клика. */
function repairBuildStep(built, oldStep, cropName) {
    const out = {
        kind: 'click',
        args: {},
        selector: Object.assign({}, built.selector, {fallbacks: recFallbacks(built)}),
        param: (oldStep && oldStep.param) || null,
        note: built.note || '',
    };
    if (oldStep?.uid) out.uid = oldStep.uid;
    // A replacement changes the target, not its stage or failure policy.
    if (oldStep?.stage) out.stage = {...oldStep.stage};
    if (oldStep?.optional) out.optional = true;
    if (oldStep?.retries) out.retries = oldStep.retries;
    if (built.texts && built.texts.length) out.texts = built.texts.slice();
    if (built.point) out.point = built.point.slice();
    if (cropName) out.crop = cropName;
    if (oldStep && oldStep.pos) out.pos = oldStep.pos;
    /* «Внутри»/«рядом с» подбираются заново по живому экрану в
       recBuildClickStep. Старое место не переносится: новая цель другая, и
       чаще всего шаг упал как раз потому, что пропал ориентир. Снятое место —
       null: по нему патч снимает его и у ждущего запуска. */
    if (built.within) out.within = built.within;
    else if (built.near) out.near = built.near;
    else if (oldStep && (oldStep.within || oldStep.near)) {
        out.within = null;
        out.near = null;
    }
    if ((built.within || built.near) && built.point_rel) out.point_rel = built.point_rel.slice();
    /* «Листать, пока не найдётся» — про поведение шага, а не про цель: остаётся. */
    if (oldStep && oldStep.scroll) out.scroll = Object.assign({}, oldStep.scroll);
    return out;
}

/* Новый рецепт с заменённым шагом; вход не трогается. cropData — base64 нового
   кропа или пусто. Кроп старого шага выкидывается из assets, если новый шаг
   на него не ссылается: /save с overwrite стирает папку ассетов и пишет заново
   только присланное, так что осиротевший файл всё равно пропал бы. */
function repairApply(recipe, stepIndex, newStep, cropData) {
    const next = JSON.parse(JSON.stringify(recipe));
    const old = next.steps[stepIndex];
    newStep = Object.assign({}, newStep);
    next.steps[stepIndex] = newStep;
    const assets = next.assets || {};
    if (old?.crop && !next.steps.some(s => s?.crop === old.crop)) delete assets[old.crop];
    if (newStep.crop && cropData) assets[newStep.crop] = cropData;
    if (newStep.crop && !assets[newStep.crop]) delete newStep.crop;
    next.assets = assets;
    return next;
}

/* Тело POST /api/recorder/save — те же ключи, что у recPayload + key/overwrite. */
function repairSaveBody(recipe, key, fallbackWidth) {
    const body = {
        key: key,
        overwrite: true,
        meta: recipe.meta || {},
        params: recipe.params || {},
        steps: recipe.steps,
    };
    if (recipe.assets && Object.keys(recipe.assets).length) {
        body.assets = recipe.assets;
        body.screen_width = recipe.screen_width || fallbackWidth || null;
    }
    if (recipe.revision) body.expected_revision = recipe.revision;
    if (recipe.situations) body.situations = recipe.situations;
    return body;
}

function repairRecipeUrl(o) {
    return "/api/recorder/recipe/" + encodeURIComponent(o.scenarioKey)
        + (o.jobId ? "?job_id=" + encodeURIComponent(o.jobId) : "");
}

/* ------------------------------------------------------------------ DOM */

const RP = {};   // состояние открытого сеанса починки

function repairNodes(dump) {
    /* Те же узлы, что рекордер рисует рамками; в порядке чтения — по нему
       ходит клавиатура. */
    const all = (dump && dump.nodes) || [];
    /* Как мышь (repairPointer): берём узел-цель, а не сам узел, и без дублей —
       иначе кнопка и её вложенная подпись дают два разных шага. */
    const seen = new Set();
    const modal = all.some(n => n.modalRoot != null);
    return all
        .filter(n => n.clickable || n.text || n.resourceId || n.description)
        .map(n => (n.target !== undefined && all[n.target]) || n)
        .filter(n => !modal || n.modalRoot != null || n.keyboard ||
            (n.package === 'com.android.systemui' && n.clickable))
        .filter(n => !seen.has(n) && seen.add(n))
        .sort((a, b) => (a.bounds[1] - b.bounds[1]) || (a.bounds[0] - b.bounds[0]));
}

function repairUsable(target) {
    const sel = target && (target.selectors || [])[0];
    return !!sel && sel.call === 'click' && !sel.oversized;
}

/* Сеанс: RP.state 'idle' (ещё не показан) → 'live' (модалка наша) → 'closed'.
   Закрытие ловим обёрткой над глобальным closeModal (его зовут Escape в
   core.js, клик мимо в index.html и кнопки; все берут глобал по имени), плюс
   проверкой класса on на случай, когда закрыли мимо closeModal. Закрытый
   сеанс больше ничего не рисует: модалка может уже принадлежать другому. */
let repairCloseHooked = false;

function repairHookClose() {
    if (repairCloseHooked) return;
    repairCloseHooked = true;
    const orig = window.closeModal;
    window.closeModal = function () {
        if (RP.state === 'live') RP.state = 'closed';
        RP.token = (RP.token || 0) + 1;   // грузящееся и летящее больше не наше
        return orig.apply(this, arguments);
    };
}

function repairSession() {
    if (RP.state === 'live' && (!$('modal').classList.contains('on') || RP.owner?.isConnected === false)) {
        RP.state = 'closed';
        RP.token = (RP.token || 0) + 1;
    }
    return RP.state;
}

/* false — сеанс закрыт, ничего не нарисовано. openModal() только при первом
   показе: он запоминает activeElement как место возврата фокуса, и повторный
   вызов изнутри модалки подменил бы opener скрытой кнопкой «Закрыть». Так
   modalReturn остаётся элементом, открывшим починку (если список после
   перерисовки его отсоединил — перенацеливает deviations.js, не мы). */
function repairShell(html, acts, focusId) {
    repairHookClose();
    const st = repairSession();
    if (st === 'closed') return false;
    /* Заголовок короткий: сырой текст отклонения бывает длинным, он есть в списке. */
    const n = RP.opts.stepIndex;
    $('mTitle').textContent = Number.isInteger(n) && n >= 0 ? 'Починка шага ' + (n + 1) : 'Починка шага';
    $('mBody').innerHTML = html;
    RP.owner = $('mBody').firstElementChild;
    $('mBody').scrollTop = 0;
    $('mActs').innerHTML = acts;
    modalSheet('wide', 'repair-sheet');
    if (st !== 'live') {
        openModal();
        RP.state = 'live';
    }
    /* Перерисовка выбросила сфокусированный элемент — фокус упал бы на <body>,
       а ловушка Tab в core.js реагирует только на первый/последний элемент
       модалки: Tab со <body> ушёл бы на страницу под ней. */
    repairFocus(focusId);
    return true;
}

function repairFocus(id) {
    const el = id && $(id);
    if (el && typeof el.focus === 'function') el.focus();
}

function repairAlternatives(opts) {
    const items = (typeof demonstratedRepairEntry === 'function' ? demonstratedRepairEntry(opts) : '')
        + (typeof situationEntry === 'function' ? situationEntry(opts) : '');
    return items ? `<div class="rp-options"><span>${esc(t('repair.other'))}</span>${items}</div>` : '';
}

function repairMessage(text, retry) {
    if (!repairShell(
        `<div class="rp-msg" role="alert"><svg class="ic" aria-hidden="true"><use href="#i-alert"/></svg>`
        + `<p>${esc(text)}</p></div>` + repairAlternatives(RP.opts),
        '<span class="sp"></span>'
        + (retry ? '<button class="sm primary" id="rpRetry">Повторить</button>' : '')
        + (RP.opts.scenarioKey ? `<button id="rpEdit">${esc(t('repair.open_editor'))}</button>` : '')
        + '<button class="sm" id="rpClose">Закрыть</button>',
        retry ? 'rpRetry' : 'rpClose')) return;
    $('rpClose').onclick = closeModal;
    if (retry) $('rpRetry').onclick = retry;
    if ($('rpEdit')) $('rpEdit').onclick = () => {
        const key = RP.opts.scenarioKey;
        closeModal();
        editScenario(key);
    };
}

function repairSkeleton() {
    if (!repairShell(
        '<div class="rp-skel" aria-busy="true" aria-label="Загрузка экрана">'
        + '<div class="rp-skel-line"></div><div class="rp-skel-shot"></div></div>',
        '<span class="sp"></span><button class="sm" id="rpCancel">Отмена</button>', 'rpCancel')) return;
    $('rpCancel').onclick = closeModal;
}

async function repairOpen(opts) {
    try {
        RP.opts = opts || {};
        if (repairSession() !== 'live') RP.state = 'idle';
        const o = RP.opts;
        if (o.mode !== 'fail' && o.mode !== 'hold') {
            repairMessage('Этот шаг нельзя починить кликом: неизвестный режим починки.');
            return;
        }
        if (!o.scenarioKey || !o.dumpUrl || (o.mode === 'hold' && !o.jobId)) {
            repairMessage('Этот шаг нельзя починить кликом: не хватает данных о сценарии или экране.');
            return;
        }
        if (!Number.isInteger(o.stepIndex) || o.stepIndex < 0) {
            repairMessage('Этот шаг нельзя починить кликом: ферма не знает, '
                + 'какой шаг сценария упал.');
            return;
        }
        await repairLoad();
    } catch (e) {
        repairMessage('Не удалось открыть починку: ' + ((e && e.message) || e), null);
    }
}

async function repairLoad() {
    const o = RP.opts;
    const token = RP.token = (RP.token || 0) + 1;
    repairSkeleton();
    let recipe, dump;
    try {
        [recipe, dump] = await Promise.all([
            repairRequest(repairRecipeUrl(o)),
            repairRequest(o.dumpUrl),
        ]);
    } catch (e) {
        if (token !== RP.token) return;
        /* 404: повтор загрузки не поможет. Предлагаем перейти к сценарию,
           где шаг можно исправить без сохранённого снимка. */
        repairMessage(e.status === 404 ? t('repair.missing_snapshot') : t('repair.load_failed', {reason: e.message}),
            [400,403,404,409,422].includes(e.status) ? null : repairLoad);
        return;
    }
    if (token !== RP.token) return;   // закрыли или открыли заново, пока грузилось
    const plan = repairPlan(recipe, o.stepIndex, o.mode);
    if (!plan.ok) {
        repairMessage(plan.full ? plan.reason
            : 'Этот шаг нельзя починить кликом: ' + plan.reason + '.');
        return;
    }
    if (!dump || !dump.screenshot || !Array.isArray(dump.nodes)) {
        repairMessage('Снимок экрана не пришёл — нажмите «Повторить».', repairLoad);
        return;
    }
    Object.assign(RP, {recipe: recipe, dump: dump, plan: plan, built: null, hover: -1,
        busy:false, picked:null, confirmed:false, once:o.mode === 'hold' && Number.isFinite(o.heldAt) && !o.rolloutGroup,
        expected: repairExpected(recipe, o.stepIndex, o.miss),
        list: repairNodes(dump)});
    if (!RP.list.some(repairUsable)) {
        repairMessage(t('repair.no_targets'), repairLoad);
        return;
    }
    repairPicker();
}

// Search only targets that the recorder can address. A result is a preview,
// never a request to the device or a new guessed selector.
function repairCandidates(list,query,nodes = []) {
    const norm = s => String(s || '').trim().toLowerCase().replace(/ё/g,'е');
    const q = norm(query);
    if (!q) return [];
    const words = q.split(/\s+/);
    // Android often puts the label on a child of the clickable control.
    const labels = new Map();
    for (const child of nodes) {
        const parent = nodes[child.target];
        if (!parent || parent === child) continue;
        if (!labels.has(parent)) labels.set(parent,[]);
        labels.get(parent).push(child.text, child.description);
    }
    const matches = [];
    list.forEach((node,i)=>{
        if (!repairUsable(node)) return;
        const fields = [node.text,node.description,...(labels.get(node)||[]),node.resourceId].filter(Boolean);
        const values = fields.map(norm);
        if (!words.every(w=>values.some(v=>v.includes(w)))) return;
        const label = fields.find(v=>norm(v)===q) || fields.find(v=>norm(v).includes(words[0]));
        matches.push({i,label,exact:values.includes(q)});
    });
    return matches.sort((a,b)=>Number(b.exact)-Number(a.exact));
}
// Empty search shows the available controls, never an empty list that looks like a dead end.
function repairRows(list, nodes, query, proposal) {
    if (query.trim()) return repairCandidates(list,query,nodes);
    const rows = [];
    const nested = new Map();
    for (const n of nodes) {
        const owner = nodes[n.target];
        if (owner && owner !== n && !nested.has(owner) && (n.text || n.description))
            nested.set(owner, n.text || n.description);
    }
    list.forEach((node,i) => {
        if (!repairUsable(node)) return;
        const label = node.text || node.description || nested.get(node)
            || (node.resourceId || '').split('/').pop() || recNodeLabel(node);
        rows.push({i,label, suggested:node === proposal, clickable:node.clickable});
    });
    return rows.sort((a,b) => Number(b.suggested)-Number(a.suggested)
        || Number(!!b.clickable)-Number(!!a.clickable));
}

function repairClear() {
    RP.built = RP.picked = null;
    // A previous decision to persist must not follow a different selection.
    RP.once = RP.opts.mode === 'hold' && Number.isFinite(RP.opts.heldAt) && !RP.opts.rolloutGroup;
    RP.confirmed = false;
    document.querySelectorAll('#rpLayer .rp-box.chosen').forEach(el => el.classList.remove('chosen'));
    repairRefresh();
    repairStatus('');
}

function repairFind(query) {
    if (RP.busy) return;
    if (RP.built) repairClear();
    repairHover(-1);
    repairRenderMatches(query);
}

const REPAIR_PAGE_SIZE = 8;
function repairRenderMatches(query, limit = REPAIR_PAGE_SIZE) {
    const box = $('rpMatches');
    const rows = repairRows(RP.list,RP.dump.nodes,query,RP.proposal);
    const result = rows.slice(0,limit).map(({i,label,suggested})=>{
        const node = RP.list[i];
        const [left,top,right,bottom] = node.bounds;
        const position = Math.round((top+bottom)*50);
        return `<button type="button" class="rp-result" data-index="${i}"
            onmouseenter="repairHover(${i})" onmouseleave="repairHover(-1)"
            onfocus="repairHover(${i})" onblur="repairHover(-1)" onclick="repairSelect(${i})">
          <span class="rp-marker" aria-hidden="true"><i style="left:${(left+right)*50}%;top:${position}%"></i></span>
          <span>${esc(label)}</span><small>${esc(suggested ? t('repair.suggested') : t('repair.location',{n:position}))}</small>
          <svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></button>`;
    }).join('');
    const more = rows.length > limit ? `<button type="button" class="sm ghost" onclick="repairRenderMatches($('rpSearch').value, ${limit+REPAIR_PAGE_SIZE})">
        ${esc(t('repair.more',{n:Math.min(REPAIR_PAGE_SIZE,rows.length-limit)}))}</button>` : '';
    box.innerHTML = result ? result + more : `<p class="rp-none">${esc(t('repair.absent'))}</p>`;
    $('rpCount').textContent = t('repair.matches',{count:rows.length,n:Math.min(rows.length,limit)});
    if (limit > REPAIR_PAGE_SIZE) box.querySelectorAll('button')[limit-REPAIR_PAGE_SIZE]?.focus();
    else box.scrollTop = 0;
}

function repairListKey(event) {
    if (event.isComposing || RP.busy || event.altKey || event.ctrlKey || event.metaKey) return;
    const rows = Array.from($('rpMatches').querySelectorAll('.rp-result'));
    const i = rows.indexOf(event.target);
    if (event.key === 'Enter' && event.target === $('rpSearch') && rows.length === 1) {
        event.preventDefault();
        rows[0].click();
        return;
    }
    if (!rows.length || !['ArrowUp','ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    if (event.key === 'ArrowUp' && i === 0) return $('rpSearch').focus();
    rows[i < 0 ? (event.key === 'ArrowUp' ? rows.length-1 : 0)
        : Math.min(i+(event.key === 'ArrowUp' ? -1 : 1),rows.length-1)].focus();
}

function repairSelect(i) {
    if (RP.busy || !repairUsable(RP.list[i])) return;
    repairPick(RP.list[i],null);
    repairFocus('rpDiff');
}

function repairPicker() {
    const o = RP.opts, hold = o.mode === 'hold';
    const old = RP.plan.old;
    RP.proposal = repairProposal(old,RP.list,RP.dump.nodes);
    const boxes = RP.list.map((node, i) => {
        if (!repairUsable(node)) return '';
        const [x1, y1, x2, y2] = node.bounds;
        return `<div class="rp-box" data-i="${i}" style="left:${x1 * 100}%;top:${y1 * 100}%;`
            + `width:${(x2 - x1) * 100}%;height:${(y2 - y1) * 100}%"></div>`;
    }).join('');
    const target = old.texts?.[0] || old.label || old.selector;
    const previous = RP.recipe.steps[o.stepIndex-1];
    const previousName = previous?.note || previous?.texts?.[0];
    const found = target && repairCandidates(RP.list,target,RP.dump.nodes).some(row=>row.exact);
    const hint = !found && !RP.proposal ? t('repair.missing') : t('repair.choose');
    if (!repairShell(`
        <div class="rp-workspace"><div class="rp-preview">
          <div class="rp-stage" id="rpStage" tabindex="0" role="application"
             aria-label="${esc(t('repair.keyboard'))}">
            <img class="rp-shot" id="rpShot" alt="" draggable="false" src="${esc(RP.dump.screenshot)}">
            <div class="rp-layer" id="rpLayer">${boxes}</div>
          </div>
          <p class="rp-hover" id="rpHover" aria-live="polite"></p>
          ${hold ? `<button class="sm ghost" id="rpReload"><svg class="ic" aria-hidden="true"><use href="#i-refresh"/></svg>${esc(t('repair.reload'))}</button>` : ''}
        </div><div class="rp-selection">
          <div class="rp-original"><small>${esc(t('repair.original'))}</small><strong>${esc(target)}</strong>
          ${previousName ? `<span>${esc(t('repair.previous',{name:previousName}))}</span>` : ''}</div>
          <div id="rpChoose">
            <p class="rp-hint">${esc(hint)} ${esc(hold ? t('repair.pick_hold') : t('repair.pick_fail'))}</p>
            <label class="rp-search-wrap"><svg class="ic" aria-hidden="true"><use href="#i-search"/></svg>
            <input type="search" id="rpSearch" autocomplete="off" placeholder="${esc(t('repair.find'))}" aria-label="${esc(t('repair.find'))}" oninput="repairFind(this.value)"></label>
            <div id="rpCount" role="status"></div><div id="rpMatches"></div>
            ${repairAlternatives(o)}
          </div>
          <div id="rpDiff" tabindex="-1" hidden></div>
          <p class="rp-status" id="rpStatus" role="status"></p>
        </div></div>`,
        `<span class="rp-foot-hint">${esc(t('repair.keyboard'))}<button type="button" class="sm ghost" onclick="coachHelp()">${esc(t('repair.help'))}</button></span><span class="sp"></span>
          <button class="sm ghost" id="rpCancel">${esc(t('repair.back'))}</button>
          <button class="primary" id="rpSave"></button>`, 'rpStage')) return;
    $('rpCancel').onclick = () => {
        if (RP.busy) return;
        repairClear();
        repairHover(-1);
        repairFocus('rpSearch');
    };
    $('rpSave').onclick = repairSubmit;
    if (hold) $('rpReload').onclick = () => { if (!RP.busy) repairLoad(); };
    $('rpChoose').addEventListener('keydown', repairListKey);
    const stage = $('rpStage');
    stage.addEventListener('click', ev => repairPointer(ev, true));
    stage.addEventListener('mousemove', ev => repairPointer(ev, false));
    stage.addEventListener('mouseleave', () => repairHover(-1));
    stage.addEventListener('keydown', repairKey);
    repairRefresh();
    repairRenderMatches('');
}

/* Точка события в долях экрана: снимок вписан в рамку, поэтому считаем по
   реальному прямоугольнику картинки, а не по размеру дампа. */
function repairPointer(ev, pick) {
    const rect = $('rpShot').getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const x = (ev.clientX - rect.left) / rect.width;
    const y = (ev.clientY - rect.top) / rect.height;
    if (x < 0 || x > 1 || y < 0 || y > 1) return;
    const hit = recHit(x, y, RP.dump);
    const node = hit ? RP.dump.nodes[hit.target] : null;
    repairHover(node ? RP.list.indexOf(node) : -1);
    if (pick) repairPick(node, [x, y]);
}

function repairHover(i) {
    if (RP.hover === i || RP.busy) return;
    RP.hover = i;
    document.querySelectorAll('#rpLayer .rp-box.hov').forEach(b => b.classList.remove('hov'));
    const box = i >= 0 && document.querySelector(`#rpLayer .rp-box[data-i="${i}"]`);
    if (box) box.classList.add('hov');
    const node = i >= 0 ? RP.list[i] : null;
    /* aria-live читает любое изменение текста: пишем, только если сменился. */
    const label = node ? recNodeLabel(node) : '';
    if ($('rpHover').textContent !== label) $('rpHover').textContent = label;
}

/* Клавиатура: Tab ставит фокус на экран, стрелки перебирают элементы в порядке
   чтения, Enter/пробел выбирают подсвеченный. Пикселя мышью здесь нет — только
   узлы дерева. */
function repairKey(ev) {
    const len = RP.list.length;
    if (!len) return;
    let i = RP.hover;
    if (ev.key === 'ArrowRight' || ev.key === 'ArrowDown') i = (i + 1) % len;
    else if (ev.key === 'ArrowLeft' || ev.key === 'ArrowUp') i = i < 0 ? len - 1 : (i - 1 + len) % len;
    else if (ev.key === 'Enter' || ev.key === ' ') {
        if (i >= 0) repairPick(RP.list[i], null);
        ev.preventDefault();
        return;
    } else return;
    ev.preventDefault();
    for (let tries = 0; tries < len && !repairUsable(RP.list[i]); tries++)
        i = (i + (['ArrowLeft','ArrowUp'].includes(ev.key) ? -1 : 1) + len) % len;
    repairHover(i);
}

function repairPick(node, point) {
    if (RP.busy) return;
    if (!repairUsable(node)) {
        if (RP.built) repairClear();
        repairStatus(node
            ? 'Здесь нет надёжного элемента — выберите другой.'
            : 'Здесь нет элемента — выберите другой.', 'warn');
        return;
    }
    if (RP.picked && RP.picked !== node) repairClear();
    RP.built = recBuildClickStep(node, RP.dump, null);
    RP.picked = node;
    document.querySelectorAll('#rpLayer .rp-box.chosen').forEach(el => el.classList.remove('chosen'));
    const mark = document.querySelector(`#rpLayer .rp-box[data-i="${RP.list.indexOf(node)}"]`);
    mark?.classList.add('chosen');
    RP.confirmed = false;
    repairRefresh();
    repairStatus(RP.built.warn ? 'Внимание: ' + RP.built.warn + '.' : '', 'warn');
}

function repairStatus(text, kind) {
    const el = $('rpStatus');
    if (!el) return;
    el.textContent = text || '';
    el.className = 'rp-status' + (kind ? ' ' + kind : '');
}

function repairZoom(bounds) {
    const canvas = $('rpZoom'), image = $('rpShot');
    if (!canvas?.getContext || !image?.naturalWidth || !bounds) return;
    const [l,t,r,b] = bounds;
    const w = image.naturalWidth, h = image.naturalHeight;
    const dw = (r-l)*w, dh = (b-t)*h;
    if (dw <= 0 || dh <= 0) return;
    const factor = Math.min(640/dw,176/dh, 3);
    canvas.width = Math.max(1,Math.round(dw*factor));
    canvas.height = Math.max(1,Math.round(dh*factor));
    canvas.getContext('2d').drawImage(image,l*w,t*h,dw,dh,0,0,canvas.width,canvas.height);
    canvas.hidden = false;
}

function repairButtonLabel() {
    return RP.opts.rolloutGroup ? t('repair.candidate')
        : RP.once ? t('repair.retry_once') : RP.confirmed ? t('repair.overwrite')
        : RP.opts.mode === 'hold' ? t('repair.save_retry') : t('repair.save');
}

function repairRefresh() {
    const old = RP.plan.old, b = RP.built, hold = RP.opts.mode === 'hold';
    const btn = $('rpSave'), diff = $('rpDiff');
    btn.hidden = $('rpCancel').hidden = diff.hidden = !b;
    $('rpChoose').hidden = !!b;
    if (hold) $('rpReload').hidden = !!b;
    disableWithReason(btn, !b || RP.busy, t('repair.choose'));
    btn.textContent = repairButtonLabel();
    diff.innerHTML = '';
    if (!b) return;
    const allowOnce = hold && Number.isFinite(RP.opts.heldAt) && !RP.opts.rolloutGroup;
    const matching = b.alts?.find(a=>a.args === b.selector.args);
    const unique = !b.warn && (b.scopeMatches === 1 || matching?.matches === 1);
    diff.innerHTML = `<div class="rp-new">
        <small>${esc(t('repair.new'))}</small><strong>${esc(b.note || b.texts?.[0] || b.selector.args)}</strong>
        <canvas id="rpZoom" hidden aria-hidden="true"></canvas>
        ${unique ? `<span>${esc(t('repair.unique'))}</span>` : ''}
      </div>
      ${allowOnce ? `<label class="rp-persist"><input type="checkbox" id="rpPersist" ${RP.once?'':'checked'}>
        <span>${esc(t('repair.persist'))}</span></label>` : ''}
      <p class="rp-hint" id="rpEffect"></p>
      <details class="rp-method"><summary>${esc(t('repair.target_details'))}</summary>
        <div><small>${esc(t('repair.original'))}</small><code>${esc(old.selector)}</code></div>
        <div><small>${esc(t('repair.new'))}</small><code>${esc(b.selector.args)}</code></div>
      </details>`;
    const effect = () => {
        $('rpEffect').textContent = RP.opts.rolloutGroup ? t('repair.rollout') : RP.once ? t('repair.effect_once')
            : hold ? t('repair.effect_hold') : t('repair.effect_fail');
        btn.textContent = repairButtonLabel();
    };
    if (allowOnce) $('rpPersist').onchange = ev => {
        if (RP.busy) return;
        RP.once = !ev.target.checked;
        effect();
    };
    effect();
    repairZoom(b.bounds);
    if (!$('rpShot').naturalWidth) $('rpShot').onload = () => {
        if (RP.built === b && repairSession() === 'live') repairZoom(b.bounds);
    };
}

function repairBusy(on, text) {
    RP.busy = on;
    document.querySelectorAll('.repair-sheet .rp-options button, #rpSearch, #rpPersist, #rpReload').forEach(el=>{ el.disabled = on; });
    const btn = $('rpSave');
    if (!btn) return;
    disableWithReason($('rpCancel'), on, 'запрос уже отправлен — отменить его нельзя');
    if (on) {
        repairFocus('rpStage');   // уходим с кнопки до её отключения
        btn.disabled = true;
        btn.innerHTML = `<span class="rp-spin" aria-hidden="true"></span>${esc(text || 'Сохраняю…')}`;
    } else {
        repairRefresh();
        repairFocus(btn.disabled ? 'rpStage' : 'rpSave');
    }
}

/* Кроп цели с замороженного/живого скрина: тем же recCropData, что при записи.
   Нет кропа — не ошибка: остальные слои поиска работают без картинки. */
function repairCrop(built) {
    return new Promise(resolve => {
        if (!built.shot || !built.bounds) return resolve('');
        const img = new Image();
        img.onload = () => {
            const [x1, y1, x2, y2] = built.bounds;
            const sw = Math.round((x2 - x1) * img.naturalWidth);
            const sh = Math.round((y2 - y1) * img.naturalHeight);
            if (sw < REC_CROP_MIN_PX || sh < REC_CROP_MIN_PX) return resolve('');
            resolve(recCropData(img, x1 * img.naturalWidth, y1 * img.naturalHeight, sw, sh, 1));
        };
        img.onerror = () => resolve('');
        img.src = built.shot;
    });
}

/* Запрос, у которого ошибка знает статус (core.js api() его не хранит):
   у POST 4xx — сервер точно ничего не записал, всё остальное (сеть, таймаут,
   5xx) — неизвестно; у GET 404 — данных больше нет. */
async function repairRequest(path, options) {
    const res = await (options ? fetch(path, options) : fetch(path));
    const type = (res.headers && res.headers.get('content-type')) || '';
    const body = type.includes('json') ? await res.json().catch(() => ({})) : await res.text();
    if (!res.ok) {
        const err = new Error((body && body.detail) || body || ('HTTP ' + res.status));
        err.status = res.status;
        throw err;
    }
    return body;
}

function repairPost(path, data) {
    return repairRequest(path, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(data === undefined ? {} : data)});
}

/* Отмену запроса в полёте не поддерживаем: пока идёт сохранение, «Отмена»
   выключена. Если диалог всё же закрыли (Escape, клик мимо), сохранение
   дойдёт до конца, чтобы не оставить полузаписанное, но повтор задачи в hold
   не шлём: человек закрыл диалог и результата не видел. Задача остаётся
   ждать, а тост говорит об этом. Закрывать модалку по завершении можно, только
   если сеанс всё ещё наш (alive): она могла достаться другому диалогу. */
async function repairSubmit() {
    if (RP.busy || !RP.built || repairSession() !== 'live') return;
    const o = RP.opts, hold = o.mode === 'hold';
    if (o.rolloutGroup) {
        const token = RP.token;
        repairBusy(true, 'Готовлю кандидата…');
        try {
            const data = await repairRolloutCandidate(o, RP.built);
            if (token !== RP.token || repairSession() !== 'live') return;
            closeModal();
            await repairRolloutOpen(data.id);
        } catch (e) {
            if (token === RP.token && repairSession() === 'live') { repairBusy(false); repairStatus(e.message, 'bad'); }
        }
        return;
    }
    /* Колбэк берём сейчас: RP.opts к концу сохранения может принадлежать уже
       другому диалогу. */
    const done = o.onDone;
    const token = RP.token;
    const alive = () => token === RP.token && repairSession() === 'live';
    const finish = () => {
        const live = alive();
        if (token === RP.token) RP.busy = false;
        if (live) closeModal();
    };
    if (hold && RP.once && Number.isFinite(o.heldAt)) {
        // Use the runner's episode-scoped patch, without rewriting the saved recipe.
        const replacement = repairBuildStep(RP.built, RP.recipe.steps[o.stepIndex], '');
        const body = repairDecideBody(replacement);
        if (!body.target) return repairStatus(t('repair.no_targets'), 'bad');
        repairBusy(true, t('repair.sending'));
        repairStatus('');
        try {
            await repairPost('/api/jobs/' + encodeURIComponent(o.jobId) + '/decide', {...body, held_at:o.heldAt});
        } catch (e) {
            if (e.status >= 400 && e.status < 500) {
                if (alive()) { repairBusy(false); repairStatus(e.message, 'bad'); }
            } else {
                finish();
                toast(t('repair.uncertain'), 'bad');
            }
            return;
        }
        finish();
        toast(t('repair.sent'), 'ok');
        if (done) done();
        return;
    }
    repairBusy(true, 'Сохраняю…');
    repairStatus('');
    let fresh, step, sent = false;
    try {
        /* Свежий рецепт: за время выбора его могли отредактировать. */
        fresh = await api(repairRecipeUrl(o));
        if (!alive()) return;   // закрыли, пока ничего не отправлено
        const plan = repairPlan(fresh, o.stepIndex, o.mode);
        if (!plan.ok) {
            throw Object.assign(new Error(plan.reason), {plan: true, full: !!plan.full});
        }
        if (repairStale(fresh, o.stepIndex, RP.expected)) {
            RP.confirmed = true;
            RP.plan = plan;
            RP.expected = repairExpected(fresh, o.stepIndex);
            repairBusy(false);
            repairStatus('Сценарий изменился: шаг ' + (o.stepIndex + 1)
                + ' уже другой. Если это он — «Всё равно заменить».', 'warn');
            return;
        }
        const width = fresh.screen_width || RP.dump.width || null;
        /* Кроп из другого масштаба испортил бы шаблоны соседних шагов: ширина
           записи одна на рецепт. */
        const sameScale = !fresh.screen_width || !RP.dump.width
            || fresh.screen_width === RP.dump.width;
        const crop = sameScale ? await repairCrop(RP.built) : '';
        if (!alive()) return;
        const name = crop ? repairCropName(fresh, o.stepIndex) : '';
        step = repairBuildStep(RP.built, fresh.steps[o.stepIndex], name);
        const next = repairApply(fresh, o.stepIndex, step, crop);
        sent = true;
        await repairPost('/api/recorder/save', repairSaveBody(next, o.scenarioKey, width));
    } catch (e) {
        const definite = !sent || (e.status >= 400 && e.status < 500);
        /* plan.full — причина уже целое предложение («Задача ждёт на шаге…»). */
        const head = e.plan
            ? (e.full ? e.message : 'Шаг больше нельзя починить: ' + e.message)
            : 'Не удалось сохранить шаг: ' + e.message;
        const msg = head.replace(/\.$/, '') + '. ' + (definite
            ? 'Файл не изменён.'
            : 'Неизвестно, записалось ли изменение — откройте сценарий и проверьте.');
        if (alive()) {
            repairBusy(false);
            repairStatus(msg, 'bad');
        } else if (sent) {
            toast(msg, 'bad');
        }
        return;
    }

    if (hold) {
        if (!alive()) {
            toast('шаг исправлен, но запуск его не повторил: окно закрыли раньше', 'bad');
            repairDone(done);
            return;
        }
        try {
            await repairPost('/api/jobs/' + encodeURIComponent(o.jobId) + '/decide',
                {...repairDecideBody(step), held_at: o.heldAt});
        } catch (e) {
            finish();
            if (/не ждёт/.test(e.message)) {
                toast('шаг исправлен в сценарии, но запуск уже не ждёт решения', 'bad');
            } else if (e.status >= 400 && e.status < 500) {
                toast('шаг исправлен в сценарии, но запуск его не повторил: ' + e.message, 'bad');
            } else {
                /* сеть/5xx: запрос мог дойти — исход неизвестен, рецепт же точно записан */
                toast('шаг исправлен; повторил ли его запуск, неизвестно — проверьте в «Запусках»', 'bad');
            }
            repairDone(done);
            return;
        }
    }
    finish();
    toast(hold ? 'шаг исправлен, запуск повторяет его' : 'шаг исправлен в сценарии', 'ok');
    repairDone(done);
}

function repairDone(done) {
    try { if (done) done(); } catch (e) { /* колбэк вызывающего */ }
    try { if (typeof loadScenarios === 'function') loadScenarios(true); } catch (e) { /* список обновится сам */ }
}

window.repairOpen = repairOpen;

// A unique stable match can prepare a patch. Applying or retrying stays explicit.
function repairProposal(old,list,nodes){
    const attrs=repairParseSel(old.selector)||{};
    const clues=[...new Set([attrs.resourceId,attrs.text,attrs.description,...(old.texts||[])].filter(x=>typeof x==='string' && x.trim().length>1))];
    const candidates=new Set();
    for(const clue of clues.slice(0,5)){
        const exact=repairCandidates(list,clue,nodes).filter(row=>row.exact);
        if(exact.length>1)return null;
        if(exact.length)candidates.add(list[exact[0].i]);
    }
    if(candidates.size!==1)return null;
    const [node]=candidates, sel=node.selectors[0];
    if(sel.fragile||sel.dynamic||sel.matches!==1||sel.args===old.selector||!sel.args)return null;
    const next=repairParseSel(sel.args);
    if(!next || (attrs.packageName && attrs.packageName!==next.packageName))return null;
    if(attrs.resourceId && next.resourceId && attrs.resourceId.includes(':id/') &&
        next.resourceId.split(':id/')[0]!==attrs.resourceId.split(':id/')[0])return null;
    return node;
}
