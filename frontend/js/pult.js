/* Пульт телефона. С фермы телефон открывают, чтобы им управлять: экран во
   всю высоту, справа — кнопки, приложения, текст, файлы и запись.
   Конструктор (рабочее место записи) появляется по «Записать
   сценарий», при правке и обучении — и пока он нужен, пульт спрятан.

   Поле текста, «живая клавиатура» и полоса «запуск ждёт» не дублируются:
   это те же узлы, что под экраном в конструкторе, их переносят в пульт и
   обратно (pultPlace). Два поля ввода с одним смыслом путали бы. */

const PULT = {apps: {}, appsFor: '', rec: null, recTimer: null};

/* Какие узлы переезжают в пульт: id → слот в пульте. */
/* «Стоп-кадр» и «В окне» в пульте уезжают в док под экраном: полоса над
   экраном ради двух кнопок съедала высоту телефона. */
const PULT_MOVES = [['deviceHeldBar', 'held'], ['padText', 'text'], ['kbLabel', 'kb'],
    ['btnStream', 'stream'], ['btnScrcpy', 'stream']];

function pultOn() {
    const work = $('work');
    return !!(work && work.classList.contains('pult-on'));
}

/* Пульт, если конструктор не нужен: не пишут, не правят, не учат. */
function pultSync() {
    const work = $('work');
    if (!work || !window.REC) return;
    if (window.jobResumePhoneReturnSync) jobResumePhoneReturnSync();
    /* Правка или обучение сами по себе пульт не прячут: открыли телефон с
       фермы — показываем пульт, а к начатой правке ведёт кнопка внизу
       («Продолжить правку»). Раньше вход с фермы попадал прямо в конструктор. */
    const on = !(REC.builder || REC.on);
    if (work.classList.contains('pult-on') !== on) {
        work.classList.toggle('pult-on', on);
        pultPlace(on);
        if (!on && REC.view === 'scheme' && window.recSchemeSpine) recSchemeSpine();
        if (window.recOverlaySync) recOverlaySync();
    }
    if (on) pultRender();
    if (window.syncInteractive) syncInteractive();   // в пульте экран живой сразу
}

function pultPlace(on) {
    PULT_MOVES.forEach(([id, slot]) => {
        const node = $(id);
        if (!node) return;
        if (!node._home) node._home = {parent: node.parentNode, next: node.nextSibling};
        if (on) {
            const target = document.querySelector(`.pult-slot[data-slot="${slot}"]`);
            if (target) target.appendChild(node);
        } else {
            node._home.parent.insertBefore(node, node._home.next);
        }
    });
}

/* «Записать сценарий»: новый сценарий и сразу запись. Если recNew открыл
   диалог (восстановить черновик, выбрать телефон) — запись не начинаем:
   кликать по экрану под диалогом нельзя, человек нажмёт «Запись» сам. */
function recBegin(command) {
    if (!command && (REC.edit || REC.teach)) {   // вернуться к начатой правке, а не начинать новую
        REC.builder = true;
        pultSync();
        return;
    }
    recNew(!!command);
    if (REC.builder && S.view === 'device' && !$('modal').classList.contains('on')) recStart();
}

/* Из конструктора обратно к пульту. Шаги не теряются — остаются черновиком. */
function pultBack() {
    if (REC.on) recPause();
    REC.builder = false;
    pultSync();
}

/* ------------------------------------------------------------ содержимое */

/* Заготовки с бликом на месте чипов, пока данных нет: раньше пустые
   заголовки мигали «команд нет» / «Загружаю…», а потом подменялись. */
function pultSkelChips(widths) {
    return widths.map(w => `<span class="sk sk-chip" style="--w:${w}px"></span>`).join('');
}

function pultRender() {
    const device = S.devices.find(d => d.serial === S.active);
    $('pult').classList.toggle('loading', !device);
    if (!device) return;
    setText($('pultName'), device.name);
    $('pultName').title = device.name;
    const bits = [];
    if (device.battery != null) bits.push(`${device.battery}%${device.charging ? ' ⚡' : ''}`);
    if (device.temperature != null && device.temperature >= 40) bits.push(`${Math.round(device.temperature)}°`);
    if (device.group) bits.push(device.group);
    new Set((device.accounts || []).map(a => PLATFORM_NAMES[a.platform] || a.platform)).forEach(p => bits.push(p));
    if (device.rest) bits.unshift(t('power.pult_otdyhaet', {reason: device.rest}));
    if (!device.online) bits.unshift(t('pult.ne_v_seti'));
    else if (heldHere()) bits.unshift(t('pult.waiting_decision'));
    else if (device.busy_job) bits.unshift(t('pult.idet_zapusk'));
    setText($('pultMeta'), bits.join(' · '));
    $('pultMeta').title = bits.join(' · ');
    pultTagsRender(device);

    const continues = REC.steps.length;
    setText($('btnRecBegin').querySelector('span'), REC.edit ? t('pult.prodolzhit_pravku')
        : continues ? t('pult.prodolzhit_zapis', {n: continues}) : t('pult.zapisat_stsenariy'));
    $('btnRecBegin').title = REC.edit ? t('pult.prodolzhit_pravku_title', {name: REC.edit.meta.name || REC.edit.key}) : '';

    if (PULT.appsFor !== device.serial && device.online) pultLoadApps(device.serial);
    if (PULT.recFor !== device.serial) pultRecRestore(device.serial);
    pultCommands();
}

/* Теги — прямо под именем телефона: здесь о них и думают («этот прогрет»).
   Массово — через «Действия → Теги» на ферме. */
function pultTagsRender(device) {
    const box = $('pultTags');
    const tags = device.tags || [];
    const key = device.serial + '|' + tags.join('|');
    if (box.dataset.key === key) return;
    box.dataset.key = key;
    box.innerHTML = tags.map(tg => `<span class="tagchip pult-tag"><svg class="ic" aria-hidden="true"><use href="#i-tag"/></svg><span class="pult-tag-name" title="${esc(tg)}">${esc(tg)}</span><button class="pult-tag-x"
            aria-label="${esc(t('pult.snyat_teg', {teg: tg}))}" title="${esc(t('pult.snyat_teg', {teg: tg}))}"
            onclick="pultTagRemove(this.dataset.t)" data-t="${esc(tg)}"><svg class="ic" aria-hidden="true"><use href="#i-x"/></svg></button></span>`).join('')
        + `<button class="sm pult-tag-add" onclick="pultTagAdd()" title="${esc(t('pult.teg_title'))}">
            <svg class="ic" aria-hidden="true"><use href="#i-tag"/></svg>${esc(tags.length ? t('pult.esche_teg') : t('pult.plus_teg'))}</button>`;
}

async function pultTagsSave(tags) {
    try {
        await post(`/api/devices/${S.active}/tags`, {tags});
        await pollDevices();
    } catch (e) {
        toast(e.message, 'bad');
    }
}

function pultTagAdd() {
    const device = S.devices.find(d => d.serial === S.active);
    if (!device) return;
    promptModal(t('pult.novyy_teg'), t('pult.tag_label'), '', t('pult.dobavit'), value => {
        const tag = String(value || '').trim();
        if (tag) pultTagsSave([...(device.tags || []), tag]);
    }, t('pult.teg_primer'));
}

function pultTagRemove(tag) {
    const device = S.devices.find(d => d.serial === S.active);
    if (device) pultTagsSave((device.tags || []).filter(tg => tg !== tag));
}

/* Приложения: сперва быстрый список по именам пакетов, потом сервер
   подтягивает настоящие названия (как на экране телефона). */
const PULT_APP_SEARCH_FROM = 12;
const PULT_BRAND_PKG = /^(com|org)\.(samsung|sec|google|miui|xiaomi|huawei|oppo|coloros|oplus|vivo|realme|oneplus|motorola|sonymobile|lge|qualcomm|mediatek)\b/;

async function pultLoadApps(serial) {
    const request = PULT.appsRequest = (PULT.appsRequest || 0) + 1;
    PULT.appsFor = serial;
    pultAppsTab('own');
    const box = $('pultApps');
    const ownsLoad = () => request === PULT.appsRequest && PULT.appsFor === serial;
    const current = () => ownsLoad() && S.active === serial && $('pultApps') === box;
    if (!PULT.apps[serial] || !(PULT.own || {})[serial]) {
        box.innerHTML = `<div class="pult-app-skel" aria-label="${esc(t('pult.zagruzhayu'))}">${
            pultSkelChips([64, 96, 80, 72, 104, 60, 88])}</div>`;
        try {
            const [all, own] = await Promise.all([api(`/api/devices/${serial}/packages`),
                api(`/api/devices/${serial}/packages?own=1`).catch(() => null)]);
            if (!ownsLoad()) return;
            PULT.apps[serial] = all;
            PULT.own = Object.assign(PULT.own || {}, {[serial]: own === null ? null : new Set(own)});
        } catch (e) {
            if (!ownsLoad()) return;
            const showError = current();
            PULT.appsFor = '';
            if (showError) box.innerHTML = `<span class="dim">${esc(t('pult.ne_zagruzilis', {error: e.message}))}</span>`;
            return;
        }
    }
    if (!current()) {
        // A settled hidden load must allow pultRender to run again on reopening.
        if (ownsLoad()) PULT.appsFor = '';
        return;
    }
    PULT.query = '';
    pultAppsRender(serial);
    pultAppLabels(serial);
}

async function pultAppLabels(serial) {
    if ((PULT.labelsFor || {})[serial]) return;
    PULT.labelsFor = Object.assign(PULT.labelsFor || {}, {[serial]: true});
    try {
        const rows = await api(`/api/devices/${serial}/apps`);
        PULT.labels = PULT.labels || {};
        PULT.labels[serial] = Object.fromEntries(rows.filter(r => r.label).map(r => [r.package, r.label]));
        /* Сервер отдаёт, что успел за 6 с, остальное доберёт в кэш: один
           повтор — и «Camera»/«Gallery» становятся «Камера»/«Галерея». */
        PULT.labelRetry = PULT.labelRetry || {};
        if (rows.some(r => !r.label) && !PULT.labelRetry[serial]) {
            PULT.labelRetry[serial] = true;
            setTimeout(() => {
                PULT.labelsFor[serial] = false;
                if (S.active === serial) pultAppLabels(serial);
            }, 2500);
        }
    } catch (e) {
        PULT.labelsFor[serial] = false;   // не вышло — в следующий раз попробуем снова
        return;
    }
    if (S.active === serial) pultAppsRender(serial);
}

function pultAppName(serial, pkg) {
    const real = ((PULT.labels || {})[serial] || {})[pkg];
    return real || appLabel(pkg);
}

function pultAppsRender(serial) {
    const box = $('pultApps');
    const all = PULT.apps[serial] || [];
    const own = (PULT.own || {})[serial];
    if (!all.length && own) {
        setText(document.querySelector('#pultAppsSeg [data-n="own"]'), '0');
        setText(document.querySelector('#pultAppsSeg [data-n="sys"]'), '0');
        box.innerHTML = `<span class="dim">${t('pult.svoih_prilozheniy_net')}</span>`;
        return;
    }
    const rows = all.map(pkg => ({pkg, name: pultAppName(serial, pkg)}));
    /* Одинаковые названия различаем хвостом пакета: «Заметки · samsung.notes». */
    const count = {};
    rows.forEach(r => { count[r.name.toLowerCase()] = (count[r.name.toLowerCase()] || 0) + 1; });
    /* «Свои» — поставленные человеком (pm list -3), «Системные» — остальные
       со значком: Настройки, Камера, Галерея. Раньше системные прятались за
       строкой «ещё системных: 31» в самом низу прокрутки — её не находили. */
    rows.forEach(r => {
        r.dup = count[r.name.toLowerCase()] > 1;
        r.sys = own ? !own.has(r.pkg) : PULT_BRAND_PKG.test(r.pkg);
    });
    const nOwn = rows.filter(r => !r.sys).length;
    setText(document.querySelector('#pultAppsSeg [data-n="own"]'), own ? String(nOwn) : '—');
    setText(document.querySelector('#pultAppsSeg [data-n="sys"]'), own ? String(rows.length - nOwn) : '—');
    rows.sort((a, b) => (REC_APPS[a.pkg] ? 0 : 1) - (REC_APPS[b.pkg] ? 0 : 1)
        || a.name.localeCompare(b.name, 'ru'));

    if (!box.querySelector('.pult-app-list')) {
        box.innerHTML = '<p class="pult-app-status" role="status" hidden></p><input type="search" class="pult-app-q" hidden><div class="pult-app-list"></div>';
        const q = box.querySelector('.pult-app-q');
        q.addEventListener('input', () => {
            PULT.query = q.value;
            pultAppsRender(S.active);
        });
    }
    const status = box.querySelector('.pult-app-status');
    status.hidden = !!own;
    status.innerHTML = own ? '' : `Не удалось разделить свои и системные приложения. Показан общий список.
      <button class="sm" onclick="pultLoadApps(${esc(JSON.stringify(serial))})">${esc(t('common.retry'))}</button>`;
    const q = box.querySelector('.pult-app-q');
    const tabRows = own ? rows.filter(r => (PULT.tab === 'sys') === r.sys) : rows;
    q.hidden = tabRows.length <= PULT_APP_SEARCH_FROM;
    q.placeholder = t('pult.poisk_prilozheniya');
    q.setAttribute('aria-label', t('pult.poisk_prilozheniya'));
    if (q.value !== (PULT.query || '')) q.value = PULT.query || '';

    const needle = (PULT.query || '').trim().toLowerCase();
    const match = r => !needle || r.name.toLowerCase().includes(needle) || r.pkg.toLowerCase().includes(needle);
    const shown = tabRows.filter(match);
    const chip = r => `<button class="chip" data-live data-pkg="${esc(r.pkg)}" title="${esc(r.pkg)}">${pultAvatar(r.name, r.pkg)}${esc(r.name)}${
        r.dup ? ` <small class="dim">${esc(appTail(r.pkg))}</small>` : ''}</button>`;
    let html = shown.map(chip).join('');
    if (!shown.length && (own || all.length)) html = `<span class="dim">${t('pult.nichego_ne_nashlos')}</span>`;
    const list = box.querySelector('.pult-app-list');
    list.innerHTML = html;
    list.onclick = ev => {
        const btn = ev.target.closest('button');
        if (!btn) return;
        if (btn.dataset.pkg) {
            act({type: 'launch', package: btn.dataset.pkg});
        }
    };
    if (window.syncInteractive) syncInteractive();
}

/* Кружок с буквой вместо иконки приложения: иконок сервер не отдаёт, а
   ряд одинаковых серых слов не различался глазом. Цвет — из токенов
   состояний по хешу пакета, у одного приложения всегда один. */
const PULT_AV_TONES = ['accent', 'busy', 'warn', 'bad', 'text2'];

function pultAvatar(name, pkg) {
    let h = 0;
    for (const ch of pkg) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
    const letter = (String(name).trim()[0] || '?').toUpperCase();
    return `<i class="av" style="--av:var(--${PULT_AV_TONES[h % PULT_AV_TONES.length]})" aria-hidden="true">${esc(letter)}</i>`;
}

/* «Свои» / «Системные» / «Открытые» — один раздел. Открытые — то, что
   висит в недавних, их можно закрыть. */
function pultAppsTab(kind) {
    const open = kind === 'open';
    if (!open) {
        PULT.tab = kind;
        PULT.query = '';
        if (S.active && PULT.apps[S.active]) pultAppsRender(S.active);
    }
    document.querySelectorAll('#pultAppsSeg button').forEach(b =>
        b.setAttribute('aria-selected', String(b.dataset.k === kind)));
    $('pultApps').hidden = open;
    $('pultRecents').hidden = !open;
    if (open) pultRecents();
}

/* Открытые приложения (бэкстек), в том числе системные: закрыть можно
   каждое отдельно или все сразу. Список читается по кнопке, не опросом. */
let pultRecentsRequest = 0;
async function pultRecents() {
    const serial = S.active, box = $('pultRecents');
    if (!serial || !box) return;
    const request = ++pultRecentsRequest;
    const current = () => request === pultRecentsRequest && S.active === serial && $('pultRecents') === box;
    if (!box.querySelector('.chip')) box.innerHTML = pultSkelChips([88, 64, 104]);
    let pkgs;
    try {
        pkgs = await api(`/api/devices/${serial}/recents`);
    } catch (e) {
        if (current()) box.innerHTML = `<span class="pult-hint">${t('pult.ne_prochitat')}</span>`;
        return;
    }
    if (!current()) return;
    if (!pkgs.length) {
        box.innerHTML = `<span class="pult-hint">${t('pult.nichego_ne_otkryto')}</span>`;
        return;
    }
    const chip = p => `<button class="chip closable" data-live data-close="${esc(p)}"
        title="${esc(t('pult.zakryt'))}">${pultAvatar(pultAppName(serial, p), p)}${esc(pultAppName(serial, p))}<svg class="ic" aria-hidden="true"><use href="#i-x"/></svg></button>`;
    box.innerHTML = pkgs.map(chip).join('')
        + `<button class="chip ghost-chip" data-live data-close-all>${esc(t('pult.zakryt_vse'))}</button>`;
    box.onclick = async ev => {
        const btn = ev.target.closest('button');
        if (!btn || !current()) return;
        const list = btn.hasAttribute('data-close-all') ? pkgs : btn.dataset.close ? [btn.dataset.close] : [];
        try {
            for (const pkg of list) {
                // Смена телефона прерывает пачку; уже отправленная команда остаётся на исходном.
                if (!current()) return;
                const result = await actSend(serial, {type: 'close_recent', package: pkg});
                if (!result?.ok) return;
            }
        } catch (e) {
            if (current()) toast(e.message, 'bad');
            return;
        }
        if (!current()) return;
        if (list.length > 1) toast(t('pult.zakryto_n', {n: list.length}), 'ok');
        pultRecents();
    };
    if (window.syncInteractive) syncInteractive();
}

/* Команды — кнопки в пульте: одно нажатие запускает короткую запись на этом
   телефоне. Список берётся из уже загруженных сценариев, без запросов. */
function pultPendingCommand() {
    const recovery = PULT.cmdRecovery;
    if (recovery && (recovery.select._rdAccepted
        || recovery.select._rdRecoveryCommand === null)) {
        // A confirmed/rejected dialog releases only its own pult owner.
        if (PULT.cmdPending?.command_id === recovery.commandId) PULT.cmdPending = null;
        PULT.cmdRecovery = null;
    }
    return (typeof rdPendingCommand === 'function' && rdPendingCommand()) || PULT.cmdPending;
}

function pultCommands() {
    if (!S.scenariosLoaded) return;   // заготовки из разметки стоят, пока список не пришёл
    const cmds = (S.scenarios || []).filter(s => s.command);
    const pending = pultPendingCommand();
    const sig = JSON.stringify([cmds.map(s => [s.key, s.name, s.description]), S.active,
        !!PULT.cmdBusy, pending || null]);
    if (sig === PULT.cmdSig) return;
    PULT.cmdSig = sig;
    const box = $('pultCmds');
    if (pending) box.innerHTML = `<button class="chip cmd" data-recover ${PULT.cmdBusy ? 'disabled' : ''}>
        ${PULT.cmdBusy ? 'Проверяю отправленный запуск…' : 'Проверить отправленный запуск'}</button>`;
    else if (!cmds.length) box.innerHTML = `<span class="pult-hint">${t('cmd.pusto')}</span>`;
    else box.innerHTML = cmds.map(s => `<button class="chip cmd" ${PULT.cmdBusy ? 'disabled' : 'data-live'} data-cmd="${esc(s.key)}"
        title="${esc(s.description || '')}"><svg class="ic" aria-hidden="true"><use href="#i-zap"/></svg>${esc(s.name)}</button>`).join('');
    box.onclick = ev => {
        const button = ev.target.closest('button');
        if (!button) return;
        return pultCommandRun(button.dataset.cmd);
    };
    if (window.syncInteractive) syncInteractive();
}

async function pultCommandRun(key) {
    const serial = S.active, view = S.view, box = $('pultCmds');
    const scenario = (S.scenarios || []).find(s => s.key === key && s.command);
    if (!serial || PULT.cmdBusy || window.RD?.submitting || (!scenario && !pultPendingCommand())) return;
    const current = () => S.active === serial && S.view === view && $('pultCmds') === box;
    PULT.cmdBusy = true; // Before the first await: even a second physical click cannot reserve again.
    let commandId = null;
    try {
        pultCommands();
        if (typeof navigator === 'undefined' || !navigator.locks?.request
            || typeof crypto === 'undefined' || !crypto.randomUUID
            || typeof rdPendingCommand !== 'function') {
            throw Error('Для безопасного запуска нужен браузер с Web Locks и защищённое соединение (HTTPS или localhost).');
        }
        const reservation = await navigator.locks.request(RD_COMMAND_KEY, () => {
            if (!current()) return null;
            const pending = pultPendingCommand();
            if (pending) return {pending};
            const id = crypto.randomUUID();
            store.set(RD_COMMAND_KEY, {command_id: id});
            if (rdPendingCommand()?.command_id !== id) {
                throw Error('Не удалось сохранить ID запуска в браузере. Задачи не отправлены.');
            }
            PULT.cmdPending = {command_id: id};
            return {commandId: id};
        });
        if (!reservation || !current()) return;
        if (reservation.pending) {
            // Reuse the ordinary dialog's recovery and explicit same-ID retry.
            // Keep a local owner even if another tab clears durable storage.
            PULT.cmdPending = reservation.pending;
            const previousSelect = $('rdScen');
            openRunDialog({scenario: scenario?.key, serials: [serial]});
            const select = $('rdScen');
            if (!select || select === previousSelect) return; // No scenarios: the dialog could not open.
            PULT.cmdRecovery = {select, commandId: reservation.pending.command_id};
            await rdRecoverCommand(reservation.pending, select);
            pultPendingCommand();
            return;
        }
        commandId = reservation.commandId;
        const res = await post('/api/run', {scenario: scenario.key, serials: [serial], command_id: commandId});
        if (!rdCommandReceipt(res, commandId)) throw Error('Сервер не подтвердил результат запуска. Проверьте отправленный запуск.');
        await rdCommandClear(commandId);
        if (PULT.cmdPending?.command_id === commandId) PULT.cmdPending = null;
        if (current()) toast(t('cmd.zapusheno', {name: scenario.name || scenario.key}), 'ok');
    } catch (error) {
        if (commandId && rdCommandRejected(error)) {
            await rdCommandClear(commandId);
            if (PULT.cmdPending?.command_id === commandId) PULT.cmdPending = null;
        }
        if (current()) toast(rdCommandErrorMessage(error), 'bad');
    } finally {
        PULT.cmdBusy = false;
        pultCommands();
    }
}

/* --------------------------------------------------------------- действия */

async function pultRotate() {
    const r = await act({type: 'rotate'});
    if (r) toast(r.landscape ? t('pult.povernut_albomnyy') : t('pult.povernut_knizhnyy'));
}

/* Буфер обмена компьютера → поле на телефоне. Браузер спросит разрешение. */
async function pultPaste() {
    const serial = S.active;
    if (!serial) return;
    let value = '';
    try {
        value = await navigator.clipboard.readText();
    } catch (e) {
        toast(t('pult.bufer_nedostupen'), 'bad');
        return;
    }
    if (S.active !== serial) return;
    if (!value) return toast(t('pult.bufer_pust'), 'bad');
    await act({type: 'text', value});
    toast(t('pult.vstavleno'));
}

function pultDownload(url) {
    const a = document.createElement('a');
    a.href = url;
    a.download = '';
    document.body.appendChild(a);
    a.click();
    a.remove();
}

function pultShot() {
    if (S.active) pultDownload(`/api/devices/${S.active}/screenshot`);
}

function pultFiles(files) {
    if (S.active && files && files.length) uploadFiles([S.active], [...files]);
}

let pultRecRequest = 0;
async function pultRecord() {
    const btn = $('btnPultRec');
    const serial = S.active;
    if (!serial || PULT.recStarting) return;
    if (PULT.rec) {
        if (PULT.recStopping) return;   // стоп уже летит: второй дёрнул бы pull/rm того же файла
        const recording = PULT.rec, request = ++pultRecRequest;
        const current = () => request === pultRecRequest && S.active === serial;
        PULT.recStopping = true;
        clearInterval(PULT.recTimer);
        btn.disabled = true;
        setText(btn.querySelector('span'), t('pult.sohranyayu'));
        try {
            const res = await post(`/api/devices/${recording}/record/stop`);
            pultDownload(res.url);
            toast(t('pult.video_sohraneno'), 'ok');
            if (current()) pultRecReset();
        } catch (e) {
            toast(e.message, 'bad');
            if (current()) {
                PULT.recStopping = false;
                btn.disabled = false;
                setText(btn.querySelector('span'), t('pult.ostanovit_video', {time: ''}));
            }
        }
        return;
    }
    const request = ++pultRecRequest;
    PULT.recStarting = true;
    btn.disabled = true;
    try {
        const res = await post(`/api/devices/${serial}/record`);
        if (request !== pultRecRequest || S.active !== serial) return;
        PULT.rec = serial;
        PULT.recStart = Date.now();
        PULT.recLimit = res.limit || 180;
        btn.classList.add('on');
        PULT.recTimer = setInterval(pultRecTick, 1000);
        pultRecTick();
    } catch (e) {
        toast(e.message, 'bad');
    } finally {
        PULT.recStarting = false;
        if (request === pultRecRequest) btn.disabled = false;
    }
}

/* Запись могла начаться до перезагрузки страницы или на другом телефоне —
   спрашиваем сервер, иначе кнопка «Видео» упиралась бы в «запись уже идёт». */
async function pultRecRestore(serial) {
    const request = ++pultRecRequest;
    PULT.recFor = serial;
    if (PULT.rec !== serial) pultRecReset();
    let st;
    try {
        st = await api(`/api/devices/${serial}/record`);
    } catch (e) {
        return;
    }
    if (S.active !== serial || request !== pultRecRequest) return;
    if (!st.recording) {
        if (!PULT.recStopping) pultRecReset();
        return;
    }
    PULT.rec = serial;
    PULT.recStart = st.since * 1000;
    PULT.recLimit = st.limit || 180;
    $('btnPultRec').classList.add('on');
    clearInterval(PULT.recTimer);
    PULT.recTimer = setInterval(pultRecTick, 1000);
    pultRecTick();
}

function pultRecTick() {
    const s = Math.floor((Date.now() - PULT.recStart) / 1000);
    setText($('btnPultRec').querySelector('span'),
        t('pult.ostanovit_video', {time: `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`}));
    /* Android сам обрывает запись через 3 минуты — забираем, что успело. */
    if (s >= PULT.recLimit) pultRecord();
}

function pultRecReset() {
    clearInterval(PULT.recTimer);
    PULT.rec = null;
    PULT.recStopping = false;
    const btn = $('btnPultRec');
    btn.disabled = false;
    btn.classList.remove('on');
    setText(btn.querySelector('span'), '');   // в доке — значок; подпись только пока пишем
}

/* Файл можно бросить и на зону в пульте, и прямо на экран телефона. */
function pultDropZone(el) {
    if (!el) return;
    el.addEventListener('dragover', ev => {
        if (!pultOn() || !ev.dataTransfer || ![...ev.dataTransfer.types].includes('Files')) return;
        ev.preventDefault();
        el.classList.add('drag');
    });
    el.addEventListener('dragleave', () => el.classList.remove('drag'));
    el.addEventListener('drop', ev => {
        el.classList.remove('drag');
        if (!pultOn() || !ev.dataTransfer || !ev.dataTransfer.files.length) return;
        ev.preventDefault();
        pultFiles(ev.dataTransfer.files);
    });
}

pultDropZone($('pultDrop'));
pultDropZone(document.querySelector('#mirror .stage'));

/* В коротком окне меню над доком выходило за прокручиваемый #work:
   громкость и поворот оставались в DOM, но попадали под шапку. Выбираем
   сторону с местом и прокручиваем само меню, не уменьшая кнопки. */
function pultMoreFit() {
    const more = document.querySelector('#pultDock .pult-more');
    if (!more || !more.open) return;
    const menu = more.querySelector('.recmore-pop');
    const anchor = more.getBoundingClientRect(), work = $('work').getBoundingClientRect();
    const gap = 8;
    const above = anchor.top - Math.max(0, work.top) - gap * 2;
    const below = Math.min(innerHeight, work.bottom) - anchor.bottom - gap * 2;
    const up = above >= below;
    menu.style.top = up ? 'auto' : 'calc(100% + var(--s2))';
    menu.style.bottom = up ? 'calc(100% + var(--s2))' : 'auto';
    menu.style.maxHeight = Math.max(50, up ? above : below) + 'px';
}
(function initPultMore() {
    const more = document.querySelector('#pultDock .pult-more');
    if (!more) return;
    more.addEventListener('toggle', pultMoreFit);
    window.addEventListener('resize', pultMoreFit);
    $('work').addEventListener('scroll', pultMoreFit);
})();

/* Полям пульта (метаданные, запуски) хватает данных, которые уже опрашивают
   ферма и журнал: здесь только перерисовка, без запросов. */
setInterval(() => {
    if (S.view === 'device' && pultOn() && !document.hidden) pultRender();
}, 2000);
