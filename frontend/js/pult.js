/* Пульт телефона. С фермы телефон открывают, чтобы им управлять: экран во
   всю высоту, справа — кнопки, приложения, текст, файлы и запись.
   Конструктор (рабочее место записи) появляется по «Записать
   сценарий», при правке и обучении — и пока он нужен, пульт спрятан.

   Поле текста, «живая клавиатура» и полоса «запуск ждёт» не дублируются:
   это те же узлы, что под экраном в конструкторе, их переносят в пульт и
   обратно (pultPlace). Два поля ввода с одним смыслом путали бы. */

const PULT = {apps: {}, appsFor: '', latestVideo: null};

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
    if (!on && typeof LocalCapture !== 'undefined') LocalCapture.stop(true);
    if (on) pultRender();
    if (window.syncInteractive) syncInteractive();   // в пульте экран живой сразу
}

// Keep the app list visible and let each secondary control group expand
// independently. The editor still owns its original text/keyboard controls.
function pultSections() {
    const body = document.querySelector('#pult .pult-body');
    if (!body) return;
    if (!body.classList.contains('grouped')) {
        body.classList.add('grouped');
        for (const section of body.querySelectorAll('.pult-sect')) {
            if (section.querySelector('#pultAppsSeg')) continue;
            const heading = section.querySelector('h4');
            const control = document.createElement('button');
            control.type = 'button';
            control.className = 'pult-expand';
            control.setAttribute('aria-expanded', 'false');
            for (const node of [...heading.childNodes]) {
                if (node.nodeName !== 'BUTTON') control.append(node);
            }
            if (section.id === 'pultCmdSect') {
                control.setAttribute('aria-controls', 'pultCmds');
                if (PULT.hasCommands) control.setAttribute('aria-expanded', 'true');
            }
            heading.prepend(control);
            section.classList.add('pult-fold');
            control.onclick = () => {
                const open = control.getAttribute('aria-expanded') !== 'true';
                const keyboard = section.querySelector('#kbCapture');
                if (!open && keyboard?.checked) {
                    keyboard.checked = false;
                    keyboard.dispatchEvent(new Event('change', {bubbles:true}));
                }
                control.setAttribute('aria-expanded', String(open));
                if (open) section.scrollIntoView({block:'nearest'});
            };
        }
    }
    if ($('kbCapture')?.checked) {
        $('kbCapture').closest('.pult-fold')?.querySelector('.pult-expand')?.setAttribute('aria-expanded','true');
    }
}

function pultPlace(on) {
    PULT_MOVES.forEach(([id, slot]) => {
        const node = $(id);
        if (!node) return;
        if (slot === 'text' && $('textInput')) {
            $('textInput').placeholder = on ? t('pult.text_short') : t('device.tekst_v_pole_na');
        }
        if (!node._home) node._home = {parent: node.parentNode, next: node.nextSibling};
        if (on) {
            const target = document.querySelector(`.pult-slot[data-slot="${slot}"]`);
            if (target) target.appendChild(node);
        } else {
            node._home.parent.insertBefore(node, node._home.next);
        }
    });
    if (on) pultSections();
}

function pultResumeBuilder() {
    REC.builder = true;
    window.syncViewHistory?.('device');
    pultSync();
}

/* «Записать сценарий»: новый сценарий и сразу запись. Если recNew открыл
   диалог (восстановить черновик, выбрать телефон) — запись не начинаем:
   кликать по экрану под диалогом нельзя, человек нажмёт «Запись» сам. */
function recBegin(command) {
    if (!command && (REC.edit || REC.teach || REC.steps.length || REC.draftForm || REC.draftError)) {   // вернуться к начатой правке, а не начинать новую
        return pultResumeBuilder();
    }
    if (command) {
        if (REC.situationSession || REC.situationRuleEdit) return situationPending();
        const dirty = REC.edit ? !REC.savedSig || stCurSig() !== REC.savedSig
            : REC.steps.length || Object.keys(REC.params || {}).length || REC.situations?.length;
        if (dirty || REC.draftForm || REC.draftError || REC.teach || REC.on || REC.runStarting || REC.run?.active || REC.runPending) {
            return confirmModal(t('cmd.draft_title'), `<p>${esc(t('cmd.draft_hint'))}</p>`,
                t('cmd.draft_return'), pultResumeBuilder);
        }
        // «Не сейчас» не разрешает затереть отложенный черновик новой командой.
        if (typeof REC_DRAFT_KEY !== 'undefined' && recDraftSnoozed(REC_DRAFT_KEY)) {
            REC_DRAFT_SNOOZED.delete(REC_DRAFT_KEY);
        }
    }
    recNew(!!command);
    if (REC.builder && S.view === 'device' && !$('modal').classList.contains('on')) recStart();
}

/* Из конструктора обратно к пульту. Шаги не теряются — остаются черновиком. */
function pultBack() {
    if (window.situationActive && (situationActive() || SITUATION.editor)) return situationPending();
    // Не меняем editRequest: к нему привязана кнопка «Вперёд» браузера.
    REC.pultEpoch = (REC.pultEpoch || 0) + 1;
    if (REC.on && REC.capture?.pending) {
        const serial = S.active, edit = REC.edit, steps = REC.steps;
        const request = REC.editRequest, epoch = REC.pultEpoch;
        REC.capture.onDrained = () => {
            if (!REC.on && REC.builder && S.view === 'device' && S.active === serial
                && REC.edit === edit && REC.steps === steps && REC.editRequest === request
                && REC.pultEpoch === epoch) pultBack();
        };
        return recStopAfterActions();
    }
    if (REC.on) recPause();
    REC.builder = false;
    pultSync();
    window.returnToPhoneHistory?.();
}

/* ------------------------------------------------------------ содержимое */

/* Заготовки с бликом на месте чипов, пока данных нет: раньше пустые
   заголовки мигали «команд нет» / «Загружаю…», а потом подменялись. */
function pultSkelChips(widths) {
    return widths.map(w => `<span class="sk sk-chip" style="--w:${w}px"></span>`).join('');
}

function pultRender() {
    const device = S.devices.find(d => d.serial === S.active);
    $('pult').classList.toggle('loading', !device && !S.devicesLoaded);
    $('pult').classList.toggle('missing', !device && !!S.devicesLoaded);
    if (!device) {
        if (S.devicesLoaded) {
            setText($('pultName'), S.devicesError ? t('common.load_error') : t('pult.choose_phone'));
            $('pultName').title = $('pultName').textContent;
        }
        return;
    }
    setText($('pultName'), device.name);
    $('pultName').title = device.name;
    const charge = $('pultCharge');
    charge.hidden = device.battery == null;
    if (!charge.hidden) {
        charge.classList.toggle('low', !device.charging && device.battery <= BATTERY_LOW);
        charge.classList.toggle('charging', !!device.charging);
        charge.title = device.charging ? t('pult.charging') : t('pult.charge');
        setText(charge.querySelector('span'), `${device.battery}%`);
    }
    const bits = [];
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
    const trial = REC.runOpen && typeof stRunSettingsCurrent === 'function' && stRunSettingsCurrent();
    const resume = trial || REC.edit || REC.teach || continues;
    const begin = $('btnRecBegin');
    const label = trial ? 'К пробе' : resume ? 'К сценарию' : t('pult.zapisat_stsenariy');
    setText(begin.querySelector('span'), label);
    begin.title = resume ? 'Вернуться без запуска записи' : '';
    const icon = begin.querySelector('svg');
    icon?.classList.toggle('dotrec', !resume);
    const use = icon?.querySelector('use'), href = resume ? '#i-left' : '#i-record';
    if (use && use.getAttribute('href') !== href) use.setAttribute('href', href);

    if (!device.online && PULT.appsFor === device.serial) {
        PULT.appsFor = '';
        PULT.appsRequest = (PULT.appsRequest || 0) + 1;
        ++pultRecentsRequest;
    }
    $('pult').classList.toggle('offline', !device.online);
    if (PULT.appsFor !== device.serial && device.online) pultLoadApps(device.serial);
    pultCommands();
}

/* Теги — прямо под именем телефона: здесь о них и думают («этот прогрет»).
   Массово — через «Действия → Теги» на ферме. */
function pultTagsRender(device) {
    const box = $('pultTags');
    const tags = device.tags || [];
    const key = JSON.stringify([device.serial, tags]);
    if (box.dataset.key === key) return;
    const expanded = box.dataset.serial === device.serial && box.querySelector('details')?.open;
    box.dataset.key = key;
    box.dataset.serial = device.serial;
    const chips = tags.map(tg => `<span class="tagchip pult-tag"><svg class="ic" aria-hidden="true"><use href="#i-tag"/></svg><span class="pult-tag-name" title="${esc(tg)}">${esc(tg)}</span><button class="pult-tag-x"
            aria-label="${esc(t('pult.snyat_teg', {teg: tg}))}" title="${esc(t('pult.snyat_teg', {teg: tg}))}"
            onclick="pultTagRemove(this.dataset.t)" data-t="${esc(tg)}"><svg class="ic" aria-hidden="true"><use href="#i-x"/></svg></button></span>`).join('')
        + `<button class="sm pult-tag-add" onclick="pultTagAdd()" title="${esc(t('pult.teg_title'))}">
            <svg class="ic" aria-hidden="true"><use href="#i-tag"/></svg>${esc(t('pult.plus_teg'))}</button>`;
    box.innerHTML = tags.length ? `<details class="pult-tag-editor"${expanded ? ' open' : ''}>
        <summary><svg class="ic" aria-hidden="true"><use href="#i-tag"/></svg>
        <span>Теги · ${tags.length}</span><small>${esc(tags.join(', '))}</small>
        <svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary>
        <div>${chips}</div></details>` : chips;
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
const PULT_APP_SEARCH_FROM = 8;
const PULT_BRAND_PKG = /^(com|org)\.(samsung|sec|google|miui|xiaomi|huawei|oppo|coloros|oplus|vivo|realme|oneplus|motorola|sonymobile|lge|qualcomm|mediatek)\b/;

function pultRefreshApps() {
    const serial = S.active;
    if (!serial) return;
    if (!$('pultRecents').hidden) return pultRecents();
    delete PULT.apps[serial];
    if (PULT.labelsFor) delete PULT.labelsFor[serial];
    return pultLoadApps(serial, PULT.tab);
}

async function pultLoadApps(serial, tab = 'own') {
    const request = PULT.appsRequest = (PULT.appsRequest || 0) + 1;
    PULT.appsFor = serial;
    pultAppsTab(tab);
    const box = $('pultApps');
    const ownsLoad = () => request === PULT.appsRequest && PULT.appsFor === serial;
    const current = () => ownsLoad() && S.active === serial && $('pultApps') === box;
    if (!PULT.apps[serial] || !(PULT.own || {})[serial]) {
        document.querySelectorAll('#pultAppsSeg [data-n]').forEach(n => setText(n, '…'));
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
            if (!showError) PULT.appsFor = '';
            else {
                document.querySelectorAll('#pultAppsSeg [data-n]').forEach(n => setText(n, '—'));
                box.innerHTML = `<div class="pult-failed" role="status"><span>${esc(t('pult.ne_zagruzilis', {error: e.message}))}</span>
                    <button class="sm" onclick="pultRefreshApps()">${esc(t('common.retry'))}</button></div>`;
            }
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
    if (S.active === serial && PULT.appsFor === serial && PULT.apps[serial]) pultAppsRender(serial);
}

function pultAppName(serial, pkg) {
    const real = ((PULT.labels || {})[serial] || {})[pkg];
    return real || appLabel(pkg);
}

function pultAppsRender(serial) {
    const box = $('pultApps');
    const all = PULT.apps[serial] || [];
    const own = (PULT.own || {})[serial];
    const rows = all.map(pkg => ({pkg, name: pultAppName(serial, pkg)}));
    // Как в выборе приложения для шага, различаем даже одинаковые окончания пакетов.
    const distinct = typeof appDistinct === 'function'
        ? appDistinct(rows.map(r => ({label:r.name, package:r.pkg}))) : null;
    /* «Свои» — поставленные человеком (pm list -3), «Системные» — остальные
       со значком: Настройки, Камера, Галерея. Раньше системные прятались за
       строкой «ещё системных: 31» в самом низу прокрутки — её не находили. */
    rows.forEach((r, i) => {
        r.suffix = distinct?.[i].label.slice(r.name.length);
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
            box.querySelector('.pult-app-list').scrollTop = 0;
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

    const normalize = text => text.toLowerCase().replaceAll('ё','е');
    const needle = normalize((PULT.query || '').trim());
    const words = needle.split(/\s+/);
    const match = r => {
        const haystack = normalize(r.name + ' ' + r.pkg);
        return words.every(word => haystack.includes(word));
    };
    const shown = tabRows.filter(match);
    const chip = r => `<button class="chip" data-live data-pkg="${esc(r.pkg)}" title="${esc(r.pkg)}">${pultAvatar(r.name, r.pkg)}<span>${esc(r.name)}${
        r.suffix ? `<small class="dim">${esc(r.suffix)}</small>` : ''}</span></button>`;
    let html = shown.map(chip).join('');
    if (!shown.length && (own || all.length)) {
        const label = needle ? t('pult.nichego_ne_nashlos') : PULT.tab === 'sys'
            ? t('pult.empty_system') : t('pult.svoih_prilozheniy_net');
        html = `<span role="status" class="pult-hint">${esc(label)}</span>`;
    }
    const list = box.querySelector('.pult-app-list');
    const activePackage = list.querySelector?.('button:focus')?.dataset.pkg;
    if (list._appsHtml === html) {
        if (window.syncInteractive) syncInteractive();
        return;
    }
    list._appsHtml = html;
    list.innerHTML = html;
    if (activePackage) {
        const match = [...list.querySelectorAll('button')].find(btn => btn.dataset.pkg === activePackage);
        if (match) match.focus({preventScroll:true});
    }
    list.onclick = ev => {
        const btn = ev.target.closest('button');
        if (!btn) return;
        if (btn.dataset.pkg) {
            act({type: 'launch', package: btn.dataset.pkg});
        }
    };
    if (window.syncInteractive) syncInteractive();
}

/* Only a display hint. The package and binding used by commands never come from the label. */
const PULT_AV_TONES = ['accent', 'busy', 'warn', 'bad', 'text2'];

function pultAvatar(name, pkg) {
    const known = typeof REC_PLATFORM_PKG==='object' && REC_PLATFORM_PKG[pkg];
    const wb = ['com.wildberries.ru.dev','com.wildberries.ru'].includes(pkg);
    const key = wb?'wb':known || Object.keys(window.PLATFORM_NAMES || {}).find(id=>
        window.PLATFORM_NAMES[id].toLowerCase()===String(name).toLowerCase());
    const icon = key && window.platformMark?.(key);
    if(icon)return `<i class="av av-platform" aria-hidden="true">${icon}</i>`;
    let h = 0;
    for (const ch of pkg) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
    const letter = (String(name).trim()[0] || '?').toUpperCase();
    return `<i class="av" style="--av:var(--${PULT_AV_TONES[h % PULT_AV_TONES.length]})" aria-hidden="true">${esc(letter)}</i>`;
}

/* «Свои» / «Системные» / «Открытые» — один раздел. Открытые — то, что
   висит в недавних, их можно закрыть. */
function pultAppsTabKey(event) {
    const tabs = Array.from(event.currentTarget.querySelectorAll('button'));
    const i = tabs.indexOf(event.target);
    if (i < 0) return;
    const next = ({ArrowRight: (i + 1) % tabs.length, ArrowLeft: (i + tabs.length - 1) % tabs.length,
        Home: 0, End: tabs.length - 1})[event.key];
    if (!Number.isInteger(next)) return;
    event.preventDefault();
    tabs[next].focus();
    pultAppsTab(tabs[next].dataset.k);
}

function pultAppsTab(kind) {
    const open = kind === 'open';
    if (!open) {
        if (PULT.tab !== kind) {
            PULT.query = '';
            const list = $('pultApps').querySelector('.pult-app-list');
            if (list) list.scrollTop = 0;
        }
        PULT.tab = kind;
        if (S.active && PULT.apps[S.active]) pultAppsRender(S.active);
    }
    document.querySelectorAll('#pultAppsSeg button').forEach(b => {
        b.setAttribute('aria-selected', String(b.dataset.k === kind));
        b.tabIndex = b.dataset.k === kind ? 0 : -1;
    });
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
    box.innerHTML = pultSkelChips([88, 64, 104]);
    box.onclick = null;
    let pkgs;
    try {
        pkgs = await api(`/api/devices/${serial}/recents`);
    } catch (e) {
        if (current()) box.innerHTML = `<div class="pult-failed" role="status"><span>${t('pult.ne_prochitat')}</span>
            <button type="button" class="sm" onclick="pultRecents()">${esc(t('common.retry'))}</button></div>`;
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
    if (!S.scenariosLoaded) {
        if (S.scenariosError && PULT.cmdSig !== 'error') {
            PULT.cmdSig = 'error';
            $('pultCmds').innerHTML = `<div class="pult-failed" role="status"><span>${esc(t('common.load_error'))}</span>
                <button class="sm" onclick="loadScenarios()">${esc(t('common.retry'))}</button></div>`;
        }
        return;
    }
    const cmds = (S.scenarios || []).filter(s => s.command);
    const pending = pultPendingCommand();
    const sig = JSON.stringify([cmds.map(s => [s.key, s.name, s.description]), S.active,
        !!PULT.cmdBusy, pending || null]);
    if (sig === PULT.cmdSig) return;
    PULT.cmdSig = sig;
    const box = $('pultCmds');
    const count = $('pultCmdCount');
    if (count) count.textContent = String(cmds.length);
    // Первую команду видно сразу. Обновления статуса не раскрывают закрытый пользователем список.
    if (pending || (cmds.length && !PULT.hasCommands)) {
        $('pultCmdSect')?.querySelector?.('.pult-expand')?.setAttribute('aria-expanded','true');
    }
    PULT.hasCommands = !!(cmds.length || pending);
    if (pending) box.innerHTML = `<button class="chip cmd" data-recover ${PULT.cmdBusy ? 'disabled' : ''}>
        ${PULT.cmdBusy ? 'Проверяю отправленный запуск…' : 'Проверить отправленный запуск'}</button>`;
    else if (!cmds.length) box.innerHTML = `<span class="pult-hint">${t('cmd.pusto')}</span>`;
    else box.innerHTML = cmds.map(s => {
        const description = /^Записано конструктором фермы \d{2}\.\d{2}\.\d{4}\.?$/.test(s.description) ? '' : s.description;
        return `<button class="chip cmd" ${PULT.cmdBusy ? 'disabled' : 'data-live'} data-cmd="${esc(s.key)}"
            title="${esc(description || '')}"><svg class="ic" aria-hidden="true"><use href="#i-zap"/></svg><span>${esc(s.name || s.key)}${description ? `<small>${esc(description)}</small>` : ''}</span></button>`;
    }).join('');
    if (!pending && cmds.length > 3 && box.insertAdjacentHTML) {
        box.insertAdjacentHTML('afterbegin', `<input class="pult-command-search" type="search" aria-label="${esc(t('cmd.search'))}" placeholder="${esc(t('cmd.search'))}"><span class="pult-hint" role="status" hidden>${esc(t('cmd.not_found'))}</span>`);
        const query = box.querySelector('input');
        const hint = box.querySelector('[role="status"]');
        const buttons = [...box.querySelectorAll('[data-cmd]')];
        const normalize = value => value.toLowerCase().replaceAll('ё','е');
        const labels = cmds.map(s => normalize([s.name, s.description].join(' ')));
        query.value = PULT.cmdSearch?.serial === S.active ? PULT.cmdSearch.value : '';
        query.oninput = () => {
            PULT.cmdSearch = {serial:S.active, value:query.value};
            const words = normalize(query.value.trim()).split(/\s+/);
            buttons.forEach((button, i) => { button.hidden = !words.every(word => labels[i].includes(word)); });
            hint.hidden = buttons.some(item => !item.hidden);
            box.scrollTop = 0;
        };
        if (query.value) query.oninput();
    }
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

/* Читаем только по нажатию. Отправка на телефон — отдельное подтверждение. */
let pasteRequest = 0;
async function pultPaste() {
    const field = $('textInput'), serial = S.active, request = ++pasteRequest;
    if (!field || !serial || field.disabled || textSendPending) return;
    const original = field.value, start = field.selectionStart, end = field.selectionEnd;
    const current = () => request === pasteRequest && S.view === 'device' && S.active === serial
        && $('textInput') === field && field.value === original && !field.disabled && !textSendPending;
    let value;
    try {
        value = await navigator.clipboard.readText();
    } catch (e) {
        if (current()) {
            field.focus();
            toast(t('pult.bufer_nedostupen'), 'bad');
        }
        return;
    }
    if (!current()) return;
    if (!value) return toast(t('pult.bufer_pust'), 'bad');
    if (/[\r\n]/.test(value)) return toast('Вставьте одну строку. Переносы могут отправить форму.', 'bad');
    field.setRangeText(value, start, end, 'end');
    field.focus();
    syncTextControls();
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
    return LocalCapture.start(false);
}

function pultFiles(files) {
    if (S.active && files && files.length) uploadFiles([S.active], [...files]);
}

function pultRecord() {
    if (LocalCapture.active) return LocalCapture.stop();
    return LocalCapture.start(true);
}

function pultCaptureStatus(session) {
    const btn = $('btnPultRec');
    const on = !!session?.started;
    btn.disabled = !!session && (!on || session.stopping);
    btn.classList.toggle('on', on);
    btn.setAttribute('aria-pressed', String(on));
    btn.title = !on ? t('capture.mirror_video') : session.external ? t('capture.stop_window') : t('capture.stop_mirror');
    btn.setAttribute('aria-label', btn.title);
    btn.querySelector('use').setAttribute('href', on ? '#i-stop' : '#i-video');
    const elapsed = on ? Math.floor((Date.now() - session.started)/1000) : 0;
    setText(btn.querySelector('span'), on ? Math.floor(elapsed/60) + ':' + String(elapsed%60).padStart(2,'0') : '');
}

function pultCaptureSaved(recent, interrupted, size) {
    if (recent) PULT.latestVideo = recent;
    const message = interrupted ? t('capture.interrupted')
        : t('capture.video_done', {size:(size / 1048576).toFixed(2).replace('.',',')});
    toast(message, interrupted ? '' : 'ok', recent ? {
        label:t('capture.from_farm'),
        onClick:()=>{
            if (PULT.latestVideo !== recent || S.active !== recent.serial || S.view !== 'device'
                || $('modal').classList.contains('on') || !captureAvailable())
                return toast(t('capture.closed'));
            // recNew can automatically select the only other idle phone.
            // A saved recording must stay bound to the phone it came from.
            const device = S.devices.find(d => d.serial === recent.serial);
            if (!device?.online) return toast(t('ai.phone_offline'));
            if (device.lab_state_error) return toast(t('zone.failure'));
            if (device.lab_only) return toast(t('zone.isolated'));
            if (device.busy_job || device.busy_action) return toast(t('device.picker_busy_hint'));
            if (device.enabled === false) return toast(t('run.device_disabled'));
            if (S.hidden.has(device.serial)) return toast(t('fleet.hidden_hint'));
            if (!REC.builder) {
                if (REC.edit || REC.steps.length) pultResumeBuilder();
                else recNew(false);
            }
            if (REC.builder && S.active === recent.serial && !$('modal').classList.contains('on'))
                captureOpen(recent);
        }
    } : undefined);
}

function pultCaptureOptions() {
    if (LocalCapture.active) return toast(t('capture.record_busy'));
    const serial = S.active;
    if (!serial || !pultOn()) return;
    const supported = !!navigator.mediaDevices?.getDisplayMedia;
    $('mTitle').textContent = t('capture.external');
    $('mBody').innerHTML = `<div class="pult-capture">
        <p>${esc(supported ? t('capture.external_help') : t('capture.external_disabled'))}</p>
        ${supported ? `<small>${esc(t('capture.external_limit'))}</small>
        <div><button id="pultWindowShot">${esc(t('capture.external_photo'))}</button>
        <button class="primary" id="pultWindowRec">${esc(t('capture.external_video'))}</button></div>` : ''}
        <details><summary>${esc(t('capture.previous'))}</summary>
        <p>${esc(t('capture.previous_help'))}</p>
        <button class="sm" id="pultPrevious">${esc(t('capture.check_previous'))}</button>
        <small role="status" id="pultPreviousState"></small></details>
    </div>`;
    $('mActs').replaceChildren();
    openModal();
    if (supported) {
        const choose = video => {
            if (serial !== S.active) return toast(t('capture.closed'));
            closeModal();
            return LocalCapture.start(video, true);
        };
        $('pultWindowShot').onclick = () => choose(false);
        $('pultWindowRec').onclick = () => choose(true);
    }
    const button = $('pultPrevious'), status = $('pultPreviousState');
    button.onclick = () => pultPreviousCheck(serial, button, status);
}

// For a recording started by an older client only. Never probe or start ADB
// during local capture. Check the original session again before explicit stop.
async function pultPreviousCheck(serial, button, status, since = null) {
    const current = () => serial === S.active && S.view === 'device'
        && $('modal').classList.contains('on') && button === $('pultPrevious');
    if (!current() || button.disabled) return;
    button.disabled = true;
    status.textContent = '';
    try {
        const path = '/api/devices/' + encodeURIComponent(serial) + '/record';
        const state = await api(path);
        if (!current()) return;
        button.textContent = t('capture.check_previous');
        button.onclick = () => pultPreviousCheck(serial, button, status);
        if (!state.recording || !Number.isFinite(state.since)) {
            status.textContent = t('capture.no_previous');
        } else if (since === null) {
            button.textContent = t('capture.finish_previous');
            button.onclick = () => pultPreviousCheck(serial, button, status, state.since);
        } else if (state.since !== since) {
            status.textContent = t('capture.previous_changed');
        } else {
            const result = await post(path + '/stop');
            if (!/^\/api\/recordings\/[\p{L}\p{N}_.-]+\.mp4$/u.test(result.url)) throw Error();
            pultDownload(result.url);
            if (current()) closeModal();
        }
    } catch (e) {
        if (current()) status.textContent = e.message || t('capture.previous_failed');
        else toast(t('capture.previous_failed'), 'bad');
    } finally {
        if (current()) button.disabled = false;
    }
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
    const foot = document.querySelector('#pult .pult-foot')?.getBoundingClientRect();
    const limit = foot && foot.left < anchor.right && foot.top > anchor.bottom ? foot.top : work.bottom;
    const below = Math.min(innerHeight, work.bottom, limit) - anchor.bottom - gap * 2;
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
