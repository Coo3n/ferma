'use strict';

/* Данные об устройствах: опрос, выбор, поиск, переименование, обслуживание.

   Рисует не этот файл, а fleet.js: здесь только состояние и запросы к
   серверу. Разделение появилось, когда список слева стал плиткой фермы —
   логика выбора устройств от этого не изменилась, а разметка изменилась
   целиком. */

const BATTERY_LOW = 20;
const BATTERY_MID = 45;

// A slow older response must not reverse the observed transport state.
let devicePollStarted = 0, devicePollApplied = 0;

async function pollDevices(report = false) {
    const request = ++devicePollStarted;
    let list;
    try {
        list = await api('/api/devices');
    } catch (e) {
        if (request < devicePollApplied) return;
        devicePollApplied = request;
        if (typeof fleetLinks !== 'undefined') fleetLinks.update(null);
        // Ответ не получен: это ошибка загрузки, а не подтверждённо пустая ферма.
        if (!S.devicesLoaded || S.devicesError) {
            S.devicesError = true;
            S.devicesLoaded = true;
            $('view-fleet').classList.remove('loading');
            renderFleet();
            if (S.view === 'device' && window.pultOn?.()) pultRender();
        }
        if (S.view === 'start') { S.devicesError = true; if (window.startRender) startRender(); }
        if (report === true) toast(e.message, 'bad');
        return;
    }
    if (request < devicePollApplied) return;
    devicePollApplied = request;
    if (typeof fleetLinks !== 'undefined') fleetLinks.update(list);
    const recovered = S.devicesError;
    S.devicesError = false;
    S.devices = list;
    window.labAlerts?.refresh();
    if (window.notifyPower) notifyPower(list);
    if (!S.devicesLoaded || recovered) {
        // Первый ответ: до него заглушка «ферма пуста» мелькала на каждом обновлении.
        S.devicesLoaded = true;
        S.devSig = '';
        $('view-fleet').classList.remove('loading');
        renderFleet();
    }

    // Полная перерисовка нужна, только если что-то правда изменилось:
    // плитки живые, в них крутятся превью, и трогать их зря не стоит.
    /* «Ждёт решения» приходит из списка запусков, а не телефонов — входит в
       подпись, иначе плитка оставалась «занято», пока не сменится что-то ещё. */
    const signature = deviceSignature(list) + '|' + list.filter(deviceHeld).map(d => d.serial).join();
    if (signature !== S.devSig) {
        S.devSig = signature;
        renderFleet();
    }
    if (S.view === 'start' && window.startRender) startRender();
    syncDeviceNav();
    autoSelectFirst();
    // On a direct link the first list arrives after the view. Show it now,
    // including the offline state, instead of waiting for the pult timer.
    if (S.view === 'device' && window.pultOn?.()) {
        pultRender();
        if (window.syncInteractive) syncInteractive();
    }
    // Активное устройство ушло из сети или вернулось — перезапустить экран,
    // иначе заглушка «не в сети» висела бы до ручного перевыбора.
    if (S.active && window.activeOffline && activeOffline() !== !!S.streamOffline) {
        startStream();
    }
    window.mirrorCheck?.();
    if (report === true) toast(list.length ? t('fleet.list_updated') : t('fleet.none_found'));
}

function matchesQuery(device) {
    if (!S.query) return true;
    const normalize = s => String(s || '').toLowerCase().replace(/ё/g, 'е');
    const tags = (device.tags || []).map(normalize);
    const fields = [device.name, device.serial, device.brand, device.model, device.group,
        device.android && 'Android ' + device.android].map(normalize).concat(tags);
    return normalize(S.query).trim().split(/\s+/).every(word =>
        fields.some(field => field.includes(word)) ||
        (word.startsWith('#') && word.length > 1 && tags.some(tag => tag.includes(word.slice(1)))));
}

function deviceSignature(list) {
    return JSON.stringify([
        S.active, [...S.selected].sort(), [...S.hidden].sort(),
        S.showHidden, S.query, FLEET.filter, FLEET.group, FLEET.tag,
        list.map(d => [d.serial, d.name, d.brand, d.model, d.online, d.enabled, d.state, d.busy_job, d.lab_only, d.lab_state_error,
            d.battery, d.temperature, d.android, d.warnings,
            d.screen && [d.screen.on, d.screen.locked], d.charging, d.width, d.height,
            d.power && [d.power.state, d.power.acked, Math.ceil((d.power.grace_left || 0) / 60)], d.group, d.tags,
            (d.accounts || []).map(a => a.platform + a.status).join()]),
    ]);
}

/* Запуск на телефоне стоит и ждёт человека — самое срочное состояние:
   на ферме оно не должно выглядеть обычным «занято». */
function deviceHeld(device) {
    return !!device.busy_job && (S.jobs || []).some(j => j.serial === device.serial && j.status === 'held');
}

function statusClass(device) {
    if (!device.online) return 'off';
    if (deviceHeld(device)) return 'held';
    if (device.busy_job) return 'busy';
    return device.warnings.length ? 'err' : 'on';
}

/* Первое устройство подставляем сами, но только один раз и только если
   пользователь ещё ничего не выбрал: иначе опрос перебивал бы выбор.

   «Один раз» — буквально: без autoPicked флаг сравнивал бы только S.active,
   а S.active снова становится null после closeDevice(). Опрос идёт каждые
   2.5 с, и на следующем же тике подстановка тихо переоткрывала бы устройство,
   которое человек только что закрыл явной кнопкой. */
let autoPicked = false;

/* Раньше первый телефон молча становился «открытым» прямо на ферме: в
   шапке появлялся чип, плитка подсвечивалась, крутился поток экрана, а
   «Настроить» без выделения била по нему. Теперь телефон открывают только
   руками; автовыбор остался лишь для прямой ссылки #device без серийника. */
function autoSelectFirst() {
    if (S.view !== 'device') return;
    if (autoPicked || S.active || S.query) return;
    const first = S.devices.find(d => d.online && !S.hidden.has(d.serial));
    if (first) {
        autoPicked = true;
        setActive(first.serial);
    }
}

function filterDevices(value) {
    S.query = value.trim().toLowerCase();
    S.devSig = '';
    renderFleet();
}

function toggleHidden() {
    S.showHidden = !S.showHidden;
    S.devSig = '';
    renderFleet();
}

function hideDevice(serial) {
    S.hidden.add(serial);
    if (typeof fleetLinks !== 'undefined') fleetLinks.render();
    saveHidden();
    S.selected.delete(serial);
    post(`/api/devices/${serial}/enabled`, {enabled: false}).catch(() => {
    });
    if (S.active === serial) {
        S.active = null;
        setText($('scrTitle'), 'Экран');
        startStream();
        syncDeviceNav();
    }
    S.devSig = '';
    renderFleet();
    closeModal();
    toast('телефон скрыт — вернуть можно внизу фермы');
}

function unhideDevice(serial) {
    S.hidden.delete(serial);
    saveHidden();
    post(`/api/devices/${serial}/enabled`, {enabled: true}).catch(() => {
    });
    S.devSig = '';
    renderFleet();
    closeModal();
    toast('телефон возвращён в список', 'ok');
}

/* Выбрать можно только то, что можно запустить: в сети и не скрыто. Так
   ведут себя галочка, «Выбрать все», Shift/Ctrl-клик и рамка одинаково. */
function selectable(serial) {
    const d = S.devices.find(x => x.serial === serial);
    return !!d && d.online && !S.hidden.has(serial);
}

function toggleSel(serial, on) {
    if (on && !selectable(serial)) return;
    if (on) S.selected.add(serial);
    else S.selected.delete(serial);
    S.devSig = '';
}

function selectAll(on) {
    S.selected.clear();
    if (on) {
        S.devices
            .filter(d => d.online && !S.hidden.has(d.serial) && matchesQuery(d) && passesFilter(d))
            .forEach(d => S.selected.add(d.serial));
    }
    S.devSig = '';
    renderFleet();
}

function markActive() {
    document.querySelectorAll('#fleet .tile').forEach(el =>
        el.classList.toggle('active', el.dataset.serial === S.active));
}

/* Кнопка «Устройство» в шапке — единственный след раскрытой карточки в
   навигации. Заодно догоняем заголовок рабочего места: при заходе по ссылке
   вида #device/SERIAL имя ещё неизвестно — устройств просто нет в списке,
   первый опрос не успел прийти. */
function syncDeviceNav() {
    const button = $('navDevice');
    if (!button) return;
    const device = S.devices.find(d => d.serial === S.active);
    /* На самом рабочем месте чип прячется: он существует, чтобы вернуться к
       открытому устройству из другого раздела («Вернуться к открытому
       устройству» в его title), а стоя на устройстве — повторяет имя,
       которое уже написано в панели ниже, и добивает шапку, где и так
       логотип, четыре раздела, две сводки и кнопка adb. Закрыть устройство
       можно кнопкой «← Ферма» там же в панели. */
    button.hidden = !device || S.view === 'device';
    if (device) {
        setText($('navDeviceName'), device.name);
        const title = $('scrTitle');
        setText(title, device.name);
        /* Заряд, температура и версия Android — в подсказке крошки, а не
           отдельной строкой: то же самое написано на плитке фермы, и ради
           этого держать над рабочим местом целую панель незачем. */
        if (title) title.title = fleetMeta(device);
    }

}

/* Конструктор живёт на экране телефона. Раньше без открытого телефона
   «Создать записью» и «Изменить» были серыми — человек шёл на ферму,
   открывал телефон и возвращался. Теперь телефон выбирается прямо здесь;
   если свободный в сети один — без вопросов. */
function pickPhone(title, then, force) {
    if (S.active && !force) {
        const cur = S.devices.find(d => d.serial === S.active);
        if (cur?.online && !cur.busy_job && cur.enabled !== false && !cur.lab_only && !cur.lab_state_error && !S.hidden.has(cur.serial)) return then(S.active);
    }
    const free = S.devices.filter(d => d.online && d.enabled !== false && !d.lab_only && !d.lab_state_error && !S.hidden.has(d.serial));
    free.sort((a, b) => Number(!!a.busy_job) - Number(!!b.busy_job));
    if (!free.length) {
        $('mTitle').textContent = 'Нет доступных телефонов';
        $('mBody').innerHTML = '<p>' + esc(t('scen.connect_hint')) + '</p>';
        $('mActs').innerHTML = `<button onclick="scenarioCreateChoose('gallery')">${esc(t('welcome.templates'))}</button><button class="primary" onclick="closeModal();deviceConnectOpen()">Подключить телефон</button>`;
        return openModal();
    }
    const idle = free.filter(d => !d.busy_job);
    if (idle.length === 1 && !force) return then(idle[0].serial);
    $('mTitle').textContent = title;
    $('mBody').innerHTML = `<div class="phone-picker-toolbar"><label class="phone-picker-search"><svg class="ic" aria-hidden="true"><use href="#i-search"/></svg><input type="search" id="phonePickerSearch" aria-label="${esc(t('device.picker_search'))}" placeholder="${esc(t('device.picker_search'))}" oninput="pickPhoneFilter(this.value)"></label><span id="phonePickerCount" role="status" aria-live="polite"></span></div><div class="phone-picker-results"><div class="phone-pick phone-pick-cards">${free.map(d => `
      <button type="button" data-phone-search="${esc([d.name, d.serial, d.group, ...(d.tags || [])].filter(Boolean).join(' ').toLocaleLowerCase())}" class="${d.serial === S.active ? 'on' : ''}" aria-pressed="${d.serial === S.active}"
        ${d.busy_job ? 'disabled' : ''} onclick="closeModal();pickPhoneGo(${esc(JSON.stringify(d.serial))})" ${d.busy_job ? `title="${esc(t('device.picker_busy_hint'))}"` : ''}>
        <span class="phone-pick-art" aria-hidden="true"><svg class="ic"><use href="#i-phone"/></svg></span>
        <b>${esc(d.name)}</b>
        <span class="phone-pick-state"><i class="dot ${d.busy_job ? 'busy' : 'on'}" aria-hidden="true"></i>${esc((d.busy_job ? t('device.picker_busy') : t('device.picker_ready')))}</span>
        ${d.group ? `<small class="phone-pick-group">${esc(d.group)}</small>` : ''}
        ${d.serial === S.active ? `<svg class="ic phone-pick-current" role="img" aria-label="${esc(t('device.picker_current'))}"><use href="#i-check"/></svg>` : ''}
      </button>`).join('')}</div><div class="phone-picker-empty" id="phonePickerEmpty" hidden><img src="/assets/illustrations/farm-phone-search-empty.png" width="180" height="180" alt=""><strong>${esc(t('device.picker_none'))}</strong></div></div>`;
    $('mActs').innerHTML = '<button onclick="closeModal()">Отмена</button>';
    PICK_PHONE.then = then;
    modalSheet('phone-picker-sheet');
    pickPhoneFilter('');
    openModal();
}

function pickPhoneFilter(query) {
    const value = String(query || '').trim().toLocaleLowerCase();
    const buttons = [...document.querySelectorAll('.phone-pick-cards > button[data-phone-search]')];
    // Закрепляем текущую высоту только на время поиска. Без запроса
    // список занимает ровно столько места, сколько нужно карточкам.
    const list = buttons[0]?.parentElement;
    if (list) {
        if (!value) list.style.height = '';
        else if (!list.style.height) list.style.height = list.offsetHeight + 'px';
        list.scrollTop = 0;
    }
    let shown = 0;
    buttons.forEach(button => {
        button.hidden = !button.dataset.phoneSearch.includes(value);
        if (!button.hidden) shown++;
    });
    setText($('phonePickerCount'), t('device.picker_count', {n: shown, total: buttons.length}));
    if ($('phonePickerEmpty')) $('phonePickerEmpty').hidden = shown > 0;
}

const PICK_PHONE = {then: null};

function pickPhoneGo(serial) {
    const then = PICK_PHONE.then;
    PICK_PHONE.then = null;
    if (then && S.devices.some(d => d.serial === serial && d.online && !d.busy_job && d.enabled !== false && !d.lab_only && !d.lab_state_error && !S.hidden.has(serial))) then(serial);
    else if (then) toast('Этот телефон уже недоступен. Выберите другой.', 'bad');
}

/* «Сменить телефон» на странице телефона: конструктор со всеми шагами
   остаётся, меняется только экран. Идущая запись встаёт на паузу — иначе
   следующее нажатие записалось бы по разметке чужого экрана. */
function switchPhone() {
    const recording = !!(window.REC && REC.on);
    pickPhone(recording ? t('device.kakoy_telefon_zapis') : t('device.kakoy_telefon'), serial => {
        if (serial === S.active) return;
        if (window.REC) {
            if (REC.on && window.recPause) {
                recPause();
                toast(t('device.zapis_na_pauze'));
            }
            REC.dump = null;
        }
        setActive(serial);
        if (window.REC?.builder && REC.draftOwner && typeof recSave === 'function') recSave();
        showView('device');
    }, true);
}

function setActive(serial) {
    if (S.active === serial) return;
    if (window.REC && REC.runOpen && typeof recRunClose === 'function') recRunClose();
    if (window.REC && REC.on) recPause();
    if (window.liveControlOff) liveControlOff();   // «управляю» не переезжает с устройством
    if (window.stopSync && window.BULK && BULK.sync) stopSync();   // и синхронный режим тоже
    S.active = serial;
    const device = S.devices.find(d => d.serial === serial);
    setText($('scrTitle'), device ? device.name : 'Экран');
    markActive();
    syncDeviceNav();
    if (window.REC) REC.packages = null;
    if (window.APP_PICK) delete APP_PICK.byDevice[S.active];   // список приложений у каждого свой
    startStream();
    if (window.syncInteractive) syncInteractive();
}

function renameDevice(serial) {
    const device = S.devices.find(d => d.serial === serial);
    const current = device ? (device.label || device.model) : '';
    promptModal('Название телефона', 'Название', current, 'Сохранить', async label => {
        try {
            await post(`/api/devices/${serial}/label`, {label});
        } catch (e) {
            toast('не удалось переименовать: ' + e.message, 'bad');
            return;
        }
        if (S.active === serial) {
            setText($('scrTitle'), label || (device && device.model) || serial);
        }
        S.devSig = '';
        pollDevices();
        toast(label ? 'переименовано' : 'название сброшено на модель', 'ok');
    });
}

function deviceLabel(serial) {
    const device = S.devices.find(d => d.serial === serial);
    return device ? device.name : serial;
}

function prepareSelected() {
    if (!S.selected.size) return toast('Сначала выберите телефоны.', 'bad');
    phoneCenterOpen('prepare',[...S.selected]);
}

async function recoverDevice() {
    if (!S.active) return;
    try {
        const result = await post(`/api/devices/${S.active}/recover`);
        toast(result.message, 'ok');
        startStream();
    } catch (e) {
        toast(e.message, 'bad');
    }
}

/* Переподключение рвёт связь со всеми телефонами сразу — идущие прогоны
   упадут. Поэтому второе нажатие и предупреждение, сколько работы оборвётся. */
async function restartAdb(ev) {
    const btn = ev && ev.currentTarget;
    if (btn && !armConfirm(btn, btn.textContent.trim() ? 'Нажмите ещё раз' : '')) {
        const busy = S.devices.filter(d => d.busy_job).length;
        toast(busy ? `нажмите ещё раз: связь со всеми телефонами прервётся, ${busy} ${declOfNum(busy, ['запуск оборвётся', 'запуска оборвутся', 'запусков оборвутся'])}`
            : 'нажмите ещё раз: связь со всеми телефонами на секунду прервётся', busy ? 'bad' : undefined);
        return;
    }
    try {
        toast((await post('/api/adb/restart')).message, 'ok');
    } catch (e) {
        toast(e.message, 'bad');
    }
}

/* Закрыть устройство — явное действие, а не побочный эффект перехода.
   Раньше выйти из рабочего места было нечем: кнопка устройства продолжала
   висеть в шапке и с фермы читалась как незакрытый раздел. */
function closeDevice() {
    const незаписано = window.REC && REC.steps && REC.steps.length;
    const уйти = () => {
        if (window.REC && REC.on) recPause();
        if (window.stopSync && window.BULK && BULK.sync) stopSync();
        S.active = null;
        syncDeviceNav();
        showView('fleet');
        // Иначе трансляция экрана продолжает крутиться на закрытом устройстве:
        // <img> с MJPEG-соединением остаётся в DOM, никто его не рвёт, а
        // захват кадров на бэкенде не видит, что зритель ушёл. Ровно то же
        // самое делает hideDevice() при скрытии активного устройства.
        startStream();
    };
    if (незаписано) {
        confirmModal('Закрыть телефон',
            `<p>Запись прервётся, шаги (${незаписано}) останутся в черновике.</p>`,
            'Закрыть', уйти, true);
        return;
    }
    уйти();
}
