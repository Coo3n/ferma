'use strict';

// The quick path always starts in an empty editor. A paused draft, a
// demonstration or a pending trial must remain in its original workspace.
function scenarioRecordNow(autoStart = true) {
    if (REC.situationSession || REC.situationRuleEdit) return situationPending();
    const request = REC.editRequest, steps = REC.steps, edit = REC.edit, view = S.view;
    pickPhone((autoStart ? t('scen.create_record') : t('scen.manual')), serial => {
        if (S.view !== view || REC.editRequest !== request || REC.steps !== steps || REC.edit !== edit
            || REC.situationSession || REC.situationRuleEdit || REC.on) return;
        const dirty = REC.edit ? !REC.savedSig || stCurSig() !== REC.savedSig : REC.steps.length > 0;
        if (REC.teach || REC.runStarting || REC.run?.active || REC.runPending || REC.submitting
            || (dirty && !REC.draftOwner && (typeof recSave !== 'function' || !recSave()))
            || (REC.draftError && !recDraftCanLeave())) {
            if (!S.active) setActive(serial);
            REC.builder = true;
            showView('device');
            recSync();
            toast(t('scen.draft_kept'));
            return;
        }
        setActive(serial);
        recNew(false, true);
        if (autoStart && S.view === 'device' && S.active === serial && REC.builder && !REC.on && !REC.steps.length
            && !$('modal').classList.contains('on')) recStart();
    });
}

function scenarioCreateOpen(otherMethods = false) {
    $('mTitle').textContent = (otherMethods ? t('scen.other_methods') : t('scen.create'));
    $('mBody').innerHTML = `<div class="scenario-create">
      <button onclick="scenarioCreateChoose('gallery')"><svg class="ic" aria-hidden="true"><use href="#i-grid"/></svg><span><b>${esc(t('welcome.templates'))}</b><small>${esc(t('welcome.gallery_hint'))}</small></span></button>
      <button onclick="scenarioCreateChoose('ai')"><svg class="ic" aria-hidden="true"><use href="#i-sparkle"/></svg><span><b>${esc(t('scen.create_ai'))}</b><small>${esc(t('scen.create_ai_hint'))}</small></span></button>
      <button data-create="${otherMethods ? 'manual' : 'record'}" onclick="scenarioCreateChoose('${otherMethods ? 'manual' : 'record'}')"><svg class="ic" aria-hidden="true"><use href="#i-${otherMethods ? 'list-checks' : 'record'}"/></svg><span><b>${esc((otherMethods ? t('scen.manual') : t('scen.create_record')))}</b><small>${esc((otherMethods ? t('scen.manual_hint') : t('scen.create_record_hint')))}</small></span></button>
      <button onclick="storyFilePick()"><svg class="ic" aria-hidden="true"><use href="#i-upload"/></svg><span><b>${esc(t('share.from_file'))}</b><small>${esc(t('share.from_hint'))}</small></span></button>
    </div>`;
    $('mActs').innerHTML = typeof showOnceLocal === 'function' && showOnceLocal()?.id
        ? '<button onclick="showOnceOpen(true)">Продолжить проверку записи</button>' : '';
    openModal();
}

function scenarioCreateChoose(method) {
    if (!['record', 'manual', 'ai', 'gallery'].includes(method)) return;
    closeModal();
    if (method === 'manual') return scenarioRecordNow(false);
    if (method === 'record' && S.view === 'scen') return scenarioRecordNow();
    if (method === 'record') recNew(false);
    else if (method === 'ai') aiOpen();
    else { showView('gallery'); if (typeof galleryReset === 'function') galleryReset(); }
}

/* Сценарии: список, форма параметров, запуск. */

/* Опрос раз в 15 с раньше пересобирал список и правую панель и заново
   грузил рецепт — панель моргала, фокус слетал. Теперь перерисовываем,
   только если что-то правда изменилось. */
let scSig = '', scLoadSeq = 0, scRecipeSeq = 0;
const scRecipeCache = new Map();
const SC_DETAIL = {key: null, tab: 'content', mobileOpen: false};

function scDraftSteps(count) {
    return count + ' ' + declOfNum(count, [
        t('draft.list_steps_one'), t('draft.list_steps_few'), t('draft.list_steps_many'),
    ]);
}

// Черновики не участвуют в фильтрах, пагинации и запуске сохранённых сценариев.
// Обновляем только строку входа. У открытого диалога свой снимок для проверки версии.
function scDraftRefresh() {
    const box = $('scList');
    if (!box || typeof recDraftList !== 'function') return [];
    const items = recDraftList();
    let button = $('scDraftHome');
    if (!items.length) {
        button?.remove();
        return items;
    }
    if (!button) {
        box.insertAdjacentHTML('afterbegin',
            '<button type="button" id="scDraftHome" aria-haspopup="dialog" onclick="scDraftOpen()"></button>');
        button = $('scDraftHome');
    }
    const first = items[0], single = items.length === 1;
    const label = single ? t('draft.list_one') : t('draft.list_many', {n: items.length});
    const age = draftAgo(first.savedAt, Date.now()) || t('draft.list_undated');
    const detail = (single ? scDraftSteps(first.count) : first.title) + ' · ' + age;
    setHTML(button, `<svg class="ic" aria-hidden="true"><use href="#i-history"/></svg>
        <span><b>${esc(label)}</b><small>${esc(detail)}</small></span>
        <svg class="ic" aria-hidden="true"><use href="#i-right"/></svg>`);
    return items;
}

function scDraftOpen() {
    let items = scDraftRefresh();
    if (!items.length) return;
    modalSheet('sc-draft-sheet');
    $('mTitle').textContent = t('draft.list_title');
    $('mActs').innerHTML = '';
    $('mBody').innerHTML = `${items.length > 6 ? `<input id="scDraftQuery" type="search" autocomplete="off"
        placeholder="${esc(t('draft.list_search'))}" aria-label="${esc(t('draft.list_search'))}">` : ''}
        <ul id="scDraftRows"></ul><p id="scDraftEmpty" role="status" hidden>${esc(t('draft.list_empty'))}</p>`;
    const list = $('scDraftRows'), search = $('scDraftQuery');
    function render() {
        const query = search?.value.trim().toLocaleLowerCase() || '';
        const visible = items.filter(d => !query || [d.title, d.phone, d.serial].some(
            value => value?.toLocaleLowerCase().includes(query)));
        $('scDraftEmpty').hidden = visible.length > 0;
        // Ни сырой рецепт, ни текст первого шага не должны попасть в разметку.
        list.innerHTML = visible.map(d => {
            const phone = d.phone || d.serial || t('accounts.f_svobodnye');
            const time = d.savedAt ? new Date(d.savedAt).toLocaleString('ru-RU', {
                dateStyle:'short', timeStyle:'short',
            }) : t('draft.list_undated');
            const title = d.variant ? d.title + ' · ' + d.variant : d.title;
            return `<li>
                <button type="button" class="sc-draft-resume">
                    <span><b>${esc(d.title)}</b>${d.variant ? `<small>${esc(d.variant)}</small>` : ''}<small>${esc(phone)}</small>
                    <small>${esc(scDraftSteps(d.count))} · ${esc(time)}</small></span>
                    <span class="sc-draft-go">${esc(t('draft.list_resume'))}
                        <svg class="ic" aria-hidden="true"><use href="#i-right"/></svg>
                    </span>
                </button>
                <button type="button" class="danger sm sc-draft-delete"
                    title="${esc(t('draft.udalit'))}" aria-label="${esc(t('draft.udalit') + ' «' + title + '»')}">
                    <svg class="ic" aria-hidden="true"><use href="#i-trash"/></svg><span></span>
                </button></li>`;
        }).join('');
        visible.forEach((entry, index) => {
            const row = list.children[index], remove = row.querySelector('.sc-draft-delete');
            row.querySelector('.sc-draft-resume').onclick = () => recDraftResume(entry);
            remove.onclick = () => {
                if (!armConfirm(remove, t('draft.list_confirm'))) return;
                recDraftDelete(entry);
                items = scDraftRefresh();
                if (!items.length) return closeModal();
                render();
                const next = list.children[Math.min(index, list.children.length - 1)];
                (next?.querySelector('.sc-draft-resume') || search)?.focus();
            };
        });
    }
    if (search) search.oninput = render;
    render();
    openModal();
}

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
    const request = ++scLoadSeq;
    scRenderTrialRecovery();
    let list;
    try {
        list = await api('/api/scenarios' + (reload ? '?reload=true' : ''));
    } catch (e) {
        if (request !== scLoadSeq) return;
        S.scenariosError = true;
        if (S.view === 'fleet' && window.fleetFirstTaskRender) fleetFirstTaskRender();
        if (S.view === 'start' && window.startRender) startRender();
        if (!S.scenariosLoaded) setHTML($('scList'), emptyBig({
            art: 'scenario', title: t('common.load_error'), text: t('common.load_error_hint'),
            action: {label: t('common.retry'), icon: 'refresh', onClick: 'loadScenarios()'},
        }));
        else if (reload) toast(e.message, 'bad');
        scRenderTrialRecovery();
        scDraftRefresh();
        return;
    }
    if (request !== scLoadSeq) return;
    S.scenariosError = false;
    if (S.view === 'start' && window.startRender && S.scenariosLoaded) startRender();
    const sig = JSON.stringify(list);
    if (sig === scSig && !reload) {
        if (S.view === 'scen') scDraftRefresh();
        if (S.view === 'fleet' && window.fleetFirstTaskRender) fleetFirstTaskRender();
        return;
    }
    scSig = sig;
    // Keep an active card on screen when a rename or insertion shifts page boundaries.
    // If the user is browsing elsewhere, keep their current page instead.
    const active = $('scCards')?.querySelector?.('.sc.on');
    const activeRect = active?.getBoundingClientRect?.();
    const listRect = activeRect && $('scList').getBoundingClientRect();
    const inView = activeRect && activeRect.bottom > listRect.top + ($('scTools')?.offsetHeight || 0)
        && activeRect.top < listRect.bottom;
    // A changed run counter alone must not replace the visible steps with a loader.
    scRecipeSeq++;
    const current = list.find(s=>s.key === S.scenario);
    const previous = S.scenarios?.find(s=>s.key === S.scenario);
    const reusable = !reload && current && previous && current.editable
        && current.revision && current.revision === previous.revision && scRecipeCache.get(S.scenario);
    scRecipeCache.clear();
    if (reusable) scRecipeCache.set(S.scenario,reusable);
    S.scenarios = list;
    S.scenariosLoaded = true;
    if (S.view === 'schedule' && typeof renderSchedules === 'function') renderSchedules();
    if (S.view === 'fleet' && window.fleetFirstTaskRender) fleetFirstTaskRender();
    if (S.view === 'start' && window.startRender) startRender();

    if (!current) S.scenario = null;
    scRenderList(Boolean(active), true);
    scDraftRefresh();
    if (inView && !active.isConnected) scRevealCard($('scCards')?.querySelector?.('.sc.on'));

    document.querySelectorAll('[data-count="scen"]').forEach(el => setText(el, S.scenarios.length ? String(S.scenarios.length) : ''));

    renderParams();
    renderRunbar();
}

/* Поиск и фильтры: сценариев набегает много, а искать глазами по списку
   тяжело. Панель собирается один раз, чтобы набор текста не терял фокус;
   перерисовываются только карточки. */
const SC_FILTER = {q: '', kind: 'all', page:0};
const SC_PAGE_SIZE = 50;
const SC_TOOLS_FROM = 3;
const scKinds = () => [['all', t('scen.f_all')], ['bad', t('scen.f_bad')], ['mine', t('scen.f_mine')]];

// Use only the human-readable step summaries already supplied with the list.
// No recipe, account, selector or input value is fetched while typing.
const scText = value => String(value || '').toLocaleLowerCase().replaceAll('ё','е');
const scWords = () => scText(SC_FILTER.q.trim()).split(/\s+/).filter(Boolean);
const scSorts = () => [['alpha', t('scen.sort_alpha')], ['short', t('scen.sort_short')]];
const scFlatList = () => !!SC_FILTER.q.trim() || ['alpha','short'].includes(SC_FILTER.kind);

function scFindMatch(s, words) {
    const title = scText(s.name || s.key);
    if (!words.length || words.every(word => title.includes(word))) return {rank:0};
    const meta = scText([s.name,s.key,s.description,s.error].join(' '));
    const remaining = words.filter(word => !meta.includes(word));
    if (!remaining.length) return {rank:1};
    if (!Array.isArray(s.steps_text)) return null;
    const step = s.steps_text.findIndex(item => {
        const label = scText(item?.text);
        return remaining.every(word => label.includes(word));
    });
    return step >= 0 ? {rank:2,step} : null;
}

function scVisible(list) {
    const words = scWords();
    const found = [];
    for (const item of list) {
        if (SC_FILTER.kind === 'bad' && !(item.failed || item.error)) continue;
        if (SC_FILTER.kind === 'mine' && (item.template || item.command)) continue;
        if (!words.length) { found.push(item); continue; }
        const match = scFindMatch(item, words);
        if (match) found.push({item,rank:match.rank});
    }
    return words.length ? found.sort((a,b)=>a.rank-b.rank).map(row=>row.item) : found;
}

function scRevealCard(card) {
    if (!card?.getBoundingClientRect) return;
    const list = $('scList');
    if (!list.clientHeight) return;
    const rect = card.getBoundingClientRect();
    const bounds = list.getBoundingClientRect();
    const top = bounds.top + ($('scTools')?.offsetHeight || 0);
    if (rect.top < top || rect.height > bounds.bottom - top) list.scrollTop += rect.top - top;
    else if (rect.bottom > bounds.bottom) list.scrollTop += rect.bottom - bounds.bottom;
}

function scFilterChanged() {
    SC_FILTER.page = 0;
    $('scList').scrollTop = 0;
    const cleared = !SC_FILTER.q.trim() && SC_FILTER.kind === 'all';
    scRenderList(cleared);
    if (cleared) scRevealCard($('scCards')?.querySelector?.('.sc.on'));
}

function scRenderList(followSelection = false, chooseFirst = false) {
    const box = $('scList');
    if (!S.scenariosLoaded) return;   // заготовки из разметки стоят до первого ответа
    $('view-scen')?.classList.toggle('sc-empty', S.scenarios.length === 0);
    if (!S.scenarios.length) {
        Object.assign(SC_FILTER, {q:'', kind:'all', page:0});
        const resume = typeof startHasDraft === 'function' && startHasDraft();
        const available = S.devices?.some(d => d.online && !d.busy_job && d.enabled !== false && !d.lab_only && !d.lab_state_error && !S.hidden?.has(d.serial));
        setHTML(box, startPanel({
            image: 'assets/illustrations/farm-ready.png',
            title: t('scen.empty_title'),
            text: t('scen.empty_hint'),
            actions: [{label: t('welcome.templates'), icon: 'grid', onClick: "showView('gallery')"}],
            options: [
                {title: resume ? t('welcome.resume_ai') : t('scen.create_ai'), text: t('scen.create_ai_hint'), onClick: 'aiOpen()'},
                {title: t('scen.create_record'), text: available ? t('scen.create_record_hint') : t('welcome.record_hint'), onClick: "scenarioCreateChoose('record')"},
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
        SC_FILTER.page = 0;
        if ($('scTools')) box.innerHTML = '<div id="scCards"></div>';
    }
    if (tools && !$('scTools')) {
        box.innerHTML = `<div id="scTools">
            <label class="sc-search"><svg class="ic" aria-hidden="true"><use href="#i-search"/></svg>
                <input type="search" id="scQ" autocomplete="off" spellcheck="false" placeholder="${esc(t('scen.find_step'))}" aria-label="${esc(t('scen.find_step'))}"></label>
            <select id="scKind" aria-label="${esc(t('scen.list_view'))}" onchange="scSetKind(this.value)">${scKinds().map(([k,label])=>
                `<option value="${k}">${esc(label)}</option>`).join('')}
                <optgroup label="${esc(t('scen.list_order'))}">${scSorts().map(([k,label])=>
                    `<option value="${k}">${esc(label)}</option>`).join('')}</optgroup></select>
            <div class="sc-ranges" id="scRanges"></div>
            </div><div id="scCards"></div>`;
        $('scQ').addEventListener('keydown', ev => {
            if (ev.isComposing || ev.altKey || ev.metaKey || ev.ctrlKey) return;
            if (ev.key !== 'ArrowDown' && ev.key !== 'Enter') return;
            const first = $('scCards')?.querySelector('.sc');
            if (!first) return;
            ev.preventDefault();
            first.focus({preventScroll:true});
            scRevealCard(first);
            if (ev.key === 'Enter') first.click();
        });
        $('scQ').addEventListener('input', ev => {
            SC_FILTER.q = ev.target.value;
            scFilterChanged();
        });
    }
    if (!$('scCards')) box.innerHTML = '<div id="scCards"></div>';
    if ($('scKind')) $('scKind').value = SC_FILTER.kind;
    const matches = scOrdered(scVisible(S.scenarios));
    if (followSelection) {
        const selected = matches.findIndex(s=>s.key===S.scenario);
        if (selected >= 0) SC_FILTER.page = Math.floor(selected / SC_PAGE_SIZE);
    }
    SC_FILTER.page = Math.min(SC_FILTER.page,Math.max(0,Math.ceil(matches.length/SC_PAGE_SIZE)-1));
    const offset = SC_FILTER.page * SC_PAGE_SIZE;
    const shown = matches.slice(offset,offset+SC_PAGE_SIZE);
    if (chooseFirst && !S.scenario && shown.length) S.scenario = shown[0].key;
    if ($('scRanges')) setHTML($('scRanges'),scRangeHtml(matches.length,offset));
    setHTML($('scCards'), shown.length ? scListHtml(shown)
        : `<div class="search-empty">
           <img src="assets/illustrations/farm-phone-search-empty.png" alt="" width="96" height="96" loading="lazy" decoding="async">
           <h3>${esc(t('scen.nichego'))}</h3><p>${esc(t('scen.search_hint'))}</p>
           <button class="sm" onclick="scResetFilters()">${esc(t('jobs.reset_filters'))}</button></div>`);
    scRenderTrialRecovery();
}

function scRangeHtml(count,offset) {
    const total = S.scenarios.length;
    const result = t('scale.count',{n:count,total});
    if (count <= SC_PAGE_SIZE) return count < total ? `<small role="status">${esc(result)}</small>` : '';
    const options = [];
    for (let i=0;i<count;i+=SC_PAGE_SIZE) {
        options.push(`<option value="${i/SC_PAGE_SIZE}"${i===offset?' selected':''}>${i+1}–${Math.min(count,i+SC_PAGE_SIZE)}</option>`);
    }
    return `<small role="status">${esc(result)}</small><select id="scPage" aria-label="${esc(t('scale.range'))}" onchange="scPageChange(this.value)">${options.join('')}</select>`;
}
// Arrow navigation never opens a scenario or launches a job. Enter and
// Space are handled by the shared data-kbd action in core.js.
function scMoveFocus(ev) {
    if (ev.altKey || ev.metaKey || ev.ctrlKey || ev.isComposing || ev.defaultPrevented) return;
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End', 'Escape'].includes(ev.key)) return;
    const cards = [...document.querySelectorAll('#scCards .sc')];
    const current = cards.indexOf(ev.currentTarget);
    if (current < 0) return;
    if (ev.key === 'Escape' || (ev.key === 'ArrowUp' && !current && !SC_FILTER.page)) {
        if ($('scQ')) { ev.preventDefault(); $('scQ').focus({preventScroll:true}); }
        return;
    }
    ev.preventDefault();
    const last = scVisible(S.scenarios).length - 1;
    const next = ev.key === 'Home' ? 0 : ev.key === 'End' ? last
        : SC_FILTER.page * SC_PAGE_SIZE + current + (ev.key === 'ArrowUp' ? -1 : 1);
    if (next < 0 || next > last) return;
    const page = Math.floor(next / SC_PAGE_SIZE);
    if (SC_FILTER.page !== page) {
        SC_FILTER.page = page;
        scRenderList();
    }
    const card = document.querySelectorAll('#scCards .sc')[next % SC_PAGE_SIZE];
    card?.focus({preventScroll:true});
    scRevealCard(card);
}

function scPageChange(value) {
    SC_FILTER.page = Number(value);
    $('scList').scrollTop = 0;
    scRenderList();
    $('scPage')?.focus({preventScroll:true});
}
function scResetFilters(focusInput = true) {
    SC_FILTER.q = '';
    SC_FILTER.kind = 'all';
    const input = $('scQ');
    if (input) input.value = '';
    scFilterChanged();
    if (focusInput) input?.focus({preventScroll:true});
}

function scSetKind(kind) {
    SC_FILTER.kind = kind;
    scFilterChanged();
}

/* Готовые шаблоны (TEMPLATE = True в файле: прогрев и т.п.) — отдельной
   группой сверху: их запускают чаще всего и без правки. Порядок карточек
   в DOM = scOrdered, на нём держится выделение в pickScenario. */
function scOrdered(list) {
    if (SC_FILTER.kind === 'alpha') {
        const names = new Intl.Collator('ru',{numeric:true,sensitivity:'base'});
        return [...list].sort((a,b)=>names.compare(a.name || a.key,b.name || b.key));
    }
    if (SC_FILTER.kind === 'short') {
        return [...list].sort((a,b)=>(a.steps ?? Infinity)-(b.steps ?? Infinity));
    }
    if (scFlatList()) return list;
    return list.filter(s => s.template).concat(list.filter(s => s.command && !s.template),
        list.filter(s => !s.template && !s.command));
}

function scListHtml(list) {
    if (scFlatList()) return list.map(scenarioCard).join('');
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
    const passed = scenario.passed || 0;
    const total = passed + (scenario.failed || 0);
    const bits = [];
    if (total) {
        const tone = scenario.failed ? (passed ? 'warn' : 'bad') : '';
        const hint = `Без сбоя: ${passed} из ${total} запусков · все версии`;
        bits.push(`<span class="hp${tone ? ' ' + tone : ''}" title="${esc(hint)}">${esc(t('scen.results',{passed,total}))}</span>`);
    }
    if (scenario.uncovered) {
        bits.push(`<span class="hp warn">${esc(t('scen.missing',{n:scenario.uncovered}))}</span>`);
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
    const description = scenario.description ? scDescription(scenario.description) : '';
    const dated = scenario.recorded && /^записан [\d.]+$/.test(description);
    const name = scenario.name?.trim() || scenario.key;
    const problem = scenario.error || scenario.failed || scenario.uncovered;
    const icon = scenario.error ? 'alert-circle' : scenario.template ? 'grid' : scenario.command ? 'play'
        : scenario.branches ? 'layers' : scenario.recorded ? 'record' : 'list-checks';
    const match = SC_FILTER.q.trim() && scFindMatch(scenario, scWords());
    const step = match?.step;
    const key = scenario.key;
    const pick = /^[a-z0-9._-]+$/i.test(key) ? `pickScenario('${key}')` : 'pickScenario(this.dataset.key)';
    return `<div class="sc ${S.scenario === key ? 'on' : ''}" data-kbd tabindex="0" role="button"
         data-key="${esc(key)}" data-tone="${scenario.error ? 'bad' : problem ? 'warn' : 'normal'}"
         onkeydown="scMoveFocus(event)" aria-pressed="${S.scenario === key}"
         onclick="${pick}">
    <span class="sc-type" aria-hidden="true"><svg class="ic"><use href="#i-${icon}"/></svg></span>
    <div class="sc-summary">
        <div class="nm"><span title="${esc(name)}">${esc(name)}</span></div>
        <div class="sc-facts">${scenarioStructure(scenario)}${dated ? `<span>${esc(description.slice(8))}</span>` : ''}</div>
        ${scenario.error ? `<div class="er">${esc(t('scen.list_problem'))}</div>` : scenarioHealth(scenario)}
        ${step != null ? `<div class="sc-hit"><b>${esc(t('scen.match_step',{n:step+1}))}</b> · ${esc(scenario.steps_text[step].text)}</div>`
            : description && !dated && description !== name && !scenario.error ? `<div class="ds">${esc(description)}</div>` : ''}
    </div>
    <svg class="ic sc-arrow" aria-hidden="true"><use href="#i-right"/></svg>
  </div>`;
}

function deleteScenario(key, onDeleted) {
    const name = ((S.scenarios || []).find(s => s.key === key) || {}).name || key;
    confirmModal('Удалить сценарий?',
        `<p>«${esc(name)}» и все его версии удалятся без возврата.</p>`,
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

// The compact layout replaces the list with a card. Give that transition
// its own history entry without serializing phone names or recipe contents.
function scOnNarrowList() {
    return S.view === 'scen' && typeof window !== 'undefined' && window.location?.hash === '#scen'
        && window.matchMedia?.('(max-width: 900px)').matches;
}

function pickScenario(key, openDetail = true, fromHistory = false) {
    if (openDetail && !fromHistory && scOnNarrowList()) {
        const method = history.state?.scCard ? 'replaceState' : 'pushState';
        history[method]({...history.state, scCard:key}, '', '#scen');
    }
    S.scenario = key;
    if (openDetail) SC_DETAIL.mobileOpen = true;
    renderParams(openDetail);
    let index = scOrdered(scVisible(S.scenarios)).findIndex(s => s.key === key);
    if (index < 0 && S.scenarios.some(s=>s.key === key)) {
        scResetFilters(false);
        index = scOrdered(S.scenarios).findIndex(s=>s.key===key);
    }
    if (index >= 0 && SC_FILTER.page !== Math.floor(index / SC_PAGE_SIZE)) {
        SC_FILTER.page = Math.floor(index / SC_PAGE_SIZE);
        scRenderList();
    }
    const cards = document.querySelectorAll('#scList .sc');
    cards.forEach(el => {
        el.classList.remove('on');
        el.setAttribute('aria-pressed', 'false');
    });
    index %= SC_PAGE_SIZE;
    if (cards[index]) {
        cards[index].classList.add('on');
        cards[index].setAttribute('aria-pressed', 'true');
        scRevealCard(cards[index]);
    }
}

if (typeof window !== 'undefined') window.addEventListener?.('popstate', ev => {
    if (!scOnNarrowList() || $('view-scen')?.classList.contains('ai-on')) return;
    const key = ev.state?.scCard;
    if (key && S.scenarios.some(s=>s.key===key)) pickScenario(key, true, true);
    else if (SC_DETAIL.mobileOpen) scShowList(true);
});

function scShowList(fromHistory = false) {
    if (!fromHistory && scOnNarrowList() && history.state?.scCard) return history.back();
    SC_DETAIL.mobileOpen = false;
    $('view-scen').classList.remove('sc-detail-open');
    const target = document.querySelector('#scList .sc.on') || $('scQ')
        || document.querySelector('#scList .sc');
    target?.focus({preventScroll: true});
    if (target?.classList.contains('sc')) scRevealCard(target);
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
    if (spec.type === 'textarea' || /[\r\n]/.test(String(value ?? '')) || /^(caption|post_text)(?:_\d+)?$/.test(name)) {
        return `<textarea id="p_${name}" rows="4"
                 placeholder="${esc(spec.placeholder || '')}">
${esc(value)}</textarea>`;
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
        let val = el.tagName === 'TEXTAREA' ? el.value : el.value === 'true' ? true : el.value === 'false' ? false : el.value;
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
        bits.push(`<span>Без сбоя: ${sc.passed} из ${sc.passed + sc.failed} запусков · все версии`
            + (sc.failed ? ` · <b class="bad">${sc.failed} ${declOfNum(sc.failed, ['сбой', 'сбоя', 'сбоев'])}</b>` : '') + '</span>');
    }
    bits.push('<span id="scArchive"></span>');
    return `<div class="sc-meta">${bits.join('')}</div>`;
}

/* Запуск — в окне запуска (rundialog.js): там же параметры, кто
   запускает и проверка готовности. Здесь только вход в него. */
function scRunBarHtml(key, editable, recorded = false) {
    return `<div class="sc-acts">
      <button class="primary" onclick="openRunDialog({scenario: '${esc(key)}'})">
         <svg class="ic" aria-hidden="true"><use href="#i-play"/></svg>Запустить</button>
      ${editable ? `<button onclick="editScenario('${esc(key)}')"><svg class="ic" aria-hidden="true"><use href="#i-pencil"/></svg>Изменить</button>` : ''}
      ${recorded ? `<details class="recmore sc-extra">
        <summary class="btn sm">Ещё</summary>
        <div class="recmore-pop" onclick="if(event.target.closest('button'))this.closest('details').open=false">
          ${editable ? `<button type="button" class="sm ghost" onclick="storyExport(this)" data-key="${esc(key)}"><svg class="ic" aria-hidden="true"><use href="#i-download"/></svg>${esc(t('share.export'))}</button>` : ''}
          ${typeof scHistoryOpen === 'function' ? '<button class="sm ghost" onclick="scHistoryOpen()"><svg class="ic" aria-hidden="true"><use href="#i-layers"/></svg>Версии сценария</button>' : ''}
          <button class="sm ghost danger sc-delete" aria-label="${esc(t('scen.delete_label'))}" title="${esc(t('scen.delete_label'))}" onclick="deleteScenario('${esc(key)}')"><svg class="ic" aria-hidden="true"><use href="#i-trash"/></svg>Удалить</button>
        </div></details>` : ''}
    </div>`;
}

function renderParams(focusDetail = false) {
    const scenario = S.scenarios.find(s => s.key === S.scenario);
    const box = $('scParams');
    if (!scenario) SC_DETAIL.mobileOpen = false;
    $('view-scen')?.classList.toggle('sc-detail-open', SC_DETAIL.mobileOpen);
    if (!scenario) {
        SC_DETAIL.key = null;
        setHTML(box, '');
        for (const id of ['scSteps', 'scPopups', 'scSituations']) {
            const details = $(id);
            if (details) {
                details.hidden = true;
                if (id === 'scSteps') details._stepsReady = false;
                setHTML(details, '');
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
    if (SC_DETAIL.tab === 'params' && !settings) SC_DETAIL.tab = 'content';
    setHTML(box, `<button type="button" class="sm ghost sc-list-back" onclick="scShowList()"><svg class="ic" aria-hidden="true"><use href="#i-back"/></svg>К списку сценариев</button>
      <div class="sc-detail-head"><div><div class="sc-heading"><h3>${esc(scenario.name?.trim() || scenario.key)}</h3></div>${scMeta(scenario)}</div>${scRunBarHtml(scenario.key, scenario.editable, scenario.recorded)}</div>
      <div class="sc-detail-nav"${settings || compatibility ? '' : ' hidden'} role="group" aria-label="Сведения о сценарии">
        <button type="button" data-sc-tab="content" aria-pressed="${SC_DETAIL.tab === 'content'}" onclick="scSetDetailTab('content')">Содержание${scenario.steps != null ? `<span>${scenario.steps}</span>` : ''}</button>
        ${settings ? `<button type="button" data-sc-tab="params" aria-pressed="${SC_DETAIL.tab === 'params'}" onclick="scSetDetailTab('params')">Параметры<span>${paramSpecs(scenario).length}</span></button>` : ''}
        ${compatibility ? `<button type="button" data-sc-tab="checks" aria-pressed="${SC_DETAIL.tab === 'checks'}" onclick="scSetDetailTab('checks')" aria-label="Проверки на телефонах">Проверки<span class="sc-checks-suffix"> на телефонах</span></button>` : ''}
      </div>
      <div id="scContent" class="sc-content"${SC_DETAIL.tab === 'content' ? '' : ' hidden'}>${what}</div>
      ${settings ? `<section id="scSettings" class="sc-settings"${SC_DETAIL.tab === 'params' ? '' : ' hidden'}>${settings}</section>` : ''}${compatibility}`);
    if(typeof scArchiveMount==='function') scArchiveMount(scenario);
    scSetDetailTab(SC_DETAIL.tab);
    if (focusDetail && S.view === 'scen' && window.matchMedia('(max-width: 900px)').matches) {
        box.closest('.sc-detail').scrollTop = 0;
        box.querySelector('.sc-list-back').focus({preventScroll: true});
    }
    const hit = focusDetail && SC_FILTER.q.trim() ? scFindMatch(scenario, scWords())?.step : null;
    renderScenarioSteps(scenario, hit);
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
function scStepText(step, previous, params) {
    const stage = step.stage;
    const heading = stage?.title && (!stage.id || stage.id !== previous?.stage?.id)
        ? `<strong class="sc-stage-name">${esc(stage.title)}</strong>` : '';
    const label = recLabel(step);
    const value = step.args?.value;
    if (step.kind !== 'type' || step.args.account || typeof value !== 'string' || !value || !label.includes(value)) {
        return heading + esc(label);
    }
    const text = params?.[step.param]?.default ?? value;
    const title = step.args.clear ? t('scen.clear_type') : t('scen.type_text');
    const action = heading && !step.args.clear ? '' : `<span class="sc-text-action">${esc(title)}</span>`;
    return `${heading}${action}
        <span class="sc-saved-copy"><span>${esc(text)}</span>
          <button type="button" class="sm ghost" onclick="scCopyText(this)" aria-label="${esc(t('scen.copy_text'))}" title="${esc(t('scen.copy_text'))}">
            <svg class="ic" aria-hidden="true"><use href="#i-copy"/></svg>
          </button>
        </span>`;
}

async function scCopyText(button) {
    const text = button.previousElementSibling.textContent;
    try {
        await navigator.clipboard.writeText(text);
        toast(t('scen.copied_text'), 'ok');
    } catch {
        if (button.isConnected) window.getSelection()?.selectAllChildren(button.previousElementSibling);
        toast(t('scen.copy_by_hand'), 'bad');
    }
}

// Search the rendered, already redacted labels. Keep surrounding branches and step numbers intact.
function scPreviewMatches(labels, query) {
    const text = scText(query.trim());
    const number = text.match(/^(?:#|№)?\s*(\d+)$/);
    if (number) {
        const index = Number(number[1]) - 1;
        return index >= 0 && index < labels.length ? [index] : [];
    }
    const terms = text.split(/\s+/);
    return labels.flatMap((label, i) => terms.every(word => label.includes(word)) ? [i] : []);
}

function scStepNavigator() {
    const placeholder = esc(t('scen.jump_search'));
    return `<div class="sc-step-nav" role="group" aria-label="${placeholder}">
      <input id="scStepSearch" type="search" autocomplete="off" placeholder="${placeholder}" aria-label="${placeholder}">
      <span role="status" aria-live="polite"></span>
      ${[-1,1].map(n => `<button type="button" class="sm ghost" data-jump="${n}">
        <svg class="ic" aria-hidden="true"><use href="#i-down"/></svg></button>`).join('')}
    </div>`;
}

function scBindStepNavigator(box, summaries = []) {
    const bar = box.querySelector?.('.sc-step-nav');
    if (!bar || bar.onkeydown) return;
    const input = bar.querySelector('input'), counter = bar.querySelector('[role=status]');
    const rows = [...box.querySelectorAll('.sc-steps > li')];
    const labels = rows.map((row,i) => scText(row.textContent + ' ' +
        (summaries?.length === rows.length ? summaries[i]?.text || '' : '')).replace(/\s+/g,' '));
    const stages = rows.flatMap((row, i) => row.querySelector('.sc-stage-name') ? [i] : []);
    if (stages.length && stages[0] !== 0) stages.unshift(0);
    const grouped = stages.length > 1;
    const defaults = grouped ? stages : rows.map((_,i) => i);
    const arrows = [...bar.querySelectorAll('[data-jump]')];
    const pane = box.closest('.sc-detail');
    let matches = defaults, current = -1, active = null;
    function jump(delta = 0) {
        const searching = !!input.value.trim();
        if (!delta) {
            matches = searching ? scPreviewMatches(labels, input.value) : defaults;
            current = searching && matches.length ? 0 : -1;
        } else if (matches.length) {
            current = current < 0 ? (delta > 0 ? 0 : matches.length-1)
                : (current + delta + matches.length) % matches.length;
        }
        active?.removeAttribute('aria-current');
        active = rows[matches[current]];
        const directions = searching ? [t('scen.jump_prev_match'),t('scen.jump_next_match')]
            : grouped ? [t('scen.jump_prev_stage'),t('scen.jump_next_stage')]
            : [t('scen.jump_prev_step'),t('scen.jump_next_step')];
        const text = !matches.length ? t('scen.jump_empty') : current >= 0 ? (current + 1)+' / '+matches.length
            : grouped ? t('editor.stage_count',{n:matches.length}) : t('scen.jump_steps',{n:matches.length});
        counter.textContent = text;
        for (const arrow of arrows) {
            arrow.title = directions[arrow.dataset.jump === '-1' ? 0 : 1];
            arrow.setAttribute('aria-label', arrow.title);
            arrow.disabled = matches.length < 2;
        }
        if (!active) return;
        active.setAttribute('aria-current','step');
        const rect = active.getBoundingClientRect(), viewport = pane.getBoundingClientRect();
        const top = viewport.top + bar.offsetHeight + 8;
        if (rect.top < top || rect.bottom > viewport.bottom) pane.scrollTop += rect.top - top;
    }
    input.oninput = () => jump();
    bar.onkeydown = event => {
        if (event.target !== input || event.isComposing || event.key !== 'Enter') return;
        event.preventDefault();
        jump(event.shiftKey ? -1 : 1);
    };
    arrows.forEach(button => button.onclick = () => jump(Number(button.dataset.jump)));
    jump();
}

async function renderScenarioSteps(scenario, hit = null) {
    const box = $('scSteps');
    if (!box) return;
    const request = ++scRecipeSeq;
    // A loader is useful only before the first result for the current scenario.
    // Keep its rendered DOM during refresh even when the API has no revision.
    if (box._scenarioKey !== scenario.key || !scenario.editable) {
        if (box._scenarioKey !== scenario.key) {
            box._html = null;
            const pane = box.closest?.('.sc-detail');
            if (pane) pane.scrollTop = 0;
        }
        box._scenarioKey = scenario.key;
        for (const id of ['scSituations', 'scPopups']) {
            const panel = $(id);
            if (panel) { panel.hidden = true; panel.innerHTML = ''; panel._html = null; }
        }
        box._stepsReady = false;
    }
    if (!scenario.editable) {
        box.hidden = true;
        setHTML(box, '');
        if (typeof POP !== 'undefined') POP.scenKey = null;
        return;
    }
    if (window.popScenarioLoad) popScenarioLoad(scenario.key);
    let recipe = scRecipeCache.get(scenario.key);
    try {
        if (!recipe) {
            box.hidden = false;
            if (!box._stepsReady) setHTML(box, `<p role="status">${esc(t('scen.steps_loading'))}</p>`);
            recipe = await api('/api/recorder/recipe/' + encodeURIComponent(scenario.key));
            if (request !== scRecipeSeq) return;
            scRecipeCache.set(scenario.key, recipe);
        }
    } catch (e) {
        if (request === scRecipeSeq && S.scenario === scenario.key) {
            box.hidden = false;
            box._stepsReady = false;
            setHTML(box, `<div role="alert"><p>${esc(t('common.load_error'))}: ${esc(e.message)}</p>
                <button class="sm" onclick="scRetrySteps()">${esc(t('common.retry'))}</button></div>`);
        }
        return;
    }
    if (S.scenario !== scenario.key) return;   // пока грузили, выбрали другой
    const steps = (recipe.steps || []).map(st => Object.assign({args: {}}, st));
    const depth = scStepDepths(steps);
    box._stepsReady = true;
    box.hidden = false;
    const history=!scenario.recorded && typeof scHistoryOpen === 'function';
    const showCount=history || scenario.steps == null || scenario.steps !== steps.length;
    const navigate=steps.length >= 7 || steps.filter((st,i)=>st.stage?.title && st.stage.id!==steps[i-1]?.stage?.id).length>1;
    setHTML(box, `${showCount?`<div class="sc-steps-head"><h3>Шаги · ${steps.length}</h3>
      ${history ? '<button class="sm ghost" onclick="scHistoryOpen()">Версии</button>' : ''}</div>`:''}
      ${navigate ? scStepNavigator() : ''}
      <ol class="sc-steps">${steps.map((st, i) => {
          const head = !!BLOCK_KINDS[st.kind];
          const cls = (head ? `blk k-${st.kind}` : st.kind === 'sleep' ? 'wait' : '')
              + (depth[i] ? ' in' : '');
          return `<li class="${cls}" style="--d:${depth[i]}">
            <span class="sc-vis">${scStepVisual(st, recipe.assets || {})}</span>
            <span class="sc-lbl">${scStepText(st, steps[i-1], recipe.params)}</span></li>`;
      }).join('')}</ol>`);
    if (navigate) scBindStepNavigator(box,scenario.steps_text);
    // The textual summary can omit internal steps. Only jump when numbering agrees.
    if (Number.isInteger(hit) && scenario.steps_text?.length === steps.length && SC_DETAIL.tab === 'content') {
        const input = box.querySelector?.('#scStepSearch');
        if (input) {
            input.value = String(hit + 1);
            input.oninput();
        } else {
            const row = box.querySelectorAll?.('.sc-steps > li')[hit];
            box.querySelector?.('[aria-current="step"]')?.removeAttribute('aria-current');
            row?.setAttribute('aria-current','step');
            row?.scrollIntoView({block:'nearest'});
        }
    }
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
        const path = Array.isArray(a.path) ? a.path.slice(0, 16)
            .filter(pair => Array.isArray(pair) && pair.length === 2 && pair.every(v => num(v) && v >= 0 && v <= 1))
            .map(([x,y]) => [x * 24, y * 44]) : [];
        const [cx, cy] = path.at(-1) || [x1, y1];
        const ang = Math.atan2(y2 - cy, x2 - cx);
        const points = [[x1,y1], ...path, [x2,y2]].map(([x,y]) => x.toFixed(1) + ',' + y.toFixed(1)).join(' ');
        const tip = s => `${(x2 - 7 * Math.cos(ang + s)).toFixed(1)},${(y2 - 7 * Math.sin(ang + s)).toFixed(1)}`;
        return phone(`<polyline points="${points}" class="sv-arrow"/>
            <polyline points="${tip(.6)} ${x2.toFixed(1)},${y2.toFixed(1)} ${tip(-.6)}" class="sv-arrow"/>`);
    }
    return `<svg class="ic" aria-hidden="true"><use href="#i-${esc(schIcon(st)[1])}"/></svg>`;
}
