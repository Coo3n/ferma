'use strict';

/* Отклонения от сценария: то, что должен разобрать человек.

   Не «тревоги»: этим словом на ферме уже зовут здоровье устройств — перегрев
   и заряд (см. фильтр «Тревоги» на ферме).

   Журнал задач отвечает «что стало с задачей», отклонения — «где ферма пошла
   не по сценарию». Поэтому это отдельный раздел, а не фильтр по журналу:
   строка тут одна на причину, со счётчиком по устройствам, и с ней можно
   что-то сделать — научить обходить, дойти до задачи, закрыть. */

// Cover the full default event history, including older unread problems.
const DEVIATIONS_LIMIT = 1000;
let deviationsRequest = 0;

/* Подписи видов из farm/deviations.py. hold_history — только отображение
   сохранённой остановки, для которой нет подтверждённого ожидания сейчас. */
const DEVIATION_KIND = {
    fail: {label: t('problems.failed_label'), many: 'Падения', hint: 'сценарий остановился'},
    hold: {label: 'Ждёт решения', many: 'Ждут решения', hint: 'запуск ждёт на шаге'},
    hold_history: {label: 'Остановка в истории', many: 'История остановок', hint: 'этот эпизод ожидания завершён'},
    escape: {label: 'Пройдено вслепую', many: 'Вслепую', hint: 'незнакомый экран обошли наугад'},
    branch: {label: 'Новый экран', many: 'Новые экраны', hint: 'развилка не узнала экран'},
    lost: {label: 'Сбился с пути', many: 'Сбился', hint: 'приложение закрылось или экран застыл'},
    layer: {label: t('problems.fallback_label'), many: 'Шаг на грани', hint: 'кнопка нашлась запасным способом — шаг может сломаться'},
    noeffect: {label: t('problems.no_response'), many: 'Без последствий', hint: 'тапнули, а экран не изменился даже после повтора'},
    skipped_optional: {label: 'Пропущено', many: 'Пропущено', hint: 'необязательный шаг не нашёл цель и был пропущен'},
    vlm_assist: {label: t('vlm.kind_assist'), many: t('vlm.kind_assist_many'), hint: t('vlm.kind_assist_hint')},
    vlm_denied: {label: t('vlm.kind_denied'), many: t('vlm.kind_denied_many'), hint: t('vlm.kind_denied_hint')},
    secure: {label: 'Экран защищён', many: 'Экран защищён', hint: 'экран закрыт от снимков — зрение здесь не работает'},
};

/* Фильтр по типу: человек приходит с вопросом «что упало», а не листать всё. */
const DVN = {kind: '', unseenOnly: false, query: ''};

function deviationSearch(value) {
    DVN.query = value;
    $('dvnList').scrollTop = 0;
    renderDeviations();
}

function setDeviationFilter(kind) {
    DVN.kind = kind;
    if ($('dvnList')) $('dvnList').scrollTop = 0;
    renderDeviations();
}

function toggleDeviationUnseen() {
    DVN.unseenOnly = !DVN.unseenOnly;
    if ($('dvnList')) $('dvnList').scrollTop = 0;
    renderDeviations();
}

function resetDeviationFilters() {
    DVN.kind = '';
    DVN.unseenOnly = false;
    DVN.query = '';
    if ($('dvnSearch')) $('dvnSearch').value = '';
    if ($('dvnList')) $('dvnList').scrollTop = 0;
    renderDeviations();
}

function renderDeviationKinds(list) {
    const box = $('dvnKinds');
    if (!box) return;
    if (!$('dvnSearch')) box.insertAdjacentHTML?.('afterend',
        `<input type="search" id="dvnSearch" autocomplete="off" spellcheck="false" aria-label="${esc(t('runs.search_problems'))}" placeholder="${esc(t('runs.search_problems'))}" oninput="deviationSearch(this.value)" value="${esc(DVN.query)}">`);
    const counts = {};
    list.forEach(d => { const kind = deviationDisplayKind(d); counts[kind] = (counts[kind] || 0) + 1; });
    const kinds = Object.keys(DEVIATION_KIND).filter(k => counts[k] || DVN.kind === k);
    const label = DVN.kind ? `${DEVIATION_KIND[DVN.kind]?.many || 'Проблемы'} · ${counts[DVN.kind] || 0}` : t('runs.all_problems', {n:list.length});
    setHTML(box, `<details class="runs-more dvn-filter-menu" data-runs-menu><summary class="btn sm" aria-label="${esc(label + (DVN.unseenOnly?' · '+t('problems.unseen_only'):''))}"><svg class="ic" aria-hidden="true"><use href="#i-sliders"/></svg><span>${esc(label)}${DVN.unseenOnly?' · непрочитанные':''}</span><svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary><div class="runs-more-body">
      <label class="dvn-kind-field">Тип проблемы<select aria-label="${esc(t('problems.tip_problemy'))}" onchange="setDeviationFilter(this.value)">
        <option value="">${esc(t('runs.all_problems', {n:list.length}))}</option>${kinds.map(k => `<option value="${k}"${DVN.kind === k ? ' selected' : ''}>${esc(DEVIATION_KIND[k].many)} · ${counts[k] || 0}</option>`).join('')}</select></label>
      <label class="dvn-unseen"><input type="checkbox" ${DVN.unseenOnly ? 'checked' : ''} onchange="toggleDeviationUnseen()">${esc(t('problems.unseen_only'))}</label></div></details>`);
}

function deviationAge(at) {
    const sec = Math.max(0, Math.round(Date.now() / 1000 - at));
    if (sec < 60) return sec + ' с назад';
    if (sec < 3600) return Math.round(sec / 60) + ' мин назад';
    if (sec < 86400) return Math.round(sec / 3600) + ' ч назад';
    return Math.round(sec / 86400) + ' дн назад';
}

/* Кнопка обучения — только там, где есть чему учить: без слепка преграды
   обучать нечему, а кнопка, ведущая в никуда, хуже её отсутствия. */
function deviationActions(item, titleOpensJob = false, expanded = false) {
    const out = [];
    const secondary = [];
    const repairPrimary = deviationRepairMode(item) === 'fail';
    /* Запуск ещё ждёт — «Показать, как быть» в полосе решения делает то же
       и вдобавок продолжает запуск; вторая кнопка обучения была бы дублем. */
    const canTeach = item.obstacle_file && item.job_id && !(item.kind === 'hold' && stillHeld(item));
    if (canTeach) {
        (repairPrimary ? secondary : out).push(`<button class="sm accent" onclick="teachDeviation('${item.id}')"><svg class="ic" aria-hidden="true"><use href="#i-lightbulb"/></svg>${esc(t('problems.teach_short'))}</button>`);
    }
    if (item.job_id && !titleOpensJob) {
        (repairPrimary || canTeach ? secondary : out).push(`<button class="sm" onclick="deviationToJob('${item.id}')"><svg class="ic" aria-hidden="true"><use href="#i-play"/></svg>${esc(t('inbox.open_run'))}</button>`);
    }
    if (item.scenario_key) {
        secondary.push(`<button class="sm" onclick="deviationToScenario('${item.id}')"><svg class="ic" aria-hidden="true"><use href="#i-pencil"/></svg>${esc(t('repair.open_editor'))}</button>`);
    }
    if (!item.seen) {
        secondary.push(`<button class="sm" onclick="deviationSeen('${item.id}')"><svg class="ic" aria-hidden="true"><use href="#i-check"/></svg>${esc(t('runs.mark_read'))}</button>`);
    }
    secondary.push(`<button class="sm danger" onclick="deviationDelete('${item.id}')"><svg class="ic" aria-hidden="true"><use href="#i-trash"/></svg>${esc(t('runs.remove_problem'))}</button>`);
    if (expanded) return out.concat(secondary).join('');
    if (secondary.length === 1 && !item.detail) return out.join('') + secondary[0];
    return out.join('') + runMoreHtml((item.detail ? `<p>${esc(item.detail)}</p>` : '') + secondary.join(''), undefined, true);
}

/* Задача ещё стоит и ждёт ответа? Решать можно только пока держится
   устройство: после HOLD_TIMEOUT или чужого ответа кнопки соврали бы. Правду
   про это знает журнал задач, а не строка отклонения — она написана один раз
   в момент остановки. */
function stillHeld(item) {
    return (S.jobs || []).some(job => job.id === item.job_id && job.status === 'held'
        && job.held_at === item.held_at);
}

/* Тип события неизменяем; текущую необходимость решения знает журнал. */
function deviationDisplayKind(item) {
    return item.kind === 'hold' && !stillHeld(item) ? 'hold_history' : item.kind;
}

/* Какая починка шага возможна у отклонения. step_index >= 0 бывает только у
   записанных сценариев (у них есть рецепт), поэтому без него чинить нечего.
   Для 'hold' «ещё держится ли устройство» тут не проверяем: это знает
   holdActions по журналу задач. */
function deviationRepairMode(item) {
    if (!item || !(Number.isInteger(item.step_index) && item.step_index >= 0)) return null;
    if (item.kind === 'fail') {
        return item.job_id && item.shot && item.scenario_key ? 'fail' : null;
    }
    if (item.kind === 'hold') return item.scenario_key ? 'hold' : null;
    return null;
}

/* repair.js подключается отдельно; без него кнопка должна честно сказать
   об этом, а не молча ничего не сделать. Аргументы — только из данных
   отклонения, а не из строк обработчиков. */
function callRepair(args) {
    if (typeof repairOpen !== 'function') {
        toast('починка шага не загрузилась — обновите страницу', 'bad');
        return;
    }
    repairOpen(args);
}

function deviationRepairFail(id) {
    const item = findDeviation(id);
    if (!item || deviationRepairMode(item) !== 'fail') return;
    callRepair({
        mode: 'fail',
        jobId: item.job_id,
        scenarioKey: item.scenario_key,
        stepIndex: item.step_index,
        dumpUrl: '/api/deviations/' + encodeURIComponent(item.id) + '/dump',
        miss: parseMiss(item),
        title: item.title,
        /* Починили — отклонение разобрано: помечаем прочитанным. */
        onDone: () => deviationSeen(item.id),
    });
}

function deviationRepairHold(id) {
    const item = findDeviation(id);
    if (!item || deviationRepairMode(item) !== 'hold') return;
    const job = (S.jobs || []).find(j => j.id === item.job_id);
    if (!job) {
        toast('этого запуска уже нет в журнале', 'bad');
        return;
    }
    if (!stillHeld(item)) {
        toast('этот запуск больше не ждёт решения на выбранном шаге', 'bad');
        return;
    }
    callRepair({
        mode: 'hold',
        scenarioKey: item.scenario_key,
        stepIndex: item.step_index,
        dumpUrl: '/api/devices/' + encodeURIComponent(job.serial) + '/inspect',
        jobId: item.job_id,
        heldAt: item.held_at,
        miss: parseMiss(item),
        title: item.title,
        onDone: () => deviationSeen(item.id),
    });
}

/* Главное действие карточки падения — кнопкой, а не ещё одной ссылкой. */
function deviationRepairButton(item) {
    if (deviationRepairMode(item) !== 'fail') return '';
    return `<div class="dvn-repair">
      <button type="button" class="sm accent" data-id="${esc(item.id)}"
        onclick="deviationRepairFail('${item.id}')">
        <svg class="ic" aria-hidden="true"><use href="#i-wrench"/></svg>Починить шаг</button>
    </div>`;
}

function holdActions(item) {
    if (item.kind !== 'hold' || !stillHeld(item)) return '';
    const задача = (S.jobs || []).find(j => j.id === item.job_id && j.held_at === item.held_at);
    /* Та же разметка, что у полосы в журнале задач (jobs.js: heldChoiceHtml):
       одна главная кнопка, остальное мелким «или:». */
    const extra = [];
    if (item.job_id) extra.push([t('held.k_zapusku'), `deviationToJob('${item.id}')`, 'activity']);
    if (item.scenario_key) extra.push([t('held.k_stsenariyu'), `deviationToScenario('${item.id}')`, 'scroll']);
    extra.push([t('runs.remove_problem'), `deviationDelete('${item.id}')`, 'x']);
    return heldChoiceHtml(задача || {id: item.job_id, step_index: item.step_index}, {
        /* repairable — вердикт сервера по рецепту (runner.hold_repairable). */
        repair: deviationRepairMode(item) === 'hold' && задача && задача.repairable
            ? `deviationRepairHold('${esc(item.id)}')` : '',
        open: `deviationToDevice('${esc(item.id)}')`,
        extra,
    });
}

/* Экран остановленной задачи ещё на телефоне — за ним и идут. */
function deviationToDevice(id) {
    const item = findDeviation(id);
    if (!item) return;
    const job = (S.jobs || []).find(j => j.id === item.job_id);
    if (!job) {
        toast('этого запуска уже нет в журнале', 'bad');
        return;
    }
    openDevice(job.serial);
}

/* ------------------------------------------------------------- скриншот */

/* Адрес картинки строим на клиенте: ещё один запрос за метаданными на каждую
   карточку списка был бы лишним, а имя файла и задача у отклонения уже есть. */
function deviationShotUrl(item) {
    return `/api/jobs/${encodeURIComponent(item.job_id)}/artifacts/${encodeURIComponent(item.shot)}`;
}

/* miss приходит строкой JSON или пустой строкой. Битый слепок не должен
   ронять отрисовку всего списка, поэтому тут никогда не бросаем. */
function parseMiss(item) {
    try {
        const value = JSON.parse(item && item.miss ? item.miss : '');
        return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
    } catch (e) {
        return {};
    }
}

/* Точка промаха нормирована к 0..1. Всё остальное (строки, NaN, за краем
   кадра) маркером рисовать нельзя: он показал бы не туда, а ложная подсказка
   хуже её отсутствия. */
function missPoint(miss) {
    const at = miss && miss.at;
    if (!Array.isArray(at) || at.length !== 2) return null;
    const [x, y] = at;
    const ok = v => typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= 1;
    return ok(x) && ok(y) ? {x, y} : null;
}

/* Состояние загрузки переключают классы на обёртке: обработчики короткие, а
   данных в них нет. */
const SHOT_IMG_EVENTS = `onload="this.parentNode.classList.add('ok')"
     onerror="this.parentNode.classList.add('gone')"`;

function deviationThumb(item) {
    if (!(item.shot && item.job_id)) return '';
    return `<button type="button" class="dvn-shot" data-id="${esc(item.id)}"
      aria-label="${esc('Открыть снимок экрана: ' + item.title)}"
      onclick="openDeviationShot(this.dataset.id)">
      <img loading="lazy" decoding="async" alt="" src="${esc(deviationShotUrl(item))}"
           ${SHOT_IMG_EVENTS}>
      <span class="dvn-gone">снимок удалён</span>
    </button>`;
}

/* Тело окна собирается из готовых кусков, чтобы его можно было проверить
   без браузера. Картинка не вписывается object-fit: проценты маркера
   должны ложиться ровно на пиксели снимка. */
function deviationShotBody(item, miss) {
    const point = missPoint(miss);
    const marker = point
        ? `<span class="dvn-mark${point.x > 0.6 ? ' flip' : ''}${point.y < 0.1 ? ' below' : ''}" style="left:${point.x * 100}%;top:${point.y * 100}%">
             <i></i><b>ожидали здесь</b></span>`
        : '';
    const rows = [];
    if (item.scenario_name) rows.push(['сценарий', esc(item.scenario_name)]);
    if ((item.devices || []).length) {
        rows.push([item.devices.length > 1 ? 'телефоны' : 'телефон',
            esc(item.devices.join(', '))]);
    }
    if (Number.isInteger(item.step_index) && item.step_index >= 0) {
        rows.push(['шаг', '«' + (item.step_index + 1) + '»']);
    }
    if (Array.isArray(miss.sel) && miss.sel.length) {
        rows.push(['что искали', `<code class="dvn-code">${esc(JSON.stringify(miss.sel[0]))}</code>`]);
    }
    if (Array.isArray(miss.text) && miss.text.length) {
        rows.push(['текст', esc(miss.text.join(', '))]);
    }
    return `<div class="dvn-big">
      <img alt="${esc('Экран телефона в момент проблемы: ' + item.title)}"
           src="${esc(deviationShotUrl(item))}" ${SHOT_IMG_EVENTS}>
      <span class="dvn-gone">снимок удалён</span>
      ${marker}
    </div>
    ${rows.map(([k, v]) => `<div class="kv"><span>${esc(k)}</span><b>${v}</b></div>`).join('')}`;
}

function openDeviationShot(id) {
    const item = findDeviation(id);
    if (!item || !item.shot || !item.job_id) return;
    $('mTitle').textContent = item.title;
    $('mBody').innerHTML = deviationShotBody(item, parseMiss(item));
    $('mActs').innerHTML = '<span class="sp"></span>'
        + '<button class="primary" onclick="closeModal()">Закрыть</button>';
    modalSheet('wide');
    openModal();
}

/* Группировка — только отображение: карточки и их состояние в S.deviations
   не меняются, каждая по-прежнему решается независимо (см. holdActions).
   «ждёт» намеренно не сливается в data.deviations (у каждой задачи свой
   ответ), но при повторных прогонах в одну и ту же слабую цель это даёт
   вереницу одинаковых строк подряд — тут их сворачиваем в одну, разворачивая
   по клику. */
function deviationGroupKey(item) {
    return (item.kind === 'hold' && !item.seen)
        ? `${deviationDisplayKind(item)}\u0000${item.title}\u0000${item.scenario_key || ''}`
        : null;
}

function groupDeviations(list) {
    const groups = [];
    const open = new Map();
    for (const item of list) {
        const key = deviationGroupKey(item);
        const bucket = key ? open.get(key) : null;
        if (bucket) {
            bucket.extra.push(item);
            continue;
        }
        const group = {main: item, extra: []};
        groups.push(group);
        if (key) open.set(key, group);
    }
    return groups;
}

/* Раскрытые группы помним сами: список перерисовывается каждые 6 с, и
   без этого группа схлопывалась у человека под курсором. */
const DVN_OPEN = new Set();

function deviationGroupToggle(gid, count) {
    const el = document.getElementById(gid);
    if (!el) return;
    const opened = el.classList.toggle('open');
    if (opened) DVN_OPEN.add(gid); else DVN_OPEN.delete(gid);
    const btn = el.querySelector('.dvn-group-toggle');
    if (btn) {
        setText(btn, opened ? t('problems.hide_group') : t('problems.show_group', {n:count}));
        btn.setAttribute('aria-expanded', String(opened));
        if (opened && typeof revealRunRow === 'function')
            revealRunRow($('dvnList'), btn, el.querySelector('.dvn-group-more > article'));
    }
}

function deviationGroupCard(group) {
    const main = deviationCard(group.main);
    if (!group.extra.length) return main;
    const gid = 'dvg-' + esc(group.main.id);
    const more = group.extra.map(deviationCard).join('');
    const opened = DVN_OPEN.has(gid);
    return `<div class="dvn-group${opened ? ' open' : ''}" id="${gid}">
    ${main}
    <button type="button" class="sm dvn-group-toggle" aria-expanded="${opened}" aria-controls="${gid}-more"
            onclick="deviationGroupToggle('${gid}', ${group.extra.length})">
      ${opened ? t('problems.hide_group') : t('problems.show_group', {n:group.extra.length})}</button>
    <div class="dvn-group-more" id="${gid}-more">${more}</div>
  </div>`;
}

/* Карточка проблемы в три уровня: что случилось (тип + заголовок),
   подробность одной строкой, справа — где и сколько. Главное действие —
   одна кнопка, остальное мелкими ссылками. Раньше всё шло одним весом:
   бейдж капсом, заголовок, мета через точки — сплошной текст. */
function deviationCard(item) {
    const displayKind = deviationDisplayKind(item);
    const kind = DEVIATION_KIND[displayKind] || {label: item.kind, hint: ''};
    const hint = displayKind === 'hold_history' && !(S.jobs || []).some(job => job.id === item.job_id)
        ? 'запуск не найден в загруженном журнале; текущий статус неизвестен' : kind.hint;
    const devices = item.devices || [];
    const phones = devices.length
        ? `${devices.length} ${declOfNum(devices.length, ['телефон', 'телефона', 'телефонов'])}` : '';
    const thumb = deviationThumb(item);
    const step = Number.isInteger(item.step_index) && item.step_index >= 0 ? `, шаг ${item.step_index + 1}` : '';
    /* Ждёт решения прямо сейчас: шаг, что случилось и кнопки — в карточке
       решения; длинный технический заголовок и ссылки рядом были бы вторым
       экземпляром того же. */
    const waiting = item.kind === 'hold' && stillHeld(item);
    const titleOpensJob = item.job_id && !waiting && !item.obstacle_file && !deviationRepairMode(item);
    const title = esc(waiting ? item.scenario_name || '' : item.title);
    // Archived advice belongs to the event, not to the delete dropdown.
    // Live decisions, training, screenshots and one-click repairs stay direct.
    if (titleOpensJob && item.detail && !thumb) {
        return `<article class="dvn dvn--${esc(displayKind)} issue-history ${item.seen ? 'seen' : ''}" data-id="${esc(item.id)}">
          <details ontoggle="if(this.open) revealRunRow($('dvnList'), this.firstElementChild, this.lastElementChild)">
            <summary><span class="dvn-kind" title="${esc(hint)}"><i aria-hidden="true"></i>${esc(kind.label)}</span>
              <span class="issue-history-copy"><strong>${title}</strong>${dvnMeta(item, false, phones, step)}</span>
            </summary>
            <div class="issue-history-info"><p>${esc(item.detail)}</p>
              <div class="dvn-acts">${deviationActions(item, false, true)}</div>
            </div>
          </details>
        </article>`;
    }
    const openTitle = `<button type="button" class="issue-open" data-id="${esc(item.id)}"
        aria-label="${esc(t('inbox.open_run'))} · ${title}" onclick="deviationToJob(this.dataset.id)">
        ${title}<svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></button>`;
    return `<article class="dvn dvn--${esc(displayKind)} ${item.seen ? 'seen' : ''} ${thumb ? 'has-shot' : ''}" data-id="${esc(item.id)}">
    ${thumb}
    <div class="dvn-main">
      <div class="dvn-kind" title="${esc(hint)}"><i aria-hidden="true"></i>${esc(kind.label)}</div>
      <h3 class="dvn-title">${titleOpensJob ? openTitle : title}</h3>
      ${dvnMeta(item, waiting, phones, step)}
      ${waiting ? holdActions(item) : `<div class="dvn-acts">${deviationRepairButton(item)}${deviationActions(item, titleOpensJob)}</div>`}
    </div>
  </article>`;
}

/* Где и когда — одной тихой строкой под заголовком, а не колонкой справа:
   «VK like · шаг 10 · Poco X3 · 3 мин назад». У ждущей решения сценарий уже
   в заголовке, а время — «ждёт N мин» в карточке решения. */
function dvnMeta(item, waiting, phones, step) {
    const devices = item.devices || [];
    const bits = [];
    if (item.scenario_name && !waiting) bits.push(esc(item.scenario_name + step));
    if (devices.length) bits.push(`<span title="${esc(devices.join(', '))}">${esc(devices.length <= 2 ? devices.join(', ') : phones)}</span>`);
    if (item.hits > 1) bits.push(esc(`повторов: ${item.hits}`));
    if (!waiting && Number.isFinite(item.last_at) && item.last_at > 0) bits.push(`<span class="dvn-age" data-at="${esc(item.last_at)}"></span>`);
    return bits.length ? `<span class="dvn-meta">${bits.join('<i aria-hidden="true">·</i>')}</span>` : '';
}

/* Возраст меняется каждый опрос, и будь он в строке HTML, список
   пересоздавался бы целиком вместе с миниатюрами — они мигали бы. Поэтому
   в разметке возраста нет, а вписывается он на месте после setHTML. */
function refreshDeviationAges() {
    document.querySelectorAll('#dvnList .dvn-age[data-at]').forEach(node =>
        setText(node, deviationAge(Number(node.dataset.at))));
}

async function pollDeviations() {
    const request = ++deviationsRequest;
    if (typeof failureClustersMount === 'function') {
        failureClustersMount();
        void failureClustersPoll();
    }
    let data;
    try {
        data = await api(`/api/deviations?limit=${DEVIATIONS_LIMIT}`);
    } catch (e) {
        if (request !== deviationsRequest) return;
        if (!S.deviationsLoaded) syncDeviationActions([]);
        if (!S.deviationsLoaded) setHTML($('dvnList'), emptyBig({art:'job', title:t('common.load_error'), text:t('common.load_error_hint'),
            action:{label:t('common.retry'), icon:'refresh', onClick:'pollDeviations()'}}));
        return;
    }
    /* Кнопки решения зависят от статуса задачи, а не от строки отклонения:
       без свежего журнала они висели бы над задачей, которая давно упала. */
    if (!(S.jobs || []).length) await pollJobs();
    if (request !== deviationsRequest) return;
    S.deviations = data.deviations;
    S.deviationsLoaded = true;
    /* Число непрочитанных уже на вкладке «Проблемы» — здесь только «всего». */
    setText($('dvnCount'), '');
    renderDeviations();
    /* Счётчик помощника живой, но только пока раздел на экране: в фоне
       лишний запрос раз в опрос ни к чему. */
    if ($('vlmChip')?.offsetParent && typeof vlmChipRefresh === 'function') vlmChipRefresh();
    repointModalReturn();
}

function syncDeviationActions(list) {
    const actions = $('issueHistoryActions');
    if (!actions) return;
    actions.hidden = !list.length;
    const mark = actions.querySelector('button');
    if (mark) mark.hidden = !list.some(row => !row.seen);
}

function stillHeldIssue(item) {
    return item.kind === 'hold' && stillHeld(item);
}

// The journal and incidents refresh separately. A stopped run must stay visible
// beside older history, without duplicating an already actionable event.
function pendingIssues(history) {
    if (typeof inboxItems !== 'function') return [];
    const {held, failed} = inboxItems();
    const waiting = new Map(), failures = new Set();
    for (const item of history) {
        if (item.kind === 'hold') {
            if (!waiting.has(item.job_id)) waiting.set(item.job_id, new Set());
            waiting.get(item.job_id).add(item.held_at);
        }
        if (item.kind === 'fail') failures.add(item.job_id);
    }
    const jobs = [...held.filter(j => !waiting.get(j.id)?.has(j.held_at)),
                  ...failed.filter(j => !failures.has(j.id))];
    return jobs.map(job => {
        const stopped = job.status === 'held';
        return {liveJob:job, id:'live:' + job.id, job_id:job.id, kind:stopped ? 'hold' : 'fail',
            held_at:job.held_at, scenario_name:job.scenario_name, scenario_key:job.scenario_key,
            title:stopped ? inboxReason(job) : jobFailureInfo(job).title,
            detail:stopped ? job.held_reason : job.error_info?.title,
            devices:[job.device_name,job.serial].filter(Boolean)};
    });
}

function issueRunRow(item, single) {
    const job = item.liveJob, waiting = item.kind === 'hold';
    const reason = waiting && typeof job.held_reason === 'string' && job.held_reason.length < 155
        && /^[А-Яа-яЁё]/.test(job.held_reason) && !/[<>{}\n]|Traceback|Exception|:id\//.test(job.held_reason)
        ? job.held_reason : item.title;
    const step = Number.isInteger(job.step_index) && job.step_index >= 0
        ? (Number.isInteger(job.step_total) && job.step_total > job.step_index
            ? t('problems.step_progress', {n:job.step_index + 1, total:job.step_total})
            : t('held.shag_n', {n:job.step_index + 1})) : '';
    const action = waiting ? t('problems.waiting_action') : t('jobs.view_report');
    const icon = key => `<svg class="ic" aria-hidden="true"><use href="#i-${key}"/></svg>`;
    const phone = job.device_name || job.serial;
    const quoted = /«([^»]+)»/.exec(job.step_label || '');
    const repeated = reason.includes(job.step_label) || (quoted && reason.includes(quoted[0]));
    const target = [step, !repeated && job.step_label].filter(Boolean).join(' · ');
    const art = waiting ? 'popup-guide.png' : 'farm-phone-search-empty.png';
    return `<button type="button" class="issue-run ${waiting ? 'waiting' : 'failed'}${single ? ' single' : ''}"
      data-id="${esc(job.id)}" onclick="inboxOpenRun(this.dataset.id)">
      ${single ? `<img alt="" src="assets/illustrations/${art}" width="128" height="128">` :
        `<span class="issue-symbol">${icon(waiting ? 'pause' : 'alert-circle')}</span>`}
      <span class="issue-copy">
        <span class="issue-source">${icon('phone')}${esc([phone, job.scenario_name || job.scenario_key].filter(Boolean).join(' · '))}</span>
        <strong>${esc(reason)}</strong>
        ${target ? `<span class="issue-step">${esc(target)}</span>` : ''}
      </span>
      <span class="issue-action">${esc(action)}${icon('right')}</span>
    </button>`;
}

function renderDeviations() {
    const all = S.deviations || [];
    const current = pendingIssues(all);
    const activeFilters = Boolean(DVN.kind || DVN.unseenOnly || DVN.query);
    $('view-deviations')?.classList.toggle('dvn-empty', !!S.deviationsLoaded && !all.length && current.length < 6 && !activeFilters);
    const terms = DVN.query.toLocaleLowerCase().split(/\s+/).filter(Boolean);
    const filtered = [...current, ...all].filter(item => {
        if (DVN.unseenOnly && item.seen) return false;
        if (!terms.length) return true;
        const text = [item.title,item.detail,item.scenario_name,item.scenario_key,item.job_id,item.liveJob?.step_label,item.liveJob?.error_info?.hint,
            DEVIATION_KIND[deviationDisplayKind(item)]?.label,
            ...(item.devices || [])].join(' ').toLocaleLowerCase();
        return terms.every(term=>text.includes(term));
    });
    renderDeviationKinds(filtered);
    if ($('dvnSearch')) $('dvnSearch').hidden = !all.length && current.length < 6 && !DVN.query;
    const list = filtered.filter(d => !DVN.kind || deviationDisplayKind(d) === DVN.kind);
    syncDeviationActions(list.filter(item => !item.liveJob));
    const box = $('dvnList');
    if (list.length) {
        const pending = list.filter(item => item.liveJob);
        const history = list.filter(item => !item.liveJob);
        const waiting = history.filter(stillHeldIssue);
        const others = history.filter(item => !stillHeldIssue(item));
        const active = pending.filter(item => item.kind === 'hold');
        const failed = pending.filter(item => item.kind === 'fail');
        const rows = [];
        function section(key, title, live, stored) {
            const total = live.length + stored.length;
            if (!total) return;
            rows.push(['section:' + key, `<h3 class="issue-heading">${esc(title)} <span>${total}</span></h3>`]);
            for (const item of live) rows.push([item.id, issueRunRow(item, total === 1 && list.length === 1)]);
            for (const group of groupDeviations(stored)) rows.push([group.main.id, deviationGroupCard(group)]);
        }
        section('waiting', active.length + waiting.length === 1 ? t('problems.single_wait') : t('problems.waiting_group'), active, waiting);
        section('recent', t('problems.failed_group'), failed, []);
        section('history', t('problems.history_group'), [], others);
        if (typeof runRowsPaint === 'function') runRowsPaint(box, rows);
        else setHTML(box, rows.map(row=>row[1]).join(''));
    } else {
        box._runRows = null;
        setHTML(box, (DVN.kind || DVN.unseenOnly || terms.length) ? emptyBig({
            image:'assets/illustrations/farm-phone-search-empty.png', title:t('problems.no_matches'), text:t('problems.no_matches_hint'),
            action:{label:t('jobs.reset_filters'), icon:'refresh', onClick:'resetDeviationFilters()'},
        }) : (S.jobs || []).some(job => job.status === 'held') ? emptyBig({
            intro: true, image: 'assets/illustrations/popup-guide.png', title: t('problems.waiting_title'), text: t('problems.waiting_hint'),
            action: {label: t('problems.waiting_action'), icon:'right', onClick: "showView('jobs');jobHelpOpen()"},
        }) : emptyBig({
            intro: true, image: 'assets/illustrations/farm-shield.svg',
            title: t('problems.empty_title'), text: t('problems.empty_hint'),
            action: S.jobsLoaded && !S.jobs?.length
                ? {label: t('welcome.prepare'), icon:'scroll', onClick: "showView('scen')"}
                : {label: t('problems.open_runs'), icon:'play', onClick: "showView('jobs')"},
        }));
    }
    refreshDeviationAges();
    if (typeof refreshWaitAges === 'function') refreshWaitAges(box);
}

/* Список пересоздаётся каждый опрос, а окно скрина может быть открыто:
   миниатюра, с которой оно открылось, к тому времени отсоединена, и
   closeModal не вернул бы на неё фокус. Перенацеливаем на новый элемент с тем
   же id и того же вида (миниатюра или кнопка починки — у них общий id
   отклонения, различает их класс). */
function repointModalReturn() {
    if (typeof modalReturn === 'undefined' || !modalReturn) return;
    if (modalReturn.isConnected || !modalReturn.dataset || !modalReturn.dataset.id) return;
    const id = modalReturn.dataset.id;
    const kind = modalReturn.className;
    const fresh = Array.from(document.querySelectorAll('#dvnList [data-id]'))
        .find(node => node.dataset.id === id && node.className === kind);
    if (fresh) modalReturn = fresh;
}

function findDeviation(id) {
    return (S.deviations || []).find(item => item.id === id);
}

/* Обучение прямо из строки. Слепок преграды лежит в артефактах задачи,
   поэтому отклонение помнит и задачу, и имя файла: за один прогон незнакомых
   экранов бывает несколько, и слепок у каждого свой. */
function teachDeviation(id) {
    const item = findDeviation(id);
    if (!item) return;
    deviationSeen(id);
    teachDetour(item.job_id, item.obstacle_file,
        item.kind === 'hold' ? (item.held_at ?? null) : null);
}

async function deviationToJob(id) {
    const item = findDeviation(id);
    if (!item) return;
    /* Журнал задач держит последние сотни: задача могла из него вытесниться,
       а отклонение — остаться. Молчать в этом случае нельзя. */
    let job = (S.jobs || []).find(job => job.id === item.job_id);
    if (!job) {
        try { job = await api('/api/jobs/' + encodeURIComponent(item.job_id)); }
        catch (e) { toast(e.message, 'bad'); return; }
    }
    showRuns(job.batch);
    pickJob(item.job_id);
}

function deviationToScenario(id) {
    const item = findDeviation(id);
    if (!item) return;
    if (!(S.scenarios || []).some(s => s.key === item.scenario_key)) {
        toast('сценарий больше не найден', 'bad');
        return;
    }
    showView('scen');
    pickScenario(item.scenario_key);
}

function deviationSeen(id) {
    return post(`/api/deviations/${id}/seen`)
        .then(() => {
            pollDeviations();
            pollStatus();
        })
        .catch(e => toast(e.message, 'bad'));
}

function deviationsSeenAll() {
    if (DVN.kind || DVN.query.trim()) {
        confirmModal(t('problems.mark_everything'), '<p>' + esc(t('problems.mark_hidden')) + '</p>',
            t('problems.otmetit_vse_prochitannym'), markAllDeviations);
        return;
    }
    return markAllDeviations();
}

function markAllDeviations() {
    return post('/api/deviations/seen')
        .then(result => {
            toast(`отмечено прочитанными: ${result.marked}`);
            pollDeviations();
            pollStatus();
        })
        .catch(e => toast(e.message, 'bad'));
}

function deviationDelete(id) {
    return api('/api/deviations/' + id, {method: 'DELETE'})
        .then(() => {
            pollDeviations();
            pollStatus();
        })
        .catch(e => toast(e.message, 'bad'));
}

function deviationsClear() {
    confirmModal('Очистить список проблем?',
        '<p>Будут удалены все записи, включая скрытые фильтрами. Снимки в журнале и автозакрытия останутся.</p>',
        'Очистить', () => {
            post('/api/deviations/clear')
                .then(result => {
                    toast(`убрано проблем: ${result.removed}`, 'ok');
                    pollDeviations();
                    pollStatus();
                })
                .catch(e => toast(e.message, 'bad'));
        }, true);
}
