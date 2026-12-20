'use strict';

/* Навигация, строка состояния, опросы. Загружается последним. */

const POLL_STATUS_MS = 3000;
const POLL_DEVICES_MS = 2500;
const POLL_JOBS_MS = 2000;
const POLL_SCENARIOS_MS = 15000;
/* Отклонения — редкий поток: значок непрочитанных едет вместе с
   /api/status, а сам список освежается пореже и нужен только на открытом
   разделе. */
const POLL_DEVIATIONS_MS = 6000;

const VIEWS = ['start', 'fleet', 'device', 'scen', 'apps', 'gallery', 'jobs', 'deviations', 'schedule', 'accounts'];

/* ------------------------------------------------------------- навигация */

/* В истории остаётся только непрозрачный номер перехода, без данных шагов.
   recOpen/recDone меняют editRequest, даже если открыли тот же файл заново.
   Сами шаги могут менять массив при отмене правки — это тот же черновик. */
let builderEntry = null;

function currentBuilderEntry(serial) {
    return !!(window.REC && builderEntry && builderEntry.id === history.state?.builder
        && builderEntry.serial === serial && S.active === serial
        && builderEntry.request === REC.editRequest
        && builderEntry.session === REC.situationSession
        && builderEntry.rule === REC.situationRuleEdit);
}

function syncViewHistory(name, replaceHistory = false) {
    const phone = name === 'device' ? '#device/' + encodeURIComponent(S.active) : '';
    const builder = phone && window.REC?.builder;
    const hash = builder ? phone + '/builder' : phone || '#' + name;
    const same = location.hash === hash;
    if (same && (!builder || currentBuilderEntry(S.active))) return;
    let state = null;
    if (builder) {
        builderEntry = {
            id: recStepUid(), serial: S.active, request: REC.editRequest,
            session: REC.situationSession, rule: REC.situationRuleEdit,
            fromPhone: location.hash === phone || (same && !!builderEntry?.fromPhone),
        };
        state = {builder: builderEntry.id};
    }
    // Нормализация маршрута при «Назад» не должна создавать новый переход.
    if (!same && location.hash && !replaceHistory) history.pushState(state, '', hash);
    else history.replaceState(state, '', hash);
}

function returnToPhoneHistory() {
    // Возврат на уже открытый пульт не добавляет в историю петлю.
    if (currentBuilderEntry(S.active) && builderEntry.fromPhone) history.back();
    else syncViewHistory('device', true);
}

/* Верхний уровень: Задача / Результаты / Телефоны.

   Уход с устройства ставит запись на паузу: она держит экран замороженным,
   а вне рабочего места это читается как зависший интерфейс. */
function showView(name, replaceHistory = false) {
    if (!VIEWS.includes(name)) name = 'fleet';
    if (name === 'device' && !S.active) {
        toast('сначала откройте телефон', 'bad');
        name = 'fleet';
    }
    if (name !== 'device' && window.REC && REC.on) recPause();

    if (S.view !== name) {
        window.hideFarmTip?.();
        $('toast')?.querySelectorAll?.('.toast[data-context="view"]').forEach(el => el.remove());
        document.querySelectorAll('header .farm-tools[open]').forEach(menu => { menu.open = false; });
    }
    S.view = name;
    document.querySelectorAll('.view').forEach(view =>
        view.classList.toggle('on', view.id === 'view-' + name));
    syncAreaNav(name);

    syncViewHistory(name, replaceHistory);

    /* Чип устройства в шапке зависит от текущего раздела (на самом
       устройстве он прячется), а не только от того, что устройство
       открыто, — иначе он обновлялся бы лишь со следующим опросом. */
    if (window.syncDeviceNav) syncDeviceNav();

    if (name === 'start' && window.startRender) startRender();
    if (name === 'scen') window.scDraftRefresh?.();
    if (name === 'fleet') renderFleet();
    if (name === 'accounts') loadAccounts();
    if (name === 'apps') apkShow();
    if (name === 'gallery') galleryShow();
    /* Фильтр «этот запуск» подменяет S.jobs; вне «Запусков» он только
       прятал бы чужие задачи от экрана телефона и «Проблем». */
    if (name !== 'jobs' && S.runBatch) S.runBatch = '';
    /* Вне этих разделов задачи опрашиваются редко — при входе догоняем сразу. */
    if (JOBS_LIVE_VIEWS.has(name)) pollJobs();
    if (name === 'deviations') pollDeviations();
    if (name === 'schedule' && window.schShow) schShow();
    // Заход на устройство мимо recOpen() (клик по плитке фермы, а не «Создать
    // записью») иначе оставлял бы схему и список непрокрашенными: их рисует
    // recRender(), а не сам показ вкладки.
    if (name === 'device' && window.REC) recRender();
    if (name === 'device' && window.pultSync) pultSync();
}

/* Адрес страницы — часть состояния: ссылку на конкретное устройство можно
   отправить коллеге или оставить в закладке. */
function applyHash() {
    if ($('modal')?.classList.contains('on')) closeModal();
    const raw = location.hash.replace(/^#/, '');
    const [name, serial, mode] = raw.split('/');
    if (name === 'shift' || name === 'lab') {
        const lab = name === 'lab' || serial === 'lab';
        showView(lab ? 'fleet' : 'accounts', true);
        if (lab) phoneCenterOpen('lab',[]);
        else accountShiftOpen();
        return;
    }
    if (name === 'rehearsal') {
        showView('gallery', true);
        return;
    }
    if (serial && name === 'device') {
        let decoded;
        try {
            decoded = decodeURIComponent(serial);
        } catch (e) {
            showView('fleet', true);
            return;
        }
        const builder = mode === 'builder' && currentBuilderEntry(decoded);
        if (mode === 'builder' && !builder && decoded !== S.active) {
            showView('fleet', true);
            return;
        }
        if (window.REC) {
            if (REC.on) recPause();
            if (!builder && REC.builder && window.situationActive && (situationActive() || SITUATION.editor)) {
                showView('fleet', true);
                situationPending();
                return;
            }
            REC.builder = builder;
        }
        setActive(decoded);
        showView('device', true);
        return;
    }
    showView(name || 'fleet', true);
}

window.addEventListener('hashchange', applyHash);

/* --------------------------------------------------------- горячие клавиши */

document.addEventListener('keydown', ev => {
    if (ev.defaultPrevented || ev.metaKey || ev.ctrlKey || ev.altKey) return;
    if ($('modal').classList.contains('on')) return;
    if (ev.key === 'Escape') {
        const menu = ev.target.closest('.recbar .recmore[open], #mirror .recmore[open], .sc-extra[open]') || ev.target.closest('#recMore[open]');
        if (menu) {
            ev.preventDefault();
            menu.open = false;
            menu.querySelector('summary').focus();
            return;
        }
    }
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(ev.target.tagName)) return;
    // Живая клавиатура забирает нажатия себе — см. screen.js.
    if (window.canInteract && canInteract() && $('kbCapture').checked) return;

    const keys = {g: 'fleet', s: 'scen', j: 'jobs', d: 'device', o: 'deviations'};
    const view = keys[ev.key.toLowerCase()];
    if (view) {
        ev.preventDefault();
        showView(view);
        return;
    }
    if (ev.key === '/') {
        ev.preventDefault();
        const view = $('view-' + S.view);
        const search = (S.view === 'device' && $('stepQuery')?.getClientRects().length)
            ? $('stepQuery') : view?.querySelector?.('#devSearch, #galSearch, input[type="search"]');
        if (search?.getClientRects().length && !search.disabled) {
            search.focus();
            search.select();
        } else {
            showView('fleet');
            $('devSearch').focus();
        }
    }
    if (ev.key === 'Escape' && S.view === 'device') {
        if (window.REC?.builder && REC.runOpen) {
            if ($('runSettings')?.open) {
                $('runSettings').open = false;
                $('runSettings').querySelector('summary').focus();
            } else {
                recRunClose();
                $('btnRecRun')?.focus();
            }
        } else if (window.REC?.builder) pultBack();
        else showView('fleet');
    }
});

/* ------------------------------------------------------------ состояние */

function syncAlertBadge() {
    if (S.alertActive == null) return;
    const {alertActive:active, alertHeld:held, alertUnseen:deviated} = S;
    // An unread incident can also refer to the same job. Keep its count separate.
    const attention = held + (window.inboxItems ? inboxItems().failed.length : 0);
    const rejected = typeof checkAlertCount==='function' ? checkAlertCount() : 0;
    const jobWaiting = attention || deviated;
    const lab = window.labAlerts?.count() || 0;
    const waiting = jobWaiting + rejected + lab;
    setHTML($('stJobs'), '');
    const badge = $('navJobs');
    badge.hidden = !!waiting || !active;
    setText(badge, active);
    const dvnBadge = $('navDeviations');
    dvnBadge.hidden = !waiting;
    const alertLabel = (attention ? 'Ждут решения: ' + held + '. Недавние сбои: ' + (attention - held)
        : 'Непрочитанные проблемы: ' + deviated) + (rejected ? '. ' + t('checks.badge',{n:rejected}) : '')
        + (lab ? '. ' + t('watch.count',{n:lab}) : '');
    dvnBadge.setAttribute?.('aria-label', alertLabel);
    dvnBadge.title = alertLabel;
    setText($('navDeviationsCount'), waiting);
    $('navRunsButton').setAttribute('aria-label', jobWaiting
        ? 'Запуски. Требуют внимания: ' + jobWaiting
        : active ? 'Запуски. Активных запусков: ' + active : 'Запуски');
    document.querySelectorAll('[data-dvn-count]').forEach(el => setText(el, deviated || ''));
}

let statusRequest = 0;
async function pollStatus() {
    const request = ++statusRequest;
    try {
        const status = await api('/api/status');
        if (request !== statusRequest) return;
        S.scheduleTimezone = status.schedule_timezone || '';
        if ($('schTimezone')) setText($('schTimezone'), window.schTimezoneLabel ? schTimezoneLabel() : '');
        /* Шапка молчит, пока всё штатно: «сколько в сети» уже на карточках
           фермы, итоги ok/сбой — в «Задачах» и «Отклонениях». Здесь только то,
           что нужно знать с любой страницы: идёт работа или что-то сломалось. */
        /* Нет scrcpy — гасим саму кнопку «В окне» с причиной, а не держим
           вечное оранжевое предупреждение в шапке на каждом экране. */
        setHTML($('stStatus'), '');
        const scr = $('btnScrcpy');
        if (scr && window.disableWithReason) disableWithReason(scr, !status.scrcpy, 'Установите scrcpy на компьютер фермы');

        const jobs = status.jobs || {};
        S.startStatus = {running: jobs.running || 0, queued: jobs.queued || 0, held: jobs.held || 0};
        if (S.view === 'start' && window.startRender) startRender();
        const held = jobs.held || 0;
        if (window.notifyHeld) notifyHeld(held, status.held_episodes);
        /* Отменяемая задача ещё держит устройство, пока шаг не дошёл до
           проверки отмены, — значок в полёте её обязан учитывать. */
        const active = (jobs.queued || 0) + (jobs.running || 0) + held
            + (jobs.cancelling || 0);
        // A single nav badge prioritizes attention; activity remains available in Results.
        const deviated = status.deviations_unseen || 0;
        S.alertHeld = held;
        S.alertUnseen = deviated;
        S.alertActive = active;
        if (typeof checkAlertsRefresh==='function') checkAlertsRefresh();
        syncAlertBadge();
    } catch (e) {
        if (request !== statusRequest) return;
        S.startStatus = null;
        if (S.view === 'start' && window.startRender) startRender();
        setHTML($('stStatus'), '<span style="color:var(--bad)">сервер недоступен</span>');
    }
}

/* ------------------------------------------------------------ опросы */

/* Скрытая вкладка ничего не показывает, а опросы продолжают дёргать adb на
   всех телефонах. Гасим их до возвращения — и сразу освежаем при возврате,
   чтобы не смотреть на устаревшую ферму лишние секунды. */
const timers = [];
const JOBS_LIVE_VIEWS = new Set(['jobs', 'deviations', 'device']);
const JOBS_IDLE_EVERY = 5;   // 5 × POLL_JOBS_MS = раз в 10 с вне этих разделов
let jobsTick = 0;

function startPolling() {
    if (timers.length) return;
    timers.push(
        setInterval(pollStatus, POLL_STATUS_MS),
        setInterval(pollDevices, POLL_DEVICES_MS),
        /* Задачи нужны целиком только там, где их читают: «Запуски»,
           «Проблемы» и экран телефона (остановленная задача держит его).
           На остальных разделах значок «Запуски» живёт на /api/status, а
           список подтягиваем реже — раз в JOBS_IDLE_EVERY тиков. */
        setInterval(() => {
            jobsTick = (jobsTick + 1) % JOBS_IDLE_EVERY;
            if (JOBS_LIVE_VIEWS.has(S.view) || !jobsTick || document.querySelector('#modal.on .inbox-sheet')) pollJobs();
        }, POLL_JOBS_MS),
        setInterval(loadScenarios, POLL_SCENARIOS_MS),
        /* Список отклонений дёргаем только на открытом разделе: значок в
           навигации и так приходит со статусом, а строки в закрытой вкладке
           никто не читает. */
        setInterval(() => {
            if (S.view === 'deviations') pollDeviations();
        }, POLL_DEVIATIONS_MS),
    );
}

function stopPolling() {
    timers.forEach(clearInterval);
    timers.length = 0;
}

/* В скрытой вкладке остаётся один дешёвый опрос статуса: телефоны он не
   трогает, а без него «ферма ждёт вас» не дошло бы до человека. */
let hiddenTimer = null;

document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
        stopPolling();
        hiddenTimer = hiddenTimer || setInterval(pollStatus, 10000);
        return;
    }
    clearInterval(hiddenTimer);
    hiddenTimer = null;
    pollStatus();
    pollDevices();
    pollJobs();
    if (S.view === 'deviations') pollDeviations();
    startPolling();
});

/* ------------------------------------------------------------ запуск */

syncInteractive();   // до первого опроса экран уже обязан быть витриной
$('recAutoAnchor').checked = recAutoAnchorOn();
applyHash();
document.documentElement.classList.remove('boot');
setTimeout(() => document.documentElement.classList.remove('nofx'), 900);
pollStatus();
pollDevices();
loadScenarios();
pollJobs();
startPolling();

window.addEventListener('storage', event => {
    if (S.view === 'scen' && (!event.key || event.key.startsWith('farm.recorder.draft'))) window.scDraftRefresh?.();
});
