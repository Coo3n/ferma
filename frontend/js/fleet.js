'use strict';

/* Плитка фермы: все устройства разом, с живым превью экрана.

   Плитки обновляются поштучно, а не переписыванием innerHTML. Это не
   украшательство: в каждой плитке живёт <img>, который сам себя перезагружает
   по кругу. Полная перерисовка раз в 2.5 с убивала бы эти картинки на
   полпути, и превью не успевало бы появиться ни разу.

   Превью тактируются сами от себя: следующий кадр заказывается только после
   того, как приехал предыдущий. Поэтому медленное устройство тормозит лишь
   свою плитку, а не копит очередь запросов, и двадцать телефонов не уходят
   в сеть одной пачкой. */

/* Период обновления превью зависит от того, сколько плиток видно: 10 на
   экране — раз в ~1.5 с, 40 на мелких плитках — раз в ~4 с. Жёсткие 4 с
   были медленно на крупных плитках и всё равно не спасали на мелких. */
const THUMB_PERIOD_MIN_MS = 1500;
const THUMB_PERIOD_MAX_MS = 5000;
const THUMB_MS_PER_VISIBLE = 100;
const THUMB_JITTER_MS = 600;

function thumbPeriod() {
    const visible = [...FLEET.tiles.values()].filter(el => {
        const img = el.querySelector('img');
        return img && img._visible !== false;
    }).length;
    return Math.min(THUMB_PERIOD_MAX_MS, Math.max(THUMB_PERIOD_MIN_MS, visible * THUMB_MS_PER_VISIBLE));
}
const THUMB_BACKOFF_MS = 15000;
/* Живой adb на настоящих телефонах по USB время от времени пропускает
   устройство в одном опросе — registry сам это логирует как «устройство
   пропало» и чаще всего видит его обратно на следующем цикле. Без запаса
   превью гасло бы от каждого такого разового пропуска, хотя телефон никуда
   не делся. Терпим 2 подряд неудачи — офлайн, увиденный дважды, а не мигнувший. */
const OFFLINE_GRACE_POLLS = 2;
const THUMB_ERROR_GRACE = 2;

const DENSITY_KEY = 'farm.density';

window.FLEET = {
    tiles: new Map(),   // serial -> элемент плитки
    filter: 'all',
    group: '',          // фильтр по группе, '' — все
    tag: '',            // фильтр по тегу, '' — все
    density: ['l', 'm', 's'].includes(store.get(DENSITY_KEY, 'l')) ? store.get(DENSITY_KEY, 'l') : 'l',
};

/* Размер плиток: крупно — разглядеть экран, мелко — 40 телефонов без
   прокрутки. Помним в браузере: это привычка человека, а не данные фермы. */
function setDensity(value) {
    FLEET.density = value;
    store.set(DENSITY_KEY, value);
    applyDensity();
}

function applyDensity() {
    const box = $('fleet');
    if (box && box.dataset.density !== FLEET.density) box.dataset.density = FLEET.density;
    const select = $('fleetDensity');
    if (select) select.value = FLEET.density;
}

const FLEET = window.FLEET;

/* Restore the saved size before the first device response. */
applyDensity();

/* Native details keeps Tab/Enter/Space; Escape closes only this disclosure. */
document.querySelectorAll('.fleet-more, .pult-more, .farm-tools').forEach(menu => {
    menu.addEventListener('keydown', ev => {
        if (ev.key !== 'Escape' || !menu.open) return;
        ev.preventDefault();
        ev.stopPropagation();
        menu.open = false;
        menu.querySelector('summary').focus();
    });
});

/* ------------------------------------------------------------------ превью */

function thumbAllowed(img) {
    return (S.view === 'fleet' || S.view === 'jobs') && !document.hidden
        && img._visible !== false;
}

/* На 40 телефонах снимать экран всем подряд — это ~10 screencap в секунду
   на ферму, и половина кадров уходит в плитки за краем прокрутки. Снимаем
   только видимые; плитка, вернувшаяся в кадр, обновляется сразу. */
const thumbSeen = 'IntersectionObserver' in window ? new IntersectionObserver(entries => {
    entries.forEach(e => {
        const img = e.target;
        const was = img._visible;
        img._visible = e.isIntersecting;
        if (e.isIntersecting && was === false && img.onload) thumbSchedule(img, 0);
    });
}, {rootMargin: '200px'}) : null;

function thumbSchedule(img, delay) {
    clearTimeout(img._timer);
    img._timer = setTimeout(() => thumbTick(img), delay);
}

/* Очередной кадр по таймеру. Уход с фермы и сворачивание вкладки съёмку
   останавливают: иначе ферма дёргала бы screencap на всех телефонах в фоне.
   Проверка стоит именно здесь, а не в thumbLoad(), — см. thumbArm(). */
function thumbTick(img) {
    if (!img.isConnected) return;
    if (!thumbAllowed(img)) {
        thumbSchedule(img, 1000);   // ждём возвращения, не снимая кадр
        return;
    }
    thumbLoad(img);
}

/* Кадр грузим в стороне и ставим, только когда он приехал. Сбой загрузки
   прямо в <img> ломает картинку — старый кадр пропадает, и плитка стояла
   пустой до следующей попытки (15 с), хотя THUMB_ERROR_GRACE обещал
   переждать одиночную заминку. Удачный кадр отдаётся из кэша
   (max-age), поэтому подстановка мгновенная и сама зовёт img.onload. */
function thumbLoad(img) {
    const url = `/api/devices/${img.dataset.serial}/thumb?t=${Date.now()}`;
    const next = new Image();
    next.onload = () => {
        if (img.isConnected && img.onload) img.src = url;
    };
    next.onerror = () => {
        if (img.isConnected && img.onerror) img.onerror();
    };
    next.src = url;
}

/* Последний показанный кадр каждого телефона. При перезагрузке страницы
   плитка сразу ставит его (браузер отдаёт из кэша) — без него все 40 экранов
   гасли бы до первого свежего screencap и загорались вразнобой. */
const THUMB_LAST_KEY = 'fleet.lastThumbs';
const thumbLast = (() => {
    try { return JSON.parse(sessionStorage.getItem(THUMB_LAST_KEY)) || {}; }
    catch { return {}; }
})();
window.addEventListener('pagehide', () => {
    try { sessionStorage.setItem(THUMB_LAST_KEY, JSON.stringify(thumbLast)); } catch {}
});

/* Первый кадр грузим безусловно, не спрашивая про видимость.

   Страница, открытая в фоновой вкладке, стартует с document.hidden === true,
   и проверка на этом месте оставила бы всю ферму с пустыми заглушками до
   первого переключения на вкладку. Кадр стоит одного screencap — дешевле,
   чем показать пользователю ферму без единого экрана. */
function thumbArm(img, serial) {
    img.dataset.serial = serial;
    img._errStreak = 0;
    if (thumbSeen) thumbSeen.observe(img);
    img.onload = () => {
        img._errStreak = 0;
        img.classList.add('ready');
        if (img.src.includes('/thumb?')) thumbLast[serial] = img.src;
        thumbSchedule(img, thumbPeriod() + Math.random() * THUMB_JITTER_MS);
    };
    img.onerror = () => {
        img._errStreak++;
        // Одиночный сбой кадра не гасит превью — иначе плитка мигала бы
        // placeholder'ом от любой заминки adb. Прячем картинку, только если
        // сбой повторился: тогда это не заминка, а действительно нет кадра.
        if (img._errStreak >= THUMB_ERROR_GRACE) img.classList.remove('ready');
        thumbSchedule(img, THUMB_BACKOFF_MS);
    };
    const cached = thumbLast[serial];
    if (cached) {
        // Класс ставим до первой отрисовки — плитка не проходит через
        // прозрачность и не мигает. Свежий кадр придёт по обычному таймеру.
        img.classList.add('ready');
        img.src = cached;
        return;
    }
    /* Первый кадр — с разбросом: 40 плиток при открытии фермы не должны
       дёрнуть screencap одной пачкой. */
    thumbSchedule(img, Math.random() * THUMB_JITTER_MS);
}

function thumbStop(img) {
    clearTimeout(img._timer);
    if (thumbSeen) thumbSeen.unobserve(img);
    img.onload = img.onerror = null;
    img.removeAttribute('src');
}

/* Аккаунт телефона в бане или просит вход — видно на ферме сразу, а не
   по упавшему сценарию. Отсутствие аккаунта не показываем: нужен он или
   нет, зависит от сценария — это скажет окно запуска. */
function tileAccountFlag(node, accounts) {
    if (!node) return;
    const banned = accounts.filter(a => a.status === 'banned');
    const login = accounts.filter(a => a.status === 'login');
    const bad = banned.length ? banned : login;
    if (node.hidden !== !bad.length) node.hidden = !bad.length;
    if (!bad.length) return;
    const names = [...new Set(bad.map(a => PLATFORM_NAMES[a.platform] || a.platform))].join(', ');
    const text = banned.length ? `бан ${names}` : `вход ${names}`;
    if (node.textContent === text) return;
    node.className = 'accflag ' + (banned.length ? 'bad' : 'warn');
    setText(node, text);
    node.title = banned.length ? `Аккаунт в бане: ${names}` : `Аккаунт просит войти заново: ${names}`;
}

/* --------------------------------------------------------------- плитка */

function tileCreate(serial) {
    const el = document.createElement('article');
    el.className = 'tile';
    el.dataset.serial = serial;
    el.tabIndex = -1;   // остановку Tab раздаёт fleetRove — одна на всю сетку
    el.setAttribute('aria-keyshortcuts', 'Enter Space I F2 Escape');
    el.innerHTML = `
    <div class="shot">
      <div class="phone">
        <span class="notch"></span>
        <div class="glass">
          <div class="noshot"><svg class="ic"><use href="#i-moon"/></svg><span></span></div>
          <div class="sleepy" hidden><svg class="ic"><use href="#i-moon"/></svg><span></span></div>
        </div>
      </div>
      <span class="flag" hidden></span>
      <button class="pick" tabindex="-1" aria-pressed="false"><svg class="ic"><use href="#i-check"/></svg></button>
      <div class="acts">
        <button class="js-info" tabindex="-1" title="Подробнее"><svg class="ic"><use href="#i-info"/></svg></button>
        <button class="js-edit" tabindex="-1"><svg class="ic"><use href="#i-pencil"/></svg></button>
      </div>
      <span class="open"><svg class="ic"><use href="#i-expand"/></svg>Открыть</span>
    </div>
    <div class="cap">
      <div class="top"><span class="nm"></span><span class="os" hidden></span></div>
      <div class="health"><span class="state"><span class="dot"></span><span class="state-text"></span></span><span class="accflag" hidden></span></div>
      <div class="labels"><div class="device-labels"></div></div>
      <div class="metrics tnum"></div>
      <div class="alert" hidden><svg class="ic"><use href="#i-alert"/></svg><span></span></div>
    </div>`;

    el.addEventListener('click', ev => {
        /* Клик сразу после рамки — это конец выделения, а не «открыть». */
        if (MARQUEE.justDone) return;
        if (ev.metaKey || ev.ctrlKey) {
            toggleSel(serial, !S.selected.has(serial));
            FLEET.anchor = serial;
            return renderFleet();
        }
        if (ev.shiftKey && FLEET.anchor) return selectRange(FLEET.anchor, serial);
        openDevice(serial);
    });
    /* Клавиши плитки — в fleetKeys, одним обработчиком на сетку. */
    el.querySelector('.pick').addEventListener('click', ev => {
        ev.stopPropagation();
        if (ev.shiftKey && FLEET.anchor) return selectRange(FLEET.anchor, serial);
        toggleSel(serial, !S.selected.has(serial));
        FLEET.anchor = serial;
        renderFleet();
    });
    el.querySelector('.js-info').addEventListener('click', ev => {
        ev.stopPropagation();
        deviceInfo(serial);
    });
    el.querySelector('.js-edit').addEventListener('click', ev => {
        ev.stopPropagation();
        tileEdit(serial);
    });
    return el;
}

function tileEdit(serial) {
    if (S.hidden.has(serial)) unhideDevice(serial);
    else renameDevice(serial);
}

/* Номер в конце часто различает телефоны с одинаковым началом имени.
   Сокращается только начало; исходная строка остаётся в подсказке. */
function tileName(node, name) {
    const text = String(name ?? '');
    if (node._name === text) return;
    node._name = text;
    // Короткий индекс модели (arm64, A52) сохраняем целиком.
    const parts = text.match(/^(.*?)(\s+\p{L}{1,6}\d+|\s*\d+)$/u);
    const numbered = !!parts && !!parts[1].trim();
    node.classList.toggle('numbered', numbered);
    node.innerHTML = numbered
        ? `<span class="nm-stem">${esc(parts[1])}</span><span class="nm-tail">${esc(parts[2])}</span>`
        : esc(text);
    node.title = text;
    node.setAttribute('aria-label', text);
    // У flex-имени переполняется stem, а не внешний .nm.
    if (numbered) delete node.dataset.tipTrunc;
    else node.dataset.tipTrunc = '1';
}

/* Точечное обновление: трогаем только то, что изменилось. Сравнение с
   прошлым состоянием держим на самом узле — так плитка сама помнит, что
   уже нарисовано, и не приходится вести отдельный реестр. */
function tileUpdate(el, device, ghost) {
    const status = statusClass(device);
    const selected = (MARQUEE.preview || S.selected).has(device.serial);

    el.classList.toggle('sel', selected);
    el.classList.toggle('active', S.active === device.serial);
    el.classList.toggle('off', !device.online);
    el.classList.toggle('ghost', !!ghost);

    // Повторная установка тех же атрибутов активирует наблюдателей подсказок.
    const attr = (node,key,value) => {
        if (node.getAttribute(key) !== value) node.setAttribute(key,value);
    };
    const pick = el.querySelector('.pick');
    attr(pick, 'aria-pressed', String(selected));
    attr(pick, 'aria-label', (selected ? 'Снять выбор: ' : 'Выбрать: ') + device.name);
    const unavailable = !device.online || !!ghost;
    if (pick.disabled !== unavailable) pick.disabled = unavailable;

    const edit = el.querySelector('.js-edit');
    const editTitle = ghost ? 'Вернуть в список' : 'Переименовать';
    if (edit.dataset.tip !== editTitle) attr(edit, 'title', editTitle);
    attr(edit, 'aria-label', editTitle + ': ' + device.name);
    setHref(edit.querySelector('use'), ghost ? '#i-undo' : '#i-pencil');

    attr(el.querySelector('.dot'), 'class', 'dot ' + status);
    attr(el, 'data-st', status);
    setText(el.querySelector('.state-text'), tileStatusWord(device));
    tileName(el.querySelector('.nm'), device.name);
    el.removeAttribute('title');
    delete el.dataset.tip;
    tileAccountFlag(el.querySelector('.accflag'), device.accounts || []);

    const os = el.querySelector('.os');
    if (os.hidden !== !device.android) os.hidden = !device.android;
    if (device.android) setText(os, 'A' + device.android);

    tileLabels(el.querySelector('.device-labels'), device);
    tileMetrics(el.querySelector('.metrics'), device);

    // Флаг поверх превью: занятость и ошибку видно, даже если экран чёрный.
    const flag = el.querySelector('.flag');
    const flagState = deviceHeld(device) ? 'held' : device.busy_job ? 'busy'
        : device.warnings.length && device.online ? 'err' : '';
    if (flag.hidden !== !flagState) flag.hidden = !flagState;
    if (flagState) {
        attr(flag, 'class', 'flag ' + flagState);
        setText(flag, flagState === 'held' ? 'ждёт решения' : flagState === 'busy' ? 'занято' : 'тревога');
    }

    const alert = el.querySelector('.alert');
    const text = device.warnings.join('; ');
    if (alert.hidden !== !text) alert.hidden = !text;
    if (text) setText(alert.querySelector('span'), device.state === 'unauthorized'
        ? t('fleet.access_needed') : text.length > 56 ? t('fleet.warning_details') : text);
    attr(el.querySelector('.js-info'), 'aria-label', 'Подробнее: ' + device.name + (text ? '. ' + text : ''));
    if (!text) {
        alert.removeAttribute('title');
        delete alert.dataset.tip;
    } else if (alert.dataset.tip !== text) attr(alert, 'title', text);

    // Превью заводим только у устройств в сети — у остальных кадра нет.
    const shot = el.querySelector('.shot');
    const glass = shot.querySelector('.glass');

    // Корпус повторяет пропорцию настоящего экрана — кадр ложится в рамку без
    // чёрных полей. Размеры приходят не сразу, до них держим обычные 9:19.
    const phone = shot.querySelector('.phone');
    const ratio = device.width && device.height ? `${device.width} / ${device.height}` : '';
    if (phone.dataset.ar !== ratio) {
        phone.dataset.ar = ratio;
        phone.style.setProperty('--ar', ratio || '9 / 19');
    }
    let img = shot.querySelector('img');
    if (device.online && !ghost) {
        el._offlineStreak = 0;
        if (!img) {
            img = document.createElement('img');
            img.alt = '';
            glass.prepend(img);
            thumbArm(img, device.serial);
        }
        setText(shot.querySelector('.noshot span'), '');
        tileScreenState(shot, device.screen);
    } else {
        tileScreenState(shot, null);
        // Скрытое явным действием рвём сразу; пропажу из опроса — только если
        // повторилась: настоящий USB-телефон мелькает офлайном сам по себе,
        // и рвать живое превью от каждого такого мига — источник «мигнуло и
        // пропало», с которым эта отсрочка и борется.
        el._offlineStreak = ghost ? OFFLINE_GRACE_POLLS : (el._offlineStreak || 0) + 1;
        if (img && el._offlineStreak >= OFFLINE_GRACE_POLLS) {
            thumbStop(img);
            img.remove();
        }
        const unauth = device.state === 'unauthorized';
        setText(shot.querySelector('.noshot span'), unauth ? 'нет доступа' : 'офлайн');
        // Погасший экран и запертый — разные беды: у первой ждут, у второй
        // идут подтверждать ключ на телефоне.
        setHref(shot.querySelector('.noshot use'), unauth ? '#i-unlock' : '#i-moon');
    }
    attr(el, 'aria-label',
        `${device.name}, ${statusWord(device)}. Открыть рабочее место`);
}

/* Погасший экран отдаёт последний кадр — без плашки плитка выглядела так,
   будто телефон включён. Выключен: кадр приглушаем и пишем словами.
   Заблокирован при горящем экране: кадр честный (виден экран блокировки),
   хватает метки. */
function tileScreenState(shot, screen) {
    const box = shot.querySelector('.sleepy');
    if (!box) return;
    const mode = !screen ? '' : !screen.on ? 'off' : screen.locked ? 'locked' : '';
    if (box.dataset.mode === mode) return;
    box.dataset.mode = mode;
    box.hidden = !mode;
    shot.classList.toggle('asleep', mode === 'off');
    setText(box.querySelector('span'), mode === 'off' ? t('fleet.ekran_vyklyuchen')
        : mode === 'locked' ? t('fleet.zablokirovan') : '');
    setHref(box.querySelector('use'), mode === 'locked' ? '#i-unlock' : '#i-moon');
}

/* Тот же href у <use> не переписываем: Chrome на любую запись атрибута
   пересобирает клон иконки, и на перерисовке фермы значки подмигивали. */
function setHref(use, href) {
    if (use && use.getAttribute('href') !== href) use.setAttribute('href', href);
}

function statusWord(device) {
    if (device.lab_state_error) return t('zone.failure');
    if (device.lab_only) return t('zone.isolated');
    if (!device.online) return device.state === 'unauthorized' ? 'не авторизовано' : 'офлайн';
    if (deviceHeld(device)) return 'ждёт вашего решения';
    if (device.busy_job) return 'занято запуском';
    return device.warnings.length ? 'есть тревоги' : fleetAvailable(device) ? 'свободен' : 'в сети';
}

/* In a narrow tile the full status already lives in its accessible name.
   Keep the visible word short so the account badge stays beside it. */
function tileStatusWord(device) {
    if (device.lab_state_error) return t('zone.laberror');
    if (device.lab_only) return t('zone.lab');
    if (!device.online) return device.state === 'unauthorized' ? 'нет доступа' : 'офлайн';
    if (deviceHeld(device)) return 'ждёт';
    if (device.busy_job) return 'занят';
    return device.warnings.length ? 'тревога' : fleetAvailable(device) ? 'свободен' : 'в сети';
}

/* Строка метаданных в виде значков: заряд, температура, способ подключения.

   Раньше это была строчка «100% · 25° · A17» — одинаковая серая каша, в
   которой низкий заряд ничем не выделялся. Теперь у каждого числа свой знак,
   а порог заряда и перегрев красят сами себя. Версия Android уехала в ярлык
   рядом с именем: её ищут отдельно. */
function tileLabels(box, device) {
    const bits = [];
    const nameStem = (device.name || '').replace(/\s*[·№#-]\s*\d+$/, '').trim();
    if (device.group && device.group !== nameStem) bits.push(`<span class="m device-group" title="Группа: ${esc(device.group)}"><svg class="ic" aria-hidden="true"><use href="#i-layers"/></svg><span class="device-group-name">${esc(device.group)}</span></span>`);
    const tags = device.tags || [];
    if (tags.length) {
        bits.push(`<span class="m tags" title="Теги: ${esc(tags.join(', '))}">${
            tags.slice(0, 1).map(tg => `<span class="tagchip" role="button" tabindex="-1"
                title="${esc(t('fleet.pokazat_tolko_teg', {teg: tg}))}"
                onclick="event.stopPropagation();fleetShowTag(this.textContent)">${esc(tg)}</span>`).join('')}${
            tags.length > 1 ? `<span class="tagmore">+${tags.length - 1}</span>` : ''}</span>`);
    }
    const key = bits.join('');
    if (box.dataset.key === key) return;
    box.dataset.key = key;
    box.innerHTML = key;
}

function tileMetrics(box, device) {
    if (!device.online) {
        const key = 'sn:' + device.serial;
        if (box.dataset.key !== key) {
            box.dataset.key = key;
            /* Состояние уже видно рядом с именем; слот метрик остаётся на месте. */
            box.innerHTML = '';
        }
        return;
    }

    const bits = [];
    if (device.battery != null) {
        const charging = !!device.charging;
        const tone = charging ? 'chg'
            : device.battery <= BATTERY_LOW ? 'low'
                : device.battery <= BATTERY_MID ? 'mid' : '';
        bits.push(`<span class="m battery ${tone}" title="Заряд${charging ? ', на зарядке' : ''}">
      <svg class="ic"><use href="#i-${charging ? 'zap' : 'battery'}"/></svg>${device.battery}%</span>`);
    }
    /* Температура — только когда это повод посмотреть: на каждой плитке она
       обрезалась на полуцифре и спорила с зарядом. */
    if (device.temperature != null && device.temperature >= 40) {
        const hot = device.temperature >= 42 ? 'hot' : '';
        bits.push(`<span class="m temperature ${hot}" title="Температура батареи">
      <svg class="ic"><use href="#i-thermo"/></svg>${device.temperature.toFixed(0)}°</span>`);
    }
    // Способ подключения пишем словом: значок кабеля в 12 пикселей
    // превращался в закорючку, которую всё равно приходилось разгадывать.
    const wifi = device.network || device.transport === 'tcp' || /:\d+$/.test(device.serial);
    bits.push(`<span class="m link" title="${wifi ? 'Подключено по сети' : 'Подключено кабелем'}"
    >${wifi ? 'NET' : 'USB'}</span>`);

    // Разметку пересобираем только при изменении — иначе каждые 2.5 с
    // переписывали бы узлы под курсором и гасили подсказки.
    const key = bits.join('');
    if (box.dataset.key === key) return;
    box.dataset.key = key;
    box.innerHTML = key;
}

function fleetMeta(device) {
    const bits = [];
    if (device.battery != null) bits.push(device.battery + '%');
    if (device.temperature != null) bits.push(device.temperature.toFixed(0) + '°');
    if (device.android) bits.push('A' + device.android);
    return bits.join(' · ') || device.serial;
}

/* ------------------------------------------------------------------ список */

/* A connected phone may still be busy or require help. The existing green
   filter is for a first trial, so keep those devices out of its result. */
function fleetAvailable(device) {
    return !!device.online && device.enabled !== false && !device.busy_job && !attentionReason(device);
}

function passesFilter(device) {
    if (FLEET.group && device.group !== FLEET.group) return false;
    if (FLEET.tag && !(device.tags || []).includes(FLEET.tag)) return false;
    switch (FLEET.filter) {
        case 'online':
            return fleetAvailable(device);
        case 'busy':
            return !!device.busy_job;
        case 'warn':
            return !!attentionReason(device);   // как в счётчике «Требуют внимания»
        default:
            return true;
    }
}

function setFleetFilter(name) {
    const focused = document.activeElement?.closest?.('#fleetStats .hs-f');
    FLEET.filter = name;
    renderFleet();
    if (focused && !focused.isConnected) $('fleetStats')?.querySelector('.hs-f.on')?.focus({preventScroll:true});
}

function fleetSearchKey(event) {
    if (event.isComposing || event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.key === 'Escape' && event.target.value) {
        event.preventDefault();
        event.stopPropagation();
        event.target.value = '';
        filterDevices('');
    } else if (event.key === 'ArrowDown' || (event.key === 'Enter' && S.query)) {
        const first = $('fleet')?.querySelector('.tile');
        if (!first) return;
        event.preventDefault();
        if (event.key === 'Enter' && FLEET.tiles.size === 1) openDevice(first.dataset.serial);
        else first.focus();
    }
}

function fleetSelectableRows() {
    return S.devices.filter(d => d.online && !S.hidden.has(d.serial) && FLEET.tiles.has(d.serial));
}

// Действие верхней панели меняет только видимые строки. Глобальный сброс остаётся внизу.
function fleetToggleVisible() {
    const rows = fleetSelectableRows();
    const add = rows.some(d => !S.selected.has(d.serial));
    for (const {serial} of rows) {
        if (add) S.selected.add(serial);
        else S.selected.delete(serial);
    }
    FLEET.anchor = null;
    S.devSig = '';
    renderFleet();
}

function renderFleet() {
    if (window.syncScreenSleep) syncScreenSleep();
    const box = $('fleet');
    if (!box) return;
    if (!S.devicesLoaded) return;   // ждём первый ответ фермы — см. pollDevices
    // Выбор оператора важнее автоматического размера. На большом парке
    // один раз выбираем средние плитки, без скачков после опроса и фильтров.
    if (!FLEET.densityInitialized && S.devices.length) {
        FLEET.densityInitialized = true;
        if (!store.get(DENSITY_KEY, '') && S.devices.length >= 24 && window.innerWidth >= 1024) {
            FLEET.density = 'm';
        }
    }
    if (window.fleetFirstTaskRender) fleetFirstTaskRender();
    $('view-fleet')?.classList.toggle('fleet-empty', S.devices.length === 0);
    // В блоке первого запуска уже есть основная кнопка подключения.
    const connectButton = $('fleetConnectBtn');
    if (connectButton) connectButton.hidden = S.devices.length === 0 && !S.devicesError;

    /* Фокус внутри сетки переживает опрос: перестановка плитки
       (insertBefore) и пропажа телефона роняют фокус на body, и человек
       со стрелками терял место каждые 2.5 с. */
    const hadFocus = box.contains(document.activeElement) ? document.activeElement : null;

    // Снятый с последнего устройства тег сбрасывается до построения списка.
    renderGroupFilter();
    renderTagFilter();
    const scope = JSON.stringify([S.query,FLEET.filter,FLEET.group,FLEET.tag]);
    const resetScroll = box._scope !== scope;
    box._scope = scope;
    const found = S.devices.filter(d => matchesQuery(d) && passesFilter(d));
    const visible = found.filter(d => !S.hidden.has(d.serial));
    const hidden = found.filter(d => S.hidden.has(d.serial));
    const shown = visible.concat(S.showHidden ? hidden : []);

    // Убрать плитки исчезнувших устройств — вместе с их таймерами превью.
    const serials = new Set(shown.map(d => d.serial));
    for (const [serial, el] of FLEET.tiles) {
        if (serials.has(serial)) continue;
        const img = el.querySelector('img');
        if (img) thumbStop(img);
        el.remove();
        FLEET.tiles.delete(serial);
    }

    shown.forEach((device, index) => {
        let el = FLEET.tiles.get(device.serial);
        if (!el) {
            el = tileCreate(device.serial);
            FLEET.tiles.set(device.serial, el);
        }
        tileUpdate(el, device, S.hidden.has(device.serial));
        // Порядок держим сами: adb возвращает устройства отсортированными,
        // и плитка не должна прыгать мимо своего места.
        if (box.children[index] !== el) box.insertBefore(el, box.children[index] || null);
    });

    const rove = fleetRove();
    if (hadFocus && document.activeElement !== hadFocus) {
        const back = hadFocus.isConnected ? hadFocus : rove;
        if (back) back.focus({preventScroll: true});
    }

    renderFleetStats();
    // The active status already shows its count. Show only the extra scope
    // applied by search, group and tag filters.
    const filtered = S.query || FLEET.group || FLEET.tag;
    const scopeLabel = [FLEET.group, FLEET.tag && '#' + FLEET.tag].filter(Boolean).join(' · ');
    setText($('fleetShown'), filtered ? (scopeLabel ? `${scopeLabel} · ${shown.length}` :
        t('fleet.matches', {n:shown.length})) : '');
    const clear = $('fleetClearScope');
    if (clear) clear.hidden = !shown.length || !scopeLabel;
    const selectAllButton = $('selAllLabel')?.closest('button');
    if (selectAllButton) selectAllButton.hidden = !visible.some(d => d.online);
    const viewCount = $('fleetViewCount');
    if (viewCount) {
        const count = Number(!!FLEET.group) + Number(!!FLEET.tag);
        viewCount.hidden = !count;
        setText(viewCount, String(count));
    }
    renderFleetEmpty(box, shown.length, hidden.length);
    renderHiddenBar(shown.length ? hidden.length : 0);
    if (resetScroll && $('fleetScroll')) $('fleetScroll').scrollTop = 0;
    renderRunbar();
    applyDensity();
    renderSyncBar();
}

/* ------------------------------------------------------------------ обзор */

/* Четыре числа над сеткой. Считаем по всем устройствам, а не по отфильтрованным:
   обзор обязан оставаться неподвижной точкой отсчёта, иначе фильтр «Тревоги»
   показывал бы «тревог: 0» ровно там, где их только что нашли. */
/* Почему телефону нужен человек, или "" — всё в порядке. Не только заряд и
   перегрев: телефон без разрешения отладки и аккаунт в бане тоже ждут
   человека, а раньше в «Требуют внимания» их не было. */
/* Разряд/перегрев (power.py): словами, что будет и когда. */
function powerReason(device) {
    const p = device.online && device.power;
    if (!p) return '';
    if (p.state === 'rest') return t('power.otdyhaet', {n: p.resume});
    if (device.power_observation_error || (p.state === 'critical' && !Number.isFinite(p.level)))
        return 'Не удалось проверить заряд и температуру';
    if (p.state === 'critical') {
        if (p.acked) return t('power.batareya', {n: p.level});
        const m = Math.ceil((p.grace_left || 0) / 60);
        return m > 0 ? t('power.sadits', {n: p.level, m}) : t('power.sadits_seychas', {n: p.level});
    }
    return '';
}

function powerAck(serial) {
    post(`/api/devices/${serial}/power/ack`).then(pollDevices).catch(e => toast(e.message, 'bad'));
}

function attentionReason(device) {
    if (device.lab_state_error) return t('zone.failure');
    if (device.lab_only) return t('zone.isolated');
    if (deviceHeld(device)) return 'запуск ждёт вашего решения';
    if (device.state === 'unauthorized') return 'нажмите «Разрешить» на телефоне';
    const acc = device.accounts || [];
    const banned = acc.find(a => a.status === 'banned');
    if (banned) return `бан ${PLATFORM_NAMES[banned.platform] || banned.platform}`;
    const power = powerReason(device);
    if (power) return power;
    if (device.online && device.warnings.length) return device.warnings[0];
    const login = acc.find(a => a.status === 'login');
    if (login) return `вход ${PLATFORM_NAMES[login.platform] || login.platform}`;
    return '';
}

function fleetStats() {
    const all = S.devices.filter(d => !S.hidden.has(d.serial));
    const online = all.filter(d => d.online);
    const available = all.filter(fleetAvailable);
    const busy = all.filter(d => d.busy_job);
    const warn = all.filter(d => attentionReason(d));

    return [
        {
            key: 'all', icon: 'grid', label: 'Все', num: all.length,
            sub: all.length ? `${all.length - online.length} офлайн` : 'ни одного',
        },
        {
            key: 'online', icon: 'phone', label: 'Свободны', num: available.length,
            sub: available.length ? 'в сети, без запусков и проблем' : 'сейчас нет',
        },
        {
            key: 'busy', icon: 'play', label: 'Заняты', num: busy.length,
            sub: busy.length ? 'идёт сценарий' : 'свободны',
        },
        {
            key: 'warn', icon: 'alert', label: 'Требуют внимания', num: warn.length,
            sub: warn.length ? 'показать телефоны с проблемами' : 'всё спокойно',
        },
    ];
}

/* Обзор фермы: четыре фильтра словами и — если есть — список тех, кому
   нужно внимание, по именам и с причиной. Полоса из сорока цветных клеток
   была непонятна без подписи: «что за зелёные квадраты». Человеку нужно не
   распределение, а «кто сломался и почему» — это и показываем. */
function renderFleetStats() {
    const box = $('fleetStats');
    if (!box) return;

    const cards = fleetStats();
    const trouble = S.devices.filter(d => !S.hidden.has(d.serial) && attentionReason(d));
    const key = cards.map(c => `${c.num}|${c.sub}`).join(';') + '#' + FLEET.filter + '#'
        + JSON.stringify(trouble.filter(d => d.power?.state === 'critical' && !d.power.acked).map(d => [d.serial, d.name, powerReason(d)]));
    if (box.dataset.key === key) return;
    box.dataset.key = key;

    box.innerHTML = `<div class="hs-legend" role="group" aria-label="Показать">${cards.map(c => `
      <button class="hs-f hs-f--${c.key}${FLEET.filter === c.key ? ' on' : ''}${c.num ? '' : ' zero'}"
              aria-pressed="${FLEET.filter === c.key}" onclick="setFleetFilter('${c.key}')"
              title="${esc(c.sub)}"><i aria-hidden="true"></i>${esc(c.label)} <b>${c.num}</b></button>`).join('')}
    </div>
    ${trouble.some(d => d.power && d.power.state === 'critical' && !d.power.acked) ? `<div class="hs-trouble" aria-label="Критическое состояние питания">${trouble.filter(d => d.power && d.power.state === 'critical' && !d.power.acked).map(d => `<div class="hs-critical"><span><b>${esc(d.name)}</b> — ${esc(powerReason(d))}</span><button class="sm" title="${esc(t('power.vizhu_title'))}" onclick="powerAck('${esc(d.serial)}')">${esc(t('power.vizhu'))}</button></div>`).join('')}</div>` : ''}`;
}

/* Переход к плитке сохраняет фокус без вспышки. */
function fleetJump(serial) {
    if (FLEET.filter !== 'all') setFleetFilter('all');
    const el = FLEET.tiles.get(serial);
    if (!el) return;
    el.scrollIntoView({block: 'center', behavior: 'instant'});
    el.focus({preventScroll: true});
}

function renderFleetEmpty(box, count, hiddenCount = 0) {
    let empty = $('fleetEmpty');
    if (count) {
        if (empty) empty.remove();
        return;
    }
    if (!empty) {
        /* Без класса: .emptybig теперь на внутреннем div (его ставит
           emptyNoDevices/emptyFiltered), а этому узлу нужен только
           grid-column на всю строку — он висит на #fleetEmpty в CSS. */
        empty = document.createElement('div');
        empty.id = 'fleetEmpty';
        box.appendChild(empty);
    }

    // Перерисовываем только при смене текста: блок живёт под курсором, а
    // renderFleet зовут каждые 2.5 с.
    const html = S.devicesError && !S.devices.length ? emptyBig({
        art: 'device', title: t('fleet.load_failed'),
        text: t('fleet.load_failed_hint'),
        action: {label: t('common.retry'), icon: 'refresh', onClick: 'pollDevices(true)'},
    }) : S.devices.length ? emptyFiltered(hiddenCount) : emptyNoDevices();
    if (empty._html === html) return;
    empty._html = html;
    empty.innerHTML = html;
}

/* Рисунок с кабелем — свой, не общий EMPTY_ART.device: там телефон просто
   не выбран, здесь его физически не воткнули, и кабель на картинке и есть
   ответ на вопрос «что делать». */
function emptyArt() {
    return `
  <svg class="art" viewBox="0 0 150 120" fill="none" aria-hidden="true">
    <rect x="49" y="9" width="52" height="86" rx="9"
          stroke="currentColor" stroke-width="2" opacity=".9"/>
    <rect x="55" y="16" width="40" height="66" rx="4"
          fill="currentColor" opacity=".08"/>
    <path d="M67 13h16" stroke="currentColor" stroke-width="2" stroke-linecap="round" opacity=".7"/>
    <circle cx="75" cy="88" r="2.4" fill="currentColor" opacity=".7"/>
    <path d="M75 95v9c0 6-5 8-11 8H30a8 8 0 0 1-8-8v-5"
          stroke="currentColor" stroke-width="2" stroke-linecap="round"
          stroke-dasharray="5 5" opacity=".55"/>
    <rect x="16" y="77" width="12" height="10" rx="2.5"
          stroke="currentColor" stroke-width="2" opacity=".8"/>
    <path d="M19 77v-4M25 77v-4" stroke="currentColor" stroke-width="2"
          stroke-linecap="round" opacity=".8"/>
    <path d="M112 36h10M117 31v10" stroke="currentColor" stroke-width="2"
          stroke-linecap="round" opacity=".45"/>
    <circle cx="128" cy="66" r="3" stroke="currentColor" stroke-width="2" opacity=".3"/>
  </svg>`;
}

/* Первый телефон. Оба способа сразу открывают нужный раздел помощника. */
function emptyNoDevices() {
    return `<section class="welcome welcome-devices" aria-labelledby="welcomePhone">
      <div class="welcome-connect">
        <div class="welcome-copy">
          <h2 id="welcomePhone">${esc(t('fleet.empty_title'))}</h2>
          <div class="welcome-methods" role="group" aria-label="${esc(t('connect.method'))}">
            <button type="button" class="primary" title="${esc(t('fleet.connect_usb'))}" onclick="deviceConnectOpen()">${recIcon('usb')}${esc(t('welcome.cable'))}</button>
            <button type="button" onclick="deviceConnectOpen('network')">${recIcon('wifi')}${esc(t('welcome.wifi'))}</button>
          </div>
          <p class="welcome-usb" role="note" aria-label="${esc(t('welcome.usb_help'))}">${esc(t('fleet.enable_debugging'))}. ${esc(t('fleet.allow_debugging'))}.</p>
        </div>
        <div class="welcome-signal" aria-hidden="true">
          <span>${recIcon('wifi')}</span>
          <img src="assets/illustrations/farm-connect.png" alt="" width="280" height="280">
          <span>${recIcon('usb')}</span>
        </div>
      </div>
      <h3>${esc(t('welcome.other'))}</h3>
      <div class="welcome-options">
        <button type="button" onclick="showView('scen')">${recIcon('scroll')}
          <span><b>${esc(t('welcome.prepare'))}</b><small>${esc(t('welcome.prepare_hint'))}</small></span>${recIcon('right')}</button>
        <button type="button" onclick="showView('accounts')">${recIcon('layers')}
          <span><b>${esc(t('welcome.accounts'))}</b><small>${esc(t('welcome.accounts_hint'))}</small></span>${recIcon('right')}</button>
      </div>
    </section>`;
}


function emptyFiltered(hiddenCount = 0) {
    const filtered = FLEET.filter !== 'all' || FLEET.group || FLEET.tag;
    const query = S.query || '';
    const title = hiddenCount ? (query || filtered ? t('fleet.hidden_results') : t('fleet.hidden_all'))
        : query ? esc(t('fleet.search_empty', {query:query.length > 64 ? query.slice(0,63) + '…' : query}))
        : t('fleet.no_matches');
    const hint = hiddenCount ? t('fleet.hidden_results_hint') : filtered ? t('fleet.filter_empty') : t('fleet.search_example');
    const action = hiddenCount ? 'toggleHidden()' : 'resetFleetFilters()';
    const label = hiddenCount ? t('fleet.reveal_results', {n:hiddenCount})
        : filtered ? t('jobs.reset_filters') : t('fleet.clear_query');
    return `<div class="emptywrap"><div class="emptybig">
  <img class="empty-image" src="assets/illustrations/farm-phone-search-empty.png" alt="" width="160" height="160">
  <h3>${title}</h3><p>${hint}</p>
  <button class="sm" onclick="${action};$('devSearch').focus()">
    <svg class="ic" aria-hidden="true"><use href="#i-${hiddenCount ? 'down' : 'x'}"/></svg>${label}</button></div></div>`;
}

function resetFleetFilters(filter='all') {
    S.query = '';
    FLEET.filter = filter;
    FLEET.group = '';
    FLEET.tag = '';
    for (const id of ['devSearch', 'groupFilter', 'tagFilter']) {
        const control = $(id);
        if (control) control.value = '';
    }
    S.devSig = '';
    renderFleet();
}

function renderHiddenBar(count) {
    const zone = $('fleetHidden');
    if (!zone) return;
    if (!count) {
        zone.innerHTML = '';
        /* Иначе тот же счётчик, вернувшись, упёрся бы в старую подпись и
           кнопка «Показать скрытые» не появилась бы вовсе. */
        delete zone.dataset.label;
        return;
    }
    const label = `${S.showHidden ? 'Скрыть' : 'Показать'} скрытые телефоны (${count})`;
    if (zone.dataset.label === label) return;
    zone.dataset.label = label;
    zone.innerHTML = `<button class="hiddenbar" onclick="toggleHidden()">
    <svg class="ic"><use href="#i-${S.showHidden ? 'down' : 'right'}"/></svg>${label}</button>`;
}

/* --------------------------------------------------------- панель запуска */

function fleetPickStatus(d) {
    if (!d?.online) return d?.state === 'unauthorized' ? t('fleet.access_needed') : 'Нет связи';
    if (d.enabled === false) return t('picks.disabled');
    return attentionReason(d) || (d.busy_job ? 'Занят' : 'Свободен');
}

function fleetSelectionOpen() {
    const groups = [{name:'Вне фильтра',ids:[]},{name:'В списке',ids:[]}];
    const devices = new Map(S.devices.map(d => [d.serial,d]));
    for (const id of S.selected) groups[FLEET.tiles.has(id) ? 1 : 0].ids.push(id);
    $('mTitle').textContent = 'Выбранные телефоны · ' + S.selected.size;
    $('mBody').innerHTML = `<div class="fleet-pick-list${S.selected.size > 5 ? ' long-list' : ''}">
        <label class="fleet-pick-search">${esc(t('picks.search'))}<input type="search" id="fleetPicksSearch" autocomplete="off" placeholder="${esc(t('picks.hint'))}"></label>
        <p id="fleetPicksEmpty" role="status" hidden>${esc(t('fleet.no_matches'))}</p>`
        + groups.filter(g => g.ids.length).map(g =>
        `<section class="fleet-picks"><header><b>${g.name} · <span>${g.ids.length}</span></b>
        <button type="button" class="sm ghost" data-clear>${esc(t('picks.clear'))}</button></header>
        ${g.ids.map(id => {
            const d = devices.get(id);
            return `<label><input type="checkbox" checked value="${esc(id)}">
                <span>${esc(d?.name || id)}<small>${esc([d?.group, id].filter(Boolean).join(' · '))}</small></span>
                <small>${esc(fleetPickStatus(d))}</small></label>`;
        }).join('')}</section>`).join('') + '</div>';
    $('mActs').innerHTML = '<button onclick="closeModal()">Отмена</button><button id="fleetPicksApply" class="primary">Применить</button>';
    const picks = [...$('mBody').querySelectorAll('.fleet-picks input')];
    const sections = [...$('mBody').querySelectorAll('.fleet-picks')].map(section => ({
        section, button:section.querySelector('[data-clear]'), count:section.querySelector('header span'),
        rows:[...section.querySelectorAll('label')].map(label => {
            const input = label.querySelector('input'), d = devices.get(input.value);
            return {label,input,words:[label.textContent,...(d?.tags || [])].join(' ').toLowerCase()};
        })
    }));
    const update = () => {
        setText($('fleetPicksApply'), 'Оставить выбранными · ' + picks.filter(p => p.checked).length);
        for (const {button,rows} of sections) {
            button.disabled = !rows.some(r => !r.label.hidden && r.input.checked);
        }
    };
    picks.forEach(p => p.onchange = update);
    for (const {button,rows} of sections) button.onclick = () => {
        for (const {label,input} of rows) if (!label.hidden) input.checked = false;
        update();
    };
    $('fleetPicksSearch').oninput = event => {
        const terms = event.target.value.toLowerCase().split(/\s+/).filter(Boolean);
        for (const {section,count,rows} of sections) {
            let hits = 0;
            for (const {label,words} of rows) {
                label.hidden = !terms.every(w => words.includes(w));
                if (!label.hidden) hits++;
            }
            setText(count,String(hits));
            section.hidden = !hits;
        }
        $('fleetPicksEmpty').hidden = sections.some(s => !s.section.hidden);
        $('mBody').scrollTop = 0;
        update();
    };
    $('fleetPicksApply').onclick = () => {
        for (const p of picks) if (!p.checked) toggleSel(p.value, false);
        closeModal(); renderFleet();
    };
    update();
    openModal();
}

function renderRunbar() {
    const bar = $('runbar');
    if (!bar) return;
    const count = S.selected.size;
    const visible = fleetSelectableRows();
    const left = visible.filter(d => !S.selected.has(d.serial)).length;
    const outsideCount = count - (visible.length - left);
    setText($('selAllLabel'), left
        ? (count ? t('fleet.select_more', {n:left}) : t('fleet.vybrat_vse'))
        : (outsideCount ? t('fleet.deselect_scope', {n:visible.length}) : t('fleet.deselect_visible')));
    bar.hidden = !count;
    if (typeof bulkSelectionUpdate === 'function') bulkSelectionUpdate();
    if (!count) return;
    const outside = [...S.selected].filter(serial => !FLEET.tiles.has(serial)).length;
    const button = $('runCount');
    setText(button, `Выбрано: ${count}${outside ? ' · вне фильтра: ' + outside : ''} ›`);
    button.classList.toggle('has-outside', !!outside);
    button.title = 'Показать выбранные телефоны и изменить выбор';
    const prep = $('runPrepare');
    if (prep) prep.title = outside ? 'Подготовить все выбранные, включая телефоны вне фильтра' : 'Проверить настройки перед съёмкой или прогоном';
}


/* ---------------------------------------------------- выделение мышью

   Как в проводнике: тянешь рамку по ферме — выбираются задетые плитки.
   С Shift/Cmd/Ctrl рамка добавляет к уже выбранному, без — заменяет.
   Cmd/Ctrl+клик — переключить одну плитку, Shift+клик — диапазон. */

const MARQUEE = {start: null, box: null, base: null, preview: null, justDone: false};
const MARQUEE_THRESHOLD = 6;

function shownTiles() {
    return [...$('fleet').querySelectorAll('.tile')];
}

function selectRange(from, to) {
    const serials = shownTiles().map(el => el.dataset.serial);
    let i = serials.indexOf(from), j = serials.indexOf(to);
    if (i < 0 || j < 0) return;
    if (i > j) [i, j] = [j, i];
    serials.slice(i, j + 1).forEach(s => toggleSel(s, true));
    renderFleet();
}

/* Снять выбор и фокус с плитки: щелчок мимо — значит «хватит». */
function fleetDeselect() {
    const focused = document.activeElement;
    if (focused && focused.closest && focused.closest('#fleet .tile')) focused.blur();
    if (S.selected.size) selectAll(false);
}

/* Мимо сетки, но в разделе фермы (пустая часть шапки раздела) — тоже
   снимает. Кнопки, поля, панель запуска и окна — нет: ими работают с выбором. */
document.addEventListener('pointerdown', ev => {
    if (ev.button !== 0 || ev.shiftKey || ev.metaKey || ev.ctrlKey) return;
    if (!ev.target.closest('#view-fleet') || ev.target.closest('#fleetScroll')) return;
    if (ev.target.closest('button, input, select, a, label, details, .runbar, #modal, .menu')) return;
    fleetDeselect();
});

function marqueeRect(a, b) {
    return {
        left: Math.min(a.x, b.x), top: Math.min(a.y, b.y),
        right: Math.max(a.x, b.x), bottom: Math.max(a.y, b.y),
    };
}

function marqueeSelection(rect, tiles, baseline) {
    const selected = new Set(baseline);
    tiles.forEach(el => {
        const bounds = el.getBoundingClientRect();
        if (selectable(el.dataset.serial) && bounds.left < rect.right && bounds.right > rect.left
            && bounds.top < rect.bottom && bounds.bottom > rect.top) selected.add(el.dataset.serial);
    });
    return selected;
}

(function initMarquee() {
    const area = $('fleetScroll');
    if (!area) return;

    /* Иначе браузер начинает тащить картинку превью вместо рамки. */
    area.addEventListener('dragstart', ev => ev.preventDefault());

    area.addEventListener('pointerdown', ev => {
        if (ev.button !== 0 || ev.target.closest('button, input, select, a')) return;
        MARQUEE.start = {x: ev.clientX, y: ev.clientY};
        MARQUEE.additive = ev.shiftKey || ev.metaKey || ev.ctrlKey;
        MARQUEE.target = ev.target;
        MARQUEE.base = MARQUEE.additive ? new Set(S.selected) : new Set();
        MARQUEE.preview = null;
    });

    /* Рамку до края — список едет сам, иначе 40 телефонов не обвести.
       Начало рамки сдвигаем вместе с прокруткой, чтобы она росла, а не плыла. */
    function edgeScroll() {
        if (!MARQUEE.box || !MARQUEE.last) return;
        const r = area.getBoundingClientRect();
        const y = MARQUEE.last.y;
        const dy = y > r.bottom - 40 ? 14 : y < r.top + 40 ? -14 : 0;
        if (dy) {
            const before = area.scrollTop;
            area.scrollTop += dy;
            MARQUEE.start.y -= area.scrollTop - before;
            marqueeMove(MARQUEE.last);
        }
        requestAnimationFrame(edgeScroll);
    }

    window.addEventListener('pointermove', ev => {
        if (!MARQUEE.start) return;
        const wasBox = !!MARQUEE.box;
        marqueeMove({x: ev.clientX, y: ev.clientY});
        if (!wasBox && MARQUEE.box) requestAnimationFrame(edgeScroll);
    });

    function marqueeMove(now) {
        MARQUEE.last = now;
        if (!MARQUEE.box) {
            if (Math.hypot(now.x - MARQUEE.start.x, now.y - MARQUEE.start.y) < MARQUEE_THRESHOLD) return;
            MARQUEE.box = document.createElement('div');
            MARQUEE.box.className = 'marquee';
            document.body.appendChild(MARQUEE.box);
            document.body.classList.add('marqueeing');
        }
        const r = marqueeRect(MARQUEE.start, now);
        Object.assign(MARQUEE.box.style, {
            left: r.left + 'px', top: r.top + 'px',
            width: r.right - r.left + 'px', height: r.bottom - r.top + 'px',
        });
        // Recompute from the gesture baseline, never from previously touched tiles.
        MARQUEE.preview = marqueeSelection(r, shownTiles(), MARQUEE.base);
        shownTiles().forEach(el => el.classList.toggle('sel', MARQUEE.preview.has(el.dataset.serial)));
    }

    window.addEventListener('pointercancel', () => {
        if (!MARQUEE.start) return;
        MARQUEE.start = null;
        MARQUEE.box?.remove();
        MARQUEE.box = null;
        MARQUEE.preview = null;
        document.body.classList.remove('marqueeing');
        S.devSig = '';
        renderFleet();
    });

    window.addEventListener('pointerup', ev => {
        if (!MARQUEE.start) return;
        if (MARQUEE.box) marqueeMove({x: ev.clientX, y: ev.clientY});
        MARQUEE.start = null;
        if (!MARQUEE.box) {
            /* Щелчок по пустому месту (не по плитке) без Shift/Cmd снимает
               выбор — как в Finder. Раньше выбранные так и висели. */
            if (!MARQUEE.additive && !MARQUEE.target.closest('.tile, .kpis')) fleetDeselect();
            return;
        }
        MARQUEE.box.remove();
        MARQUEE.box = null;
        document.body.classList.remove('marqueeing');
        S.selected = MARQUEE.preview || new Set(MARQUEE.base);
        MARQUEE.preview = null;
        S.devSig = '';
        renderFleet();
        MARQUEE.justDone = true;
        setTimeout(() => { MARQUEE.justDone = false; }, 0);
    });
})();

/* ------------------------------------------------------------ клавиатура

   Сетка — одна остановка Tab, а не четыре на плитку (плитка, галочка,
   «подробнее», «переименовать»): на 40 телефонах до панели запуска было
   173 нажатия. Внутри сетки фокус ходит стрелками — tabindex=0 только у
   текущей плитки, у остальных и у кнопок в плитках -1. Кнопки остаются
   для мыши, с клавиатуры то же делают клавиши: пробел — выбрать, Enter —
   открыть, i — подробнее, F2 — имя, Esc — снять выбор. */

/* Раздать остановку Tab: текущей плитке (последней, где был фокус), а
   если её больше нет — соседке на том же месте. Возвращает эту плитку. */
function fleetRove(serial) {
    const tiles = shownTiles();
    if (!tiles.length) return null;
    let el = FLEET.tiles.get(serial || FLEET.focus);
    if (!el || !el.isConnected) el = tiles[Math.min(FLEET.focusIndex || 0, tiles.length - 1)];
    FLEET.focus = el.dataset.serial;
    FLEET.focusIndex = tiles.indexOf(el);
    tiles.forEach(tile => {
        const v = tile === el ? 0 : -1;
        if (tile.tabIndex !== v) tile.tabIndex = v;
    });
    return el;
}

/* Сколько плиток в ряду — у самой сетки: auto-fill меняет число колонок
   с шириной окна и размером плиток L/M/S. */
function fleetCols(box) {
    return Math.max(1, getComputedStyle(box).gridTemplateColumns.split(' ').filter(Boolean).length);
}

/* Куда шагнуть со стрелкой. Вниз с предпоследнего ряда, где под плиткой
   пусто, — на последнюю плитку: иначе до неё стрелками не дойти. */
function fleetStep(key, i, count, cols) {
    switch (key) {
        case 'ArrowRight': return Math.min(count - 1, i + 1);
        case 'ArrowLeft': return Math.max(0, i - 1);
        case 'ArrowDown':
            if (i + cols < count) return i + cols;
            return Math.floor(i / cols) < Math.floor((count - 1) / cols) ? count - 1 : i;
        case 'ArrowUp': return i - cols >= 0 ? i - cols : i;
        case 'Home': return 0;
        case 'End': return count - 1;
        default: return null;
    }
}

(function fleetKeys() {
    const box = $('fleet');
    if (!box) return;

    box.addEventListener('focusin', ev => {
        const tile = ev.target.closest('.tile[data-serial]');
        if (tile) fleetRove(tile.dataset.serial);
    });

    box.addEventListener('keydown', ev => {
        const tile = ev.target.closest('.tile[data-serial]');
        if (!tile || ev.target !== tile || ev.altKey || ev.metaKey || ev.ctrlKey) return;
        const serial = tile.dataset.serial;
        if (ev.key === 'Enter') {
            ev.preventDefault();
            return openDevice(serial);
        }
        if (ev.key === ' ') {   // пробел — выбрать, как у флажка
            ev.preventDefault();
            toggleSel(serial, !S.selected.has(serial));
            FLEET.anchor = serial;
            return renderFleet();
        }
        // По коду клавиши, а не по букве: в русской раскладке «i» — это «ш».
        if (ev.code === 'KeyI' && !ev.shiftKey) {
            ev.preventDefault();
            return deviceInfo(serial);
        }
        if (ev.key === 'F2') {
            ev.preventDefault();
            return tileEdit(serial);
        }
        const tiles = shownTiles();
        const to = fleetStep(ev.key, tiles.indexOf(tile), tiles.length, fleetCols(box));
        if (to == null) return;
        ev.preventDefault();
        tiles[to].focus({preventScroll: true});
        tiles[to].scrollIntoView({block: 'nearest'});
    });
})();

/* Esc на ферме снимает выбор — с плитки и с любого места раздела, кроме
   полей ввода (там Esc очищает поиск). Окно ловит Esc раньше (core.js). */
document.addEventListener('keydown', ev => {
    if (ev.key !== 'Escape' || S.view !== 'fleet' || !S.selected.size) return;
    if ($('modal').classList.contains('on')) return;
    if (['INPUT', 'TEXTAREA', 'SELECT'].includes(ev.target.tagName)) return;
    ev.preventDefault();
    S.selected.clear();
    S.devSig = '';
    renderFleet();
});

/* ------------------------------------------------------------- навигация */

function openDevice(serial) {
    setActive(serial);
    if (window.REC) REC.builder = false;   // с фермы — пульт, конструктор по «Записать сценарий»
    showView('device');
}

/* Перед передачей файлов показываем состав и явно подтверждаем установку APK. Брошен
   на выбранную плитку — уходит на все выбранные; на невыбранную — только ей. */
(function fleetDrop() {
    const area = $('fleetScroll');
    if (!area) return;
    const files = ev => ev.dataTransfer && [...ev.dataTransfer.types].includes('Files');
    let over = null;
    const mark = el => {
        if (over === el) return;
        if (over) over.classList.remove('drop');
        over = el;
        if (over) over.classList.add('drop');
    };
    area.addEventListener('dragover', ev => {
        const tile = ev.target.closest('.tile[data-serial]');
        if (!files(ev) || !tile) return mark(null);
        ev.preventDefault();
        mark(tile);
    });
    area.addEventListener('dragleave', ev => {
        if (!area.contains(ev.relatedTarget)) mark(null);
    });
    area.addEventListener('drop', ev => {
        const tile = ev.target.closest('.tile[data-serial]');
        mark(null);
        if (!files(ev) || !tile) return;
        ev.preventDefault();
        uploadFiles(S.selected.has(tile.dataset.serial) ? bulkTargets() : [tile.dataset.serial],
            [...ev.dataTransfer.files]);
    });
})();


/* Клик по тегу на плитке — показать на ферме только телефоны с этим тегом. */
function fleetShowTag(tag) {
    setTagFilter(tag);
    const sel = $('tagFilter');
    if (sel) sel.value = tag;
}
