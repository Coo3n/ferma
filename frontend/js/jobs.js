'use strict';

/* Журнал задач: список, живой лог, артефакты, отмена и удаление. */

const JOBS_LIMIT = 1000;
const BATCH_LIMIT = 1000;
const AUTOSCROLL_SLACK = 40;
const JOB_FILTER = {query: '', status: ''};
const JOB_PENDING = new Set();
let jobsRequest = 0;

/* Only the two toolbar overlays behave as popup menus. Other runs-more
   disclosures (files, card details) stay in flow and retain their state. */
function runsMenuPlace(menu) {
    const pop = menu.querySelector('.runs-more-body');
    if (!menu.open || !pop) return;
    pop.style.setProperty('--runs-menu-shift', '0px');
    const r = pop.getBoundingClientRect();
    const shift = Math.max(8 - r.left, Math.min(0, window.innerWidth - 8 - r.right));
    pop.style.setProperty('--runs-menu-shift', shift + 'px');
}

function runsMenuClose(menu, restoreFocus = false) {
    menu.open = false;
    if (restoreFocus) menu.querySelector('summary').focus({preventScroll: true});
}

function runsMenuPointer(ev) {
    document.querySelectorAll('details[data-runs-menu][open]').forEach(menu => {
        // Do not move focus on outside input: the clicked control owns it.
        if (!menu.contains(ev.target)) runsMenuClose(menu);
    });
}

function runsMenuKey(ev) {
    if (ev.key !== 'Escape' || ev.defaultPrevented || document.querySelector('#modal.on')) return;
    const menu = ev.target.closest('details[data-runs-menu][open]');
    if (!menu) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    runsMenuClose(menu, true);
}

function runsMenuAction(ev) {
    const action = ev.target.closest('button, a[href]');
    const menu = action && action.closest('details[data-runs-menu][open]');
    if (!menu || action.disabled || action.getAttribute('aria-disabled') === 'true') return;
    // Close before the action opens a dialog, so its return target is the
    // visible summary, not a now-hidden button. Never override dialog focus.
    runsMenuClose(menu, menu.contains(document.activeElement));
}

if (document.addEventListener && window.addEventListener) {
    document.addEventListener('pointerdown', runsMenuPointer, true);
    document.addEventListener('keydown', runsMenuKey);
    document.addEventListener('click', runsMenuAction, true);
    document.addEventListener('toggle', ev => {
        if (ev.target.matches('details[data-runs-menu]')) runsMenuPlace(ev.target);
    }, true);
    window.addEventListener('resize', () => {
        document.querySelectorAll('details[data-runs-menu][open]').forEach(runsMenuPlace);
    });
}

function runMoreHtml(content, label) {
    return content ? `<details class="runs-more"><summary class="btn sm ghost">${esc(label || t('held.eshe'))}</summary><div class="runs-more-body">${content}</div></details>` : '';
}

/* Keep whole batches: filtering their children would falsify totals and retries. */
function filteredJobs(jobs) {
    const query = JOB_FILTER.query.trim().toLocaleLowerCase();
    const matches = j => (!JOB_FILTER.status || j.status === JOB_FILTER.status)
        && (!query || [j.scenario_name, j.device_name, j.batch, j.id]
            .some(v => String(v || '').toLocaleLowerCase().includes(query)));
    const batches = new Set(jobs.filter(matches).map(j => j.batch).filter(Boolean));
    return jobs.filter(j => j.batch ? batches.has(j.batch) : matches(j));
}

function jobFiltersEnsure() {
    if ($('jobFilters')) return;
    const bar = $('jobBatch');
    if (!bar) return;
    bar.insertAdjacentHTML('beforebegin', `<div id="jobFilters" class="bar jobs-filters">
      <input id="jobSearch" type="search" aria-label="${esc(t('jobs.search'))}" placeholder="${esc(t('jobs.search'))}" oninput="setJobFilter('query',this.value)">
      <select id="jobStatusFilter" aria-label="${esc(t('jobs.status_filter'))}" onchange="setJobFilter('status',this.value)">
        <option value="">${esc(t('jobs.all_statuses'))}</option>${['held','failed','running','queued','passed','cancelled'].map(s => `<option value="${s}">${esc(jobStatusWord(s))}</option>`).join('')}
      </select><button class="sm ghost" id="jobFilterReset" onclick="resetJobFilters()" hidden>${esc(t('jobs.reset_filters'))}</button>
    </div>`);
}

function setJobFilter(key, value) {
    JOB_FILTER[key] = value;
    renderJobs();
}

function resetJobFilters() {
    JOB_FILTER.query = JOB_FILTER.status = '';
    if ($('jobSearch')) $('jobSearch').value = '';
    if ($('jobStatusFilter')) $('jobStatusFilter').value = '';
    renderJobs();
}
/* Журнал не выбран — не ошибка и не пустота: слева есть что выбрать.
   Поэтому шагов и кнопки нет, только объяснение, что здесь будет. */
function jobLogEmptyHtml() {
    return emptyBig({
        art: 'log',
        title: 'Подробности запуска',
        text: 'Выберите запуск слева — здесь будет его журнал.',
    });
}

function isActive(status) {
    return status === 'queued' || status === 'running' || status === 'held'
        || status === 'cancelling';
}

/* CANCELLING — отмена уже принята, но шаг ещё не дошёл до проверки. Кнопку
   отмены прятать надо: второе нажатие ничего не меняет, а выглядит как
   «первое не сработало». */
function isCancelling(status) {
    return status === 'cancelling';
}

/* Решения, которые можно принять над остановленной задачей. Строки — те же,
   что в farm/context.py: их знают шаг, очередь и API, и расхождение здесь
   означало бы 400 на каждое нажатие. */
const JOB_DECISIONS = [
    ['retry', 'повторить шаг', 'Попробовать шаг заново'],
    ['skip', 'пропустить шаг', 'Идти дальше без этого шага'],
    ['drop', 'завершить со сбоем', 'Засчитать как сбой'],
    /* Только для шага вслепую (held_kind === 'blind'): экран нужный, идти дальше. */
    ['go', 'продолжить как есть', 'Пройти шаг как записано'],
];

/* «lost» — сторож долгого цикла: не шаг промахнулся, а экран не тот. Те же
   решения, но подписи про экран, а не про шаг. */
const LOST_WORDS = {
    retry: ['я поправил — продолжить', 'Экран снова свой — работать дальше'],
    drop: ['завершить', 'Засчитать как сбой'],
};

function jobDecisions(kind) {
    const list = JOB_DECISIONS.filter(([код]) => код !== 'go' || kind === 'blind');
    return list.map(([code, ...words]) => code === 'skip'
        ? [code, t('held.skip_step'), kind === 'lost' ? t('held.skip_lost_consequence') : t('held.skip_consequence')]
        : [code, ...(kind === 'lost' ? LOST_WORDS[code] || words : words)]);
}

/* «Дошло, но не совсем»: цель нашлась запасным слоем резолвера (картинка,
   координаты), а не селектором или текстом. Задача не упала и не встала —
   выглядит обычным зелёным PASSED, — но экран в конце мог оказаться не тем,
   и без этого значка узнать об этом можно было только вручную сверив id
   задачи со списком «Отклонения». */
function jobDegradedBadge(job) {
    if (!job.degraded) return '';
    return `<span class="degraded" title="Кнопка нашлась запасным способом — проверьте результат" aria-label="Есть предупреждение">⚠</span>`;
}

/* Отмена одной задачи — прямо в карточке. Раньше она жила только в строке
   артефактов справа (и то без queued), и из списка оставалось лишь
   «Отменить всё». В CANCELLING кнопки нет: второе нажатие ничего не даст. */
function jobCardAction(job) {
    if (isCancelling(job.status)) return '';
    if (isActive(job.status))
        return `<button class="xstop" title="Остановить этот запуск" aria-label="Остановить запуск"
             onclick="event.stopPropagation();cancelJob('${job.id}')">■</button>`;
    return `<button class="xdel" title="Удалить из журнала" aria-label="Удалить из журнала"
             onclick="event.stopPropagation();deleteJob('${job.id}')">✕</button>`;
}

function jobCard(job, grouped = false) {
    const remove = jobCardAction(job);
    return `<div class="job ${S.job === job.id ? 'on' : ''}" data-kbd tabindex="0" role="button"
         aria-label="${esc(job.device_name + ' · ' + job.scenario_name + ' · ' + jobStatusWord(job.status))}"
         onclick="pickJob('${job.id}')">
    <span class="badge b-${job.status}">${jobStatusWord(job.status)}</span>${jobDegradedBadge(job)}
    <span class="nm" title="${esc(job.device_name + ' · ' + job.scenario_name)}">${esc(job.device_name || job.serial)}${grouped ? '' : ' · ' + esc(job.scenario_name)}${window.jobProgressHtml ? jobProgressHtml(job) : ''}</span>
    <span class="jdur" data-job="${esc(job.id)}" style="color:var(--dim)"></span>
    ${remove}${jobWhyHtml(job)}
  </div>`;
}

/* Длительность идущего запуска растёт каждый опрос. Будь она в разметке,
   setHTML пересоздавал бы весь список раз в 2 с, пока хоть что-то идёт:
   «■» под курсором подменялся между нажатием и отпусканием (клик терялся),
   фокус с карточки слетал. Поэтому в разметке пустой .jdur, а число
   вписывается на месте — как возраст в «Проблемах». */
function refreshJobDurations(list) {
    const byId = new Map((list || []).map(j => [j.id, j.duration]));
    document.querySelectorAll('#jobList .jdur[data-job]').forEach(node => {
        const sec = byId.get(node.dataset.job);
        setText(node, sec ? sec + ' с' : '');
    });
}

/* «Где встал» — прямо в строке упавшего телефона: в запуске на сорок без
   этого приходилось открывать каждую задачу, чтобы понять, одна ли причина. */
function jobWhereStopped(job) {
    if (!job || job.status !== 'failed') return '';
    const info = job.error_info || job.error ? jobFailureInfo(job) : null;
    const why = info && info.title ? info.title : '';
    const step = Number.isInteger(job.step_index) && job.step_index >= 0 ? job.step_index + 1 : 0;
    if (step && why) return t('jobs.vstal_na_shage', {n: step, why});
    if (step) return t('jobs.vstal_na_shage_bez', {n: step});
    return why;
}

function jobWhyHtml(job) {
    const where = jobWhereStopped(job);
    return where ? `<small class="jwhy" title="${esc(where)}">${esc(where)}</small>` : '';
}

/* The server's explanation is authoritative; older journal entries may only
   contain the exception. Never use that exception as the user-facing title. */
function jobFailureInfo(job) {
    const info = job.error_info || {};
    if (info.kind === 'not_found' || /цель не найдена ни одним слоем/.test(job.error || '')) {
        const canRepair = job.scenario_key && Number.isInteger(job.step_index) && job.step_index >= 0
            && ['99_failure.jpg', 'failure_hierarchy.xml', 'failure_size.json'].every(name => (job.artifacts || []).includes(name));
        return {title: t('job.target_missing'), hint: canRepair ? t('job.target_missing_hint') : t('job.target_missing_no_snapshot')};
    }
    if (info.title && info.kind !== 'other') return info;
    if (!info.title && /^[А-Яа-яЁё][А-Яа-яЁё\s.,!?—-]{0,199}$/.test(job.error || '')) {
        return {title: job.error, hint: t('job.failed_hint')};
    }
    return {title: t('job.failed_title'), hint: t('job.failed_hint')};
}

function jobErrorDetails(job) {
    return job.error ? `<details class="job-error-details"><summary>${esc(t('job.technical_details'))}</summary><pre>${esc(job.error)}</pre></details>` : '';
}

/* «Перезапустить упавшие»: тот же сценарий с теми же параметрами, только на
   телефонах, где задача этого запуска упала. Повтор — по одному разу. */
function rerunFailedPlan(jobs) {
    const failed = (jobs || []).filter(j => j.status === 'failed');
    if (!failed.length) return null;
    return {scenario: failed[0].scenario_key, params: failed[0].params || {},
        serials: [...new Set(failed.map(j => j.serial))]};
}

function rerunFailedButton(batch, jobs) {
    const plan = rerunFailedPlan(jobs);
    /* Пока решается пробный запуск, у полосы проверки свои кнопки. */
    const trial = (jobs || []).map(j => j.trial).find(Boolean);
    if (!batch || !plan || (window.rdTrialPending && rdTrialPending(trial))) return '';
    return `<button class="sm" onclick="event.stopPropagation();rerunFailed('${esc(batch)}')">
      <svg class="ic" aria-hidden="true"><use href="#i-refresh"/></svg>${esc(t('jobs.perezapustit_upavshie', {n: plan.serials.length}))}</button>`;
}

/* Через окно запуска, а не напрямую: сводка готовности покажет, если
   сбой был из-за аккаунта или телефон выпал из сети. */
async function rerunFailed(batch) {
    let jobs;
    try {
        jobs = await api(`/api/jobs?limit=${BATCH_LIMIT}&batch=${encodeURIComponent(batch)}`);
    } catch (e) {
        return toast(e.message, 'bad');
    }
    const plan = rerunFailedPlan(jobs);
    if (!plan) return toast(t('jobs.upavshih_net'));
    if (!S.scenarios.some(s => s.key === plan.scenario)) return toast(t('jobs.stsenariya_bolshe_net'), 'bad');
    const online = new Set(S.devices.filter(d => d.online).map(d => d.serial));
    const away = plan.serials.filter(s => !online.has(s)).length;
    if (away) toast(t('jobs.upavshie_ne_v_seti', {n: away}), 'bad');
    openRunDialog({scenario: plan.scenario, params: plan.params, serials: plan.serials});
}

async function pollJobs() {
    const request = ++jobsRequest, batch = S.runBatch;
    let list;
    try {
        /* Запуск на 100 телефонов не влезает в общий лимит — его задачи
           берём целиком отдельным запросом, иначе полоса «на N тел.» врёт. */
        list = await api(S.runBatch
            ? `/api/jobs?limit=${BATCH_LIMIT}&batch=${encodeURIComponent(S.runBatch)}`
            : `/api/jobs?limit=${JOBS_LIMIT}`);
        if (batch) {
            const recent = await api(`/api/jobs?limit=${JOBS_LIMIT}`);
            const ids = new Set(list.map(j => j.id));
            list = list.concat(recent.filter(j => !ids.has(j.id)));
        }
    } catch (e) {
        if (request !== jobsRequest || batch !== S.runBatch) return;
        if (!S.jobsLoaded) setHTML($('jobList'), emptyBig({
            art: 'job', title: t('common.load_error'), text: t('common.load_error_hint'),
            action: {label: t('common.retry'), icon: 'refresh', onClick: 'pollJobs()'},
        }));
        return;
    }
    if (request !== jobsRequest || batch !== S.runBatch) return;
    S.jobs = list;
    S.jobsLoaded = true;
    if (window.syncInteractive) syncInteractive();
    if (window.rdTrialNotice) rdTrialNotice(list);
    renderJobs();
}

function renderJobs() {
    const list = S.jobs || [];
    jobFiltersEnsure();
    if ($('jobFilterReset')) $('jobFilterReset').hidden = !(JOB_FILTER.query || JOB_FILTER.status);
    const batchJobs = S.runBatch ? list.filter(j => j.batch === S.runBatch) : list;
    const shown = filteredJobs(batchJobs);
    const summary = $('jobsSummary');
    if (summary) {
        setText(summary, S.runBatch ? '' : t('jobs.summary_recent', {n: shown.length}));
    }
    /* Пустой журнал: справа нечего «выбирать слева», а кнопки чистки и
       отмены работать не с чем — объясняем, а не молчим. */
    $('view-jobs').classList.toggle('no-jobs', !list.length);
    /* Не серые, а скрытые: «Остановить всё» красное и всегда на виду рядом с
       безобидными кнопками, а чистить и останавливать, когда нечего, незачем. */
    $('btnClearJobs').hidden = !list.some(j => !isActive(j.status));
    $('btnCancelAll').hidden = !list.some(j => isActive(j.status));
    const dl = document.querySelector('#view-jobs .dl-menu');
    if (dl) dl.hidden = !list.length;   // скачивать нечего, пока запусков не было
    renderBatchBar(batchJobs);
    setHTML($('jobList'), shown.length
        ? (S.runBatch ? shown.map(job => jobCard(job, true)).join('')
            : runGroupsHtml(shown))
        : (JOB_FILTER.query || JOB_FILTER.status) ? emptyBig({
            art: 'job', title: t('jobs.no_matches'), text: t('jobs.no_matches_hint'),
            action: {label: t('jobs.reset_filters'), icon: 'refresh', onClick: 'resetJobFilters()'},
        }) : emptyBig({
            art: 'job',
            title: 'Запусков пока не было',
            text: 'Запустите сценарий на телефонах — здесь будет журнал.',
            action: {label: 'К сценариям', icon: 'right', onClick: "showView('scen')"},
        }));
    refreshJobDurations(shown);
    /* Правая колонка на первом открытии раздела: resetJobView() зовут
       только при удалении и отмене, а объяснить, что здесь будет, надо и
       до первого клика по задаче. */
    if (S.job) refreshJobLog();
    else if (!$('jobLogEmpty').innerHTML) $('jobLogEmpty').innerHTML = jobLogEmptyHtml();
}

/* Список запусков сгруппирован по нажатию «Запустить», как прогоны в CI:
   «vk_auth на 40 · 30 готово · 2 сбоя» одной строкой с прогрессом, а сорок
   задач внутри — по клику. Сплошной список из сорока одинаковых строк не
   отвечал на вопрос «как прошёл запуск». Одиночные задачи — как есть. */
const RUNS_OPEN = new Set();

function runGroupsHtml(jobs) {
    const groups = [];
    const byBatch = new Map();
    for (const j of jobs) {
        if (j.batch && byBatch.has(j.batch)) {
            byBatch.get(j.batch).jobs.push(j);
            continue;
        }
        const g = {batch: j.batch, jobs: [j]};
        groups.push(g);
        if (j.batch) byBatch.set(j.batch, g);
    }
    /* Запуск с пробой — группа даже из одной задачи: пока идёт проба,
       остальные телефоны ещё без задач, а полоса пробы должна быть видна. */
    return groups.map(g => g.jobs.length < 2 && !g.jobs[0].trial ? jobCard(g.jobs[0]) : runGroupHtml(g)).join('');
}

function runGroupHtml(g) {
    const n = g.jobs.length;
    const done = g.jobs.filter(j => j.status === 'passed').length;
    const fail = g.jobs.filter(j => j.status === 'failed').length;
    const held = g.jobs.filter(j => j.status === 'held').length;
    const cancelled = g.jobs.filter(j => j.status === 'cancelled').length;
    const live = g.jobs.filter(j => isActive(j.status)).length;
    const running = g.jobs.filter(j => j.status === 'running').length;
    const queued = g.jobs.filter(j => j.status === 'queued').length;
    const cancelling = g.jobs.filter(j => j.status === 'cancelling').length;
    const open = RUNS_OPEN.has(g.batch) || g.jobs.some(j => j.id === S.job);
    const trial = g.jobs[0].trial;
    /* Пока остальные ждут пробы, «на 1 телефоне» врало бы о размере запуска. */
    const phones = Math.max(new Set(g.jobs.map(j => j.serial)).size, trial ? trial.rest + 1 : 0);
    const st = held ? 'held' : live ? 'running' : fail ? 'failed' : cancelled ? 'cancelled' : 'passed';
    return `<section class="rgroup rg-${st}${open ? ' open' : ''}">
    <button class="rg-head" aria-expanded="${open}" aria-controls="rg-${esc(g.batch)}" onclick="toggleRunGroup('${esc(g.batch)}')">
      <span class="rg-title"><b>${esc(g.jobs[0].scenario_name)}</b> на ${phones} ${declOfNum(phones, ['телефоне', 'телефонах', 'телефонах'])}</span>
      ${g.jobs[0].created_at ? `<time class="rg-date" datetime="${new Date(g.jobs[0].created_at * 1000).toISOString()}">${esc(new Date(g.jobs[0].created_at * 1000).toLocaleString('ru-RU', {day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit'}))}</time>` : ''}
      <span class="rg-counts">
        ${done ? `<span class="ok">${done} готово</span>` : ''}
        ${fail ? `<span class="bad">${fail} ${declOfNum(fail, ['сбой', 'сбоя', 'сбоев'])}</span>` : ''}
        ${held ? `<span class="warn">${held} ждёт</span>` : ''}
        ${cancelled ? `<span>${esc(t('jobs.cancelled_count', {n: cancelled}))}</span>` : ''}
        ${running ? `<span class="busy">${esc(t('jobs.running_count', {n: running}))}</span>` : ''}
        ${queued ? `<span>${esc(t('jobs.queued_count', {n: queued}))}</span>` : ''}
        ${cancelling ? `<span>${esc(t('jobs.cancelling_count', {n: cancelling}))}</span>` : ''}
      </span>
      <span class="rg-toggle"><svg class="ic" aria-hidden="true"><use href="#i-down"/></svg>${esc(open ? t('jobs.collapse_batch') : t('jobs.expand_batch', {n}))}</span>
    </button>
    ${window.rdTrialBarHtml ? rdTrialBarHtml(g.jobs) : ''}
    <div class="rg-body" id="rg-${esc(g.batch)}"${open ? '' : ' hidden'}>${open ? `${g.jobs.map(job => jobCard(job, true)).join('')}
      <div class="rg-acts">${rerunFailedButton(g.batch, g.jobs)}
       ${runMoreHtml(`<button class="sm ghost" onclick="showRuns('${esc(g.batch)}')">${esc(t('runs.only_batch'))}</button>
        <a class="btn sm ghost" href="/api/batches/${encodeURIComponent(g.batch)}/report.html" target="_blank">${esc(t('jobs.otchet_po_pachke'))}</a>`)}</div>` : ''}</div>
  </section>`;
}

function toggleRunGroup(batch) {
    if (RUNS_OPEN.has(batch)) RUNS_OPEN.delete(batch); else RUNS_OPEN.add(batch);
    if ((S.jobs || []).some(j => j.batch === batch && j.id === S.job) && !RUNS_OPEN.has(batch)) resetJobView();
    renderJobs();
    document.querySelectorAll('#jobList .rg-head').forEach(btn => {
        if (btn.getAttribute('onclick') === `toggleRunGroup('${batch}')`) btn.focus({preventScroll:true});
    });
}

/* «Запуски» после нажатия «Запустить» — про этот запуск, а не про всю
   историю: «auth на 40: 12 готово · 1 сбой · 27 в работе». */
function showRuns(batch) {
    S.runBatch = batch || '';
    JOB_FILTER.query = JOB_FILTER.status = '';
    if ($('jobSearch')) $('jobSearch').value = '';
    if ($('jobStatusFilter')) $('jobStatusFilter').value = '';
    showView('jobs');
    pollJobs();
}

function renderBatchBar(jobs) {
    const bar = $('jobBatch');
    if (!bar) return;
    if (!S.runBatch || !jobs.length) {
        if (S.runBatch) {
            bar.hidden = false;
            setHTML(bar, `<span>${esc(t('jobs.batch_missing'))}</span><button class="sm" onclick="showRuns()">${esc(t('jobs.all_runs'))}</button>`);
            return;
        }
        bar.hidden = true;
        return;
    }
    const done = jobs.filter(j => j.status === 'passed').length;
    const fail = jobs.filter(j => j.status === 'failed').length;
    const live = jobs.filter(j => isActive(j.status)).length;
    const trial = jobs[0].trial;
    const phones = Math.max(new Set(jobs.map(j => j.serial)).size, trial ? trial.rest + 1 : 0);
    bar.hidden = false;
    setHTML(bar, `<span class="bb-title"><b>${esc(jobs[0].scenario_name)}</b> на ${phones} тел.</span>
      ${done ? `<span class="bb-n ok"><b>${done}</b> готово</span>` : ''}
      ${fail ? `<span class="bb-n bad"><b>${fail}</b> сбой</span>` : ''}
      ${live ? `<span class="bb-n busy"><b>${live}</b> в работе</span>` : ''}
      <span class="sp"></span>
      ${rerunFailedButton(S.runBatch, jobs)}
      <button class="sm" onclick="showRuns()">Показать все запуски</button>
      ${window.rdTrialBarHtml ? rdTrialBarHtml(jobs) : ''}`);
}

/* «Починить шаг» у упавшей задачи — та же кнопка, что на карточке
   «Проблем»: падение уже лежит там отклонением со скрином и шагом. */
function jobRepairHtml(job) {
    if (job.status !== 'failed' || !window.deviationRepairButton) return '';
    /* A JPEG alone cannot repair a target: the picker also needs the tree
       and original screen size. Old/cleaned runs used to offer a dead end. */
    if (Array.isArray(job.artifacts) && !['99_failure.jpg', 'failure_hierarchy.xml', 'failure_size.json']
        .every(name => job.artifacts.includes(name))) {
        return job.scenario_key ? `<div class="job-repair-unavailable">
          <button class="sm" onclick="editScenario('${esc(job.scenario_key)}')">${esc(t('repair.open_editor'))}</button></div>` : '';
    }
    const item = (S.deviations || []).find(d => d.job_id === job.id && d.kind === 'fail');
    if (!item) {
        /* Отклонения грузятся только на «Проблемах» — подтягиваем один раз
           на задачу, а не на каждом опросе журнала. */
        if (S.repairAskedFor !== job.id && window.pollDeviations) {
            S.repairAskedFor = job.id;
            pollDeviations().then(refreshJobLog);
        }
        return '';
    }
    return deviationRepairButton(item);
}

function pickJob(id) {
    if (S.job !== id) {
        resetJobView();
        $('jobLogEmpty').innerHTML = `<p role="status">${esc(t('jobs.loading_report'))}</p>`;
    }
    S.job = id;
    pollJobs();
    refreshJobLog();
}

function cancelLink(job, label) {
    return `<a href="#" onclick="cancelJob('${job.id}');return false"
             style="color:var(--bad)">${label}</a>`;
}

/* Почему задача ещё жива после нажатия: шаг прервётся на ближайшей проверке
   отмены, а не посреди ожидания элемента. */
function cancellingNote() {
    return `<span style="color:var(--warn)">останавливаю — жду конца шага…</span>`;
}

/* Снимок экрана в момент остановки: ферма его уже сняла (hold_N.jpg,
   последний по счёту — самый свежий), просто раньше нигде не показывала
   рядом с решением. Без него человек не мог решить retry/skip/drop, не
   сходив на устройство и не вернувшись — лишний круг на каждую остановку. */
function jobHeldShotName(job) {
    const shots = (job.artifacts || []).filter(name => /^hold_\d+\.jpg$/.test(name));
    if (!shots.length) return '';
    return shots.sort((a, b) => Number(a.match(/\d+/)[0]) - Number(b.match(/\d+/)[0])).pop();
}

function jobHeldShotHtml(job, repair) {
    const name = jobHeldShotName(job);
    if (!name) return '';
    const url = `/api/jobs/${job.id}/artifacts/${encodeURIComponent(name)}`;
    const img = `<img loading="lazy" decoding="async" alt="" src="${esc(url)}"
           onload="this.parentNode.classList.add('ok')"
           onerror="this.parentNode.classList.add('gone')">`;
    /* Миниатюра — самое заметное в полосе, и по ней кликают первой. Если шаг
       можно починить кликом, она ведёт туда же, куда главная кнопка. */
    if (repair) {
        return `<button type="button" class="held-shot" onclick="${repair}"
          title="Указать на снимке, куда нажать" aria-label="Указать на снимке, куда нажать">${img}</button>`;
    }
    return `<a class="held-shot" href="${url}" target="_blank"
      aria-label="Открыть снимок экрана в момент остановки">${img}</a>`;
}

/* Что человеку делать с остановленной задачей — одна разметка на три места
   (журнал задач, рабочее место устройства, «Отклонения»).

   Раньше это были пять равных кнопок подряд, а самый прямой путь — «ткнуть
   на скрине, куда надо было нажать» — жил только в «Отклонениях», и о нём
   просто не знали. Теперь один главный шаг с подписью, что будет, остальное
   — мелкими «или:» ниже, а «уронить задачу» отодвинуто и красное.

   Главный шаг выбирается по тому, что вообще возможно:
     указать на скрине — шаг записанного сценария, кликом его и чинят;
     продолжить как есть — шаг вслепую: вопрос «экран тот?», а не «куда жать»;
     открыть устройство — поправить руками, когда чинить кликом нечего;
     повторить шаг — то же, но устройство уже открыто.

   opts.repair — onclick для починки (или '' — нельзя), opts.open — onclick
   «открыть устройство» (или '' — уже на нём). */
function heldChoiceHtml(job, opts) {
    const o = opts || {};
    const blind = job.held_kind === 'blind';
    const lost = job.held_kind === 'lost';
    const decide = код => `decideJob('${esc(job.id)}','${код}')`;
    const решения = jobDecisions(job.held_kind);
    /* Одна главная кнопка — по тому, что вообще возможно (см. выше). */
    const главное = lost && job.held_obstacle ? {onclick: `teachDetour('${esc(job.id)}','${esc(job.held_obstacle)}')`,
        icon: 'crosshair', label: t('held.pokazat_kak'), code: 'teach'}
        : lost && o.open ? {onclick: o.open, icon: 'phone', label: t('held.otkryt_telefon'), code: 'open'}
        : lost ? {onclick: decide('retry'), icon: 'check', label: t('held.popravil'), code: 'retry'}
        : blind ? {onclick: decide('go'), icon: 'check', label: t('held.ekran_nuzhnyy'), code: 'go'}
        : o.repair ? {onclick: o.repair, icon: 'crosshair', label: t('held.ukazat'), code: 'repair'}
        : o.open ? {onclick: o.open, icon: 'phone', label: t('held.otkryt_telefon'), code: 'open'}
        : {onclick: decide('retry'), icon: 'refresh', label: t('held.povtorit'), code: 'retry'};
    /* Рядом — не больше двух простых ответов; редкое и необратимое — в «⋯». */
    const простые = решения.filter(([код]) => код !== 'drop' && !(код === 'skip' && o.open) && код !== 'go' && код !== главное.code)
        .slice(0, 2)
        .map(([код, подпись, зачем]) => `<button class="sm" title="${esc(зачем)}" onclick="${decide(код)}">${esc(подпись)}</button>`);
    const меню = [];
    const skip = решения.find(([code]) => code === 'skip');
    if (skip && o.open) меню.push(`<button type="button" title="${esc(skip[2])}" onclick="${decide('skip')}">${esc(skip[1])}</button>`);
    /* Окно-помеха: научить ферму закрывать его — прямо отсюда, на экране
       этого телефона (он сейчас держит это окно). */
    if (job.serial && window.popNew) меню.push(`<button type="button" onclick="popNew('', '${esc(job.serial)}')">${recIcon('layers')}${esc(t('held.meshaet_okno'))}</button>`);
    (o.extra || []).forEach(([label, onclick, icon]) =>
        меню.push(`<button type="button" onclick="${onclick}">${recIcon(icon || 'external')}${esc(label)}</button>`));
    const уронить = решения.find(([код]) => код === 'drop');
    if (уронить) меню.push(`<button type="button" class="danger" onclick="${decide('drop')}">${recIcon('x')}${esc(t('held.zavershit'))}</button>`);
    const step = Number.isInteger(job.step_index) && job.step_index >= 0
        ? `<b>${esc(t('held.shag_n', {n: job.step_index + 1}))}</b>${job.step_label
            ? ` · <span>${esc(window.jobLabelWords ? jobLabelWords(job.step_label) : job.step_label)}</span>` : ''}` : '';
    const what = lost ? t('held.chto_lost') : blind ? t('held.chto_blind') : t('held.chto_miss');
    const ждёт = job.held_at ? Math.max(1, Math.round((Date.now() / 1000 - job.held_at) / 60)) : 0;
    return `<div class="held-choice">
      ${step || ждёт ? `<div class="held-step">${step}${ждёт ? `<span class="held-age">${esc(t('held.zhdet_min', {n: ждёт}))}</span>` : ''}</div>` : ''}
      <p class="held-what" title="${esc(job.held_reason || '')}">${esc(what)}</p>
      ${job.held_hint ? `<p class="held-hint"><b>${esc(t('vlm.podskazka'))}</b> ${esc(job.held_hint)}</p>` : ''}
      <div class="held-acts">
        <button class="sm primary held-main" onclick="${главное.onclick}">${recIcon(главное.icon)}${esc(главное.label)}</button>
        ${o.open && главное.code !== 'open' ? `<button class="sm" onclick="${o.open}">${recIcon('phone')}${esc(t('held.otkryt_telefon'))}</button>` : ''}
        ${простые.join('')}
        ${меню.length ? `<details class="held-more"><summary class="sm ghost" aria-label="${esc(t('held.eshe'))}" title="${esc(t('held.eshe'))}">${recIcon('more')}</summary>
          <div class="held-pop">${меню.join('')}</div></details>` : ''}
      </div>
    </div>`;
}

/* Починка шага прямо из задачи: те же данные, что у отклонения «ждёт»
   (сценарий, номер шага, живой экран), лежат и в самой задаче. Промах (miss)
   берём у отклонения этой задачи, если оно уже пришло: с ним repair.js
   ловит сдвиг шагов в сценарии. */
function jobCanRepair(job) {
    /* repairable считает сервер по рецепту (runner.hold_repairable): только он
       знает, во что рендерится шаг. */
    return !!(job && job.repairable && job.held_kind !== 'blind' && job.scenario_key
        && Number.isInteger(job.step_index) && job.step_index >= 0);
}

function jobRepairHold(id) {
    const job = (S.jobs || []).find(j => j.id === id);
    if (!jobCanRepair(job)) return;
    if (typeof repairOpen !== 'function') {
        toast('починка шага не загрузилась — обновите страницу', 'bad');
        return;
    }
    const dvn = (S.deviations || []).find(d => d.job_id === id && d.kind === 'hold');
    repairOpen({
        mode: 'hold',
        scenarioKey: job.scenario_key,
        stepIndex: job.step_index,
        dumpUrl: '/api/devices/' + encodeURIComponent(job.serial) + '/inspect',
        jobId: job.id,
        miss: dvn && dvn.miss ? dvn.miss : '',
        title: job.held_reason,
        onDone: () => { if (dvn && window.deviationSeen) deviationSeen(dvn.id); },
    });
}

/* Остановленная задача держит устройство и экран: пока она ждёт, решение —
   единственное, что от человека нужно. Поэтому кнопки стоят прямо под
   журналом, а не в отдельной модалке. opts.onDevice — полоса стоит на
   рабочем месте этого же устройства: «открыть устройство» там лишнее. */
function decisionBar(job, opts) {
    if (job.status !== 'held') return '';
    const onDevice = !!(opts && opts.onDevice);
    const repair = jobCanRepair(job) ? `jobRepairHold('${esc(job.id)}')` : '';
    return `<div class="held-bar">
    <div class="held-body">
      ${jobHeldShotHtml(job, repair)}
      <div class="held-text">
        ${heldChoiceHtml(job, {repair, open: onDevice ? '' : (opts && opts.open) || `openDevice('${esc(job.serial)}')`})}
      </div>
    </div>
  </div>`;
}

/* Ссылка на обучение. Показывается только там, где есть чему учить: слепок
   преграды снимается лишь при падении. */
function teachLink(job) {
    if (job.status !== 'failed'
        || !(job.artifacts || []).includes('obstacle.json')) return '';
    return `<a href="#" onclick="teachDetour('${job.id}');return false"
             style="color:var(--warn)">научить обходить</a>`;
}

// «Отчёт» — одна страница с кадрами шагов; «Скачать» — тот же файл, чтобы
// отправить коллеге. Только у завершённой задачи: у идущей отчёта ещё нет.
function reportLinks(job) {
    if (!['passed', 'failed', 'cancelled'].includes(job.status)) return '';
    const u = `/api/jobs/${encodeURIComponent(job.id)}/report.html`;
    return `<a href="${u}" target="_blank">${esc(t('jobs.otchet'))}</a>`
        + `<a href="${u}?download=1">${esc(t('jobs.skachat_otchet'))}</a>`;
}

function renderArtifacts(job) {
    const box = $('jobArts');
    const running = job.status === 'queued' || job.status === 'running'
        || job.status === 'held';
    const отменяется = isCancelling(job.status);

    const rl = reportLinks(job);
    const files = (job.artifacts || []).map(name => `<a href="/api/jobs/${job.id}/artifacts/${encodeURIComponent(name)}" target="_blank">${esc(name)}</a>`).join('');
    const report = rl ? `<a href="/api/jobs/${encodeURIComponent(job.id)}/report.html" target="_blank">${esc(t('jobs.otchet'))}</a>` : '';
    const download = rl ? `<a href="/api/jobs/${encodeURIComponent(job.id)}/report.html?download=1">${esc(t('jobs.skachat_otchet'))}</a>` : '';
    box.hidden = !(running || отменяется || rl || files);
    box.style.display = box.hidden ? 'none' : 'flex';
    setHTML(box, report + runMoreHtml(download + files + teachLink(job), t('runs.files'))
        + (running ? cancelLink(job, 'остановить запуск') : отменяется ? cancellingNote() : ''));
}

/* Живой экран задачи не пересоздаётся на каждый опрос (раз в POLL_JOBS_MS) —
   иначе собственное расписание кадра из thumbArm сбрасывалось бы чаще, чем
   успевал бы прийти новый. Пересобираем только когда сменилась сама задача
   или она перестала/начала быть активной. */
let jobLiveFor = null;

function jobLiveHtml(job) {
    return `<div class="job-live">
    <img class="job-live-img" alt="Экран телефона сейчас">
    <div class="job-live-info">
      <span>обновляется сам</span>
      <a href="#" onclick="openDevice('${esc(job.serial)}');return false">открыть телефон →</a>
    </div>
  </div>`;
}

function syncJobLive(job) {
    const box = $('jobLive');
    if (!box) return;
    const active = isActive(job.status);
    const ключ = active ? job.id : null;
    if (ключ === jobLiveFor) return;
    const old = box.querySelector('.job-live-img');
    if (old && window.thumbStop) thumbStop(old);
    if (!active) {
        box.innerHTML = '';
        jobLiveFor = null;
        return;
    }
    box.innerHTML = jobLiveHtml(job);
    const img = box.querySelector('.job-live-img');
    if (img && window.thumbArm) thumbArm(img, job.serial);
    jobLiveFor = ключ;
}

async function refreshJobLog() {
    if (!S.job) return;
    const wanted = S.job;
    let job;
    try {
        job = await api('/api/jobs/' + wanted);
    } catch (e) {
        if (S.job === wanted) {
            $('jobLogEmpty').innerHTML = emptyBig({art:'job', title:t('common.load_error'), text:t('common.load_error_hint'),
                action:{label:t('common.retry'), icon:'refresh', onClick:'refreshJobLog()'}});
        }
        return;
    }
    if (S.job !== wanted) return;   // пока ждали ответ, выбрали другую задачу
    syncJobLive(job);

    const pre = $('jobLog');
    /* Raw log is secondary to the human-readable step report. Keep its node
       intact so polling preserves selection and scroll inside the disclosure. */
    if (!$('jobLogDetails') && document.createElement && pre.parentNode) {
        const details = document.createElement('details');
        details.id = 'jobLogDetails';
        const summary = document.createElement('summary');
        summary.textContent = t('runs.log');
        details.appendChild(summary);
        pre.parentNode.insertBefore(details, pre);
        details.appendChild(pre);
    }
    if ($('jobLogDetails')) $('jobLogDetails').hidden = false;
    /* Заглушку прячем до замера прокрутки: пока журнал скрыт, его
       scrollHeight равен нулю, и atBottom вышел бы ложным. */
    $('jobLogEmpty').innerHTML = '';
    pre.hidden = false;
    const atBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < AUTOSCROLL_SLACK;
    /* Тот же журнал не переписываем: выделенная мышью строка слетала бы
       каждые 2 с. */
    setText(pre, (job.log || []).join('\n') || '(пусто)');
    if (atBottom) pre.scrollTop = pre.scrollHeight;

    const held = $('jobHeld');
    /* setHTML, а не innerHTML: в полосе миниатюра снимка — переписанная
       каждый опрос, она заново грузилась и мигала пустой рамкой. */
    setHTML(held, decisionBar(job));
    setHTML($('jobRepair'), jobRepairHtml(job));
    const stepsBox = $('jobSteps');
    if (stepsBox && window.jobStepsHtml) setHTML(stepsBox, jobStepsHtml(job));
    renderArtifacts(job);
}

function resetJobView() {
    S.job = null;
    if ($('jobLive')) {
        const img = $('jobLive').querySelector('.job-live-img');
        if (img && window.thumbStop) thumbStop(img);
        $('jobLive').innerHTML = '';
    }
    jobLiveFor = null;
    setHTML($('jobHeld'), '');
    setHTML($('jobRepair'), '');
    setHTML($('jobSteps'), '');
    $('jobLog').textContent = '';
    $('jobLog').hidden = true;
    if ($('jobLogDetails')) $('jobLogDetails').hidden = true;
    $('jobLogEmpty').innerHTML = jobLogEmptyHtml();
    $('jobArts').style.display = 'none';
    $('jobArts').hidden = true;
    setHTML($('jobArts'), '');
}

/* 409 здесь не ошибка интерфейса, а опоздание: пока человек читал, истёк
   HOLD_TIMEOUT или ответил кто-то другой. Говорим это прямо. */
function decideJob(id, decision) {
    if (JOB_PENDING.has(id)) return Promise.resolve();
    JOB_PENDING.add(id);
    jobPendingControls(id, true);
    return post(`/api/jobs/${id}/decide`, {decision})
        .then(() => {
            pollJobs();
            if (window.pollDeviations && S.view === 'deviations') pollDeviations();
        })
        .catch(e => toast(e.message, 'bad'))
        .finally(() => { JOB_PENDING.delete(id); jobPendingControls(id, false); });
}

function jobPendingControls(id, pending) {
    document.querySelectorAll('button[onclick]').forEach(btn => {
        const action = btn.getAttribute('onclick') || '';
        if (action.includes(`decideJob('${esc(id)}'`) || action.includes(`cancelJob('${id}'`)) {
            btn.disabled = pending;
            btn.setAttribute('aria-busy', String(pending));
        }
    });
}

function cancelJob(id) {
    if (JOB_PENDING.has(id)) return Promise.resolve();
    JOB_PENDING.add(id);
    jobPendingControls(id, true);
    /* Работающая задача отменяется не мгновенно: поток прерывается на
       ближайшей проверке отмены. Обещать «отменено» до этого нельзя — статус
       в списке ещё не тот, и человек решает, что кнопка не сработала. */
    return post(`/api/jobs/${id}/cancel`).then(result => {
        /* ok:false — задача успела закончиться или отмена уже принята:
           обещать «останавливаю» тогда неправда. */
        toast(result && result.ok ? 'останавливаю — запуск закончит текущий шаг'
            : 'запуск уже завершён или останавливается');
        pollJobs();
        if (S.job === id) refreshJobLog();
    }).catch(e => toast(e.message, 'bad'))
        .finally(() => { JOB_PENDING.delete(id); jobPendingControls(id, false); });
}

/* Аварийная остановка: запуски, включённые смены и отложенные массовые
   действия — иначе смена через полчаса запускала ферму снова. */
function cancelAll(ev) {
    const live = (S.jobs || []).filter(j => isActive(j.status)).length;
    const shifts = (window.SCHED && SCHED.items || []).filter(s => s.enabled).length;
    if (ev && !armConfirm(ev.currentTarget, t('jobs.ostanovit_vse_podtv', {
        n: live, slovo: declOfNum(live, ['запуск', 'запуска', 'запусков']),
    }))) return;
    return post('/api/jobs/cancel_all?everything=1').then(result => {
        const parts = [`остановлено запусков: ${result.cancelled}`];
        if (result.shifts_paused) parts.push(`смен на паузе: ${result.shifts_paused}`);
        if (result.actions_dropped) parts.push(`отменено действий: ${result.actions_dropped}`);
        toast(parts.join(', '));
        pollJobs();
        if (window.loadSchedules) loadSchedules();
    }).catch(e => toast(e.message, 'bad'));
}

function deleteJob(id) {
    return api('/api/jobs/' + id, {method: 'DELETE'})
        .then(() => {
            if (S.job === id) resetJobView();
            pollJobs();
        })
        .catch(e => toast(e.message, 'bad'));
}

function clearJobs() {
    return post('/api/jobs/clear')
        .then(result => {
            toast(`удалено запусков: ${result.removed}`, 'ok');
            resetJobView();
            pollJobs();
        })
        .catch(e => toast(e.message, 'bad'));
}
