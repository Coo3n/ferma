'use strict';

/* Трансляция экрана, жесты по картинке и ручной ввод. */

const LONG_TAP_MS = 600;
const LONG_TAP_DURATION = 0.8;
const SWIPE_MIN_DURATION = 0.1;
const SWIPE_MAX_DURATION = 0.8;
const RECORD_SWIPE_MAX_DURATION = 5;  // как у жестов из видео (captureGesture)

/* ------------------------------------------------------------------ просмотр

   Экран на сайте — витрина. Жесты и клавиши уходят на телефон только при
   включённой записи: конструктор иначе нечем наполнять. В остальное время
   ручная работа живёт в отдельном окне scrcpy — MJPEG отстаёт на десятые доли
   секунды, и случайный тап «мимо» дороже удобства. */

/* Экран оживает и когда задача на этом устройстве стоит и ждёт человека
   (HELD): именно затем она и держит телефон — поправить экран руками и
   ответить «повторить». Тап при этом не записывается: запись выключена. */
function heldHere() {
    return (S.jobs || []).some(job => job.serial === S.active && job.status === 'held')
        || !!(window.REC && REC.run && REC.run.job && REC.run.job.status === 'held'
            && REC.run.job.serial === S.active);
}

function canInteract() {
    return !!(window.REC && (REC.on || REC.blockPick != null)) || heldHere() || !!S.liveControl
        || pultLive();
}

/* Пульт: телефон открыли, чтобы управлять, — экран живой сразу. Но не когда
   на нём идёт запуск: случайный клик «посмотреть» сбил бы сценарий. */
function pultLive() {
    if (!(window.pultOn && pultOn())) return false;
    const device = S.devices.find(d => d.serial === S.active);
    return !!device?.online && !device.busy_job;
}

/* «Управлять»: трогать устройство, не записывая шаги, вместо перехода в
   scrcpy для мелочи вроде закрыть системный диалог или отскроллить один
   раз. Тот же неточный поток, что и у записи, — не обещаем большего.
   Выключается сама при старте записи и при уходе с устройства: индикатор
   «управляю», оставшийся висеть на чужом экране, был бы ровно той путаницей,
   которую эта кнопка должна снять. */
function toggleLiveControl() {
    S.liveControl = !S.liveControl;
    syncInteractive();
}

function liveControlOff() {
    if (!S.liveControl) return;
    S.liveControl = false;
    syncInteractive();
}

/* Задача, которая держит именно активное устройство — если такая есть. */
function heldJobHere() {
    return (S.jobs || []).find(job => job.serial === S.active && job.status === 'held');
}

/* «Открыть устройство» из решения по HELD-задаче (jobs.js: decisionBar)
   роняет человека в конструктор, где не видно ни причины, ни «повторить
   шаг» — решать всё равно приходится, вернувшись на «Задачи». Тот же
   decisionBar, показанный прямо тут, делает то же самое, что и обещает
   README: «открыл → поправил руками → повторить шаг», без прыжка обратно. */
function syncDeviceHeldBar() {
    const box = $('deviceHeldBar');
    if (!box || !window.decisionBar) return;
    const job = heldJobHere();
    /* Уже показываем, как быть на этом экране, — второй раз ту же кнопку не
       предлагаем: после «Сохранить» запуск продолжится сам. */
    const учим = job && window.REC && ((REC.teach && REC.teach.resume === job.id)
        || (window.SITUATION?.session && SITUATION.session.job_id === job.id));
    /* Зовётся с каждым опросом задач: innerHTML заново грузил миниатюру
       снимка в полосе, и она мигала пустой рамкой раз в 2 с. */
    setHTML(box, job && !учим ? decisionBar(job, {onDevice: true}) : '');
}

function syncInteractive() {
    const live = canInteract();
    const reason = window.pultOn?.()
        ? (activeOffline() ? t('pult.ne_v_seti') : S.devices.some(d => d.serial === S.active && d.busy_job)
            ? t('pult.idet_zapusk') : t('pult.choose_phone'))
        : 'Включите «Управлять телефоном» над экраном';
    document.querySelectorAll('[data-live]').forEach(el =>
        disableWithReason(el, !live, reason));
    const stage = document.querySelector('.stage');
    if (stage) stage.classList.toggle('ro', !live);
    /* Пока идёт запись или задача HELD, экран и так управляется —
       переключатель прячем, иначе он противоречил бы происходящему. */
    const toggle = $('btnLiveControl');
    if (toggle) {
        const recording = !!(window.REC && REC.on);
        const held = heldHere();
        toggle.hidden = !S.active || recording || held || pultLive();
        toggle.classList.toggle('on', !!S.liveControl);
        toggle.setAttribute('aria-checked', String(!!S.liveControl));
    }
    syncTextControls(live);
    syncDeviceHeldBar();
}

/* Клик по витрине не уходит на устройство, а предлагает scrcpy — иначе
   молчаливое бездействие читается как «сайт завис». */
function offerScrcpy() {
    if ($('modal').classList.contains('on')) return;
    const device = S.devices.find(d => d.serial === S.active);
    const busy = !!(device && device.busy_job);
    $('mTitle').textContent = busy ? t('screen.view_busy_title') : t('screen.view_only_title');
    $('mBody').innerHTML = `<div class="viewonly">
        <svg class="viewonly-art" viewBox="0 0 96 96" aria-hidden="true">
            <rect x="30" y="8" width="36" height="72" rx="7" class="vo-body"/>
            <rect x="35" y="16" width="26" height="50" rx="2" class="vo-screen"/>
            <circle cx="48" cy="73" r="2.2" class="vo-dot"/>
            <path d="M64 70c6-9 18-9 24 0c-6 9-18 9-24 0z" class="vo-eye"/>
            <circle cx="76" cy="70" r="3.4" class="vo-pupil"/>
        </svg>
        <p class="viewonly-text">${esc(busy ? t('screen.view_busy_text') : t('screen.view_only_text'))}</p>
    </div>`;
    $('mActs').innerHTML = '<span class="sp"></span>'
        + `<button class="sm" onclick="closeModal();openScrcpy()">
            <svg class="ic"><use href="#i-external"/></svg>${esc(t('screen.in_window'))}</button>`
        + (busy ? '' : `<button class="primary" onclick="closeModal();if(!S.liveControl)toggleLiveControl()">
            ${esc(t('screen.enable_control'))}</button>`);
    openModal();
}

function streamUrl() {
    const kind = S.streaming ? 'stream' : 'frame';
    /* live — кадры чаще: на экране работают руками (пульт, запись, ожидание) */
    const live = S.streaming && canInteract() ? '&live=1' : '';
    return `/api/devices/${encodeURIComponent(S.active)}/${kind}?t=${Date.now()}${live}`;
}

/* Узел <img> пересоздаётся, а не переиспользуется: смена src не рвёт
   MJPEG-соединение и исчерпывает лимит сокетов. См. docs/GOTCHAS.md. */
const EMPTY_NONE = ['Телефон не выбран',
    'Откройте телефон на ферме.'];
const EMPTY_OFFLINE = ['Телефон не в сети',
    'Проверьте кабель или Wi-Fi — экран появится сам.'];

/* Офлайн-устройство сервер отвергает 409, и <img> молча оставался пустым —
   читалось как «трансляция сломалась». Неизвестное устройство (заход по
   ссылке до первого опроса) не считаем офлайном: пусть попробует. */
function activeOffline() {
    const device = (S.devices || []).find(d => d.serial === S.active);
    return !!device && !device.online;
}

// A stream belongs to one tab and one device. Only the image transport can retry.
let mirrorSession = null;
const mirrorDelays = [900, 2200, 5000];

function mirrorReset() {
    window.cancelScreenGesture?.();
    window.dispatchEvent(new Event('farm-stream-reset'));
}

function mirrorVisible() {
    return S.view === 'device' && !document.hidden;
}

function mirrorCheck() {
    const m = mirrorSession;
    if (!m || !m.current() || !m.live || !mirrorVisible() || activeOffline()) return;
    if (m.resume) return m.resume();
    if (m.failed) return;
    if (!m.ready) return m.firstFrame();
    if (Date.now() - m.born < 3500) return;
    const d = S.devices.find(d=>d.serial===m.serial);
    if (!d || !Object.hasOwn(d,'mirror')) return; // Compatible with older servers.
    const stream = d.mirror;
    if (stream && stream.viewer !== m.viewer) return m.fail(true);
    if (!stream || stream.state === 'ended' || stream.state === 'stalled') m.fail(false);
}

function startStream(retry = null) {
    const prev = mirrorSession;
    if (prev) prev.dispose();
    mirrorSession = null;
    mirrorReset();
    const empty = $('scrEmpty'), load = $('scrLoad');
    $('scrEmptyFleet').hidden = !!S.active;
    const img = document.createElement('img');
    img.id = 'screen';
    img.alt = '';
    img.dataset.mirrorSerial = S.active || '';
    $('screen').replaceWith(img);
    S.streamOffline = activeOffline();
    if (!S.active || S.streamOffline) {
        const [title, text] = S.active ? EMPTY_OFFLINE : EMPTY_NONE;
        setText($('scrEmptyTitle'), title);
        setText($('scrEmptyText'), text);
        img.style.display = 'none';
        empty.style.display = 'flex';
        load.hidden = true;
        syncInteractive();
        return;
    }

    const serial = S.active, live = S.streaming;
    const resume = retry && retry === prev && retry.serial === serial && live;
    const viewer = resume ? prev.viewer : Array.from(crypto.getRandomValues(new Uint32Array(3)), n=>n.toString(36)).join('');
    const attempts = resume ? prev.attempts : [];
    const current = () => mirrorSession === m && $('screen') === img && S.active === serial && S.streaming === live;
    let timer, watch;
    function dispose() {
        clearTimeout(timer);
        clearInterval(watch);
        img.onload = img.onerror = null;
        img.removeAttribute('src');
    }
    const m = mirrorSession = {serial, live, viewer, attempts, born:Date.now(), current, firstFrame, fail, dispose};
    const caption = load.querySelector('[data-t="screen.loading"]');
    setText(caption, resume ? t('mirror.reconnecting',{n:attempts.length}) : t('screen.loading'));
    empty.style.display = 'none';
    img.style.display = 'block';
    // Keep the decoder eligible to paint. Block gestures, not rendering, until frame one.
    img.loading = 'eager';
    img.fetchPriority = 'high';
    img.style.pointerEvents = 'none';
    img.style.boxShadow = 'none';
    load.hidden = false;
    load.classList.remove('slow');

    function loaded() {
        if (!current() || m.failed || m.ready || !img.naturalWidth || !img.naturalHeight) return;
        clearInterval(watch);
        m.ready = true;
        img.alt = t('device.ekran_telefona');
        img.style.pointerEvents = '';
        img.style.boxShadow = '';
        load.hidden = true;
    }
    function fail(other) {
        if (!current() || m.failed) return;
        m.failed = true;
        img.classList.add('dead');
        img.style.display = 'none';
        mirrorReset();
        dispose();
        const now = Date.now();
        // A slow / background tab can spend over a minute waiting for its first
        // frame. Only a stream that actually displayed a frame renews the budget.
        if (m.ready) while (attempts.length && now - attempts[0] > 60000) attempts.shift();
        if (live && !other && !activeOffline() && attempts.length < mirrorDelays.length) {
            load.hidden = false;
            load.classList.remove('slow');
            setText(caption, t('mirror.reconnecting',{n:attempts.length+1}));
            timer = setTimeout(function retryLater() {
                if (!current()) return;
                if (!mirrorVisible()) { m.resume = retryLater; return; }
                m.resume = null;
                attempts.push(Date.now());
                startStream(m);
            }, mirrorDelays[attempts.length]);
            return;
        }
        load.hidden = true;
        setText($('scrEmptyTitle'), other ? t('mirror.moved') : t('mirror.failed'));
        const hint = $('scrEmptyText');
        setText(hint, other ? t('mirror.moved_hint') : live ? t('mirror.failed_hint') : t('mirror.still_hint'));
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'sm mirror-retry';
        button.textContent = t('screen.retry');
        button.onclick = () => { if (current()) startStream(); };
        hint.append(document.createElement('br'),button);
        empty.style.display = 'flex';
    }
    img.onload = loaded;
    img.onerror = () => fail(false);
    // Multipart images may never fire load or settle decode(). Never await it.
    function firstFrame() {
        if (!current()) return dispose();
        if (m.failed || m.ready) return;
        if (img.naturalWidth && img.naturalHeight) return loaded();
        const age = Date.now() - m.born;
        if (age > 15000) return fail(false);
        if (age > 8000) load.classList.add('slow');
        if (!live || !mirrorVisible()) return;
        if (age > 1200 && !m.decodeRequested && img.decode) {
            m.decodeRequested = true;
            img.decode().then(loaded, () => {});
        }
        // Only shorten the first wait if our own viewer is already live.
        // An older device poll may still describe a previous connection.
        if (age > 5500 && !attempts.length) {
            const stream = S.devices.find(d => d.serial === serial)?.mirror;
            if (stream?.viewer === viewer && stream.state === 'live') fail(false);
        }
    }
    watch = setInterval(firstFrame, 180);
    img.src = streamUrl() + (live ? '&viewer='+viewer+(resume?'&retry=1':'') : '');
    syncInteractive();
}


/* Меняем иконку и подпись по отдельности: textContent на всей кнопке снёс бы
   вложенный <svg> вместе с иконкой. */
function syncStreamBtn() {
    const button = $('btnStream');
    button.querySelector('use').setAttribute('href', S.streaming ? '#i-pause' : '#i-play');
    setText(button.querySelector('span'), S.streaming ? 'стоп-кадр' : 'смотреть');
    button.title = S.streaming
        ? 'Заморозить кадр'
        : 'Возобновить трансляцию';
}

function toggleStream() {
    S.streaming = !S.streaming;
    syncStreamBtn();
    startStream();
}

async function openScrcpy() {
    if (!S.active) return;
    try {
        toast((await post(`/api/devices/${S.active}/scrcpy`)).message, 'ok');
    } catch (e) {
        toast(e.message, 'bad');
    }
}

async function act(payload) {
    if (!S.active) {
        toast('телефон не выбран', 'bad');
        return;
    }
    const serial = S.active;
    const recording = window.REC && REC.on ? {steps: REC.steps, edit: REC.edit, capture:REC.capture} : null;
    const capture = recording?.capture;
    if (capture?.stopping) return;
    /* Выбор цели блока на зеркале не отправляет жест даже без записи. */
    if (window.REC && REC.blockPick != null && window.recBlockPickTap && await recBlockPickTap(payload)) return;
    if (capture) capture.pending++;
    try {
        const teaching = window.situationActionRoute ? situationActionRoute(serial, payload) : null;
        // В сценарий попадает только подтверждённый свайп. Флаг нужен HTTP,
        // в шаге оставляем исходный жест без транспортных параметров.
        const direct = recording && ['swipe','long_tap'].includes(payload.type) ? {...payload, wait_for_completion: true} : payload;
        const result = await (teaching || syncRoute(payload) || actSend(serial, direct, recording));
        /* Единственная точка перехвата: через act() идут не только жесты,
           но и launch/stop/url со вкладки «Устройство». */
        if (recording && result?.ok !== false && window.REC && REC.on && REC.capture === capture && S.active === serial
            && REC.steps === recording.steps && REC.edit === recording.edit) {
            if (!result?.situation_recorded) recNote(payload);
            if (teaching && window.situationRemember) { situationRemember(); situationPanel(); }
        }
        return result;
    } catch (e) {
        toast(e.message, 'bad');
        throw e;
    } finally {
        if (capture && --capture.pending === 0 && capture.stopping && REC.capture === capture) recPause();
    }
}

/* Жесты одного телефона уходят по очереди: два параллельных запроса к
   серверу могли прийти не в том порядке (тап обгонял свайп). Сервер на долгие
   жесты отвечает сразу, так что очередь не копит задержку. Сбой одного
   жеста цепочку не рвёт. */
let actChain = Promise.resolve();
const ACT_DEBUG = /[?&]debug\b/.test(location.search);

function actSend(serial, payload, recording = null) {
    const contact = ['tap','long_tap','swipe'].includes(payload.type) && serial === S.active ? $('screen') : null;
    const assertCurrent = () => {
        if (recording && (!REC.on || REC.capture !== recording.capture || REC.steps !== recording.steps
                || REC.edit !== recording.edit || S.active !== serial)) throw new Error(t('mirror.cancelled'));
        if (contact && (contact !== $('screen') || contact.classList.contains('dead') || S.active !== serial ||
            S.view !== 'device' || document.hidden || !canInteract() || activeOffline())) {
            throw new Error(t('mirror.cancelled'));
        }
    };
    const run = async () => {
        assertCurrent();
        if (recording?.capture && payload.type === 'tap' && recNeedsFrame(payload)) {
            await recRefreshBeforeTap();
            assertCurrent();
        }
        const t0 = performance.now();
        return fetch(`/api/devices/${serial}/action`, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload),
            keepalive: true,
        }).then(async response => {
            const body = await response.json().catch(() => ({}));
            if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'не получилось');
            if (ACT_DEBUG) {
                console.log(`[farm] ${payload.type}: ${Math.round(performance.now() - t0)} мс туда-обратно, `
                    + `сервер ${response.headers.get('Server-Timing') || '?'}`);
            }
            return body;
        }, () => {
            throw new Error('нет связи с фермой — программа фермы запущена?');
        });
    };
    const next = actChain.then(run, run);
    actChain = next.catch(() => {});
    return next;
}

function sendKey(name) {
    return act({type: 'key', name});
}

/* Нажали «Разбудить» — плашку прячем сразу, не дожидаясь опроса: телефон
   просыпается за полсекунды, а сведения об экране приходят с задержкой, и
   плашка висела поверх уже проснувшегося экрана. Не проснулся — опрос
   вернёт её через несколько секунд. */
const SLEEP_HUSH_MS = 6000;

function doUnlock() {
    S.sleepHushUntil = Date.now() + SLEEP_HUSH_MS;
    syncScreenSleep();
    return act({type: 'unlock'});
}

/* Текстовые действия зависят и от содержимого, и от доступности телефона.
   Вызывается после общего data-live sync и программной очистки поля. */
let textSendPending = false;
function syncTextControls(live = canInteract()) {
    const field = $('textInput');
    if (!field) return;
    const empty = !field.value;
    const send = $('btnTextSend'), replace = $('btnTextReplace');
    const device = (S.devices || []).find(item => item.serial === S.active);
    const online = !!device?.online;
    const reason = textSendPending ? 'Ожидаем ответ фермы'
        : !online ? 'Подключите телефон для ввода текста'
        : !live ? 'Включите «Управлять телефоном» над экраном' : 'Введите текст в поле выше';
    const method = $('textMethod'), hint = $('textRouteHint');
    if (method) {
        method.disabled = textSendPending || !online || !live;
        if (hint) {
            const message = method.value === 'clipboard'
                ? 'Текст заменит буфер телефона. Android может показать уведомление о вставке.'
                : method.value === 'keyboard' ? 'Через клавиатуру фермы, без буфера.' : '';
            if (hint.textContent !== message) hint.textContent = message;
            hint.hidden = !message;
        }
    }
    const paste = $('btnDraftPaste');
    if (paste) disableWithReason(paste, textSendPending || !online || !live, reason);
    const enter = $('btnDeviceEnter');
    if (enter) disableWithReason(enter, textSendPending || !online || !live || !empty,
        !empty && !textSendPending ? 'Сначала введите или замените текст на телефоне' : reason);
    disableWithReason(send, textSendPending || !online || !live || empty, reason);
    disableWithReason(replace, textSendPending || !online || !live || empty, reason);
    if (replace) {
        if (empty && document.activeElement === replace) field.focus();
        replace.hidden = empty;
    }
}

async function sendText(clear) {
    const field = $('textInput');
    const serial = S.active;
    if (!field?.value || textSendPending || !canInteract()
        || !(S.devices || []).some(device => device.serial === serial && device.online)) return;
    const value = field.value;
    textSendPending = true;
    syncTextControls();
    try {
        const payload = {type: 'text', value, clear: !!clear};
        const method = $('textMethod')?.value;
        if (method && method !== 'auto') payload.method = method;
        const result = await act(payload);
        // Ответ относится к исходному полю и телефону, не к новому черновику.
        if (result?.ok === true && S.active === serial && $('textInput') === field && field.value === value) {
            field.value = '';
            // Разовая системная вставка не меняет режим следующего ввода.
            if (method === 'clipboard' && $('textMethod')?.value === method) $('textMethod').value = 'auto';
        }
    } catch (_) {
        // act уже показал ошибку. Текст остаётся; автоматического повтора нет.
    } finally {
        textSendPending = false;
        syncTextControls();
    }
}

/* Пока мышь зажата, MJPEG не показывает жест — кадр придёт раз в
   FARM_STREAM_FPS, а не за движением курсора. Экран в эти секунды выглядел
   мёртвым: палец двигается, а видно только неподвижную картинку. Этот
   штрих — чисто локальная отрисовка, ни одного запроса к устройству, только
   чтобы палец на экране не казался бездействующим до самого отпускания. */
function gestureTrailStart(stage, from) {
    const el = document.createElement('div');
    el.className = 'gesture-trail';
    el.innerHTML = '<i class="gesture-dot gesture-from"></i>'
        + '<i class="gesture-line"></i><i class="gesture-dot gesture-to"></i>';
    stage.appendChild(el);
    gestureTrailMove(el, from, from);
    return el;
}

function gestureTrailMove(el, from, to, bends = []) {
    if (!el) return;
    const lines = el._segments ||= [el.querySelector('.gesture-line')];
    let a = from;
    for (let i=0; i<=bends.length; i++) {
        const b = bends[i] || to;
        if (!lines[i]) {
            const segment = document.createElement('i');
            segment.className = 'gesture-line';
            el.appendChild(segment);
            lines.push(segment);
        }
        const dx = b.x - a.x, dy = b.y - a.y;
        const angle = Math.atan2(dy, dx) * 180 / Math.PI;
        lines[i].style.cssText = `left:${a.x}px;top:${a.y}px;width:${Math.hypot(dx,dy)}px;`
            + `transform:rotate(${angle}deg)`;
        a = b;
    }
    for (let i=bends.length+1; i<lines.length; i++) lines[i].style.display = 'none';
    const start = el.querySelector('.gesture-from');
    start.style.left = from.x + 'px';
    start.style.top = from.y + 'px';
    const end = el.querySelector('.gesture-to');
    end.style.left = to.x + 'px';
    end.style.top = to.y + 'px';
}

function gestureTrailEnd(el) {
    if (!el) return;
    el.classList.add('fade');
    setTimeout(() => el.remove(), 200);
}

/* Тап виден сразу, не дожидаясь кадра с телефона: без отклика экран
   казался зависшим на те десятые секунды, пока едет ответ. */
function tapRipple(stage, at) {
    const image = $('screen');
    if (!at || !image || !stage.contains(image) || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    const frame = image.getBoundingClientRect(), parent = stage.getBoundingClientRect();
    const x = frame.left - parent.left, y = frame.top - parent.top;
    const clip = document.createElement('span');
    clip.className = 'tap-clip';
    clip.setAttribute('aria-hidden','true');
    Object.assign(clip.style, {
        left:(x - stage.clientLeft + stage.scrollLeft)+'px', top:(y - stage.clientTop + stage.scrollTop)+'px',
        width:frame.width+'px', height:frame.height+'px', borderRadius:getComputedStyle(image).borderRadius
    });
    const el = document.createElement('i');
    el.className = 'tap-ripple';
    el.style.left = (at.x-x)+'px';
    el.style.top = (at.y-y)+'px';
    clip.appendChild(el);
    stage.appendChild(clip);
    el.addEventListener('animationend',()=>clip.remove(),{once:true});
    setTimeout(() => clip.remove(), 450);
}

/* Слушаем .stage, а не сам <img>: startStream() пересоздаёт узел #screen. */
(function initGestures() {
    const stage = document.querySelector('.stage');
    let down = null, timer = null, longFired = false, trail = null, downPx = null, downPx0 = null;
    let samples = [];
    // Вариант Дугласа — Пекера с лимитом точек. Сначала сохраняем самые
    // заметные изгибы. Расстояния считаем в пикселях, а не в долях сторон.
    function bends(points, w, h, limit, tolerance) {
        const keep = [0, points.length - 1];
        while (keep.length < limit + 2) {
            let best = tolerance ** 2, at = -1, segment;
            for (let k = 1; k < keep.length; k++) {
                const lo = keep[k - 1], hi = keep[k];
                const [x,y] = points[lo];
                const dx = (points[hi][0] - x) * w, dy = (points[hi][1] - y) * h;
                const len2 = dx*dx + dy*dy;
                for (let i = lo + 1; i < hi; i++) {
                    const px = (points[i][0] - x) * w, py = (points[i][1] - y) * h;
                    const t = len2 ? Math.min(1, Math.max(0, (px*dx + py*dy) / len2)) : 0;
                    const error = (px - t*dx) ** 2 + (py - t*dy) ** 2;
                    if (error > best) { best = error; at = i; segment = k; }
                }
            }
            if (at < 0) break;
            keep.splice(segment, 0, at);
        }
        return keep.slice(1,-1).map(i => points[i]);
    }
    // Вход включает начало и конец, результат — только внутренние точки.
    window.simplifySwipePath = (points, width, height) => {
        if (!Array.isArray(points) || !(width > 0 && height > 0)) return [];
        const valid = points.filter(p => Array.isArray(p) && p.length === 2 &&
            p.every(v => Number.isFinite(v) && v >= 0 && v <= 1));
        if (valid.length < 3) return [];
        return bends(valid, width, height, 16, Math.max(2, Math.min(width,height) * .006));
    };
    const pointers = new Set();
    let pointerId = null, screen = null, serial = null, bounds, moved, threshold;
    const stableGeometry = () => {
        const r = screen.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && ['left','top','width','height'].every(k=>Math.abs(bounds[k]-r[k])<1)
            && !screen.classList?.contains('dead') && screen.naturalWidth !== 0;
    };
    const cancel = () => {
        clearTimeout(timer);
        samples = [];
        trail?.remove();
        trail = down = downPx = downPx0 = null;
        const id = pointerId;
        pointerId = null;
        if (id !== null && stage.hasPointerCapture(id)) stage.releasePointerCapture(id);
    };
    window.cancelScreenGesture = cancel;
    const current = () => down && S.view === 'device' && S.active === serial && $('screen') === screen
        && stableGeometry() && canInteract() && !activeOffline() && !document.hidden
        && !$('modal').classList.contains('on');
    const send = payload => { Promise.resolve(act(payload)).catch(() => {}); };

    const normalize = ev => {
        const rect = bounds;
        return {
            x: Math.min(1, Math.max(0, (ev.clientX - rect.left) / rect.width)),
            y: Math.min(1, Math.max(0, (ev.clientY - rect.top) / rect.height)),
        };
    };
    const sample = ev => {
        if (!Number.isFinite(ev.clientX) || !Number.isFinite(ev.clientY)) return;
        const {x,y} = normalize(ev);
        const last = samples[samples.length - 1];
        if (last && last[0] === x && last[1] === y) return;
        samples.push([x,y]);
        if (samples.length >= 1024) {
            samples = [samples[0], ...bends(samples, bounds.width, bounds.height, 64, .75), [x,y]];
        }
    };
    const preview = path => {
        const point = ([x,y]) => ({x:downPx.x+(x-down.x)*bounds.width, y:downPx.y+(y-down.y)*bounds.height});
        gestureTrailMove(trail, downPx, point(samples[samples.length-1]), path.map(point));
    };
    /* Тот же клик, но в пикселях самой .stage — трек ведём по ней, а не
       по нормализованным долям экрана, иначе линия рисовалась бы криво на
       любом масштабе картинки. */
    const stagePoint = ev => {
        const rect = stage.getBoundingClientRect();
        return {x: ev.clientX - rect.left, y: ev.clientY - rect.top};
    };

    window.addEventListener('pointerdown', ev => {
        pointers.add(ev.pointerId);
        if (pointers.size > 1) cancel();
    }, true);
    stage.addEventListener('pointerdown', ev => {
        if (pointers.size > 1 || !ev.isPrimary || ev.button !== 0) return;
        if (ev.target.id !== 'screen' || !S.active) return;
        ev.preventDefault();
        if (!canInteract()) {
            offerScrcpy();
            return;
        }
        cancel();
        pointerId = ev.pointerId;
        screen = $('screen');
        serial = S.active;
        bounds = screen.getBoundingClientRect();
        if (!stableGeometry() || !Number.isFinite(ev.clientX) || !Number.isFinite(ev.clientY)) return cancel();
        // Compare both axes in CSS pixels. A portrait display should not turn
        // a short vertical scroll into a click just because it is tall.
        threshold = Math.min(ev.pointerType === 'touch' ? 9 : 5, Math.max(3, Math.min(bounds.width,bounds.height)*.05));
        moved = false;
        stage.setPointerCapture(pointerId);
        down = {...normalize(ev), t: Date.now()};
        sample(ev);
        longFired = false;
        downPx = stagePoint(ev);
        downPx0 = downPx;
        trail = gestureTrailStart(stage, downPx);
        timer = setTimeout(() => {
            if (!current()) return cancel();
            longFired = true;
            send({type: 'long_tap', x: down.x, y: down.y, duration: LONG_TAP_DURATION});
        }, LONG_TAP_MS);
    });

    window.addEventListener('pointermove', ev => {
        if (ev.pointerId !== pointerId) return;
        if (!current()) return cancel();
        if (!down || !trail || longFired) return;
        /* Палец поехал — это прокрутка, а не долгое нажатие: без этого
           медленный скролл дольше 600 мс срабатывал как long_tap. */
        const crossed = p => Math.hypot(p.clientX-bounds.left-down.x*bounds.width,
            p.clientY-bounds.top-down.y*bounds.height) > threshold;
        const coalesced = ev.getCoalescedEvents?.() || [];
        for (const p of coalesced) sample(p);
        sample(ev);
        preview(window.simplifySwipePath(samples, bounds.width, bounds.height));
        if (!moved && (crossed(ev) || coalesced.some(crossed))) {
            moved = true;
            clearTimeout(timer);
        }
    });

    window.addEventListener('pointerup', ev => {
        pointers.delete(ev.pointerId);
        if (ev.pointerId !== pointerId) return;
        if (!current()) return cancel();
        if (!down) return;
        clearTimeout(timer);
        if (!Number.isFinite(ev.clientX) || !Number.isFinite(ev.clientY)) return cancel();
        const up = normalize(ev);
        sample(ev);
        const path = window.simplifySwipePath(samples, bounds.width, bounds.height);
        preview(path);
        gestureTrailEnd(trail);
        trail = null;
        downPx = null;
        const distance = Math.hypot((up.x - down.x)*bounds.width, (up.y - down.y)*bounds.height);
        const elapsed = (Date.now() - down.t) / 1000;

        if (!longFired) {
            // Dragging out and back along the same line cancels a tap. A
            // drawn loop must also depart from that line by a visible amount.
            let loop = false;
            if (moved && distance <= threshold && path.length >= 2) {
                const offsets = path.map(([x,y])=>[(x-down.x)*bounds.width,(y-down.y)*bounds.height]);
                const [dx,dy] = offsets.reduce((a,b)=>Math.hypot(...a)>Math.hypot(...b)?a:b);
                const radius = Math.hypot(dx,dy);
                loop = radius > 2*threshold && offsets.some(([x,y])=>Math.abs(x*dy-y*dx)>threshold*radius);
            }
            if (distance > threshold || loop) {
                send({
                    type: 'swipe', x1: down.x, y1: down.y, x2: up.x, y2: up.y,
                    ...(path.length ? {path} : {}),
                    duration: Math.min(window.REC?.on ? RECORD_SWIPE_MAX_DURATION : SWIPE_MAX_DURATION,
                        Math.max(SWIPE_MIN_DURATION, elapsed))
                });
            } else if (!moved) {
                tapRipple(stage, downPx0);
                send({type: 'tap', x: down.x, y: down.y});
            }
        }
        cancel();
    });
    window.addEventListener('pointercancel', ev => {
        pointers.delete(ev.pointerId);
        if (ev.pointerId === pointerId) cancel();
    });
    stage.addEventListener('lostpointercapture', ev => { if (ev.pointerId === pointerId) cancel(); });
    window.addEventListener('blur', () => { pointers.clear(); cancel(); });
    window.addEventListener('hashchange', cancel);
    document.addEventListener('visibilitychange', () => { if (document.hidden) { pointers.clear(); cancel(); } });
})();

/* ------------------------------------------------------------ живая клавиатура */

const LIVE_KEYS = {queue: [], timer: null, busy: false, sink: null, state: null};
const LIVE_KEYS_DELAY_MS = 60;

function liveKeysOn() {
    const box = $('kbCapture');
    return !!(box && box.checked && S.active && canInteract());
}

function liveKeysPush(op) {
    if (!op) return;
    // Буфер Android используется только по явной команде из панели.
    // Ctrl/Cmd+V и настоящие нажатия не должны менять буфер телефона.
    const action = {...op, serial: S.active};
    if (op.k === 'text' && $('textMethod')?.value === 'keyboard') action.method = 'keyboard';
    liveKeyMerge(LIVE_KEYS.queue, action);
    if (!LIVE_KEYS.timer) LIVE_KEYS.timer = setTimeout(liveKeysFlush, LIVE_KEYS_DELAY_MS);
}

/* Одна пачка за раз и строго по порядку: следующая уходит после ответа. */
async function liveKeysFlush() {
    LIVE_KEYS.timer = null;
    if (LIVE_KEYS.busy || !LIVE_KEYS.queue.length) return;
    LIVE_KEYS.busy = true;
    const queue = LIVE_KEYS.queue;
    LIVE_KEYS.queue = [];
    try {
        const payloads = liveKeyActions(queue);
        for (const [index, payload] of payloads.entries()) {
            /* Запись шагов знает только одиночные нажатия. */
            const times = payload.count && window.REC && REC.on ? payload.count : 1;
            for (let i = 0; i < times; i++) {
                if (queue[index].serial !== S.active || !liveKeysOn()) break;
                await act(times > 1 ? {type: 'key', name: payload.name} : payload);
            }
        }
    } catch (e) {
        LIVE_KEYS.queue = [];   // act() уже сказал об ошибке; хвост не досылаем
    }
    LIVE_KEYS.busy = false;
    if (LIVE_KEYS.queue.length) liveKeysFlush();
}

/* Скрытое поле ловит ввод, который keydown не отдаёт: кириллицу и IME,
   виртуальные клавиатуры планшетов, вставку. Фокус держим на нём, пока
   «Живая клавиатура» включена. */
function liveKeysSink() {
    if (LIVE_KEYS.sink) return LIVE_KEYS.sink;
    const sink = document.createElement('textarea');
    sink.id = 'kbSink';
    sink.className = 'kb-sink';
    sink.setAttribute('aria-label', t('device.zhivaya_klaviatura'));
    sink.autocapitalize = 'off';
    sink.autocomplete = 'off';
    sink.spellcheck = false;
    document.body.appendChild(sink);
    sink.addEventListener('keydown', ev => {
        if (!liveKeysOn()) return;
        const op = liveKeyOp(ev);
        if (op && op !== 'defer' && op.k === 'key') {
            ev.preventDefault();
            liveKeysPush(op);
        }
        /* символы — через input: так работают и IME, и раскладки */
    });
    sink.addEventListener('input', ev => {
        if (ev.isComposing) return;   // дождёмся compositionend
        const op = liveKeysOn() ? liveInputOp(ev.inputType, ev.data || sink.value) : null;
        sink.value = '';
        liveKeysPush(op);
    });
    sink.addEventListener('compositionend', ev => {
        if (liveKeysOn() && ev.data) liveKeysPush({k: 'text', v: ev.data});
        sink.value = '';
    });
    sink.addEventListener('paste', ev => {
        if (!liveKeysOn()) return;
        ev.preventDefault();
        const text = ev.clipboardData && ev.clipboardData.getData('text');
        if (text) liveKeysPush({k: 'text', v: text});
    });
    sink.addEventListener('focus', liveKeysSyncState);
    sink.addEventListener('blur', () => setTimeout(liveKeysSyncState, 0));
    LIVE_KEYS.sink = sink;
    return sink;
}

/* Подпись рядом с галочкой: видно, ловит ли страница ввод прямо сейчас. */
function liveKeysSyncState() {
    const label = $('kbLabel');
    if (!label) return;
    let badge = label.querySelector('.kb-state');
    if (!badge) {
        badge = document.createElement('span');
        badge.className = 'kb-state';
        label.appendChild(badge);
    }
    const on = $('kbCapture').checked;
    const catching = on && liveKeysOn() && document.activeElement === LIVE_KEYS.sink;
    label.dataset.state = !on ? '' : catching ? 'on' : 'idle';
    setText(badge, !on ? '' : catching ? t('device.kb_lovit_vvod') : t('device.kb_nazhmite_na_ekran'));
}

function liveKeysFocus() {
    if (liveKeysOn()) liveKeysSink().focus({preventScroll: true});
    liveKeysSyncState();
}

document.addEventListener('change', ev => {
    if (ev.target.id !== 'kbCapture') return;
    if (ev.target.checked) liveKeysFocus();
    else if (LIVE_KEYS.sink) LIVE_KEYS.sink.blur();
    liveKeysSyncState();
});
/* Клик по экрану возвращает ввод в телефон. */
document.querySelector('.stage').addEventListener('pointerup', () => setTimeout(liveKeysFocus, 0));

/* Запасной путь: фокус не на скрытом поле (клик по кнопке, вкладка). Чекбокс
   и кнопки не мешают — раньше после клика по «Живой клавиатуре» фокус
   оставался на ней, и каждое нажатие отбрасывалось как «ввод в поле». */
const LIVE_TEXT_INPUTS = new Set(['text', 'search', 'password', 'email', 'url', 'tel', 'number']);

function typingInField(el) {
    if (!el || el === LIVE_KEYS.sink) return false;
    if (el.isContentEditable || el.tagName === 'TEXTAREA' || el.tagName === 'SELECT') return true;
    return el.tagName === 'INPUT' && LIVE_TEXT_INPUTS.has((el.type || 'text').toLowerCase());
}

document.addEventListener('keydown', ev => {
    if (!liveKeysOn() || ev.target === LIVE_KEYS.sink) return;
    if ($('modal').classList.contains('on')) return;
    if (typingInField(ev.target)) return;
    const op = liveKeyOp(ev);
    if (!op) return;
    if (op === 'defer') {
        liveKeysFocus();   // следующий символ придёт в скрытое поле
        return;
    }
    ev.preventDefault();   // и Пробел не переключит чекбокс
    liveKeysPush(op);
});

document.addEventListener('paste', ev => {
    if (!liveKeysOn() || ev.target === LIVE_KEYS.sink || typingInField(ev.target)) return;
    const text = ev.clipboardData && ev.clipboardData.getData('text');
    if (!text) return;
    ev.preventDefault();
    liveKeysPush({k: 'text', v: text});
});

/* Экран телефона погашен или заблокирован: поток показывает старый или
   чёрный кадр, и казалось, что телефон «завис». Говорим, что с ним, и
   даём разбудить одной кнопкой. Состояние приходит с опросом телефонов. */
function syncScreenSleep() {
    const box = $('scrSleep');
    if (!box) return;
    const device = (S.devices || []).find(d => d.serial === S.active);
    const screen = device && device.online ? device.screen : null;
    const hushed = Date.now() < (S.sleepHushUntil || 0);
    const mode = !screen || hushed ? '' : !screen.on ? 'off' : screen.locked ? 'locked' : '';
    if (hushed && !S.sleepHushTimer) {
        S.sleepHushTimer = setTimeout(() => {
            S.sleepHushTimer = 0;
            syncScreenSleep();
        }, S.sleepHushUntil - Date.now() + 50);
    }
    if (box.dataset.mode === mode) return;
    box.dataset.mode = mode;
    box.hidden = !mode;
    setText($('scrSleepTitle'), mode === 'off' ? t('device.ekran_vyklyuchen')
        : mode === 'locked' ? t('device.telefon_zablokirovan') : '');
    setText(box.querySelector('button'), mode === 'locked' ? t('device.razblokirovat') : t('device.razbudit'));
    const stage = document.querySelector('.stage');
    if (stage) stage.classList.toggle('asleep', mode === 'off');
}
