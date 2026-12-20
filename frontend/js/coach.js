'use strict';

/* Подсказки по экрану: экран темнеет, нужная часть подсвечена, рядом —
   карточка «что это и зачем». Открываются только по кнопке помощи,
   никогда не прерывают работу автоматически.

   Шаг, чьего элемента сейчас нет на экране (нет выбранных телефонов, пустой
   список), молча пропускается — подсвечивать пустоту хуже, чем промолчать.
   Тексты — литералами t('…') внутри функций: так их видит тест строк. */

const COACH_SEEN_KEY = 'farm.coach.seen';   // localStorage: экраны, где тур уже был — навсегда
const COACH_AUTO_KEY = 'farm.coach.auto';   // sessionStorage: сам тур за сессию уже показан
const COACH_OFF_KEY = 'farm.onb.off';       // общий с onboarding.js «больше не показывать»
const COACH = {key: '', steps: [], i: 0, opener: null, raf: 0, lastScreen: ''};

const COACH_TOURS = {
    repair: () => [
        {sel:'#rpChoose #rpSearch', title:t('coach.pick_t'),text:t('coach.pick')},
        {sel:'#rpChoose .rp-options',title:t('coach.teach_t'),text:t('coach.teach')},
        {sel:'#rpDiff .rp-new',title:t('coach.proof_t'),text:t('coach.proof')},
        {sel:'#rpPersist',up:'.rp-persist',title:t('coach.once_t'),text:t('coach.once')},
    ],
    boundaries: () => [
        {sel:'.stage-arrange .stage-name input',title:t('coach.group_t'),text:t('coach.group')},
        {sel:'.stage-arrange [data-boundary]',title:t('coach.boundary_t'),text:t('coach.boundary')},
        {sel:'#stageApply',title:t('coach.apply_t'),text:t('coach.apply')},
    ],
    create: () => [
        {sel:'.scenario-create',title:t('coach.scen_new_t'),text:t('coach.scen_new')},
        {sel:'.scenario-create [data-create="record"]',title:t('scen.create_record'),text:t('coach.show_phone')},
    ],
    start: () => [
        {sel: '#startTask', title: t('coach.start_task_t'), text: t('coach.start_task')},
        {sel: '#startContent .start-actions .primary', title: t('coach.start_next_t'), text: t('coach.start_next')},
    ],
    ai: () => [
        {sel: '#aiWiz [data-in="task"]', title: t('coach.ai_task_t'), text: t('coach.ai_task')},
        {sel: '#aiWiz [data-act="draft"]', title: t('coach.ai_draft_t'), text: t('coach.ai_draft')},
        {sel: '#aiWiz [data-act="answer"]', title: t('coach.ai_answers_t'), text: t('coach.ai_answers')},
        {sel: '#aiWiz .ai-steps > li', part: true, title: t('coach.ai_steps_t'), text: t('coach.ai_steps')},
        {sel: '#aiWiz .ai-expected', part: true, title: t('coach.ai_expected_t'), text: t('coach.ai_expected')},
        {sel: '#aiWiz .ai-stage-actions [data-act="stage"][data-i="2"]', title: t('coach.ai_check_t'), text: t('coach.ai_check')},
        {sel: '#aiWiz .ai-phones .ai-ph', title: t('coach.ai_phone_t'), text: t('coach.ai_phone')},
        {sel: '#aiWiz [data-act="run"]', title: t('coach.ai_run_t'), text: t('coach.ai_run')},
        {sel: '#aiWiz .ai-expected-summary', part: true, title: t('coach.ai_result_t'), text: t('coach.ai_result')},
        {sel: '#aiWiz [data-act="analyze"]', title: t('coach.ai_analyze_t'), text: t('coach.ai_analyze')},
        {sel: '#aiWiz [data-act="farm"]', title: t('coach.ai_farm_t'), text: t('coach.ai_farm')},
    ],
    gallery: () => [
        {sel: '#galSearch', title: t('coach.gallery_search_t'), text: t('coach.gallery_search')},
        {sel: '#galList .gal-card:not(.gal-skel)', part: true, title: t('coach.gallery_card_t'), text: t('coach.gallery_card')},
    ],
    schedule: () => [
        {sel:'#schList .start-actions .primary',title:t('schedule.first_title'),text:t('schedule.first_help')},
        {sel: '#btnSchNew', title: t('coach.schedule_new_t'), text: t('coach.schedule_new')},
        {sel: '#schList .sch-card', part: true, title: t('coach.schedule_card_t'), text: t('coach.schedule_card')},
    ],
    apps: () => [
        {sel: ['#btnApkAdd', '#apkList .apk-empty button[onclick="apkPick()"]'], title: t('coach.apps_add_t'), text: t('coach.apps_add')},
        {sel: '#apkList .apk-row', part: true, title: t('coach.apps_file_t'), text: t('coach.apps_file')},
    ],
    fleet: () => [
        {sel: '#fleetStats', title: t('coach.fleet_kpi_t'), text: t('coach.fleet_kpi')},
        {sel: '#devSearch', up: '.find', title: t('coach.fleet_search_t'), text: t('coach.fleet_search')},
        {sel: '#fleet .tile', title: t('coach.fleet_tile_t'), text: t('coach.fleet_tile')},
        {sel: '#selAllLabel', up: 'button', title: t('coach.fleet_select_t'), text: t('coach.fleet_select')},
        {sel: '#runbar', title: t('coach.fleet_bar_t'), text: t('coach.fleet_bar')},
        {sel:'#fleetEmpty .welcome-methods .primary',title:t('fleet.empty_title'),text:t('welcome.subtitle')},
    ],
    pult: () => [
        {sel: '#screen', title: t('coach.pult_screen_t'), text: t('coach.pult_screen')},
        {sel: '#pultDock', title: t('coach.pult_keys_t'), text: t('coach.pult_keys')},
        {sel: '#pultApps button', title: t('coach.pult_apps_t'), text: t('coach.pult_apps')},
        {sel: '#pult #padText', title: t('coach.pult_text_t'), text: t('coach.pult_text')},
        {sel: '.pult-files', title: t('coach.pult_files_t'), text: t('coach.pult_files')},
        {sel: '#btnRecBegin', title: t('coach.pult_rec_t'), text: t('coach.pult_rec')},
    ],
    builder: () => [
        {sel: '.stage-structure button', title:t('coach.structure_t'),text:t('coach.structure')},
        {sel: '#btnRecStart', title: t('coach.build_rec_t'), text: t('coach.build_rec')},
        {sel: ['#recSteps:has(.rs)', '#recScheme:has(.gr-node)'], part: true, title: t('coach.build_steps_t'), text: t('coach.build_steps')},
        {sel: '#recSteps .rs', title: t('coach.build_one_t'), text: t('coach.build_one')},
        {sel: 'button[onclick="recLibOpen()"]', title: t('coach.build_add_t'), text: t('coach.build_add')},
        {sel: '#btnRecRun', title: t('coach.build_check_t'), text: t('coach.build_check')},
        {sel: '#btnRecSituations', title: t('coach.pop_head_t'), text: t('coach.build_popups')},
        {sel: '#btnRecSave', title: t('coach.build_save_t'), text: t('coach.build_save')},
    ],
    scen: () => [
        {sel:'#scList .welcome-formats',title:t('welcome.create'),text:t('welcome.social')},
        {sel: '#scList .sc', part: true, title: t('coach.scen_list_t'), text: t('coach.scen_list')},
        {sel:'#storyImportEmpty',title:t('share.from_file'),text:t('coach.import_file')},
        {sel: '#btnScenQuickRecord', title: t('coach.scen_new_t'), text: t('coach.scen_new')},
        {sel: '.sc-acts .sc-extra summary',title:t('share.export'),text:t('coach.export_file')},
        {sel: ['#scContent .sc-what', '#scSteps'], part: true, title: t('coach.scen_steps_t'), text: t('coach.scen_steps')},
    ],
    held: () => [
        {sel:'#view-jobs .held-bar .held-main[onclick*="jobRepairHold"]', title:t('coach.repair_t'),text:t('coach.repair')},
        {sel:'#view-jobs .held-bar summary',title:t('coach.more_t'),text:t('coach.more')},
    ],
    jobs: () => [
        {sel:'#jobList .start-actions .primary',title:t('jobs.first_title'),text:t('jobs.first_text')},
        {sel:'#jobSearch',up:'.jobs-search',title:t('coach.jobs_search_t'),text:t('coach.jobs_search')},
        {sel:'#jobStatusFilter',title:t('coach.jobs_filter_t'),text:t('coach.jobs_filter')},
        {sel:'#queueForecast > summary',title:t('coach.jobs_queue_t'),text:t('coach.jobs_queue')},
        {sel: '#jobList .rgroup .rg-head', title: t('coach.jobs_group_t'), text: t('coach.jobs_group')},
        {sel: '#jobList .job', part: true, title: t('coach.jobs_list_t'), text: t('coach.jobs_list')},
        {sel:'#jobSummary',part:true,title:t('coach.jobs_result_t'),text:t('coach.jobs_result')},
        {sel:'.job-failure-diagnostics > summary',title:t('coach.jobs_details_t'),text:t('coach.jobs_details')},
        {sel: '#btnCancelAll', title: t('coach.jobs_stop_t'), text: t('coach.jobs_stop')},
    ],
    deviations: () => [
        {sel:'#dvnList .start-actions .primary',title:t('section.deviations'),text:t('problems.empty_hint')},
        {sel: '#dvnKinds summary', title: t('coach.dvn_kinds_t'), text: t('coach.dvn_kinds')},
        {sel: '#dvnList .dvn', part: true, title: t('coach.dvn_list_t'), text: t('coach.dvn_list')},
    ],
    accounts: () => [
        {sel:'#accList .start-actions .primary',title:t('accounts.pusto_title'),text:t('accounts.pusto_text')},
        {sel:'#accSearch',up:'.acc-search',title:t('coach.acc_search_t'),text:t('coach.acc_search')},
        {sel:'#accStatusFilter',part:true,title:t('coach.acc_filter_t'),text:t('coach.acc_filter')},
        {sel: '#btnAccAdd', title: t('coach.acc_add_t'), text: t('coach.acc_add')},
        {sel: '#accDetail .acc-binding-button', title: t('coach.acc_bind_t'), text: t('coach.acc_bind')},
        {sel: '#accList .acc-item-open', part: true, title: t('coach.acc_list_t'), text: t('coach.acc_list')},
    ],
    /* Подсказки для отдельных инструментов. */
    popups: () => [
        {sel: '#recSide .pop-head', title: t('coach.pop_head_t'), text: t('coach.pop_head')},
        {sel: '#recSide .pop-rule', title: t('coach.pop_rule_t'), text: t('coach.pop_rule')},
        {sel: '#recSide .pop-head .primary', title: t('coach.pop_new_t'), text: t('coach.pop_new')},
    ],
    how: () => [
        {sel: '#recSteps .how-mode', title: t('coach.how_mode_t'), text: t('coach.how_mode')},
        {sel: '#recSteps .how-list', part: true, title: t('coach.how_list_t'), text: t('coach.how_list')},
        {sel: '#recSteps .how-add .sm', title: t('coach.how_add_t'), text: t('coach.how_add')},
    ],
    scenpop: () => [
        {sel: '#scPopups .pop-head', title: t('coach.scenpop_t'), text: t('coach.scenpop')},
        {sel: '#scPopups .live-switch', title: t('coach.scenpop_sw_t'), text: t('coach.scenpop_sw')},
    ],
    run: () => [
        {sel: '#rdScen', title: t('coach.run_scen_t'), text: t('coach.run_scen')},
        {sel: '#rdWho', part: true, title: t('coach.run_who_t'), text: t('coach.run_who')},
        {sel: '#rdTrialRow', title: t('coach.run_trial_t'), text: t('coach.run_trial')},
        {sel: '#rdCheck:not(:empty)', part: true, title: t('coach.run_check_t'), text: t('coach.run_check')},
        {sel: '#rdGo', title: t('coach.run_go_t'), text: t('coach.run_go')},
    ],
};

/* Какие экраны уже показывали — помним навсегда: одно и то же дважды
   человеку не надо, «?» всегда покажет снова. */
function coachSession(value) {
    if (value === undefined) {
        const seen = window.store ? store.get(COACH_SEEN_KEY, []) : [];
        return Array.isArray(seen) ? seen : [];
    }
    if (window.store) store.set(COACH_SEEN_KEY, value);
}

/* Сам тур — не чаще одного за сессию, и не после приветствия: иначе подряд
   идут два «знакомства». Остальные ждут своего часа по «?». */
function coachAutoUsed(mark) {
    try {
        if (mark) sessionStorage.setItem(COACH_AUTO_KEY, '1');
        return !!sessionStorage.getItem(COACH_AUTO_KEY);
    } catch (e) {
        return false;
    }
}

function coachOff() {
    return !!(window.store && store.get(COACH_OFF_KEY, false));
}

/* Какой экран сейчас перед человеком — ключ тура или ''. */
function coachScreen(force) {
    const modal = $('modal');
    if (modal && modal.classList.contains('on')) {
        if (modal.querySelector?.('.repair-sheet .rp-workspace')) return 'repair';
        if (modal.querySelector?.('.stage-arrange')) return 'boundaries';
        if (modal.querySelector?.('.scenario-create')) return 'create';
        return ['rdScen', 'rdWho', 'rdGo'].some(id => {
            const el = $(id);
            return el && modal.contains(el) && coachVisible(el);
        }) ? 'run' : '';
    }
    if (S.view === 'jobs' && coachFind(COACH_TOURS.held()[0])) return 'held';
    if (S.view === 'scen' && coachVisible($('aiWiz'))) return 'ai';
    if (S.view === 'device') {
        if (!window.REC) return '';
        if (REC.on && !force) return '';   // идёт запись шагов — сами не мешаем, по «?» покажем
        return window.pultOn && pultOn() ? 'pult' : 'builder';
    }
    return COACH_TOURS[S.view] ? S.view : '';
}

function coachVisible(el) {
    if (!el || el.closest('[hidden], [inert]')) return false;
    const details = el.closest('details:not([open])');
    if (details && !el.closest('summary')) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 24 || r.height < 16) return false;   // точка-пустышка не в счёт
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none') return false;
    /* Тихие кнопки строки прозрачны до наведения — подсвечивать пустоту нельзя. */
    for (let n = el; n && n !== document.body; n = n.parentElement) {
        if (parseFloat(getComputedStyle(n).opacity) < .3) return false;
    }
    return true;
}

function coachFind(step) {
    const sels = Array.isArray(step.sel) ? step.sel : [step.sel];
    for (const sel of sels) {
        for (let el of document.querySelectorAll(sel)) {
            if (step.up) el = el.closest(step.up) || el;
            if (coachVisible(el)) return el;
        }
    }
    return null;
}

function coachStart(key, manual, auto) {
    const make = COACH_TOURS[key];
    if (!make || COACH.key || $('onb')) return false;
    const steps = make().filter(step => coachFind(step));
    if (!steps.length) return false;
    const seen = coachSession();
    if (!seen.includes(key)) coachSession([...seen, key]);
    if (auto) coachAutoUsed(true);
    COACH.key = key;
    COACH.steps = steps;
    COACH.i = 0;
    COACH.manual = !!manual;
    COACH.opener = document.activeElement?.closest?.('details:not([open])')?.querySelector('summary') || document.activeElement;
    const root = document.createElement('div');
    root.className = 'coach';
    root.id = 'coach';
    root.innerHTML = `<div class="coach-hole" aria-hidden="true"></div>
      <div class="coach-card" role="dialog" aria-modal="true" aria-labelledby="coachTitle"
           aria-describedby="coachText" tabindex="-1">
        <div class="coach-top"><span class="coach-n" id="coachN"></span>${manual && !$('modal')?.classList.contains('on')
            ? `<button class="coach-link" onclick="coachToWelcome()">${esc(t('coach.vse_o_ferme'))}</button>` : ''}</div>
        <h3 id="coachTitle"></h3>
        <p id="coachText"></p>
        <div class="coach-acts">
          <button class="sm ghost" onclick="coachClose()">${esc(t('coach.propustit'))}</button>
          <span class="sp"></span>
          <button class="sm" id="coachBack" onclick="coachGo(-1)">${esc(t('coach.nazad'))}</button>
          <button class="sm primary" id="coachNext" onclick="coachGo(1)"></button>
        </div>
      </div>`;
    document.body.appendChild(root);
    requestAnimationFrame(() => root.classList.add('on'));
    coachShow();
    return true;
}

function coachShow() {
    const step = COACH.steps[COACH.i];
    const el = step && coachFind(step);
    if (!el) {
        /* Элемент пропал (список перерисовали) — к следующему, а не в пустоту. */
        if (COACH.i < COACH.steps.length - 1) { COACH.i++; return coachShow(); }
        return coachClose();
    }
    COACH.el = el;
    el.scrollIntoView({block: 'nearest', inline: 'nearest', behavior: 'instant'});
    const last = COACH.i === COACH.steps.length - 1;
    setText($('coachN'), t('coach.schet', {n: COACH.i + 1, total: COACH.steps.length}));
    setText($('coachTitle'), step.title);
    setText($('coachText'), step.text);
    $('coachBack').hidden = COACH.i === 0;
    const skip = document.querySelector('.coach-acts .ghost');
    if (skip) skip.hidden = last;
    setText($('coachNext'), last ? t('coach.ponyatno') : t('coach.dalee'));
    coachPlace();
    if ($('coachNext')) $('coachNext').focus({preventScroll: true});
    requestAnimationFrame(() => { if (COACH.key) coachPlace(); });
}

const COACH_PAD = 6, COACH_GAP = 14, COACH_EDGE = 12;

/* A scroll pane can hide part of a target even when its DOM rectangle is
   large. Highlight only what the user can actually see. */
function coachTargetRect(el) {
    const raw = el.getBoundingClientRect();
    let left = raw.left, top = raw.top, right = raw.right, bottom = raw.bottom;
    for (let parent = el.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
        const style = getComputedStyle(parent), r = parent.getBoundingClientRect();
        if (/^(auto|scroll|hidden|clip)$/.test(style.overflowX)) {
            left = Math.max(left, r.left); right = Math.min(right, r.right);
        }
        if (/^(auto|scroll|hidden|clip)$/.test(style.overflowY)) {
            top = Math.max(top, r.top); bottom = Math.min(bottom, r.bottom);
        }
    }
    return {left, top, right, bottom, width: Math.max(0, right - left), height: Math.max(0, bottom - top)};
}

/* Вырез вокруг элемента и карточка рядом: снизу, если влезает, иначе
   сверху, иначе сбоку; всегда в пределах окна. */
function coachPlace() {
    const root = $('coach');
    if (!root || !COACH.el) return;
    if (!COACH.el.isConnected || !coachVisible(COACH.el)) {
        /* Список перерисовали или элемент исчез — ищем заново, иначе рамка висит в пустоте. */
        const again = coachFind(COACH.steps[COACH.i]);
        if (!again) return coachGo(1);
        COACH.el = again;
    }
    const r = coachTargetRect(COACH.el);
    const vw = innerWidth, vh = innerHeight;
    const hole = root.querySelector('.coach-hole');
    const x = Math.max(COACH_EDGE / 2, Math.min(vw - COACH_EDGE / 2, r.left - COACH_PAD));
    const y = Math.max(COACH_EDGE / 2, Math.min(vh - COACH_EDGE / 2, r.top - COACH_PAD));
    const w = Math.max(0, Math.min(vw - x - COACH_EDGE / 2, r.right + COACH_PAD - x));
    let h = Math.max(0, Math.min(vh - y - COACH_EDGE / 2, r.bottom + COACH_PAD - y));
    hole.hidden = !r.width || !r.height || !w || !h;
    root.style.background = hole.hidden ? 'var(--coach-scrim)' : '';
    /* Список на весь экран: рамка — только на верх (первые строки), иначе
       карточка ляжет поверх подсвеченного и читать нечего. */
    if (COACH.steps[COACH.i].part && r.height > vh * .5) h = Math.min(h, Math.round(vh * .4));
    Object.assign(hole.style, {left: x + 'px', top: y + 'px', width: w + 'px', height: h + 'px'});

    const card = root.querySelector('.coach-card');
    const cw = card.offsetWidth, ch = card.offsetHeight;
    let side, left, top;
    if (y + h + COACH_GAP + ch <= vh - COACH_EDGE) {
        side = 'below'; top = y + h + COACH_GAP;
    } else if (y - COACH_GAP - ch >= COACH_EDGE) {
        side = 'above'; top = y - COACH_GAP - ch;
    } else if (x + w + COACH_GAP + cw <= vw - COACH_EDGE) {
        side = 'right'; left = x + w + COACH_GAP;
    } else if (x - COACH_GAP - cw >= COACH_EDGE) {
        side = 'left'; left = x - COACH_GAP - cw;
    } else {
        side = 'inside'; top = vh - ch - COACH_EDGE * 2;   // элемент на весь экран
    }
    if (side === 'below' || side === 'above' || side === 'inside') {
        left = r.left + r.width / 2 - cw / 2;
    } else {
        top = r.top + r.height / 2 - ch / 2;
    }
    left = Math.max(COACH_EDGE, Math.min(vw - cw - COACH_EDGE, left));
    top = Math.max(COACH_EDGE, Math.min(vh - ch - COACH_EDGE, top));
    card.dataset.side = side;
    card.style.left = left + 'px';
    card.style.top = top + 'px';
    /* Стрелка смотрит на середину элемента, даже если карточку прижало к краю. */
    const ax = Math.max(18, Math.min(cw - 18, r.left + r.width / 2 - left));
    const ay = Math.max(18, Math.min(ch - 18, r.top + r.height / 2 - top));
    card.style.setProperty('--ax', ax + 'px');
    card.style.setProperty('--ay', ay + 'px');
}

function coachGo(dir) {
    const next = COACH.i + dir;
    if (next < 0) return;
    if (next >= COACH.steps.length) return coachClose();
    COACH.i = next;
    coachShow();
}

function coachClose() {
    cancelAnimationFrame(COACH.raf);
    const root = $('coach');
    if (root) root.remove();
    COACH.key = '';
    COACH.el = null;
    COACH.steps = [];
    if (COACH.opener && COACH.opener.focus && COACH.opener.isConnected) COACH.opener.focus({preventScroll: true});
    COACH.opener = null;
}

/* «?» opens only the current screen's visible targets. Never replace an
   empty known tour or a modal with unrelated onboarding. */
function coachHelp() {
    if (COACH.key) coachClose();
    const key = coachScreen(true);
    if (key) return coachStart(key, true);
    if ($('modal')?.classList.contains('on')) return false;
    if (window.onbOpen) onbOpen();
}

/* Из карточки тура — к общему знакомству со всей фермой. */
function coachToWelcome() {
    coachClose();
    if (window.onbOpen) onbOpen();
}

function coachReflow() {
    if (!COACH.key) return;
    cancelAnimationFrame(COACH.raf);
    COACH.raf = requestAnimationFrame(coachPlace);
}

window.addEventListener('resize', coachReflow);
document.addEventListener('scroll', coachReflow, true);

/* Пока идёт тур, клавиатура — его: стрелки, Esc, Tab по кнопкам карточки.
   Ловим в capture, чтобы горячие клавиши приложения не сработали под ним. */
document.addEventListener('keydown', ev => {
    if (!COACH.key) {
        if (!['?', 'F1'].includes(ev.key) || ev.defaultPrevented || ev.isComposing || ev.repeat || ev.ctrlKey || ev.metaKey
            || ev.altKey || window.liveKeysOn?.() || $('onb')) return;
        if (ev.key === '?' && (ev.target?.isContentEditable || ev.target?.closest?.('input,textarea,select,[role="textbox"]'))) return;
        const key = coachScreen(true);
        if (!key || !coachStart(key, true)) return;
        ev.preventDefault();
        ev.stopImmediatePropagation();
        return;
    }
    const card = document.querySelector('.coach-card');
    if (ev.key === 'Tab') {
        const items = [...card.querySelectorAll('button:not([hidden]):not(:disabled)')];
        const i = items.indexOf(document.activeElement);
        ev.preventDefault();
        if (items.length) items[i < 0 ? (ev.shiftKey ? items.length - 1 : 0)
            : (i + (ev.shiftKey ? -1 : 1) + items.length) % items.length].focus();
    } else if (ev.key === 'Escape') {
        coachClose();
    } else if (ev.key === 'ArrowRight') {
        coachGo(1);
    } else if (ev.key === 'ArrowLeft') {
        coachGo(-1);
    } else if ((ev.key === 'Enter' || ev.key === ' ') && ev.target.tagName === 'BUTTON') {
        ev.stopImmediatePropagation();
        return;   // нативное нажатие кнопки карточки
    }
    ev.stopImmediatePropagation();
    if (ev.key !== 'Tab') ev.preventDefault();
}, true);

/* Guidance is opened explicitly with Help; it must not interrupt work.
   Keep the active spotlight aligned when live content updates. */
setInterval(() => {
    if (COACH.key) coachReflow();
}, 250);
