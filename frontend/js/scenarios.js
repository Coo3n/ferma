'use strict';

function scenarioCreateOpen() {
    $('mTitle').textContent = t('scen.create');
    $('mBody').innerHTML = `<div class="scenario-create">
      <button onclick="scenarioCreateChoose('ai')"><svg class="ic" aria-hidden="true"><use href="#i-lightbulb"/></svg><span><b>${esc(t('scen.create_ai'))}</b><small>${esc(t('scen.create_ai_hint'))}</small></span></button>
      <button onclick="scenarioCreateChoose('record')"><svg class="ic" aria-hidden="true"><use href="#i-record"/></svg><span><b>${esc(t('scen.create_record'))}</b><small>${esc(t('scen.create_record_hint'))}</small></span></button>
    </div>`;
    $('mActs').innerHTML = typeof showOnceLocal === 'function' && showOnceLocal()?.id
        ? '<button onclick="showOnceOpen(true)">Продолжить проверку записи</button>' : '';
    openModal();
}

function scenarioCreateChoose(method) {
    if (!['record', 'ai', 'gallery'].includes(method)) return;
    closeModal();
    if (method === 'record') recNew(false);
    else if (method === 'ai') aiOpen();
    else showView('gallery');
}

/* Сценарии: список, форма параметров, запуск. */

/* Опрос раз в 15 с раньше пересобирал список и правую панель и заново
   грузил рецепт — панель моргала, фокус слетал. Теперь перерисовываем,
   только если что-то правда изменилось. */
let scSig = '';
const scRecipeCache = new Map();
const SC_DETAIL = {key: null, tab: 'content', mobileOpen: false};

function scRenderTrialRecovery() {
    const box = $('scList');
    if (!box || typeof aiPendingTrials !== 'function') return;
    const count = aiPendingTrials().length;
    let entry = $('scAiTrialRecovery');
    if (!count) { entry?.remove(); return; }
    if (!entry) {
        box.insertAdjacentHTML('afterbegin', '<div id="scAiTrialRecovery" class="ai-card" role="status"></div>');
        entry = $('scAiTrialRecovery');
    }
    setHTML(entry, `<p class="ai-note">${count === 1 ? 'Проверка осталась без ответа и могла уже начаться.'
        : `Проверки без ответа: ${count}. Они могли уже начаться.`}</p>
        <button class="sm" onclick="aiOpen()">${count === 1 ? 'Восстановить проверку' : 'Восстановить проверки'}</button>`);
}

async function loadScenarios(reload) {
    scRenderTrialRecovery();
    let list;
    try {
        list = await api('/api/scenarios' + (reload ? '?reload=true' : ''));
    } catch (e) {
        S.scenariosError = true;
        if (S.view === 'fleet' && window.fleetFirstTaskRender) fleetFirstTaskRender();
        if (S.view === 'start' && window.startRender) startRender();
        if (!S.scenariosLoaded) setHTML($('scList'), emptyBig({
            art: 'scenario', title: t('common.load_error'), text: t('common.load_error_hint'),
            action: {label: t('common.retry'), icon: 'refresh', onClick: 'loadScenarios()'},
        }));
        else if (reload) toast(e.message, 'bad');
        scRenderTrialRecovery();
        return;
    }
    S.scenariosError = false;
    if (S.view === 'start' && window.startRender && S.scenariosLoaded) startRender();
    const sig = JSON.stringify(list);
    if (sig === scSig && !reload) {
        if (S.view === 'fleet' && window.fleetFirstTaskRender) fleetFirstTaskRender();
        return;
    }
    scSig = sig;
    scRecipeCache.clear();
    S.scenarios = list;
    S.scenariosLoaded = true;
    if (S.view === 'fleet' && window.fleetFirstTaskRender) fleetFirstTaskRender();
    if (S.view === 'start' && window.startRender) startRender();

    scRenderList();

    document.querySelectorAll('[data-count="scen"]').forEach(el => setText(el, S.scenarios.length ? String(S.scenarios.length) : ''));

    if (S.scenario && !S.scenarios.some(s => s.key === S.scenario)) S.scenario = null;
    if (!S.scenario && S.scenarios.length) pickScenario(scOrdered(S.scenarios)[0].key, false);
    else renderParams();
    renderRunbar();
}

/* Поиск и фильтры: сценариев набегает много, а искать глазами по списку
   тяжело. Панель собирается один раз, чтобы набор текста не терял фокус;
   перерисовываются только карточки. */
const SC_FILTER = {q: '', kind: 'all'};
const SC_TOOLS_FROM = 6;
const scKinds = () => [['all', t('scen.f_all')], ['bad', t('scen.f_bad')], ['mine', t('scen.f_mine')]];

function scVisible(list) {
    const q = SC_FILTER.q.trim().toLowerCase();
    return list.filter(s => {
        if (SC_FILTER.kind === 'bad' && !(s.failed || s.error)) return false;
        if (SC_FILTER.kind === 'mine' && s.template) return false;
        return !q || (s.name + ' ' + (s.description || '')).toLowerCase().includes(q);
    });
}

function scRenderList() {
    const box = $('scList');
    if (!S.scenariosLoaded) return;   // заготовки из разметки стоят до первого ответа
    $('view-scen')?.classList.toggle('sc-empty', S.scenarios.length === 0);
    if (!S.scenarios.length) {
        setHTML(box, startPanel({
            image: 'assets/illustrations/farm-ready.png', eyebrow: 'Первый сценарий',
            title: t('scen.empty_title'),
            text: t('scen.empty_hint'),
            actions: [{label: 'Посмотреть готовые сценарии →', onClick: "showView('gallery')"}],
            options: [
                {title: 'Описать задачу ИИ', text: 'Помощник составит черновик шагов для вашей задачи.', onClick: 'aiOpen()'},
                {title: 'Записать на телефоне', text: 'Покажите действия один раз и сохраните их как сценарий.', onClick: "scenarioCreateChoose('record')"},
            ],
        }));
        scRenderTrialRecovery();
        return;
    }
    /* Поиск и фильтры нужны, когда список не помещается в глаз; на двух
       сценариях это три лишних ряда над списком. */
    const tools = S.scenarios.length >= SC_TOOLS_FROM;
    box._html = null; // the list below owns its DOM; invalidate the previous empty-state signature
    if (!tools) {
        SC_FILTER.q = '';
        SC_FILTER.kind = 'all';
        if ($('scTools')) box.innerHTML = '<div id="scCards"></div>';
    }
    if (tools && !$('scTools')) {
        box.innerHTML = `<div id="scTools">
            <input type="search" id="scQ" placeholder="${esc(t('scen.poisk'))}" aria-label="${esc(t('scen.poisk'))}">
            <div class="seg" role="group">${scKinds().map(([k, label]) =>
                `<button class="sm" data-k="${k}" onclick="scSetKind('${k}')">${esc(label)}</button>`).join('')}</div>
            </div><div id="scCards"></div>`;
        $('scQ').addEventListener('input', ev => {
            SC_FILTER.q = ev.target.value;
            scRenderList();
        });
    }
    if (!$('scCards')) box.innerHTML = '<div id="scCards"></div>';
    box.querySelectorAll('#scTools .seg button').forEach(b => {
        b.classList.toggle('on', b.dataset.k === SC_FILTER.kind);
        b.setAttribute('aria-pressed', String(b.dataset.k === SC_FILTER.kind));
    });
    const shown = scVisible(S.scenarios);
    setHTML($('scCards'), shown.length ? scListHtml(shown)
        : `<div class="search-empty">
           <img src="assets/illustrations/farm-ready.png" alt="" width="96" height="96" loading="lazy" decoding="async">
           <h3>${esc(t('scen.nichego'))}</h3><p>${esc(t('scen.no_matches_hint'))}</p>
           <button class="sm" onclick="scResetFilters()">${esc(t('jobs.reset_filters'))}</button></div>`);
    scRenderTrialRecovery();
}

function scResetFilters() {
    SC_FILTER.q = '';
    SC_FILTER.kind = 'all';
    const input = $('scQ');
    if (input) input.value = '';
    scRenderList();
    if (input) input.focus();
}

function scSetKind(kind) {
    SC_FILTER.kind = kind;
    scRenderList();
}

/* Готовые шаблоны (TEMPLATE = True в файле: прогрев и т.п.) — отдельной
   группой сверху: их запускают чаще всего и без правки. Порядок карточек
   в DOM = scOrdered, на нём держится выделение в pickScenario. */
function scOrdered(list) {
    return list.filter(s => s.template).concat(list.filter(s => s.command && !s.template),
        list.filter(s => !s.template && !s.command));
}

function scListHtml(list) {
    const templates = list.filter(s => s.template);
    const commands = list.filter(s => s.command && !s.template);
    const own = list.filter(s => !s.template && !s.command);
    const group = (title, items) => items.length
        ? `<div class="sc-group">${esc(title)}</div>${items.map(scenarioCard).join('')}` : '';
    if (!templates.length && !commands.length) return own.map(scenarioCard).join('');
    return group('Готовые шаблоны', templates) + group(t('cmd.komandy'), commands)
        + group('Мои сценарии', own);
}

/* Вторая строка карточки: сколько в сценарии шагов и развилок. Только у
   записанных конструктором — сырой .py обратно в шаги не разбирается, и
   врать числом было бы хуже, чем промолчать. */
function scenarioStructure(scenario) {
    if (scenario.steps == null) return '';
    const bits = [`${scenario.steps} ${declOfNum(scenario.steps, ['шаг', 'шага', 'шагов'])}`];
    if (scenario.branches) {
        bits.push(`${scenario.branches} ${declOfNum(scenario.branches, ['развилка', 'развилки', 'развилок'])}`);
    }
    return `<div class="meta">${esc(bits.join(' · '))}</div>`;
}

/* Третья строка: сколько запусков завершились без сбоя, а не сколько доказали
   итоговый экран. uncovered === null значит «пакет не задан в параметрах» —
   тогда бейдж тревог просто не показываем, а не гадаем на нуле. */
function scenarioHealth(scenario) {
    const done = scenario.passed + scenario.failed;
    const bits = [];
    if (done) {
        const tone = scenario.failed ? (scenario.passed ? 'warn' : 'bad') : '';
        bits.push(`<span class="hp${tone ? ' ' + tone : ''}">Без сбоя: ${scenario.passed} из ${done} запусков</span>`);
    }
    if (scenario.uncovered) {
        bits.push(`<span class="hp bad">⚠ ${scenario.uncovered} ${
            declOfNum(scenario.uncovered, ['помеха', 'помехи', 'помех'])}</span>`);
    }
    return bits.length ? `<div class="health tnum">${bits.join(' ')}</div>` : '';
}

/* Русское склонение по числу — 1 шаг / 2 шага / 5 шагов. */
function declOfNum(n, forms) {
    const mod10 = n % 10, mod100 = n % 100;
    if (mod10 === 1 && mod100 !== 11) return forms[0];
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return forms[1];
    return forms[2];
}

function scenarioCard(scenario) {
    const lastErrorLine = String(scenario.error || '').split('\n').filter(Boolean).pop();
    const mark = scenario.recorded
        ? '<svg class="ic rec-mark"><title>Записано конструктором</title><use href="#i-record"/></svg>'
        : '';
    return `<div class="sc ${S.scenario === scenario.key ? 'on' : ''}" data-kbd tabindex="0" role="button"
         aria-pressed="${S.scenario === scenario.key}"
               onclick="pickScenario('${scenario.key}')">
    <div class="nm">${mark}<span>${esc(scenario.name)}</span></div>
    ${scenarioStructure(scenario)}
    ${scenarioHealth(scenario)}
    ${scenario.description ? `<div class="ds">${esc(scDescription(scenario.description))}</div>` : ''}
    ${scenario.error ? `<div class="er">${esc(lastErrorLine)}</div>` : ''}
  </div>`;
}

function deleteScenario(key, onDeleted) {
    const name = ((S.scenarios || []).find(s => s.key === key) || {}).name || key;
    confirmModal('Удалить сценарий?',
        `<p>«${esc(name)}» удалится без возврата.</p>`,
        'Удалить сценарий', async () => {
            try {
                await api('/api/scenarios/' + encodeURIComponent(key), {method: 'DELETE'});
                toast('сценарий удалён', 'ok');
                if (S.scenario === key) S.scenario = null;
                await loadScenarios(true);
                if (typeof onDeleted === 'function') await onDeleted();
            } catch (e) {
                toast(e.message, 'bad');
            }
        }, true);
}

function pickScenario(key, openDetail = true) {
    S.scenario = key;
    if (openDetail) SC_DETAIL.mobileOpen = true;
    renderParams(openDetail);
    const cards = document.querySelectorAll('#scList .sc');
    cards.forEach(el => {
        el.classList.remove('on');
        el.setAttribute('aria-pressed', 'false');
    });
    const index = scOrdered(scVisible(S.scenarios)).findIndex(s => s.key === key);
    if (cards[index]) {
        cards[index].classList.add('on');
        cards[index].setAttribute('aria-pressed', 'true');
    }
}

function scShowList() {
    SC_DETAIL.mobileOpen = false;
    $('view-scen').classList.remove('sc-detail-open');
    const target = document.querySelector('#scList .sc.on') || $('scQ')
        || document.querySelector('#scList .sc');
    target?.focus({preventScroll: true});
}

function paramField(name, spec, value) {
    if (spec.options) {
        const options = spec.options.map(option =>
            `<option value="${esc(option)}" ${String(option) === String(value) ? 'selected' : ''}>${esc(option)}</option>`
        ).join('');
        return `<select id="p_${name}">${options}</select>`;
    }
    if (spec.type === 'bool' || typeof value === 'boolean') {
        return `<select id="p_${name}">
      <option value="true" ${value ? 'selected' : ''}>да</option>
      <option value="false" ${!value ? 'selected' : ''}>нет</option>
    </select>`;
    }
    if (spec.type === 'number' || typeof value === 'number') {
        const lim = (spec.min != null ? ` min="${esc(spec.min)}"` : '')
            + (spec.max != null ? ` max="${esc(spec.max)}"` : '');
        return `<input type="number" id="p_${name}" value="${esc(value)}" step="any"${lim}>`;
    }
    if (spec.type === 'textarea') {
        return `<textarea id="p_${name}" rows="4"
                 placeholder="${esc(spec.placeholder || '')}">${esc(value)}</textarea>`;
    }
    return `<input type="text" id="p_${name}" value="${esc(value)}"
                 placeholder="${esc(spec.placeholder || '')}">`;
}

/* Настройки сценария — одна разметка для окна запуска и формы смены.
   prefix разводит id полей двух мест; values — уже сохранённые значения
   (смена), иначе берутся значения по умолчанию из PARAMS сценария. */
function paramSpecs(sc) {
    return Object.entries((sc && sc.params) || {}).map(([name, raw]) =>
        [name, (raw && typeof raw === 'object') ? raw : {default: raw}]);
}

function paramsFormHtml(sc, values, prefix) {
    const v = values || {};
    return paramSpecs(sc).map(([name, spec]) => {
        const value = name in v ? v[name] : (spec.default == null ? '' : spec.default);
        return `<label class="bulk-row sc-param-field"><span>${esc(spec.label || name)}</span>
          ${paramField(name, spec, value).replace(/id="p_/g, `id="${prefix}`)}${spec.help ? `<small>${esc(spec.help)}</small>` : ''}</label>`;
    }).join('');
}

function paramsRead(sc, prefix) {
    const out = {};
    for (const [name, spec] of paramSpecs(sc)) {
        const el = $(prefix + name);
        if (!el) continue;
        let val = el.value === 'true' ? true : el.value === 'false' ? false : el.value;
        if (spec.type === 'number' && val !== '') {
            val = Number(val);
            if (spec.min != null) val = Math.max(spec.min, val);
            if (spec.max != null) val = Math.min(spec.max, val);
        }
        out[name] = val;
    }
    return out;
}

/* Что нужно сценарию и как он прошёл в последний раз — до запуска, а не
   после сорока упавших задач. */
/* Автоописание «Записано конструктором фермы 29.09.2026.» — служебное;
   человеку достаточно даты. */
function scDescription(text) {
    const m = /^Записано конструктором фермы\s+([\d.]+?)\.?$/.exec(text.trim());
    return m ? `записан ${m[1]}` : text;
}

function scMeta(sc) {
    const bits = [];
    if ((sc.needs_accounts || []).length) {
        bits.push(`<span>нужен аккаунт: <b>${sc.needs_accounts.map(p => PLATFORM_NAMES[p] || p).join(', ')}</b></span>`);
    }
    if (sc.passed || sc.failed) {
        bits.push(`<span>Без сбоя: ${sc.passed} из ${sc.passed + sc.failed} запусков`
            + (sc.failed ? ` · <b class="bad">${sc.failed} сбой</b>` : '') + '</span>');
    } else {
        bits.push('<span>ещё не запускался</span>');
    }
    return `<div class="sc-meta">${bits.join('')}</div>`;
}

/* Запуск — в окне запуска (rundialog.js): там же параметры, кто
   запускает и проверка готовности. Здесь только вход в него. */
function scRunBarHtml(key, editable, recorded = false) {
    return `<div class="sc-acts">
      <button class="primary" onclick="openRunDialog({scenario: '${esc(key)}'})">
         <svg class="ic" aria-hidden="true"><use href="#i-play"/></svg>Запустить</button>
      ${editable ? `<button onclick="editScenario('${esc(key)}')"><svg class="ic" aria-hidden="true"><use href="#i-pencil"/></svg>Изменить</button>` : ''}
      ${recorded ? `<button class="sm ghost danger sc-delete" onclick="deleteScenario('${esc(key)}')"><svg class="ic" aria-hidden="true"><use href="#i-trash"/></svg>Удалить</button>` : ''}
    </div>`;
}

function renderParams(focusDetail = false) {
    const scenario = S.scenarios.find(s => s.key === S.scenario);
    const box = $('scParams');
    if (!scenario) SC_DETAIL.mobileOpen = false;
    $('view-scen')?.classList.toggle('sc-detail-open', SC_DETAIL.mobileOpen);
    if (!scenario) {
        setHTML(box, '');
        for (const id of ['scSteps', 'scPopups']) {
            const details = $(id);
            if (details) {
                details.hidden = true;
                details.innerHTML = '';
            }
        }
        if (typeof POP !== 'undefined') POP.scenKey = null;
        return;
    }

    // Recipes already expose their actual recorded steps below; code-only stories need the textual summary.
    const what = scenario.editable ? '' : scWhatHtml(scenario);
    const compatibility = typeof compatibilityMatrixHtml === 'function' ? compatibilityMatrixHtml(scenario.key) : '';
    if (SC_DETAIL.key !== scenario.key) { SC_DETAIL.key = scenario.key; SC_DETAIL.tab = 'content'; }
    const settings = scTemplateInfo(scenario);
    setHTML(box, `<button type="button" class="sm ghost sc-list-back" onclick="scShowList()"><svg class="ic" aria-hidden="true"><use href="#i-back"/></svg>К списку сценариев</button>
      <div class="sc-detail-head"><div><div class="sc-heading"><h3>${esc(scenario.name)}</h3></div>${scMeta(scenario)}</div>${scRunBarHtml(scenario.key, scenario.editable, scenario.recorded)}</div>
      <div class="sc-detail-nav" role="group" aria-label="Сведения о сценарии">
        <button type="button" data-sc-tab="content" aria-pressed="${SC_DETAIL.tab === 'content'}" onclick="scSetDetailTab('content')">Содержание${scenario.steps != null ? `<span>${scenario.steps}</span>` : ''}</button>
        ${settings ? `<button type="button" data-sc-tab="params" aria-pressed="${SC_DETAIL.tab === 'params'}" onclick="scSetDetailTab('params')">Параметры<span>${paramSpecs(scenario).length}</span></button>` : ''}
        ${compatibility ? `<button type="button" data-sc-tab="checks" aria-pressed="${SC_DETAIL.tab === 'checks'}" onclick="scSetDetailTab('checks')">Проверки на телефонах</button>` : ''}
      </div>
      <div id="scContent" class="sc-content"${SC_DETAIL.tab === 'content' ? '' : ' hidden'}>${what}</div>
      ${settings ? `<section id="scSettings" class="sc-settings"${SC_DETAIL.tab === 'params' ? '' : ' hidden'}>${settings}</section>` : ''}${compatibility}`);
    scSetDetailTab(SC_DETAIL.tab);
    renderScenarioSteps(scenario);
    if (focusDetail && S.view === 'scen' && window.matchMedia('(max-width: 900px)').matches) {
        box.closest('.sc-detail').scrollTop = 0;
        box.querySelector('.sc-list-back').focus({preventScroll: true});
    }
}

function scSetDetailTab(tab) {
    if (!['content', 'params', 'checks'].includes(tab)) return;
    SC_DETAIL.tab = tab;
    const box = $('scParams');
    box?.closest?.('.sc-detail')?.setAttribute('data-tab', tab);
    box?.querySelectorAll?.('[data-sc-tab]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.scTab === tab)));
    if ($('scContent')) $('scContent').hidden = tab !== 'content';
    if ($('scSettings')) $('scSettings').hidden = tab !== 'params';
    const matrix = $('compatibilityMatrix');
    if (matrix) {
        matrix.hidden = tab !== 'checks';
        if (tab === 'checks' && typeof loadCompatibilityMatrix === 'function') compatibilityMatrixToggle(matrix);
    }
}

/* Нумерованный список «Что делает»: отступ — по depth, номера рисует CSS.
   Чистая функция: items = [{text, depth}] от сервера. */
function scStepsListHtml(items) {
    if (!Array.isArray(items) || !items.length) return '';
    return '<ol class="sc-what-list">' + items.map(it => {
        const d = Math.max(0, Math.min(8, Math.floor(Number(it && it.depth)) || 0));
        return `<li style="--d:${d}">${esc(it && it.text != null ? it.text : '')}</li>`;
    }).join('') + '</ol>';
}

const SC_WHAT_KEY = 'sc_what_open';

/* Сворачиваемый блок «Что делает». Раскрытие помним на все сценарии сразу. */
function scWhatHtml(sc) {
    const items = sc.steps_text || [];
    if (!items.length) return '';
    const open = !!store.get(SC_WHAT_KEY, true);
    const foot = sc.editable
        ? `<button class="sm" onclick="editScenario('${esc(sc.key)}')">
             <svg class="ic"><use href="#i-pencil"/></svg>${esc(t('scen.what_open'))}</button>`
        : `<p class="sc-what-note">${esc(t('scen.what_code_note'))}</p>`;
    return `<div class="sc-what${open ? ' open' : ''}">
      <button class="sc-what-head" aria-expanded="${open}" onclick="scWhatToggle(this)">
        <svg class="ic" aria-hidden="true"><use href="#i-right"/></svg>
         <span>${esc(t('scen.what_title'))}</span><span class="sc-what-count">${items.length}</span></button>
      <div class="sc-what-body"${open ? '' : ' hidden'}>${scStepsListHtml(items)}${foot}</div>
    </div>`;
}

function scWhatToggle(btn) {
    const wrap = btn.closest('.sc-what');
    const open = !wrap.classList.contains('open');
    wrap.classList.toggle('open', open);
    btn.setAttribute('aria-expanded', String(open));
    wrap.querySelector('.sc-what-body').hidden = !open;
    store.set(SC_WHAT_KEY, open);
}

/* Настройки показываем только при наличии параметров. Менять их можно
   в окне запуска или в смене; действия доступны прямо в панели сценария. */
function scTemplateInfo(sc) {
    if (!sc.template && !sc.recorded) return '';
    const facts = paramSpecs(sc).map(([name, spec]) => {
        const d = spec.default;
        const shown = d == null || d === '' ? 'Не задано' : d === true ? 'Да' : d === false ? 'Нет' : esc(d);
        return `<div class="sc-tpl-field"><dt>${esc(spec.label || name)}</dt><dd>${shown}</dd>${spec.help ? `<dd class="sc-tpl-help">${esc(spec.help)}</dd>` : ''}</div>`;
    }).join('');
    if (!facts) return '';
    return `<div class="sc-settings-head"><h3>${esc(t('scen.defaults'))}</h3><p>${esc(t('scen.defaults_hint'))}</p></div><div class="sc-tpl-info">
      <dl class="sc-tpl-facts">${facts}</dl>
    </div>`;
}

/* Что сценарий делает — по шагам, теми же словами, что в конструкторе.
   Без этого список сценариев — набор имён, и понять «vk_auth» от «auth»
   можно было только открыв каждый в конструкторе. */
async function renderScenarioSteps(scenario) {
    const box = $('scSteps');
    if (!box) return;
    if (!scenario.editable) {
        box.hidden = true;
        if ($('scPopups')) $('scPopups').hidden = true;
        if (typeof POP !== 'undefined') POP.scenKey = null;
        return;
    }
    if (window.popScenarioLoad) popScenarioLoad(scenario.key);
    let recipe = scRecipeCache.get(scenario.key);
    try {
        if (!recipe) {
            box.hidden = false;
            setHTML(box, `<p role="status">${esc(t('scen.steps_loading'))}</p>`);
            recipe = await api('/api/recorder/recipe/' + encodeURIComponent(scenario.key));
            scRecipeCache.set(scenario.key, recipe);
        }
    } catch (e) {
        if (S.scenario === scenario.key) {
            box.hidden = false;
            setHTML(box, `<div role="alert"><p>${esc(t('common.load_error'))}: ${esc(e.message)}</p>
                <button class="sm" onclick="scRetrySteps()">${esc(t('common.retry'))}</button></div>`);
        }
        return;
    }
    if (S.scenario !== scenario.key) return;   // пока грузили, выбрали другой
    const steps = (recipe.steps || []).map(st => Object.assign({args: {}}, st));
    const depth = scStepDepths(steps);
    box.hidden = false;
    setHTML(box, `<div class="sc-steps-head"><h3>Шаги · ${steps.length}</h3></div>
      <ol class="sc-steps">${steps.map((st, i) => {
          const head = !!BLOCK_KINDS[st.kind];
          const cls = (head ? `blk k-${st.kind}` : st.kind === 'sleep' ? 'wait' : '')
              + (depth[i] ? ' in' : '');
          return `<li class="${cls}" style="--d:${depth[i]}">
            <span class="sc-vis">${scStepVisual(st, recipe.assets || {})}</span>
            <span class="sc-lbl">${esc(recLabel(st))}</span></li>`;
      }).join('')}</ol>`);
}

function scRetrySteps() {
    const scenario = S.scenarios.find(s => s.key === S.scenario);
    if (scenario) return renderScenarioSteps(scenario);
}

/* Глубина вложенности по span заголовков блоков — шаги внутри «Повторять»
   сдвинуты вправо, чтобы было видно, что крутится. */
function scStepDepths(steps) {
    const open = [];   // индекс последнего шага каждого открытого блока
    return steps.map((st, i) => {
        while (open.length && i > open[open.length - 1]) open.pop();
        const d = open.length;
        if (BLOCK_KINDS[st.kind]) open.push(i + (Number(st.args.span) || 0));
        return d;
    });
}

/* Картинка шага: что именно сделано. Нажатие по кнопке — её вырезка в
   рамке (она уже хранится в рецепте, новых фото сервер не копит); нажатие
   по точке и жест — схема телефона с точкой или стрелкой; остальное — значок. */
function scStepVisual(st, assets) {
    const a = st.args || {};
    const crop = st.crop && assets[st.crop];
    if (crop) return `<img class="sc-crop" alt="" src="data:image/png;base64,${crop}">`;
    const dot = (x, y) => `<circle cx="${(x * 24).toFixed(1)}" cy="${(y * 44).toFixed(1)}" r="4" class="sv-dot"/>`
        + `<circle cx="${(x * 24).toFixed(1)}" cy="${(y * 44).toFixed(1)}" r="7.5" class="sv-ring"/>`;
    const phone = inner => `<svg class="sc-phone" viewBox="-2 -2 28 48" aria-hidden="true">
        <rect x="0" y="0" width="24" height="44" rx="4" class="sv-body"/>${inner}</svg>`;
    const num = v => typeof v === 'number' && isFinite(v);
    if ((st.kind === 'tap' || st.kind === 'long_tap') && num(a.x) && num(a.y)) return phone(dot(a.x, a.y));
    if (st.kind === 'swipe' && [a.x1, a.y1, a.x2, a.y2].every(num)) {
        const [x1, y1, x2, y2] = [a.x1 * 24, a.y1 * 44, a.x2 * 24, a.y2 * 44];
        const ang = Math.atan2(y2 - y1, x2 - x1);
        const tip = s => `${(x2 - 7 * Math.cos(ang + s)).toFixed(1)},${(y2 - 7 * Math.sin(ang + s)).toFixed(1)}`;
        return phone(`<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" class="sv-arrow"/>
            <polyline points="${tip(.6)} ${x2.toFixed(1)},${y2.toFixed(1)} ${tip(-.6)}" class="sv-arrow"/>`);
    }
    return `<svg class="ic" aria-hidden="true"><use href="#i-${esc(schIcon(st)[1])}"/></svg>`;
}
