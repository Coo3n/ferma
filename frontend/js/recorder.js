'use strict';

/* Конструктор сценариев: запись действий, список шагов, сохранение.

   Дамп UI кэшируется вперёд — читается при старте записи и заново после
   каждого действия. Если под курсором устаревшие данные или слабый
   селектор, перечитываем экран непосредственно перед нажатием.

   Состояние на window, а не const: у обычного (не module) скрипта
   верхнеуровневый const не становится свойством window. */

const REC_REFRESH_MS = 400;
const REC_PAUSE_MIN_S = 1.0;
const REC_DRAFT_KEY = 'farm.recorder.draft';
const REC_DRAFT_SNOOZED = new Set();

/* Тултип объясняет «Якорь»/«Развилку» до клика, но тултип читает не
   каждый — наводить курсор специально, чтобы прочитать подсказку, никто не
   станет. Первое фактическое использование каждой кнопки в этом браузере
   получает развёрнутый тост вместо обычного короткого — дальше, когда
   смысл уже понятен, снова короткий. */
function recFirstHint(key, long, short) {
    const flagKey = 'farm.recorder.hint.' + key;
    if (store.get(flagKey, null)) return short;
    store.set(flagKey, 1);
    return long;
}

/* Запасные слои цели. Селектор ломается от перевёрстки, смены прошивки и
   локали, а на Compose и в WebView его часто нет вовсе — поэтому вместе с
   селектором пишем текст, картинку цели и координаты. На прогоне резолвер
   пробует их по очереди (см. farm/resolve.py). */
const REC_TEXTS_MAX = 3;        // столько же принимает steps.py
const REC_ASSETS_MAX = 60;      // потолок бэкенда на число ассетов
const REC_CROP_MAX_BYTES = 300000;  // потолок бэкенда на размер одного ассета
const REC_CROP_MIN_PX = 8;      // мельче matchTemplate находит что попало

/* Якоря экранов. На разных устройствах сценарий встречает разные экраны —
   A/B-онбординги, неожиданные пейволлы. Без якоря он уезжает не туда и
   тапает в пустоту несколько шагов подряд, а падает далеко от причины.
   Якорь ставится перед первым действием на новом экране и проверяет
   «я там, где думаю» (см. ctx.expect_screen). */
const REC_SCREEN_DIFF = 0.4;    // доля сменившихся узлов, считаем экран новым
const REC_ANCHOR_MAX = 3;       // столько признаков принимает steps.py

/* Развилка: «если на экране то-то — делай то». Потолок ветвей тот же, что в
   steps.py (ARMS_MAX): дальше это не сюжет, а таблица переходов. */
const REC_ARMS_MAX = 5;

/* Типы действий /action → виды шагов. Действия shell тут нет намеренно:
   adb shell из вкладки «Управление» это диагностика, и писать dumpsys в
   сценарий никто не просил. Шаг shell попадает в сценарий только из
   библиотеки готовых скриптов — см. recLibOpen(). */
const REC_KIND = {
    tap: 'tap', long_tap: 'long_tap', swipe: 'swipe', text: 'type',
    key: 'key', unlock: 'unlock',
    launch: 'launch_app', stop: 'stop_app', url: 'open_url',
};

/* Шаги, у которых есть одно строковое значение: его правят и выносят в PARAMS. */
const REC_VALUE_KEY = {
    type: 'value', launch_app: 'package', stop_app: 'package',
    telegram_channel: 'channel', open_url: 'url', shell: 'cmd', sleep: 'seconds', screenshot: 'name', ensure_app: 'package',
};

window.REC = {
    on: false,
    baseWidth: null,    // ширина устройства записи при правке — см. recPayload()
    steps: [],
    situations: [],
    params: {},
    open: null,
    hover: null,
    nextId: 1,
    lib: null,
    packages: null,
    dump: null,
    dumpSeq: 0,         // поколение inspect: поздний ответ не принадлежит новому экрану
    screenWidth: null,  // ширина устройства записи — нужна для масштаба шаблона
    teach: null,        // слепок преграды, когда учим её обходить
    edit: null,         // {key, meta} — правим уже сохранённый сценарий
    editRequest: 0,     // поздний рецепт не открывает прошлую правку
    builder: false,     // конструктор открыт; false — пульт телефона (pult.js)
    lastSig: null,      // отпечаток экрана на момент последнего шага
    screenN: 0,         // счётчик имён экранов для якорей
    branchN: 0,         // счётчик подписей развилок
    stale: false,
    pauses: false,
    lastAt: 0,
    timer: null,
    drag: null,       // id шага, который тащат мышью
    view: 'list',     // 'scheme' | 'list'; схема скрыта — список-фразы читаются проще графа
    schemeTimer: null,
    zoom: 1,          // масштаб холста схемы, см. grZoomSet()
};

const REC = window.REC;

function recStepUid() {
    if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID().replace(/-/g, '');
    return Array.from({length: 32}, () => Math.floor(Math.random() * 16).toString(16)).join('');
}

/* ------------------------------------------------------------------ режимы */

/* Запись живёт в рабочем месте устройства: шаги пишутся кликами по экрану,
   а экран есть только там. Кнопка «Создать записью» на «Сценариях» поэтому
   не открывает форму на месте, а уводит к устройству. */
function recOpen(keepSteps) {
    if (window.situationActive && situationActive() && S.active !== SITUATION.session.serial) return situationPending();
    REC.editRequest++;
    if (!S.active) {
        toast('сначала откройте телефон', 'bad');
        showView('fleet');
        return;
    }
    REC.dumpSeq++;
    if ($('recValidation')) $('recValidation').hidden = true;
    REC.builder = true;
    showView('device');
    if (typeof stepSearchReset === 'function') stepSearchReset();
    if (!keepSteps) recRestore();
    /* Список — единственный вид: схема-граф путала операторов, а всё, что
       она умела показать (блоки, развилки), список рисует рамками. */
    recSetView('list');
    recRender();
    recSync();
}

/* Запись закончена — показать результат. Имя важно: функция не «закрывает
   конструктор», а уводит к списку сценариев, где только что появился новый. */
function recDone() {
    REC.editRequest++;
    if (REC.on) recPause();
    showView('scen');
}

function recStepControlsSync() {
    const empty = !REC.steps.length;
    if (typeof stepSearchVisibility === 'function') stepSearchVisibility();
    if ($('btnRecCode')) $('btnRecCode').hidden = !recDebugMode();
    disableWithReason($('btnRecCode'), empty, 'Сначала запишите хотя бы один шаг');
    disableWithReason($('btnRecSave'), empty, 'Сначала запишите хотя бы один шаг');
    const save = $('btnRecSave'), localCheck = $('btnRecRun'), transferCheck = $('btnShowOnce');
    // Start/stop and adding steps are the useful actions before a recording exists.
    if (save) save.hidden = empty || REC.on || !!REC.situationSession;
    if (localCheck) localCheck.hidden = empty || REC.on || !!REC.teach || !!REC.runOpen || !!REC.situationSession || !!REC.situationRuleEdit;
    if (localCheck && !localCheck.hidden && localCheck.lastChild?.nodeType === 3) {
        const label = REC.run && !REC.run.stale && typeof stRunSettingsCurrent === 'function' && stRunSettingsCurrent()
            ? 'К пробе' : t('rec.trial_run');
        if (localCheck.lastChild.nodeValue.trim() !== label) localCheck.lastChild.nodeValue = ' ' + label;
    }
    if (transferCheck) transferCheck.hidden = empty || REC.on || !!REC.teach || !!REC.situationSession || !!REC.situationRuleEdit
        || typeof showOnceSource !== 'function' || !showOnceSource(REC.steps);
    const start = $('btnRecStart');
    if (start) start.classList[empty && !REC.situationSession ? 'add' : 'remove']('primary');
    if (save) save.classList[REC.on ? 'remove' : 'add']('primary');
    setText($('recStartLbl'), !REC.steps.some(step => step.recordedSerial) ? t('device.zapis') : t('device.prodolzhit_zapis'));
}

function recSync() {
    const title = $('recTitle');
    if (title) setText(title, REC.situationSession ? t('situations.show_actions') : REC.situationRuleEdit ? t('situations.edit_rule') : REC.teach ? 'Обучение автозакрытию'
        : REC.draftForm?.name || (REC.edit ? REC.edit.meta.name || REC.edit.key
        : REC.command ? 'Новая команда' : 'Новый сценарий'));
    if (title) title.title = title.textContent;
    const teachingMode = !!(REC.situationSession || REC.situationRuleEdit);
    if ($('btnPultBack')) { const label = teachingMode ? t('situations.exit_teaching') : t('situations.back_phone'); setText($('btnPultBack').querySelector('span'), label); $('btnPultBack').title = label; $('btnPultBack').setAttribute('aria-label', label); }
    if ($('recMore')) { $('recMore').hidden = teachingMode; if (teachingMode) $('recMore').open = false; }
    if ($('recModeTitle')) { $('recModeTitle').hidden = !teachingMode; setText($('recModeTitle'), REC.situationRuleEdit ? t('situations.edit_rule') : t('situations.teaching_mode')); }
    if ($('btnSwitchPhone')) disableWithReason($('btnSwitchPhone'), teachingMode, t('situations.phone_locked'));

    /* Плашка молчит, пока нечего сказать: идёт запись или стоит — видно по
       кнопке (красная «Остановить запись» / обычная «Начать запись»). Говорит
       она только когда экран ещё обновляется. */
    const state = $('recState');
    if (state) state.hidden = !(REC.on && REC.stale);
    /* Одна кнопка на два состояния: показываем ту, что сейчас что-то сделает. */
    /* Пустой список подсказывает по-разному: «нажмите Запись» при уже идущей
       записи сбивало с толку. Перерисовываем только пустой вид и только при
       смене состояния. */
    if (!REC.steps.length && REC.emptyOn !== REC.on) {
        REC.emptyOn = REC.on;
        recRender();
    }
    const start = $('btnRecStart');
    if (start) {
        start.hidden = REC.on;
    }
    const stop = $('btnRecPause');
    if (stop) {
        stop.hidden = !REC.on;
        stop.disabled = !REC.on || !!REC.capture?.stopping;
        stop.setAttribute?.('aria-busy', String(!!REC.capture?.stopping));
    }

    /* Кнопка, которая ничего не сделает, должна об этом говорить заранее. */
    recStepControlsSync();

    /* В режиме обучения сохраняется отвод, в режиме правки — уже существующий
       файл. Кнопка обязана называться тем, что произойдёт. */
    const save = $('btnRecSave');
    if (save) {
        setText(save.querySelector('span'),
            REC.situationRuleEdit ? t('situations.save_rule') : REC.teach ? 'Сохранить автозакрытие'
                : REC.edit ? 'Сохранить изменения' : REC.command ? 'Сохранить команду' : 'Сохранить сценарий');
    }
    /* Выход из режима — один и тот же жест «ничего не сохранять», поэтому и
       кнопка одна: два соседних выхода читались бы как разные действия. */
    const выход = $('btnRecModeOff');
    if (выход) {
        выход.hidden = !REC.teach && !REC.edit;
        выход.title = REC.teach
            ? 'Выйти из обучения, не сохраняя автозакрытие'
            : 'Выйти из правки, не сохраняя изменения';
        выход.ariaLabel = выход.title;
    }
    /* Клики по экрану разрешены только на время записи — см. canInteract(). */
    if (window.syncInteractive) syncInteractive();
    if (window.pultSync) pultSync();
    if (window.situationPanel) situationPanel();
}

/* tone 'info' — сообщение о режиме («правим сценарий»), не предупреждение:
   жёлтая плашка с восклицательным знаком пугала человека, который ничего не
   сломал. Предупреждения (экран не разобрался) остаются жёлтыми. */
function recBanner(message, tone) {
    REC.bannerMsg = message || '';
    REC.bannerTone = tone || '';
    const box = $('recBanner');
    if (!box) return;
    box.hidden = !message;
    /* .warn несёт раскладку (flex, gap), «note» только гасит жёлтый: без .warn
       иконка и текст вставали в столбик. */
    box.className = tone === 'info' ? 'warn note' : 'warn';
    box.innerHTML = message
        ? `<svg class="ic"><use href="#${tone === 'info' ? 'i-info' : 'i-alert'}"/></svg><span>${esc(message)}</span>`
        : '';
}

/* ------------------------------------------------------------------ запись */

async function recStart() {
    if (REC.situationSession && window.SITUATION) {
        if (S.active !== SITUATION.session?.serial) return situationPending();
        if (SITUATION.phase === 'saved') return;
        if (SITUATION.pendingAction) return situationError(new Error(t('situations.action_wait')));
        SITUATION.phase = 'recording';
    }
    if (!S.active) {
        toast('сначала выберите телефон', 'bad');
        return;
    }
    /* Кликать по экрану нечем, если зеркало свёрнуто: разворачиваем сами,
       а не отказываем — человек нажал «Запись», намерение однозначно. */
    if (window.mirrorShow) mirrorShow();
    if (window.liveControlOff) liveControlOff();   // запись сама даёт интерактивность
    REC.capture = {pending:0, stopping:false};
    REC.on = true;
    REC.builder = true;
    /* Экран «забывается» на старте: первое действие всегда получает якорь,
       иначе сценарий начинался бы без проверки, где он вообще находится. */
    REC.lastSig = null;
    REC.lastAt = Date.now();
    recSync();
    await recLoadDump();
    recSync();
}

// Only the explicit Stop button drains pending gestures. Navigation and
// changing devices must invalidate the session straight away.
function recStopAfterActions() {
    if (!REC.capture?.pending) return recPause();
    REC.capture.stopping = true;
    recSync();
    recBanner('Завершаем последний шаг…', 'info');
}

function recPause() {
    const onDrained = REC.capture?.stopping && !REC.capture?.pending && REC.capture.onDrained;
    if (REC.capture?.stopping) recBanner('');
    REC.capture = null;
    $('recSteps')?.querySelector?.('.rec-just-picked')?.remove();
    REC.on = false;
    REC.dumpSeq++;
    if (typeof windowMemory !== "undefined") windowMemory.paint(null, null);
    REC.stale = false;
    if (REC.insertAfter) {
        REC.insertAfter = null;
        recBanner(REC.bannerBefore || '', REC.bannerBeforeTone);
        recRender();
    }
    recOverlayOff();
    recSync();
    recSave();
    if (onDrained) queueMicrotask(onDrained);
}

async function recLoadDump() {
    if (!S.active) return;
    const serial = S.active;
    const seq = REC.dumpSeq = (REC.dumpSeq || 0) + 1;
    const current = () => S.active === serial && REC.dumpSeq === seq;
    REC.stale = true;
    if (typeof windowMemory !== "undefined") windowMemory.paint(null, null);
    recOverlayOff();
    recSync();
    try {
        const dump = await api(`/api/devices/${serial}/inspect`);
        if (!current()) return;
        REC.dump = dump;
        REC.dumpAt = Date.now();
        /* Ширина УСТРОЙСТВА, а не скриншота: скриншот отмасштабирован до 1080,
           а на прогоне масштаб шаблона считается от реального разрешения.
           Запоминаем отдельно — к моменту сохранения дамп может смениться. */
        if (REC.dump.width) REC.screenWidth = REC.dump.width;
        recBanner(REC.dump.nodes.length
            ? ''
            : 'кнопки не распознаются — шаги запишутся как нажатия в точку');
    } catch (e) {
        if (!current()) return;
        REC.dump = null;
        recBanner('не удалось разобрать экран — шаги запишутся как нажатия в точку: ' + e.message);
    }
    REC.stale = false;
    if (REC.on && typeof windowMemory !== "undefined") windowMemory.paint(serial, REC.dump);
    recOverlayRender();
    recSync();
}

// Do not freeze an anonymous loading placeholder (e.g. View #33) into
// a permanent target when the visible screen has finished loading.
function recNeedsFrame(payload) {
    if (REC.stale || !REC.dump?.nodes?.length) return true;
    const hit = recHit(payload.x, payload.y);
    const node = hit && REC.dump.nodes[hit.target];
    const sel = node?.selectors?.[0];
    if (!sel || sel.call !== 'click' || sel.oversized) return true;
    if (sel.fragile || sel.obfuscated || sel.dynamic || sel.matches !== 1)
        return !recClickChoice(node, REC.dump.nodes).scopes.length;
    return Date.now() - REC.dumpAt > 4500;
}

async function recRefreshBeforeTap() {
    clearTimeout(REC.timer);
    await recLoadDump();
    if (REC.stale || !REC.dump) throw new Error('Экран не обновился. Проверьте цель и нажмите ещё раз.');
}

function recRefreshDump() {
    clearTimeout(REC.timer);
    REC.stale = true;
    recOverlayOff();
    recSync();
    REC.timer = setTimeout(() => {
        if (REC.on) recLoadDump();
    }, REC_REFRESH_MS);
}

/* ------------------------------------------------------------------ шаги */

/* Наименьший по площади узел под точкой — тот же критерий, что в инспекторе.
   При равной площади берётся более поздний в дампе: это вложенный узел с
   теми же рамками (кнопка внутри обёртки) или то, что нарисовано поверх
   (диалог над лентой). Раньше выигрывал первый — обёртка или то, что под. */
function recHit(x, y, dump) {
    const src = dump || REC.dump;
    const nodes = (src && src.nodes) || [];
    // У дерева может оставаться вся лента под диалогом. Пустое место
    // в окне не должно «пробиваться» до кнопки, которую пользователь не видит.
    const modal = nodes.some(n => n.modalRoot != null && !recIsIme(n));
    // A sticky toolbar can overlap a smaller product behind it. Prefer the
    // foreground actionable subtree, retaining the label inside the button.
    let top = null;
    for (const n of nodes) {
        const [l,t,r,b] = n.bounds;
        if (!n.clickable || recIsIme(n) || (modal && n.modalRoot == null)
            || (r-l)*(b-t) > .25 || x < l || x >= r || y < t || y >= b) continue;
        top = n;
    }
    const front = new Set();
    if (top) front.add(top);
    let best = null, bestArea = Infinity, onKey = false;
    for (const node of nodes) {
        if (top && front.has(nodes[node.parent])) front.add(node);
        const [x1, y1, x2, y2] = node.bounds;
        if (x < x1 || x >= x2 || y < y1 || y >= y2) continue;
        const area = (x2 - x1) * (y2 - y1);
        // Мелкая плитка в ленте под клавиатурой может быть меньше клавиши.
        // Контейнер IME часто занимает весь экран, поэтому нужен сам ключ.
        const key = !!(recIsIme(node) && area < .25 && (node.clickable || node.text || node.description));
        const nav = node.package === 'com.android.systemui' && node.clickable;
        if (top && !key && !nav && !front.has(node)) continue;
        if (modal && !key && !nav && (node.modalRoot == null ||
            !(node.text || node.description || (node.clickable && area <= .25)))) continue;
        if ((key && !onKey) || (key === onKey && area <= bestArea)) {
            onKey = key;
            bestArea = area;
            best = node;
        }
    }
    return best;
}

function recIsIme(n) {
    return !!n.keyboard || n.package === 'com.github.uiautomator';
}

function recNodeLabel(node) {
    if (node.inputField) {
        const label = node.hint || (!node.descriptionDynamic && node.description);
        return label ? `Поле «${label}»` : 'Поле ввода';
    }
    const name = node.text || node.description
        || (node.resourceId || '').split('/').pop();
    return name ? `«${name}»` : (node.class || '').split('.').pop();
}

/* Подписи шагов читает не программист: «Тап по LinearLayout» и
   «shell pm clear …» ничего ему не говорят. Технические имена переводим,
   безымянные элементы описываем местом на экране. */
const REC_APPS = {
    'com.vkontakte.android': 'VK',
    'com.instagram.android': 'Instagram',
    'com.zhiliaoapp.musically': 'TikTok',
    'com.ss.android.ugc.trill': 'TikTok',
    'org.telegram.messenger': 'Telegram',
    'org.telegram.messenger.web': 'Telegram',
    'com.android.chrome': 'Chrome',
    'com.android.settings': 'Настройки',
};

const REC_KEYS = {
    back: 'Назад', home: 'Домой', recents: 'Недавние приложения',
    enter: 'Enter', tab: 'Tab', delete: 'Стереть', search: 'Поиск',
    up: 'Вверх', down: 'Вниз', left: 'Влево', right: 'Вправо',
    volume_up: 'Громче', volume_down: 'Тише', menu: 'Меню', camera: 'Камера',
    wake: 'Разбудить экран', sleep: 'Погасить экран', power: 'Питание',
};

function recKeyLabel(name) {
    const raw = String(name || ''), key = raw.toLowerCase().replace(/^keycode_/, '');
    if (key === 'app_switch') return REC_KEYS.recents;
    if (key === 'del') return REC_KEYS.delete;
    return Object.hasOwn(REC_KEYS,key) ? REC_KEYS[key] : raw;
}

/* Неизвестный пакет — имя из самого пакета: com.example.app.dev →
   «Example». Полный пакет остаётся в подсказке и в коде. */
const REC_PKG_NOISE = new Set(['com', 'org', 'net', 'ru', 'io', 'app', 'apps', 'android',
    'mobile', 'dev', 'debug', 'release', 'client', 'lite', 'beta', 'main']);

/* Бренды производителей: у com.samsung.android.app.notes имя — «Notes», а не
   «Samsung»; иначе десять разных приложений подписаны одинаково. */
const REC_PKG_BRANDS = new Set(['samsung', 'sec', 'google', 'miui', 'xiaomi', 'huawei',
    'oppo', 'coloros', 'oplus', 'vivo', 'realme', 'oneplus', 'motorola', 'lenovo', 'sony',
    'sonymobile', 'asus', 'honor', 'meizu', 'zte', 'htc', 'lge', 'nokia', 'hmd', 'qualcomm',
    'mediatek', 'tecno', 'infinix', 'transsion']);

/* Компания + продукт: ru.yandex.searchplugin → «Yandex Searchplugin»,
   com.yandex.music → «Yandex Music». Раньше бралось первое слово, и у всех
   приложений Яндекса подпись была одна — «Yandex». */
function recAppWord(pkg) {
    const parts = String(pkg || '').split('.').filter(p => p.length > 2
        && !REC_PKG_NOISE.has(p.toLowerCase()));
    const own = parts.filter(p => !REC_PKG_BRANDS.has(p.toLowerCase()));
    if (!own.length) return parts[0] || '';
    const cap = w => w[0].toUpperCase() + w.slice(1);
    if (own.length < 2) return own[0];
    /* yandexmaps → Maps: продукт без повтора имени компании. */
    let product = own[own.length - 1];
    if (product.toLowerCase().startsWith(own[0].toLowerCase()) && product.length > own[0].length + 2) {
        product = product.slice(own[0].length);
    }
    return `${cap(own[0])} ${cap(product)}`;
}

function ensureAppLabel(a) {
    const app = recApp(a.package);
    if (a.install === false) {
        return a.min_version ? t('rec.gotov_proverka_v', {app, v: a.min_version}) : t('rec.gotov_proverka', {app});
    }
    return a.min_version ? t('rec.gotov_postavit_v', {app, v: a.min_version}) : t('rec.gotov_postavit', {app});
}

function recApp(pkg) {
    if (REC_APPS[pkg]) return `«${REC_APPS[pkg]}»`;
    const known = typeof appKnownLabel === 'function' ? appKnownLabel(pkg) : '';   // имя с телефона, если уже узнали
    if (known) return `«${known}»`;
    const word = recAppWord(pkg);
    return word ? `«${word[0].toUpperCase()}${word.slice(1)}»` : pkg;
}

/* Автоимя экрана «screen8» — для человека просто «экран 8». */
function recScreenName(name) {
    const m = /^screen(\d+)$/i.exec(name || '');
    return m ? `экран ${m[1]}` : `«${name}»`;
}

function recWhere(p) {
    if (Array.isArray(p)) p = {x: p[0], y: p[1]};
    if (!p || p.x == null) return '';
    const col = p.x < 0.34 ? 'слева' : p.x > 0.66 ? 'справа' : 'по центру';
    const row = p.y < 0.2 ? 'вверху' : p.y > 0.8 ? 'внизу' : p.y < 0.45 ? 'выше середины'
        : p.y > 0.55 ? 'ниже середины' : 'в середине';
    return `${row} ${col}`;
}

/* «layout_email_or_phone» → «email or phone»; голое имя класса
   (View, LinearLayout) — это не подпись, а её отсутствие. */
function recHumanNote(note) {
    const m = /^«(.+)»$/.exec(note || '');
    if (!m) return '';
    /* Обычная подпись («Продолжить») — как есть; переводим только
       технические имена: с подчёркиванием или в camelCase. */
    if (!/_|[a-z][A-Z]/.test(m[1])) return note;
    const t = m[1].replace(/([a-zа-я])([A-ZА-Я])/g, '$1_$2')   // getCodeButton → get_Code_Button
        .replace(/^(layout|btn|button|tv|iv|et|text|edit)_/i, '')
        .replace(/_(button|btn|view|container|layout|text|textview)$/i, '')
        .replace(/_/g, ' ').trim().toLowerCase();
    const labels = {'sort':'Сортировка', 'search input field':'Поиск', 'search input field placeholder':'Поиск',
        'search':'Поиск', 'filters':'Фильтры','filter':'Фильтр', 'apply':'Применить', 'close':'Закрыть',
        'back':'Назад', 'clear':'Очистить'};
    return t ? `«${Object.hasOwn(labels,t) ? labels[t] : t}»` : note;
}

// Только точные совпадения со встроенными действиями. У произвольной
// команды всегда показываем полный текст, включая любые дополнительные операции.
function recSystemAction(command) {
    const cmd = String(command || '').trim();
    const clear = /^pm clear ([a-zA-Z0-9_.]+)$/.exec(cmd);
    if (clear) return `Очистить данные ${recApp(clear[1])}`;
    switch (cmd) {
        case 'svc data enable': return t('rec.data_enable');
        case 'svc data disable': return t('rec.data_disable');
        case 'svc wifi enable': return t('rec.wifi_enable');
        case 'svc wifi disable': return t('rec.wifi_disable');
        case 'cmd connectivity airplane-mode enable': return t('rec.air_enable');
        case 'cmd connectivity airplane-mode disable': return t('rec.air_disable');
        case 'settings put system accelerometer_rotation 0': return t('rec.no_auto_rotation');
        case 'settings put system user_rotation 0': return t('rec.default_rotation');
        case 'cmd media_session volume --stream 3 --set 0 || ' +
            '(for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do input keyevent KEYCODE_VOLUME_DOWN; done)':
            return t('rec.mute_media');
        default: return '';
    }
}

function recLabel(step) {
    const a = step.args;
    switch (step.kind) {
        case 'account_check':
            return `Проверить аккаунт на экране: ${PLATFORM_NAMES[a.platform] || a.platform}`;
        case 'expect':
            return `Проверка экрана: ${recScreenName(a.name)}`;
        case 'branch': {
            const arms = step.arms || [];
            const title = a.name && !/^развилка(?: \d+)?$/i.test(a.name) ? a.name : 'Выбор по экрану';
            if (arms.length > 1) return title + ' · ' + arms.length + (arms.length < 5 ? ' экрана' : ' экранов');
            const name = arms[0]?.name;
            // Keep the original value editable even for old status-bar captions.
            return name && !/^\d{1,2}:\d{2}$/.test(name) && name !== title ? title + ' · ' + name : title;
        }
        case 'click': {
            /* У безымянного View подпись часто есть в самом селекторе:
               description="Закрыть" — это и есть имя кнопки для человека. */
            const sel = step.selector && typeof step.selector.args === 'string'
                ? /(?:text|description)="([^"]+)"/.exec(step.selector.args) : null;
            const name = recHumanNote(step.note) || (sel ? `«${sel[1]}»` : '');
            const label = name ? 'Нажать ' + name : 'Нажать элемент ' + (recWhere(step.point) || 'на экране');
            const anchor = step.near || step.within;
            return anchor && /^(text|description)=/.test(anchor) ? label + ' · ' + recScopeName(anchor) : label;
        }
        case 'tap':
            return 'Нажать ' + recWhere(a);
        case 'long_tap':
            return 'Долгое нажатие ' + recWhere(a);
        case 'double_tap':
            return t('rec.double_tap_label', {where: recWhere(a) || t('rec.po_ekranu')});
        case 'wait':
            return t('rec.wait_label', {chto: blockTarget(step)});
        case 'wait_gone':
            return t('rec.wait_gone_label', {chto: blockTarget(step)});
        case 'proxy':
            return a.off ? t('rec.proxy_off_label')
                : t('rec.proxy_on_label', {name: PLATFORM_NAMES[a.account] || a.account});
        case 'swipe': {
            const dy = a.y2 - a.y1, dx = a.x2 - a.x1;
            if (a.path?.length && Math.hypot(dx,dy) < 0.02) return 'Свайп с возвратом';
            const dir = Math.abs(dy) >= Math.abs(dx) ? (dy < 0 ? 'вверх' : 'вниз') : (dx < 0 ? 'влево' : 'вправо');
            return a.path?.length ? t('gesture.recorded', {dir}) : `Свайп ${dir}`;
        }
        case 'type':
            if (a.account) {
                return `Ввести ${REC_ACC_FIELDS[a.field] || a.field} аккаунта ${PLATFORM_NAMES[a.account] || a.account}`;
            }
            {
                const вариантов = phrCount(a.value);
                if (вариантов > 1) return t('rec.vvesti_variant', {n: вариантов});
                return (a.clear ? 'Стереть и ввести «' : 'Ввести «') + a.value + '»';
            }
        case 'key':
            return `Кнопка «${recKeyLabel(a.name)}»`;
        case 'unlock':
            return 'Разблокировать экран';
        case 'launch_app':
            return `Открыть ${recApp(a.package)}`;
        case 'stop_app':
            return `Закрыть ${recApp(a.package)}`;
        case 'telegram_channel':
            return `Открыть Telegram-канал ${a.channel || ''}`;
        case 'open_url':
            return `Открыть ссылку ${a.url}`;
        case 'shell':
            return recSystemAction(a.cmd) || `Команда: ${a.cmd}`;
        case 'sleep':
            return a.seconds_max != null && Number(a.seconds_max) > Number(a.seconds)
                ? t('rec.pauza_ot_do', {a: recNum(a.seconds), b: recNum(a.seconds_max)}) : `Пауза ${a.seconds} с`;
        case 'screenshot':
            return 'Снимок экрана' + (a.name ? ` «${a.name}»` : '');
        case 'loop':
        case 'chance':
        case 'until':
        case 'if_seen':
        case 'if_phone':
            return blockLabel(step);
        case 'ensure_app':
            return ensureAppLabel(a);
        case 'break':
            return t('rec.vyyti_iz_povtora');
        case 'finish':
            return a.result === 'fail'
                ? t('rec.zakonchit_oshibka', {why: a.reason || '—'})
                : t('rec.zakonchit_uspeh');
        case 'budget':
            return t('rec.potolok_label', {name: a.name, n: a.limit});
        case 'call':
            return t('rec.zapustit_stsenariy', {name: recScenName(a.scenario)});
        default:
            return step.kind;
    }
}

function recRecordAfter(id) {
    const index = REC.steps.findIndex(s => s.id === id);
    if (index < 0) return;
    if (!REC.insertAfter) { REC.bannerBefore = REC.bannerMsg || ''; REC.bannerBeforeTone = REC.bannerTone; }
    REC.insertAfter = id;
    if (typeof blockCursorSync === 'function') blockCursorSync();
    if (typeof blockCursorOwner !== 'function' || !blockCursorOwner())
        recBanner(`Запись после шага ${index + 1}. Пауза — вернуться в конец.`);
    if (!REC.on) recStart();
}

/* Глубина места вставки до присвоения id, render и сохранения черновика. */
function recInsertDepth() {
    const prev = REC.insertAfter ? recFind(REC.insertAfter) : null;
    return prev ? blockDepth(prev) + (blockIsHead(prev) ? 1 : 0) : 0;
}

function recPush(step, {fromLibrary = false} = {}) {
    step.uid ||= recStepUid();
    // Keep actual recording provenance through draft restore; never use the target phone.
    if (!fromLibrary && REC.on && !REC.teach && S.active) step.recordedSerial = S.active;
    step.id = REC.nextId++;
    step.param = step.param || null;
    step.note = step.note || '';
    step.warn = step.warn || '';
    /* «Записать после этого шага»: новые шаги встают за выбранным и дальше
       друг за другом, а не в конец сюжета. */
    const at = REC.insertAfter ? REC.steps.findIndex(s => s.id === REC.insertAfter) : -1;
    if (at >= 0) {
        /* Запись внутри блока дописывает его. */
        const prev = REC.steps[at];
        if (!step.stage && prev.stage) step.stage = {...prev.stage};
        step.parent = blockIsHead(prev) ? prev.id : (prev.parent ?? null);
        REC.steps.splice(at + 1, 0, step);
        REC.insertAfter = step.id;
    } else {
        REC.steps.push(step);
    }
    REC.lastAt = Date.now();
    recRender();
    recSave();
    return step;
}

/* Пауза перед действием — только если её явно попросили галкой: ctx.click()
   и так ждёт элемент до 10 секунд, автопаузы просто зашумили бы код. */
function recAutoPause() {
    if (!REC.pauses || !REC.lastAt) return;
    const gap = (Date.now() - REC.lastAt) / 1000;
    if (gap < REC_PAUSE_MIN_S) return;
    recPush({kind: 'sleep', args: {seconds: Math.round(gap * 2) / 2}});
}

/* Шаг click по узлу дампа — чистая часть recNoteTap, её же берёт починка шага
   (repair.js). Без id/param: их проставляет recPush. Селектор узла обязан быть
   кликабельным и не oversized — это проверяет вызывающий. */
/* Пометка способа поиска словами — рядом с каждым вариантом в «Как искать».
   Номер среди одинаковых («2-й из 3») — это и есть «нужен вот этот». */
function recSelMark(alt) {
    if (!alt || alt.matches == null) return '';
    const parts = [alt.nth ? t('rec.sel_nth', {k: alt.nth[0], n: alt.nth[1]})
        : alt.matches === 1 ? t('rec.sel_odin') : t('rec.sel_pohozhih', {n: alt.matches})];
    if (alt.obfuscated) parts.push(t('rec.sel_obfusc'));
    else if (alt.dynamic) parts.push(t('rec.sel_menyaetsya'));
    return parts.join(' · ');
}

/* Предупреждение шага по выбранному способу. Шаг из файла (matches нет) —
   дампа того экрана нет, предупреждать не о чем. */
function recSelWarn(alt) {
    if (!alt || alt.matches == null) return '';
    const warns = [];
    if (alt.nth) {
        warns.push(t('rec.warn_nth', {k: alt.nth[0], n: alt.nth[1]}));
    } else {
        if (alt.matches !== 1) warns.push(t('rec.warn_mnogo', {n: alt.matches}));
        if (alt.fragile) warns.push(t('rec.warn_hrupkiy'));
    }
    if (alt.obfuscated) warns.push(t('rec.warn_obfusc'));
    else if (alt.dynamic) warns.push(t('rec.warn_menyaetsya'));
    return warns.join('; ');
}

/* Без подписи допустима явная роль кнопки внутри именованной карточки.
   Только если роль встречается там один раз. Любой View сюда не подходит. */
function recButtonInCard(target, nodes) {
    if (!target.clickable || target.keyboard || target.password || target.text || target.description
        || target.selectorNode != null || (target.resourceId && !target.idObfuscated)
        || !/^android\.widget\.(?:ImageButton|Button|CheckBox|RadioButton|Switch)$/.test(target.class)) return null;
    const box = nodes[target.parent];
    if (!box || box.keyboard || box.inputField) return null;
    const name = recContainerArgs(nodes, box);
    if (!name || name.name.length > 200) return null;
    let args = 'className=' + JSON.stringify(target.class) + ', clickable=True';
    if (target.package) args += ', packageName=' + JSON.stringify(target.package);
    const scope = {within:name.args};
    if (recScopeCount(nodes, args, scope) !== 1 || recScopePick(nodes, args, scope)?.id !== target.id) return null;
    const selector = {call:'click', args, fragile:true, matches:recSelFind(nodes, recParseArgs(args)).length};
    return {selector, scopes:[{kind:'within', ...name, base:args}], cardOnly:true};
}

function recModalTitle(nodes, modal, target) {
    // У панели Compose может не быть имени. Ориентиром служит единственная
    // самостоятельная надпись, не являющаяся частью кнопки или поля ввода.
    const titles = nodes.filter(n => n.modalRoot === modal.id && n.id === n.target && n.id !== target.id
        && n.id !== target.selectorNode && !n.clickable && !n.inputField && !n.keyboard && !n.password
        && !n.textDynamic && n.text?.trim() && n.text.length <= 200);
    if (titles.length !== 1 || recCount(nodes, 'text', titles[0].text) !== 1) return null;
    return titles[0].text;
}

function recModalScope(nodes, modal, target) {
    const title = recModalTitle(nodes, modal, target);
    if (title) return {kind:'near',args:'text=' + JSON.stringify(title),name:title};
    const box = recContainerArgs(nodes, modal);
    if (box && box.name.length <= 200) return {kind:'within', ...box};
    if (/(?:^|\.)(?:Dialog|AlertDialog|DialogLayout|AlertDialogLayout|BottomSheetDialog|PopupWindow|PopupDecorView)$/.test(modal.class)
        && recCount(nodes,'class',modal.class) === 1)
        return {kind:'within', args:'className=' + JSON.stringify(modal.class),name:'Диалог'};
    return null;
}

function recClickChoice(target, nodes) {
    let selector = target.selectors[0];
    // Сохраняем границу диалога при повторе: одинаковая кнопка в ленте
    // не заменит кнопку окна, если самого окна больше нет.
    const modal = target.modalRoot != null && nodes[target.modalRoot];
    if (modal && modal.id !== target.id && !target.keyboard) {
        const name = recModalScope(nodes, modal, target);
        if (name) {
            const scope = {[name.kind]:name.args};
            for (const base of target.selectors) {
                if (base.call !== 'click' || base.fragile || base.dynamic || base.oversized) continue;
                const pick = recScopePick(nodes,base.args,scope);
                if (pick && (pick.id === target.id || pick.id === target.selectorNode)
                        && recScopeCount(nodes,base.args,scope) === 1)
                    return {selector:base, scopes:[{...name, base:base.args}]};
            }
        }
    }
    /* Похожих несколько — сначала «где искать» («рядом с «Иван Петров»»),
       а не номер среди одинаковых: номер ломается, как только лента сдвинется.
       Номер остаётся последним средством со своим предупреждением. */
    let scopes = [];
    if (nodes.length && !(selector.matches === 1 && !selector.fragile && !selector.dynamic)) {
        // One row can contain several actions sharing a resource ID.
        // Try the next stable attribute before falling back to instance=N.
        for (const base of target.selectors) {
            if (base.call !== 'click' || base.fragile || base.dynamic || base.oversized || !(base.matches > 1)) continue;
            scopes = recScopeSuggest(nodes, target, base.args);
            if (modal) scopes = scopes.filter(s => {
                const anchor = (recSelFind(nodes, recParseArgs(s.args) || {}) || [])[0];
                return anchor?.modalRoot === target.modalRoot;
            });
            if (scopes.length) {
                selector = base;
                break;
            }
        }
    }
    if (!scopes.length && selector.call === 'click' && selector.fragile && !selector.oversized) {
        const card = recButtonInCard(target, nodes);
        if (card) return card;
    }
    return {selector, scopes};
}

function recBuildClickStep(target, dump, point) {
    const nodes = dump?.nodes || [];
    const {selector, scopes, cardOnly} = recClickChoice(target, nodes);
    const placeholder = !target.text && !target.description && nodes.find(n =>
        n.parent === target.id && !n.inputField && !n.password && n.text && !n.textDynamic
        && /placeholder|hint/i.test(n.resourceId));
    const label = placeholder || nodes[target.selectorNode] || target;
    // Когда карточка сохранилась, а действие исчезло, старая точка может
    // принадлежать уже другой кнопке. Остаются подпись и картинка в карточке.
    const scopedOnly = cardOnly || target.modalRoot != null ||
        (scopes.length && (target.idObfuscated || target.selectorNode != null));
    const warns = scopes.length ? [] : [recSelWarn(selector)].filter(Boolean);
    const step = {
        kind: 'click',
        args: {},
        selector: {call: selector.call, args: selector.args},
        alts: cardOnly ? [selector] : target.selectors,
        note: cardOnly ? 'Кнопка в «' + scopes[0].name + '»' : recNodeLabel(label),
        bounds: target.bounds,
        shot: dump.screenshot,
        // Tree-text and OCR do not know which identical label we tapped.
        texts: (target.keyboard ? [] : recTexts(label)).filter(text => !nodes.some(other => other !== label && other.id !== label.id
            && [other.text, other.description].some(value => value?.trim() === text))),
        point: target.keyboard || scopedOnly ? null : point || recPoint(target.bounds),
        // Не искать по изображению старого запроса или исчезнувшей клавиши.
        ...(target.keyboard || target.inputField ? {skipCrop: true} : {}),
        ...(cardOnly ? {cardOnly:true} : {}),
        warn: warns.join('; '),
    };
    if (scopes.length) {
        /* Точка шага от каждого места — запасной слой «точка» с местом
           считается от него, а не от угла экрана (resolve.point_from). */
        scopes.forEach(s => { s.rel = recPointRel(nodes, step.point, {[s.kind]: s.args}); });
        step.scopes = scopes;
        step[scopes[0].kind] = scopes[0].args;
        if (scopes[0].rel) step.point_rel = scopes[0].rel;
        step.scopeMatches = 1;
    }
    return step;
}

/* Точка шага от места поиска: у «внутри» — доли рамки контейнера, у «рядом
   с» — смещение от центра ориентира. Зеркалит resolve.point_from. null —
   места на этом экране нет или точка вне рамки контейнера. */
function recPointRel(nodes, point, scope) {
    if (!point || !scope) return null;
    const sel = recParseArgs(scope.within || scope.near);
    const node = sel ? (recSelFind(nodes, sel) || [])[0] : null;
    if (!node) return null;
    const r = v => Math.round(v * 1e4) / 1e4;
    if (scope.within) {
        const [x1, y1, x2, y2] = node.bounds;
        if (!(x2 > x1 && y2 > y1)) return null;
        const rx = (point[0] - x1) / (x2 - x1), ry = (point[1] - y1) / (y2 - y1);
        return rx >= 0 && rx <= 1 && ry >= 0 && ry <= 1 ? [r(rx), r(ry)] : null;
    }
    const [ax, ay] = recCenter(node);
    return [r(point[0] - ax), r(point[1] - ay)];
}

/* ------------------------------------------------ «внутри» и «рядом с»
   Чистая логика над узлами дампа (id, parent, bounds, text, resourceId,
   description, class). Зеркалит farm/ui/scope.py — тот же выбор делает прогон;
   tests/test_scope_js.py сверяет обе стороны. */

/* `resourceId="a", instance=1` → {resourceId: 'a', instance: 1}; не
   разобралось целиком — null. */
function recParseArgs(args) {
    if (typeof args !== 'string' || !args.trim()) return null;
    const re = /\s*(\w+)\s*=\s*("(?:[^"\\]|\\.)*"|-?\d+|True|False)\s*(,|$)/y;
    const out = {};
    let pos = 0;
    while (pos < args.length) {
        re.lastIndex = pos;
        const m = re.exec(args);
        if (!m) return null;
        const raw = m[2];
        out[m[1]] = raw[0] === '"' ? raw.slice(1, -1).replace(/\\(.)/g, '$1')
            : raw === 'True' ? true : raw === 'False' ? false : Number(raw);
        pos = re.lastIndex;
        if (m[3] === '' && pos < args.length) return null;
    }
    return Object.keys(out).length ? out : null;
}

const REC_MATCH = {
    text: (n, v) => (n.text || '') === v,
    textContains: (n, v) => (n.text || '').includes(v),
    textStartsWith: (n, v) => (n.text || '').startsWith(v),
    description: (n, v) => (n.description || '') === v,
    descriptionContains: (n, v) => (n.description || '').includes(v),
    descriptionStartsWith: (n, v) => (n.description || '').startsWith(v),
    resourceId: (n, v) => (n.resourceId || '') === v,
    className: (n, v) => (n['class'] || '') === v,
    packageName: (n, v) => (n.package || '') === v,
    clickable: (n, v) => !!n.clickable === !!v,
};
const REC_MATCH_RE = {resourceIdMatches: 'resourceId', textMatches: 'text',
    descriptionMatches: 'description', classNameMatches: 'class'};

/* Узлы под селектор в порядке дерева; instance — номер среди них. null —
   ключ, который по дампу не проверить. */
function recSelFind(nodes, sel, among) {
    const pool = among || nodes;
    const keys = Object.keys(sel).filter(k => k !== 'instance');
    for (const k of keys) if (!REC_MATCH[k] && !REC_MATCH_RE[k]) return null;
    const found = pool.filter(n => keys.every(k => {
        if (REC_MATCH[k]) return REC_MATCH[k](n, sel[k]);
        try {
            return new RegExp('^(?:' + sel[k] + ')$', 's').test(n[REC_MATCH_RE[k]] || '');
        } catch (e) {
            return false;
        }
    }));
    if ('instance' in sel) {
        const k = Number(sel.instance);
        return found[k] ? [found[k]] : [];
    }
    return found;
}

/* id предков узла от него самого до корня. */
function recChain(nodes, node) {
    const out = [node.id];
    let cur = node;
    while (cur.parent != null && nodes[cur.parent] && out.length < 200) {
        cur = nodes[cur.parent];
        out.push(cur.id);
    }
    return out;
}

function recInside(nodes, node, box) {
    return node.id !== box.id && recChain(nodes, node).includes(box.id);
}

function recCommonDepth(nodes, a, b) {
    const ca = recChain(nodes, a).reverse(), cb = recChain(nodes, b).reverse();
    let d = 0;
    while (d < ca.length && d < cb.length && ca[d] === cb[d]) d++;
    return d;
}

function recCenter(n) {
    return [(n.bounds[0] + n.bounds[2]) / 2, (n.bounds[1] + n.bounds[3]) / 2];
}

/* Как scope.repeated_row: одинаковый id или явный список и другая
   непересекающаяся строка. В JSON дампа есть parent, но нет children. */
function recRepeatedRow(nodes, anchor) {
    const [x, y] = recCenter(anchor);
    const parents = new Set(nodes.map(n => n.parent));
    for (const id of recChain(nodes, anchor).slice(1)) {
        const row = nodes[id];
        const [left, top, right, bottom] = row.bounds;
        if (!(left <= x && x < right && top <= y && y < bottom)) continue;
        const parentClass = nodes[row.parent]?.class?.split('.').pop();
        // Compose often exposes each list entry as an anonymous wrapper around one clickable card.
        const card = n => {
            if (n.class !== 'android.view.View') return false;
            const children = nodes.filter(child => child.parent === n.id);
            return children.length === 1 && children[0].clickable && parents.has(children[0].id);
        };
        const anonymous = !row.resourceId && !(row.class && ['ListView','RecyclerView','GridView'].includes(parentClass));
        if (anonymous && !card(row)) continue;
        const sibling = nodes.some(n => {
            if (n.id === id || n.parent !== row.parent || !parents.has(n.id) || (anonymous && !card(n))
                || n.resourceId !== row.resourceId || n.class !== row.class || n.package !== row.package)
                return false;
            const [x1, y1, x2, y2] = n.bounds;
            return x2 > x1 && y2 > y1 && left < x2 && x1 < right && (y2 <= top || bottom <= y1);
        });
        if (sibling) return row;
    }
    return null;
}

/* Выбор и счётчик учитывают только кнопки карточки ориентира. */
function recClosest(nodes, found, anchor) {
    const [ax, ay] = recCenter(anchor);
    const row = recRepeatedRow(nodes, anchor);
    return found.filter(n => n.id !== anchor.id && (!row || n.id === row.id || recInside(nodes, n, row))).map(n => {
        const [x, y] = recCenter(n);
        return {n, d: recCommonDepth(nodes, n, anchor), r: (x - ax) ** 2 + (y - ay) ** 2};
    }).sort((a, b) => (b.d - a.d) || (a.r - b.r));
}

/* Какой узел нажмёт прогон: args цели, scope {within} или {near} строками. */
function recScopePick(nodes, args, scope) {
    const sel = recParseArgs(args);
    if (!sel) return null;
    let among = null;
    if (scope && scope.within) {
        const box = (recSelFind(nodes, recParseArgs(scope.within) || {}) || [])[0];
        if (!box) return null;
        among = nodes.filter(n => recInside(nodes, n, box));
    }
    let found = recSelFind(nodes, sel, among) || [];
    if (scope && scope.near) {
        const anchor = (recSelFind(nodes, recParseArgs(scope.near) || {}) || [])[0];
        if (!anchor) return null;
        found = recClosest(nodes, found, anchor).map(c => c.n);
    }
    return found[0] || null;
}

function recCount(nodes, key, value) {
    return nodes.filter(n => (n[key] || '') === value).length;
}

function recIdName(rid) {
    return String(rid || '').split('/').pop().replace(/_/g, ' ');
}

/* Устойчивый уникальный признак ориентира: надпись, подпись, id. */
function recAnchorArgs(nodes, n) {
    if (n.password || n.keyboard) return null;
    if (n.text && !n.textDynamic && recCount(nodes, 'text', n.text) === 1) {
        return {args: 'text=' + JSON.stringify(n.text), name: n.text};
    }
    if (n.description && !n.descriptionDynamic && recCount(nodes, 'description', n.description) === 1) {
        return {args: 'description=' + JSON.stringify(n.description), name: n.description};
    }
    if (n.resourceId && !n.idObfuscated && recCount(nodes, 'resourceId', n.resourceId) === 1) {
        return {args: 'resourceId=' + JSON.stringify(n.resourceId), name: recIdName(n.resourceId)};
    }
    return null;
}

/* Контейнер узнаётся по id или подписи — надпись внутри него у разных
   постов своя, а у самого контейнера её обычно нет. */
function recContainerArgs(nodes, n) {
    if (n.password || n.keyboard) return null;
    if (n.resourceId && !n.idObfuscated && recCount(nodes, 'resourceId', n.resourceId) === 1) {
        return {args: 'resourceId=' + JSON.stringify(n.resourceId),
            name: n.description || recIdName(n.resourceId)};
    }
    if (n.description && !n.descriptionDynamic && recCount(nodes, 'description', n.description) === 1) {
        return {args: 'description=' + JSON.stringify(n.description), name: n.description};
    }
    // Compose может объединить заголовок с узлом самой карточки.
    if (n.text?.trim() && !n.textDynamic && n.text.length <= 200 && recCount(nodes, 'text', n.text) === 1) {
        return {args: 'text=' + JSON.stringify(n.text), name: n.text};
    }
    return null;
}

/* Наш узел среди совпавших: сама цель или её подписанный потомок (по нему
   selectors.py строит селектор безымянной кнопки). */
function recOurs(nodes, found, target) {
    return found.find(n => n.id === target.id || recInside(nodes, n, target)) || null;
}

/* Подсказки «где искать» для неоднозначной цели: до одной «внутри» и одной
   «рядом с», каждая оставляет на экране ровно один подходящий элемент.
   base — селектор цели, к которому они относятся. */
function recScopeSuggest(nodes, target, args) {
    const sel = recParseArgs(args);
    if (!sel || 'instance' in sel || !target) return [];
    const found = recSelFind(nodes, sel);
    if (!found || found.length < 2) return [];
    const ours = recOurs(nodes, found, target);
    if (!ours) return [];
    const out = [];
    const up = recChain(nodes, ours);
    /* «внутри»: наименьший предок с уникальным id, где совпадение одно. */
    const shared = new Set(found.filter(n => n !== ours).flatMap(n => recChain(nodes, n)));
    let row = null;
    for (const id of up.slice(1)) {
        if (shared.has(id)) break;
        row = nodes[id];
        const c = recContainerArgs(nodes, row);
        if (c && !out.length) out.push({kind: 'within', args: c.args, name: c.name, base: args});
    }
    // With no ancestor exclusive to this match, every anchor is a tie.
    if (!row) return out;
    /* «рядом с»: ближайший уникальный устойчивый узел, чей общий с целью
       предок не содержит других совпадений. */
    let best = null, dated = null;
    const [ox, oy] = recCenter(ours);
    for (const n of nodes) {
        if (up.includes(n.id) || !recInside(nodes, n, row) || recInside(nodes, n, ours)) continue;
        const a = recAnchorArgs(nodes, n);
        if (!a) {
            // Fixed publication dates distinguish repeated titles. Relative times and
            // live counters remain ineligible. Prefer any stable label over a date.
            if (!dated && !n.password && !n.keyboard && n.publicationStamp && recCount(nodes,'text',n.text) === 1)
                dated = {a:{args:'text=' + JSON.stringify(n.text), name:n.text}};
            continue;
        }
        const [x, y] = recCenter(n);
        const d = recCommonDepth(nodes, ours, n), r = (x - ox) ** 2 + (y - oy) ** 2;
        if (!best || d > best.d || (d === best.d && r < best.r)) best = {d, r, a};
    }
    best ||= dated;
    if (best) out.push({kind: 'near', args: best.a.args, name: best.a.name, base: args});
    return out;
}

/* Сколько элементов остаются неразличимыми, если искать так. 1 — однозначно. */
function recScopeCount(nodes, args, scope) {
    const sel = recParseArgs(args);
    if (!sel) return null;
    if (scope.within) {
        const box = (recSelFind(nodes, recParseArgs(scope.within) || {}) || [])[0];
        if (!box) return 0;
        return (recSelFind(nodes, sel, nodes.filter(n => recInside(nodes, n, box))) || []).length;
    }
    const anchor = (recSelFind(nodes, recParseArgs(scope.near) || {}) || [])[0];
    const ranked = anchor ? recClosest(nodes, recSelFind(nodes, sel) || [], anchor) : [];
    return ranked.length ? ranked.filter(c => c.d === ranked[0].d).length : 0;
}

/* Пометка места поиска словами — как у способов: «✓ один на экране». */
function recSelScopeMark(step) {
    const m = step.scopeMatches;
    if (m == null) return '';
    return m === 1 ? t('rec.sel_odin') : t('rec.sel_pohozhih', {n: m});
}

function recScopeLabel(kind, name) {
    return kind === 'within' ? t('rec.scope_vnutri', {name}) : t('rec.scope_ryadom', {name});
}

function recScopeName(args) {
    const sel = recParseArgs(args) || {};
    const k = Object.keys(sel)[0];
    if (!k) return String(args || '');
    return k === 'resourceId' ? recIdName(sel[k]) : String(sel[k]);
}

/* Основа для места поиска: способ без номера по счёту. */
function recScopeBase(step) {
    if (step.near || step.within) return step.selector.args;
    const plain = (step.alts || []).find(a => a.call === 'click' && !a.fragile && !a.dynamic
        && !a.oversized && a.matches > 1);
    if (plain) return plain.args;
    return String(step.selector.args).replace(/,\s*instance=\d+/, '');
}

function recPickScope(id, index) {
    const step = recFind(id);
    if (!step || step.kind !== 'click') return;
    delete step.within;
    delete step.near;
    delete step.point_rel;
    step.scopeMatches = null;
    const s = index >= 0 ? (step.scopes || [])[index] : null;
    if (s) {
        step.selector = {call: 'click', args: s.base};
        step[s.kind] = s.args;
        if (s.rel) step.point_rel = s.rel;
        step.scopeMatches = 1;
        step.warn = '';
    } else {
        step.warn = recSelWarn((step.alts || []).find(a => a.args === step.selector.args));
    }
    recRender();
    recSave();
}

/* Ориентир выбирают только на снимке. Живой экран и очередь жестов
   не меняют режим, даже если оператор уже управляет телефоном. */
function recScopeOnScreen(id) {
    const step = recFind(id);
    if (step?.kind !== 'click' || !step.selector) return;
    const serial = S.active, request = REC.editRequest, selector = step.selector.args;
    const base = recScopeBase(step);
    function preview(v) {
        if (S.active !== serial || v.serial !== serial || request !== REC.editRequest
            || recFind(id) !== step || step.selector?.args !== selector) {
            return {error: 'Телефон или шаг изменился. Откройте снимок заново.'};
        }
        const nodes = v.dump?.nodes || [];
        if (!v.node) return {error: t('rec.scope_tap_hint')};
        const anchor = recAnchorArgs(nodes, v.node);
        if (!anchor || v.node.password || Object.values(recParseArgs(anchor.args) || {})[0]?.length > 200)
            return {error: t('rec.scope_ne_godit')};
        const scope = {near: anchor.args};
        const count = recScopeCount(nodes, base, scope);
        if (!count) return {error: recRepeatedRow(nodes, v.node)
            ? 'В этой карточке нет нужной кнопки. Выберите подпись в карточке с кнопкой.'
            : 'На снимке нет нужной кнопки. Проверьте экран телефона.'};
        if (count !== 1) return {error: 'Рядом несколько похожих кнопок. Выберите подпись ближе к нужной.'};
        const goal = recScopePick(nodes, base, scope);
        return {anchor, goal, rel: recPointRel(nodes, recCenter(goal), scope)};
    }
    vpOpen({
        title: 'Выберите ориентир', serial, snapshot:recTargetFrame(step), pickStep:true, context: 'scope', mode: 'element', rawNodes: true, noCrop: true,
        side: v => {
            const result = preview(v);
            if (result.error) return `<p role="status" class="${v.node ? 'vp-warn' : 'vp-h'}">${esc(result.error)}</p>`;
            return `<p role="status" class="vp-h">Искать ${esc(recNodeLabel(result.goal))}
                рядом с «${esc(result.anchor.name)}»</p>`;
        },
        acts: v => `<button type="button" class="sm" onclick="closeModal()">${esc(t('rec.otmena'))}</button>
            <button type="button" class="primary" id="vpGo" onclick="VP.opts.applyScope(VP)"
              ${preview(v).error ? 'disabled' : ''}>Выбрать ориентир</button>`,
        applyScope: v => {
            const result = preview(v);
            if (result.error) return toast(result.error, 'bad');
            delete step.within;
            step.selector = {call: 'click', args: base};
            step.near = result.anchor.args;
            if (result.rel) step.point_rel = result.rel;
            else delete step.point_rel;
            step.scopeMatches = 1;
            step.warn = '';
            closeModal();
            recRender();
            recSave();
        },
    });
}

/* Блок «где искать» в «Как искать»: везде / подсказки / свой ориентир. */
function recScopeHtml(step) {
    if (step.cardOnly && step.within)
        return `<span class="rs-alts-k">Только внутри «${esc(recScopeName(step.within))}»</span>`;
    const alt = (step.alts || []).find(a => a.args === step.selector.args);
    const ambiguous = !!alt && alt.matches != null && (alt.matches !== 1 || !!alt.nth);
    const scopes = step.scopes || [];
    if (!ambiguous && !scopes.length && !step.within && !step.near) return '';
    const cur = step.within ? ['within', step.within] : step.near ? ['near', step.near] : null;
    const radio = (checked, index, label, mark) => `
      <label><input type="radio" name="scope${step.id}" ${checked ? 'checked' : ''}
             onchange="recPickScope(${step.id}, ${index})">
        <span>${esc(label)}</span>${mark ? `<span class="rs-sel-ok">${esc(mark)}</span>` : ''}</label>`;
    let html = radio(!cur, -1, t('rec.scope_vezde'), '');
    let shown = false;
    scopes.forEach((s, i) => {
        const on = !!cur && cur[0] === s.kind && cur[1] === s.args;
        shown = shown || on;
        html += radio(on, i, recScopeLabel(s.kind, s.name), t('rec.sel_odin'));
    });
    if (cur && !shown) {
        const mark = recSelScopeMark(step);
        html += `<label><input type="radio" name="scope${step.id}" checked disabled>
          <span title="${esc(cur[1])}">${esc(recScopeLabel(cur[0], recScopeName(cur[1])))}</span>
          ${mark ? `<span class="${step.scopeMatches === 1 ? 'rs-sel-ok' : 'rs-sel-bad'}">${esc(mark)}</span>` : ''}</label>`;
    }
    return `<span class="rs-alts-k">${esc(t('rec.scope_gde'))}</span>${html}
      <div><button class="sm" onclick="recScopeOnScreen(${step.id})"
        title="${esc(t('rec.scope_tap_hint'))}">${esc(t('rec.scope_ukazat'))}</button></div>`;
}

/* ------------------------------------------------ «листать, пока не найдётся»
   Поле шага scroll {dir, max} — по выбору, по умолчанию выключено (владелец:
   «не всегда нужно; человек не должен удивляться „что это“»). Панель только
   предлагает его, сама не включает. */
const REC_SCROLL_MAX = 10;     // = SCROLL_MAX в backend/farm/recorder/steps.py
const REC_SCROLL_DEFAULT = 5;

/* Предложить ли листание шагу index: перед этим нажатием записан свайп по
   ленте (вертикальный, в том же блоке; паузы между ними не в счёт). Ответ —
   'down' / 'up' (куда листал человек) или ''. Чистая функция. */
function recScrollSuggest(steps, index) {
    const step = steps[index];
    if (!step || step.kind !== 'click' || !step.selector || step.scroll || step.scrollNo
        || step.adopted) return '';
    for (let i = index - 1; i >= 0; i--) {
        const prev = steps[i];
        if (prev.kind === 'sleep' && (prev.parent || null) === (step.parent || null)) continue;
        if (prev.kind !== 'swipe' || (prev.parent || null) !== (step.parent || null)) return '';
        const a = prev.args || {};
        const dx = Number(a.x2) - Number(a.x1), dy = Number(a.y2) - Number(a.y1);
        if (!isFinite(dx) || !isFinite(dy) || Math.abs(dy) < 0.1 || Math.abs(dy) <= Math.abs(dx)) {
            return '';
        }
        /* Палец вверх — лента едет вниз, к следующим постам. */
        return dy < 0 ? 'down' : 'up';
    }
    return '';
}

/* Значок в строке шага: включённое листание видно, не раскрывая шаг. */
function recScrollBadge(step) {
    if (step.kind !== 'click' || !step.scroll) return '';
    const arrow = step.scroll.dir === 'up' ? '↑' : '↓';
    return `<span class="rs-badge" title="${esc(t('rec.scroll_badge_hint', {n: step.scroll.max}))}">${
        esc(t('rec.scroll_badge', {arrow, n: step.scroll.max}))}</span>`;
}

/* «Если не видно на экране: не листать / листать вниз / вверх, до N раз». */
function recScrollEditor(step, index) {
    if (step.kind !== 'click' || !step.selector) return '';
    const sc = step.scroll || null;
    const dir = sc ? sc.dir : '';
    const opt = (v, label) => `<option value="${v}" ${dir === v ? 'selected' : ''}>${esc(label)}</option>`;
    const counts = Array.from({length: REC_SCROLL_MAX}, (_, i) => i + 1).map(k =>
        `<option value="${k}" ${sc && sc.max === k ? 'selected' : ''}>${k}</option>`).join('');
    const tip = recScrollSuggest(REC.steps, index);
    return `<div class="rs-flex rs-fail rs-scroll">
    <span class="rs-fail-h">${esc(t('rec.scroll_h'))}</span>
    <select onchange="recSetScroll(${step.id}, 'dir', this.value)" aria-label="${esc(t('rec.scroll_h'))}"
            title="${esc(sc ? t('rec.scroll_why_on') : t('rec.scroll_why_off'))}">
      ${opt('', t('rec.scroll_off'))}${opt('down', t('rec.scroll_down'))}${opt('up', t('rec.scroll_up'))}
    </select>
    ${sc ? `<label>${esc(t('rec.scroll_do'))}
      <select onchange="recSetScroll(${step.id}, 'max', this.value)">${counts}</select>
      ${esc(t('rec.scroll_raz'))}</label>` : ''}
  </div>${tip ? `<div class="rs-scroll-tip">
    <span>${esc(t('rec.scroll_tip'))}</span>
    <button class="sm" onclick="recSetScroll(${step.id}, 'dir', '${tip}')">${
        esc(tip === 'up' ? t('rec.scroll_tip_up') : t('rec.scroll_tip_down'))}</button>
    <button class="sm ghost" onclick="recScrollNo(${step.id})">${esc(t('rec.scroll_tip_no'))}</button>
  </div>` : ''}`;
}

function recSetScroll(id, field, value) {
    const step = recFind(id);
    if (!step || step.kind !== 'click') return;
    if (field === 'dir') {
        if (value === 'down' || value === 'up') {
            step.scroll = {dir: value, max: (step.scroll && step.scroll.max) || REC_SCROLL_DEFAULT};
        } else {
            delete step.scroll;
        }
    } else if (field === 'max' && step.scroll) {
        const n = Math.round(Number(value));
        if (n >= 1 && n <= REC_SCROLL_MAX) step.scroll.max = n;
    }
    recRender();
    recSave();
}

/* «Не надо» — подсказка у этого шага больше не появляется. */
function recScrollNo(id) {
    const step = recFind(id);
    if (!step) return;
    step.scrollNo = true;
    recRender();
    recSave();
}

// The screen may already have changed by the time the operator edits a tap.
// Keep only recent snapshots in memory. Nothing from the tree goes into the recipe.
const recTargetFrames = new Map();
function recRememberFrame(step, dump) {
    if (!dump?.screenshot || !step.uid || REC.teach || REC.situationSession || REC.situationRuleEdit) return;
    recTargetFrames.delete(step.uid);
    recTargetFrames.set(step.uid, {serial:S.active, dump});
    if (recTargetFrames.size > 12) recTargetFrames.delete(recTargetFrames.keys().next().value);
}

function recTargetFrame(step) {
    const frame = recTargetFrames.get(step.uid);
    return frame && frame.serial === S.active && frame.dump.screenshot === step.shot ? frame.dump : null;
}

function recNoteTap(payload) {
    const node = recHit(payload.x, payload.y);
    const target = node ? REC.dump.nodes[node.target] : null;
    const selector = target && (target.selectors || [])[0];

    recMaybeAnchor();

    /* oversized — цель размером с пол-экрана. Она уникальна, поэтому раньше
       писалась как обычный click и выглядела надёжной, но на прогоне такой
       клик бьёт в центр контейнера, а не туда, куда нажимал человек.
       Координаты в этом случае честнее селектора. */
    if (!selector || selector.call !== 'click' || selector.oversized) {
        const шаг = recPush({kind: 'tap', args: {x: payload.x, y: payload.y}});
        if (REC.on && !REC.stale && REC.dump?.screenshot) {
            шаг.shot = REC.dump.screenshot;
            recRememberFrame(шаг, REC.dump);
        }
        if (selector && selector.oversized) {
            шаг.warn = 'под пальцем контейнер во весь экран — записано нажатие в точку';
        } else if (target?.idObfuscated || target?.selectors?.some(s => s.obfuscated)) {
            шаг.warn = 'У кнопки нет устойчивой подписи. Записана точка. Проверьте её перед запуском.';
        } else {
            /* Раньше это ветвление ничего не писало в warn: голые координаты —
               самый хрупкий из возможных шагов (текст и картинку с этого узла
               взять неоткуда), а сообщал об этом интерфейс только у гораздо
               более безобидного oversized-случая выше. На динамических
               списках (подсказки поиска, сетка товаров) именно такой шаг
               чаще всего и промахивается на повторном прогоне — и раньше об
               этом узнавали только после прогона, а не во время записи. */
            шаг.warn = 'элемент не распознан — записано нажатие в точку, может промахнуться';
        }
        recRender();
        recSave();
        return;
    }
    const step = recPush(recBuildClickStep(target, REC.dump, [payload.x, payload.y]));
    if (REC.on && !REC.stale) recRememberFrame(step, REC.dump);
    recCropStep(step);
}

/* Отпечаток экрана: набор опознавательных знаков его узлов. Сравнивать сами
   дампы бесполезно — таймеры, счётчики и анимации меняют их постоянно. */
function recScreenSig(dump) {
    if (!dump || !dump.nodes) return null;
    const marks = [];
    dump.nodes.forEach(node => {
        if (recIsIme(node)) return;
        const mark = node.resourceId || (node.inputField ? node.hint : node.text || node.description);
        if (mark && marks.indexOf(mark) < 0) marks.push(mark);
    });
    return marks;
}

/* Экран считается новым, если сменилась большая часть опознавательных знаков.
   Порог, а не точное равенство: на одном и том же экране всегда что-то
   плывёт — время, бейдж уведомлений, подгрузившаяся картинка. */
function recScreenChanged(sig) {
    const was = REC.lastSig;
    if (!sig || !sig.length) return false;
    if (!was || !was.length) return true;
    const общих = sig.filter(mark => was.indexOf(mark) >= 0).length;
    return 1 - общих / Math.max(sig.length, was.length) >= REC_SCREEN_DIFF;
}

/* Признаки экрана для якоря: самые надёжные однозначные селекторы.
   resourceId устойчивее текста — он не меняется от локали. */
function recAnchorFeatures(dump) {
    return recBranchEvidence(dump).any;
}

/* Поставить якорь, если экран сменился. Зовётся перед записью действия:
   якорь должен стоять ПЕРЕД первым действием на новом экране, иначе он
   проверяет экран уже после того, как по нему кликнули. */
/* Авто-проверки экрана — по желанию, по умолчанию выключены: экраны
   приложений меняются от обновления к обновлению, и проверка на каждом шаге
   роняла сценарий там, где он прошёл бы. Нужная проверка ставится руками
   («Проверка экрана»), там, где экран действительно важен. */
const REC_AUTO_ANCHOR_KEY = 'farm.recorder.autoAnchor';

function recAutoAnchorOn() {
    return !!store.get(REC_AUTO_ANCHOR_KEY, false);
}

function recAutoAnchorSet(on) {
    store.set(REC_AUTO_ANCHOR_KEY, on ? 1 : 0);
}

function recMaybeAnchor() {
    if (!REC.dump || !recAutoAnchorOn()) return;
    const sig = recScreenSig(REC.dump);
    if (!recScreenChanged(sig)) {
        if (sig) REC.lastSig = sig;
        return;
    }
    REC.lastSig = sig;
    const evidence = recBranchEvidence(REC.dump);
    const features = evidence.any;
    if (!features.length) return;  // опознать экран нечем — якорь был бы пустым
    REC.screenN += 1;
    recPush({
        kind: 'expect',
        args: {name: evidence.name && evidence.name !== t('rec.other_screen') ? evidence.name : 'screen' + REC.screenN},
        any: features,
        shot: REC.dump.screenshot,
    });
}

/* ------------------------------------------------------------- развилка */

/* «Если на экране то-то — делай то». До развилки сюжет был прямолинейным:
   сценарий шёл одним путём и падал, если экран оказывался другим. На живой
   ферме это не так — один и тот же шаг встречает то онбординг, то пейволл,
   то сразу каталог.

   Ветка описывается тем же способом, что якорь (признаки экрана), а действие
   на ней — это блок, обычный записанный сценарий. Поэтому список шагов
   остаётся плоским: развилка — один шаг, а ветвление живёт в блоках, у
   которых уже есть и защита от рекурсии, и своя правка. */

/* Ветка описывает тот экран, который сейчас на устройстве. Поэтому и первая
   ветка, и каждая следующая добавляются с него же: перейдите на телефоне к
   нужному экрану и нажмите. */
async function recBranchArm() {
    if (!S.active) {
        toast('сначала выберите телефон', 'bad');
        return null;
    }
    const serial = S.active, request = REC.editRequest, steps = REC.steps, after = REC.insertAfter;
    const pending = recLoadDump();
    const sequence = REC.dumpSeq;
    await pending;
    if (serial !== S.active || request !== REC.editRequest || steps !== REC.steps ||
        REC.insertAfter !== after || sequence !== REC.dumpSeq) return;
    if (!REC.dump) {
        toast('не удалось снять экран', 'bad');
        return null;
    }
    const arm = recBranchEvidence(REC.dump);
    if (!arm.any.length) {
        toast('Не удалось распознать экран. Дождитесь загрузки и попробуйте ещё раз.', 'bad');
        return null;
    }
    return arm;
}

/* Любой ОДИН признак может включить ветку. Не добираем до трёх общей
   навигацией, фоном открытого окна, часами или временным уведомлением. */
function recBranchEvidence(dump) {
    const nodes = dump.nodes || [];
    let modal;
    for (const n of nodes) if (n.modalRoot != null && !recIsIme(n)) modal = n.modalRoot;
    const idName = id => (id || '').split('/').pop().replace(/[_-]/g, '').toLowerCase();
    const chrome = /snackbar|bottombar|bottomnav|navigationbar|statusbar|systembar|tabbar|toast|^clock$|^navbar|^vpnmessage|^keyboard$/;
    const generic = /^(?:actionbarroot|maincontentroot|maintabcontainer|fragmenttabcontainer|toolbar|topbar|container|root|content|scrim|spacer|shadow|compose|title|header|text|icon|list|back|close|search)(?:view|layout|compose)?$/;
    const hidden = new Set(), repeated = new Set(), insideButton = new Set();
    const labels = [], ids = [], headings = [], texts = [];
    function readable(value) {
        const s = (value || '').replace(/[\u200e\u200f]/g, '').trim().replace(/\s+/g, ' ');
        if (!/\p{L}/u.test(s) || /^\d{1,2}:\d\d(?::\d\d)?\s*[ap]m$/i.test(s)) return '';
        return /^(назад|закрыть|поиск|back|close|search|navigate up)$/i.test(s) ? '' : s;
    }
    for (const n of nodes) {
        if (insideButton.has(nodes[n.parent]) || nodes[n.parent]?.clickable) insideButton.add(n);
        if (repeated.has(nodes[n.parent]) || /(?:card|item|cart|cell)\w*[_-]\d+$/i.test(n.resourceId || '')) repeated.add(n);
        if (hidden.has(nodes[n.parent]) || recIsIme(n) || n.inputField || n.password || chrome.test(idName(n.resourceId))
            || /^(android|com\.android\.systemui)$/.test(n.package)) {
            hidden.add(n);
        }
    }
    for (const n of nodes) {
        if (hidden.has(n) || repeated.has(n) || hidden.has(nodes[n.selectorNode]) || hidden.has(nodes[n.target])
            || (modal != null && n.modalRoot !== modal)) continue;
        const id = idName(n.resourceId);
        const title = /title|header|heading/.test(id);
        const nearTop = n.bounds && n.bounds[1] < .20 && !insideButton.has(n);
        const field = /searchinputfield|searchtoolbar|searchbox/.test(id);
        const text = !n.textDynamic && readable(n.text);
        const label = text || (!n.descriptionDynamic && readable(n.description));
        // Дочерняя подпись может дать имя, а селекторы её кнопки уже учтены.
        const lifted = n.target != null && n.target !== n.id;
        let stableId, exact;
        for (const sel of lifted ? [] : n.selectors || []) {
            if (sel.call !== 'click' || sel.matches !== 1 || sel.fragile || sel.dynamic || sel.obfuscated
                || /com\.android\.systemui|android:id\//.test(sel.args)) continue;
            const args = recParseArgs(sel.args);
            if (!args) continue;
            if (args.resourceId) {
                const key = idName(args.resourceId);
                if (!n.idObfuscated && !generic.test(key) && !chrome.test(key)) stableId ||= sel.args;
            } else if ((args.text && !n.textDynamic && readable(args.text))
                || (args.description && !n.descriptionDynamic && readable(args.description))) {
                exact ||= sel.args;
            }
        }
        const feature = stableId || exact;
        if (feature && !/^(?:очистить|отменить|cancel|clear|ещё|еще)$/i.test(label || '')) {
            if (title || field || (nearTop && label && !n.clickable)) headings.push(feature);
            else if (stableId || !insideButton.has(n)) (stableId ? ids : texts).push(feature);
        }
        if (label && label.length <= 48 && (title || !n.bounds || (nearTop && !n.clickable) || modal != null)) {
            const score = (title ? 8 : 0) + (feature ? 4 : 0) + (text ? 2 : 0) + (n.clickable ? 0 : 1);
            labels.push({label, score});
        }
    }
    const ranked = typeof windowMemory === 'undefined' ? ids : windowMemory.rank(dump, ids);
    const candidates = headings.length && nodes.some(n => n.bounds) ? headings : [...headings, ...ranked, ...texts];
    const any = [...new Set(candidates)].slice(0, REC_ANCHOR_MAX);
    const list = nodes.some(n => !hidden.has(n) && /(?:feed|content|catalog|product)list/.test(idName(n.resourceId)));
    const name = labels.sort((a, b) => b.score - a.score)[0]?.label ||
        (list && repeated.size ? t('rec.catalog_screen') : t('rec.other_screen'));
    return {name, any, run: ''};
}

async function recBranchHere() {
    const ветка = await recBranchArm();
    if (!ветка) return;
    REC.branchN = (REC.branchN || 0) + 1;
    const step = recPush({
        kind: 'branch',
        args: {name: 'развилка ' + REC.branchN, on_unknown: 'ask', strict: true},
        arms: [ветка],
        report: true,
        shot: REC.dump.screenshot,
    });
    REC.open = step.id;   // ветку без блока ставить незачем — раскрываем сразу
    recRender();
    toast(recFirstHint('branch',
        'Выберите действие для текущего экрана.',
        'Выберите действие для экрана.'));
}

async function recBranchAdd(id) {
    const step = recFind(id);
    if (!step) return;
    if ((step.arms || []).length >= REC_ARMS_MAX) {
        toast(`больше ${REC_ARMS_MAX} ветвей в одной развилке не читается — `
            + 'разнесите по блокам', 'bad');
        return;
    }
    const ветка = await recBranchArm();
    if (!ветка || recFind(id) !== step || step.arms.length >= REC_ARMS_MAX) return;
    const taken = new Set(step.arms.flatMap(a => a.any || []));
    ветка.any = ветка.any.filter(f => !taken.has(f));
    if (!ветка.any.length) {
        toast('Этот экран уже есть. Откройте другой экран на телефоне.', 'bad');
        return;
    }
    const baseName = ветка.name;
    let suffix = 2;
    while (step.arms.some(a => a.name === ветка.name)) ветка.name = baseName + ' ' + suffix++;
    step.arms.push(ветка);
    recRender();
    recSave();
    toast('ветка добавлена');
}

function recBranchDrop(id, index) {
    const step = recFind(id);
    if (!step || step.arms.length <= 1) {
        toast('в развилке должна остаться хотя бы одна ветка', 'bad');
        return;
    }
    step.arms.splice(index, 1);
    recRender();
    recSave();
}

// Keep focus and the insertion point while editing an arm, including long names.
// Only the heading and code preview depend on these fields.
function recBranchSyncText(step) {
    if (typeof document === 'undefined' || !document.querySelector) return;
    const row = document.querySelector(`#recSteps .rs[data-id="${step.id}"]`);
    const label = row?.querySelector('.rs-label');
    const code = row?.querySelector('.rs-code');
    if (label) label.textContent = recLabel(step);
    if (code) code.textContent = recCode(step, REC.steps.indexOf(step));
    if (typeof stepSearchSync === 'function') stepSearchSync();
}

function recBranchEdit(id, index, field, value) {
    const step = recFind(id);
    if (!step) return;
    const ветка = step.arms[index];
    if (!ветка) return;
    if (field === 'name') {
        /* Пустое имя сделало бы ветку неотличимой в коде и в журнале: по имени
           выбирается блок. Пустое поле означает «верни подсказку». */
        ветка.name = value.split('\n')[0].trim() || ('ветка ' + (index + 1));
    } else {
        ветка.run = value;
    }
    recSave();
    recBranchSyncText(step);
}

function recBranchRename(id, value) {
    const step = recFind(id);
    if (!step) return;
    step.args.name = value.split('\n')[0].trim() || 'развилка';
    recSave();
    recBranchSyncText(step);
}

function recBranchReport(id, on) {
    const step = recFind(id);
    if (!step) return;
    step.report = !!on;
    recSave();
    recBranchSyncText(step);
}

function recBranchPolicy(id, value) {
    const step = recFind(id);
    if (!step || step.kind !== 'branch') return;
    step.args.on_unknown = ['ask', 'continue', 'fail'].includes(value) ? value : 'ask';
    step.args.strict = true;
    recSave();
    recBranchSyncText(step);
}

/* Блоки — обычные сценарии. Свой же сценарий в список не попадает: вызвать
   себя из себя нельзя, ctx.run это прямо запрещает. */
function recBranchBlocks(выбран) {
    const свой = REC.edit ? REC.edit.key : null;
    const живые = (S.scenarios || []).filter(s => s.key !== свой && !s.error);
    const опции = живые
        .map(s => `<option value="${esc(s.key)}" ${s.key === выбран ? 'selected' : ''}>`
            + `${esc(s.name)}</option>`).join('');
    /* Блок мог быть удалён после записи развилки. Без этой строки select не
       нашёл бы совпадения и показал бы первый вариант — «ничего не делать», —
       то есть соврал бы: в коде остаётся ctx.run на пропавший блок, и на
       прогоне он упадёт «блок не найден». */
    const пропал = выбран && !живые.some(s => s.key === выбран)
        ? `<option value="${esc(выбран)}" selected>«${esc(выбран)}» — блок не найден</option>`
        : '';
    return `<option value="" ${выбран ? '' : 'selected'}>${esc(t('rec.next_step'))}</option>`
        + пропал + опции;
}

function recBranchEditor(step) {
    if (step.kind !== 'branch') return '';
    const arms = step.arms || [];
    const policy = step.args.on_unknown || 'continue';
    const routes = arms.map((arm, i) => {
        const features = arm.any || [];
        const remove = arms.length > 1 ? `<button type="button" class="sm ghost rs-branch-drop"
            title="Убрать ветку" aria-label="Убрать ветку ${i + 1}" onclick="recBranchDrop(${step.id}, ${i})">${recIcon('trash')}</button>` : '';
        return `<div class="rs-branch-route">
          <label>Экран ${i + 1}
            <input type="text" value="${esc(arm.name)}" placeholder="Название экрана"
                   oninput="recBranchEdit(${step.id}, ${i}, 'name', this.value)">
          </label>
          ${recIcon('right')}
          <label>Действие
            <select aria-label="Действие для экрана ${i + 1}" onchange="recBranchEdit(${step.id}, ${i}, 'run', this.value)">
              ${recBranchBlocks(arm.run)}
            </select>
          </label>
          ${remove}
          ${features.length ? `<details class="rs-branch-features">
            <summary>Признаки экрана · ${features.length}</summary>
            <ul>${features.map(args => `<li>${esc(recFeatText(args))}</li>`).join('')}</ul>
          </details>` : '<span class="rs-warn">Нет признаков экрана</span>'}
        </div>`;
    }).join('');
    return `<div class="rs-branch-form" data-policy="${esc(policy)}">
      <div class="rs-branch-matrix">
        ${recThumb(step, true)}
        <div class="rs-branch-routes">${routes}</div>
      </div>
      <div class="rs-branch-tools">
        ${arms.length < REC_ARMS_MAX ? `<button type="button" class="sm ghost" onclick="recBranchAdd(${step.id})"
            title="Откройте нужный экран на телефоне">${recIcon('plus')}Добавить текущий экран</button>` : ''}
        <details><summary>Название развилки</summary>
          <input type="text" aria-label="Название развилки" value="${esc(step.args.name || '')}"
            oninput="recBranchRename(${step.id}, this.value)">
        </details>
      </div>
      <div class="rs-branch-policy">
        <label for="branchUnknown${step.id}">${esc(t('situations.unknown_screen'))}</label>
        <select id="branchUnknown${step.id}" onchange="recBranchPolicy(${step.id},this.value);this.closest('.rs-branch-form').dataset.policy=this.value">
          ${[['ask', t('situations.ask')], ['continue', t('situations.keep_going')], ['fail', t('situations.stop_error')]].map(([value, label]) =>
            `<option value="${value}" ${policy === value ? 'selected' : ''}>${esc(label)}</option>`).join('')}
        </select>
        <label class="rs-branch-report">
          <input type="checkbox" ${step.report === false ? '' : 'checked'} onchange="recBranchReport(${step.id}, this.checked)">
          Записать в «Проблемы»
        </label>
      </div>
    </div>`;
}

/* --------------------------------------------------------------- схема */

/* Геометрия холста. Фиксированные пиксельные шаги, не проценты: карточки
   не тянутся под контент — длинная подпись обрезается многоточием (см.
   CSS), иначе рёбра, посчитанные по этим константам, разъехались бы с
   реальной высотой карточки. */
const GR_NODE_W_MIN = 190;  // узкая боковая панель: меньше подпись не читается
const GR_NODE_W_MAX = 380;  // шире карточка не нужна: подписи короче
const GR_NODE_H = 44;      // высота карточки хребта (шаг, экшен, якорь, развилка)
const GR_ARM_H = 54;       // высота карточки ветки (имя + блок/«ничего не делать»)
const GR_COL_X = 16;       // x хребта
const GR_ROW_H = 70;       // шаг между карточками хребта по вертикали
const GR_ARM_GAP = 60;     // просвет между карточкой развилки и дорожкой ветки
const GR_ARM_ROW_H = 66;   // шаг между дорожками одной развилки

/* Ширина карточки подстраивается под холст. Фиксированные 190px достались
   от узкой боковой панели: в полноэкранном режиме они оставляли 1300px
   пустоты справа, а подписи при этом резались многоточием. Ширина считается
   один раз за отрисовку и кладётся в layout — рёбра считаются из неё же,
   иначе линии разъехались бы с карточками. */
function grNodeW() {
    const host = $('recCanvas');
    /* Ширина холста в его собственных координатах: на уменьшенном масштабе
       видимого места больше, и карточки должны считаться от него, иначе
       «вписать» делало бы подписи вдвое короче, чем нужно. */
    const avail = host ? host.clientWidth / grZoom() : 0;
    if (!avail) return GR_NODE_W_MIN;
    /* 0.26 резало «Проверка экрана «scr…» на 25 символах — подписи шагов
       теперь словами, им нужно больше места. */
    /* На узком холсте (1280 рядом с экраном телефона) доля 0.36 давала
       минимальную карточку и резала подписи — там отдаём карточке больше. */
    const share = avail < 800 ? 0.6 : 0.36;
    return Math.max(GR_NODE_W_MIN, Math.min(Math.floor(avail * share), GR_NODE_W_MAX));
}
/* Цвет дорожки по индексу ветки — столько же оттенков, сколько ARMS_MAX
   в steps.py: развилка на 5 ветвей — предел и в бэкенде, и здесь. */
const GR_LANES = ['#6dc4ff', '#ffcf5c', '#ff9f6b', '#8fe3a0', '#d99bff'];

/* Раскладка холста: позиция каждой карточки хребта плюс дорожек развилки.
   Карточка без сохранённой step.pos встаёт в поток — следующей вниз по
   хребту от той точки, на которой остановилась предыдущая (в том числе
   перетащенная руками). Так ручная правка одной карточки не спорит с
   автоматической раскладкой всех, что идут после неё. */
function grLayout() {
    const pos = new Map();     // stepId -> {x, y}, карточки хребта
    const arms = new Map();    // stepId -> [{x, y}, ...], параллельно step.arms
    const nodeW = grNodeW();
    const armX = nodeW + GR_ARM_GAP;
    let y = 16;
    let maxX = GR_COL_X + nodeW;

    /* Шаг без своей позиции встаёт под предыдущим (со сдвигом по
       вложенности), а не в левую колонку: если предыдущие карточки
       перетащили вправо, новый шаг оказывался в стороне, и рамка блока
       растягивалась через весь холст. */
    let prevHere = null, prevDepth = 0;
    REC.steps.forEach(step => {
        const depth = blockDepth(step);
        const here = step.pos ? {x: step.pos[0], y: step.pos[1]}
            : prevHere ? {x: Math.max(GR_COL_X, prevHere.x + (depth - prevDepth) * GR_BLOCK_INDENT), y}
                : {x: GR_COL_X + depth * GR_BLOCK_INDENT, y};
        prevHere = here;
        prevDepth = depth;
        pos.set(step.id, here);

        let blockHeight = GR_ROW_H;
        if (step.kind === 'branch') {
            const armList = (step.arms || []).map((arm, i) => ({
                x: here.x + armX,
                y: here.y + i * GR_ARM_ROW_H,
            }));
            arms.set(step.id, armList);
            const armSpan = armList.length
                ? (armList.length - 1) * GR_ARM_ROW_H + GR_ARM_H
                : 0;
            blockHeight = Math.max(GR_ROW_H, armSpan + GR_ROW_H - GR_NODE_H);
            maxX = Math.max(maxX, here.x + armX + nodeW);
        }
        y = here.y + blockHeight;
        maxX = Math.max(maxX, here.x + nodeW);
    });

    return {pos, arms, nodeW, width: maxX + 40, height: y + 40};
}

/* Карточка шага хребта. Ручка ⠿ — отдельный элемент: тащим за неё
   (перетаскивание), а клик по телу карточки открывает шаг в списке — то
   же разделение, что у строк списка (recRow), и по той же причине:
   внутри раскрытой карточки будут поля ввода, и перетаскивание за
   произвольное место отнимало бы у них выделение текста. */
/* Иконка из спрайта frontend/icons.svg — тот же <svg class="ic"><use></svg>,
   что у обычных кнопок, только с классом gr-icon под размер карточки. */
function grIcon(id) {
    return `<svg class="ic gr-icon" aria-hidden="true"><use href="#i-${id}"/></svg>`;
}

/* Тот же спрайт, но без gr-icon: та задаёт цвет акцентом, и внутри красной
   кнопки «Удалить» значок вышел бы зелёным, споря с её смыслом. Здесь цвет
   наследуется от кнопки или строки. */
function recIcon(id) {
    return `<svg class="ic" aria-hidden="true"><use href="#i-${id}"/></svg>`;
}

/* Номер на карточке — тот же, что в «Списке»: без него два вида одного
   сюжета невозможно сопоставить глазами, а «шаг 12 упал» из журнала не с
   чем сличить на холсте. */
function grNode(step, xy, index, nodeW) {
    const [cls, iconId] = schIcon(step);
    const sel = REC.sel && REC.sel.has(step.id) ? 'sel' : '';
    /* Выделенную карточку можно тащить за любое место — едет вся группа. */
    return `<div class="gr-node ${cls} ${sel}" style="left:${xy.x}px;top:${xy.y}px;width:${nodeW}px" data-id="${step.id}"
      ${sel ? `onpointerdown="if(!event.target.closest('.gr-try'))grDragStart(event, ${step.id})"` : ''}>
      <span class="gr-grip" title="Перетащите карточку" onpointerdown="event.stopPropagation();grDragStart(event, ${step.id})">${grIcon('grip')}</span>
      <button class="gr-body" onclick="schOpenStep(${step.id})" title="Открыть шаг в списке">
        <span class="gr-n">${index + 1}</span>
        ${grIcon(iconId)}<span class="gr-label">${esc(schLabel(step))}</span>
      </button>
      <button class="gr-try" onclick="recRunStep(${index})"
              title="Проверить этот шаг на телефоне" aria-label="Проверить шаг ${index + 1}">${grIcon('play')}</button>
    </div>`;
}

/* Карточка ветки развилки: блок (кликабелен — открывает его в
   конструкторе), «ничего не делать» или «блок не найден» (пропал после
   записи развилки — молчать нельзя, иначе на прогоне ctx.run упадёт
   далеко отсюда). Позиция не хранится — считается в grLayout()
   относительно родительской развилки. */
function grArmNode(arm, index, xy, nodeW, parentId) {
    const цвет = GR_LANES[index % GR_LANES.length];
    const блок = (S.scenarios || []).find(s => s.key === arm.run);
    let inner, extra = '';
    if (!arm.run) {
        inner = '<span class="gr-arm-empty">ничего не делать</span>';
        extra = 'ghost';
    } else if (!блок) {
        inner = `<span class="gr-arm-lost">блок «${esc(arm.run)}» не найден</span>`;
        extra = 'missing';
    } else {
        inner = `<button class="gr-arm-block" onclick="schOpenBlock('${esc(arm.run)}')"
                   title="Открыть блок в конструкторе">${grIcon('external')} ${esc(блок.name)}</button>`;
    }
    return `<div class="gr-node gr-arm ${extra}" data-arm-of="${parentId}"
         style="left:${xy.x}px;top:${xy.y}px;width:${nodeW}px;border-left-color:${цвет}">
      <div class="gr-arm-name" style="color:${цвет}">${esc(arm.name)}</div>
      ${inner}
    </div>`;
}

/* Кривая между двумя точками: пологая при горизонтальной связи (развилка
   → ветка), почти прямая при вертикальной (шаг → следующий шаг). Один и
   тот же кубический безье справляется с обоими — не нужно две формулы. */
function grEdgePath(x1, y1, x2, y2, color) {
    const midX = (x1 + x2) / 2;
    return `<path d="M${x1},${y1} C${midX},${y1} ${midX},${y2} ${x2},${y2}"
      fill="none" stroke="${color}" stroke-width="2"/>`;
}

/* Рёбра холста: хребет — нейтральным цветом, дорожки развилки — цветом
   своей дорожки от развилки до карточки ветки и от карточки ветки до
   следующего шага хребта. Место слияния веток нигде не хранится отдельной
   сущностью: это просто следующий шаг в REC.steps, и все ветки рисуют
   ребро туда же — так же, как codegen.py безусловно эмитит его после
   развилки для любой сработавшей ветки. */
function grEdges(layout) {
    const parts = [];
    const nodeW = layout.nodeW;
    for (let i = 0; i < REC.steps.length; i++) {
        const step = REC.steps[i];
        const xy = layout.pos.get(step.id);
        const next = REC.steps[i + 1];

        if (step.kind === 'branch') {
            const armXY = layout.arms.get(step.id) || [];
            armXY.forEach((axy, ai) => {
                const цвет = GR_LANES[ai % GR_LANES.length];
                parts.push(grEdgePath(
                    xy.x + nodeW, xy.y + GR_NODE_H / 2,
                    axy.x, axy.y + GR_ARM_H / 2, цвет));
                if (next) {
                    const nxy = layout.pos.get(next.id);
                    parts.push(grEdgePath(
                        axy.x + nodeW, axy.y + GR_ARM_H / 2,
                        nxy.x + nodeW / 2, nxy.y, цвет));
                }
            });
        } else if (next) {
            const nxy = layout.pos.get(next.id);
            parts.push(grEdgePath(
                xy.x + nodeW / 2, xy.y + GR_NODE_H,
                nxy.x + nodeW / 2, nxy.y, '#3a4256'));
        }
    }
    return parts.join('');
}

/* Холст целиком: SVG с рёбрами под карточками (pointer-events:none — клики
   и перетаскивание обязаны доходить до карточек, не до линий), сверху —
   карточки хребта и веток. Ширина/высота — инлайн из раскладки: контейнер
   с абсолютно позиционированными детьми сам себя не размеряет, а скролл
   внешней панели (#recScheme.scroll) должен знать, докуда прокручивать. */
/* В пустом сценарии подсказываем первое действие. Импорт видео
   доступен в меню «Добавить шаг». */
function recEmptySteps() {
    return emptyBig({
        image: 'assets/illustrations/popup-guide.png',
        title: t('rec.pusto_title'),
        text: (REC.on ? t('rec.pusto_text_idet') : t('rec.pusto_text')),
    });
}

function grRender() {
    if (!REC.steps.length) {
        return recEmptySteps();
    }
    const layout = grLayout();
    const edges = grEdges(layout);
    const nodes = REC.steps.map((step, index) => {
        const xy = layout.pos.get(step.id);
        let html = grNode(step, xy, index, layout.nodeW);
        if (step.kind === 'branch') {
            const armXY = layout.arms.get(step.id) || [];
            html += (step.arms || [])
                .map((arm, i) => grArmNode(arm, i, armXY[i], layout.nodeW, step.id))
                .join('');
        }
        return html;
    }).join('');
    return `<div class="gr-canvas" style="width:${layout.width}px;height:${layout.height}px">
      <svg class="gr-edges" width="${layout.width + 90}" height="${layout.height}">${grBlockFrames(layout)}${edges}</svg>
      ${nodes}
    </div>`;
}

/* Перетаскивание карточки хребта. Не HTML5 DnD (тот снап-based — годится
   для смены порядка в списке, но не для произвольных x,y) и не глобальные
   слушатели на document — Pointer Events с setPointerCapture: элемент сам
   получает все move/up, даже если курсор уйдёт с карточки во время тяги.

   Рёбра и ветки развилки едут вместе с карточкой: на каждый кадр
   (requestAnimationFrame, не каждый pointermove — их бывает больше 60 в
   секунду) step.pos временно ставится в текущую точку, grLayout()/grEdges()
   пересчитывают только SVG и позиции веток этой карточки. Линии, которые
   стоят на месте и запрыгивают на отпускании, читались как поломка.
   Полный перерендер (recSchemeSpine) — по-прежнему на отпускании. */
function grDragStart(ev, id) {
    ev.preventDefault();
    const host = ev.target.closest('.gr-node');
    if (!host) return;
    const startX = ev.clientX, startY = ev.clientY;
    const baseLeft = host.offsetLeft, baseTop = host.offsetTop;

    host.setPointerCapture(ev.pointerId);

    /* Едет то же, что в списке (recDragBlock): отмеченная галочками пачка,
       если карточка в ней, иначе блок целиком — заголовок со всеми шагами
       внутри. Раньше ехала одна карточка, и блок рассыпался по холсту. */
    const moving = recDragBlock(id);
    const movingIds = new Set(moving.map(s => s.id));
    moving.forEach(s => {
        const el = host.parentElement.querySelector(`.gr-node[data-id="${s.id}"]`);
        if (el) el.classList.add('dragging');
    });

    /* Курсор ходит по экрану, карточка живёт в координатах сюжета: на
       масштабе 50% сдвиг мыши на 100px обязан двигать её на 200. */
    const zoom = grZoom();
    /* Ноль — левый верхний край полотна: за него карточку не пускаем,
       иначе она уезжает туда, куда холст не прокручивается. */
    const at = e => [
        Math.max(0, Math.round(baseLeft + (e.clientX - startX) / zoom)),
        Math.max(0, Math.round(baseTop + (e.clientY - startY) / zoom)),
    ];

    const step = recFind(id);
    const canvas = host.parentElement;
    const svg = canvas.querySelector('.gr-edges');
    let frame = 0, last = null;

    /* Блоки без сохранённой позиции стоят «под предыдущим», и сдвиг одного
       тянул за собой весь хвост сюжета. Перед перетаскиванием закрепляем
       текущее место каждого — двигается только тот, кого тянут. */
    const pinned = grLayout();
    REC.steps.forEach(st => {
        if (st.pos || movingIds.has(st.id)) return;
        const xy = pinned.pos.get(st.id);
        if (xy) st.pos = [xy.x, xy.y];
    });
    /* Пачка сдвигается целиком на одно смещение; за левый/верхний край не
       уходит ни одна её карточка — форма группы сохраняется. */
    const base = new Map(moving.map(s => {
        const xy = pinned.pos.get(s.id) || {x: 0, y: 0};
        return [s.id, [xy.x, xy.y]];
    }));
    const minX = Math.min(...[...base.values()].map(b => b[0]));
    const minY = Math.min(...[...base.values()].map(b => b[1]));
    const shift = e => [
        Math.max(-minX, Math.round((e.clientX - startX) / zoom)),
        Math.max(-minY, Math.round((e.clientY - startY) / zoom)),
    ];
    function applyShift(d) {
        moving.forEach(s => {
            const b = base.get(s.id);
            s.pos = [b[0] + d[0], b[1] + d[1]];
        });
    }

    /* Шаги без сохранённой позиции стоят под предыдущим (grLayout), так
       что двигаются не только тащимая карточка и её ветки — раскладку
       применяем ко всем карточкам, иначе линии разойдутся с ними. */
    function place(el, xy) {
        if (!el || !xy) return;
        el.style.left = xy.x + 'px';
        el.style.top = xy.y + 'px';
    }
    function paint() {
        frame = 0;
        if (!step || !svg) {
            place(host, {x: last[0], y: last[1]});
            return;
        }
        applyShift(last);
        const layout = grLayout();
        svg.innerHTML = grBlockFrames(layout) + grEdges(layout);
        canvas.querySelectorAll('.gr-node[data-id]').forEach(el =>
            place(el, layout.pos.get(Number(el.dataset.id))));
        layout.arms.forEach((list, parentId) => {
            const els = canvas.querySelectorAll(`[data-arm-of="${parentId}"]`);
            list.forEach((xy, i) => place(els[i], xy));
        });
    }
    let moved = false;
    /* Холст прокручивается сам, если тащить к краю; сдвиг прокрутки входит в
       смещение карточек — иначе они отставали бы от курсора. */
    const view = $('recCanvas');
    const scroll0 = view ? [view.scrollLeft, view.scrollTop] : [0, 0];
    let lastEv = null, edgeTimer = 0;
    const withScroll = e => {
        const sx = view ? view.scrollLeft - scroll0[0] : 0, sy = view ? view.scrollTop - scroll0[1] : 0;
        return {clientX: e.clientX + sx, clientY: e.clientY + sy};
    };
    function edgeScroll() {
        edgeTimer = 0;
        if (!view || !lastEv) return;
        const r = view.getBoundingClientRect(), edge = 60;
        const dx = lastEv.clientX < r.left + edge ? -12 : lastEv.clientX > r.right - edge ? 12 : 0;
        const dy = lastEv.clientY < r.top + edge ? -12 : lastEv.clientY > r.bottom - edge ? 12 : 0;
        if (!dx && !dy) return;
        view.scrollLeft += dx;
        view.scrollTop += dy;
        last = step ? shift(withScroll(lastEv)) : at(withScroll(lastEv));
        if (!frame) frame = requestAnimationFrame(paint);
        edgeTimer = requestAnimationFrame(edgeScroll);
    }
    function onMove(e) {
        if (Math.hypot(e.clientX - startX, e.clientY - startY) > 3) moved = true;
        lastEv = e;
        if (!edgeTimer) edgeTimer = requestAnimationFrame(edgeScroll);
        e = withScroll(e);
        last = step ? shift(e) : at(e);
        if (!frame) frame = requestAnimationFrame(paint);
    }
    function onUp(e) {
        host.removeEventListener('pointermove', onMove);
        host.removeEventListener('pointerup', onUp);
        if (frame) cancelAnimationFrame(frame);
        if (edgeTimer) cancelAnimationFrame(edgeTimer);
        const raw = e;
        e = Object.assign(withScroll(raw), {clientXRaw: raw.clientX, clientYRaw: raw.clientY});
        canvas.querySelectorAll('.gr-node.dragging').forEach(el => el.classList.remove('dragging'));
        /* Тащили за тело карточки — её click («открыть шаг») не нужен. */
        if (moved) {
            const swallow = c => c.stopPropagation();
            window.addEventListener('click', swallow, {capture: true, once: true});
            setTimeout(() => window.removeEventListener('click', swallow, true), 0);
        }
        /* Бросили на другую карточку — это перестановка шагов, как в списке:
           порядок выполнения меняется, схема раскладывается заново. Бросили на
           пустое место — карточка просто стоит там, куда её поставили. */
        const over = document.elementsFromPoint(e.clientXRaw, e.clientYRaw)
            .map(el => el.closest && el.closest('.gr-node[data-id]'))
            .find(el => el && !movingIds.has(Number(el.dataset.id)));
        if (step && over) {
            /* Перестановка — только если порядок шагов правда меняется.
               Вложенные карточки стоят вплотную к соседним, и при отпускании
               курсор почти всегда над соседом: «перестановка» на то же место
               сбрасывала раскладку, и карточка прыгала назад, будто не
               двигалась. Порядок тот же — карточка остаётся, куда поставили. */
            const r = over.getBoundingClientRect();
            const before = REC.steps.map(s => s.id).join();
            const parents = REC.steps.map(s => s.parent ?? null).join();
            const pos = new Map(REC.steps.map(s => [s.id, s.pos]));
            const done = recMovePack(moving, Number(over.dataset.id), e.clientYRaw < r.top + r.height / 2);
            const changed = done && (REC.steps.map(s => s.id).join() !== before
                || REC.steps.map(s => s.parent ?? null).join() !== parents);
            if (changed) {
                REC.steps.forEach(s => { delete s.pos; });
                recRender();
                recSave();
                recSchemeSpine();
                return;
            }
            REC.steps.forEach(s => { s.pos = pos.get(s.id); });
        }
        if (step) {
            applyShift(shift(e));
            recSave();
        }
        recSchemeSpine();
    }
    host.addEventListener('pointermove', onMove);
    host.addEventListener('pointerup', onUp);
}

/* Значок шага на холсте — id иконки из спрайта (frontend/icons.svg), не
   юникод-символ: значки на узлах опознают тип шага так же, как кнопки
   «Якорь экрана»/«Развилка» — одна иконка = один смысл во всём
   конструкторе, а не набор символов, которые надо запоминать отдельно. */
/* Свой значок на каждый вид шага. Раньше всё, кроме развилки, якоря и
   запуска, сводилось к одной «молнии» — а это 11 из 15 видов: тап, свайп,
   ввод текста, пауза, shell. Сюжет из восемнадцати шагов читался как
   восемнадцать одинаковых строк, и глазу не за что было зацепиться. */
const SCH_ICONS = {
    branch: ['branch', 'branch'],
    loop: ['loop', 'repeat'],
    chance: ['chance', 'dices'],
    until: ['until', 'search'],
    if_seen: ['until', 'eye'],
    if_phone: ['until', 'phone'],
    ensure_app: ['block', 'check-square'],
    break: ['block', 'stop'],
    finish: ['block', 'check'],
    budget: ['block', 'shield'],
    call: ['block', 'layers'],
    expect: ['anchor', 'crosshair'],
    launch_app: ['block', 'app'],
    stop_app: ['block', 'app-close'],
    open_url: ['block', 'external'],
    telegram_channel: ['block', 'search'],
    shell: ['block', 'terminal'],
    sleep: ['block', 'timer'],
    screenshot: ['block', 'image'],
    type: ['', 'text-input'],
    key: ['', 'key-enter'],
    unlock: ['', 'unlock'],
    swipe: ['', 'swipe'],
    long_tap: ['', 'hand'],
    double_tap: ['', 'target'],
    wait: ['until', 'history'],
    wait_gone: ['until', 'history'],
    proxy: ['block', 'plug'],
};

function schIcon(step) {
    /* «Если на экране нет» — перечёркнутый глаз, «есть» — обычный. */
    if (step.kind === 'if_seen' && step.args && step.args.negate) return ['until', 'eye-off'];
    /* У клавиши значок по её имени: «Домой» со стрелкой Enter читался как ошибка. */
    if (step.kind === 'key') {
        const by = {back: 'left', home: 'home', recents: 'layers', power: 'power',
            volume_up: 'volume-high', volume_down: 'volume-low'};
        const name = step.args && step.args.name;
        if (by[name]) return ['', by[name]];
    }
    return SCH_ICONS[step.kind] || ['', 'pointer'];   // click / tap
}

/* Подпись узла на хребте. У развилки она короче, чем в списке шагов: имена
   ветвей стоят дорожками прямо под ней, и повторять их в подписи значило бы
   дважды сказать одно и то же в двух строках подряд. */
function schLabel(step) {
    if (step.kind === 'branch') return `Развилка «${step.args.name}»`;
    return recLabel(step);
}

function schOpenStep(id) {
    recSetView('list');
    REC.open = id;
    recRender();
    const row = document.querySelector('#recSteps .rs.open');
    if (row) row.scrollIntoView({block: 'center', behavior: 'smooth'});
}

/* Блок — обычный сценарий, поэтому «открыть» значит «открыть на правку», а
   если рецепта нет (написан руками) — хотя бы выбрать его в списке. */
function schOpenBlock(key) {
    const блок = (S.scenarios || []).find(s => s.key === key);
    if (блок && блок.editable) {
        editScenario(key);
        return;
    }
    showView('scen');
    pickScenario(key);
    if (блок) toast('этот блок написан руками — правьте его в редакторе');
}

/* Знакомые системные экраны зовём по имени. Ферма подписывает преграду
   текстами, которые сумела прочитать, и для этих случаев получается
   бессмыслица: на рабочем столе это список ярлыков, на заблокированном
   экране — одни часы. Пакет знает правду, тексты — нет. */
const SCH_KNOWN = [
    [/launcher|nexuslauncher|\.home$/i, 'Рабочий стол', 'сценарий вышел из приложения'],
    [/permissioncontroller/i, 'Запрос разрешения', 'системный диалог доступа'],
    [/systemui/i, 'Системное окно', 'шторка, громкость или диалог Android'],
    [/packageinstaller/i, 'Установка приложения', 'диалог установки или обновления'],
];

/* Текст-пустышка: часы, дата, проценты заряда. Такие подписи ничего не
   говорят о том, куда уткнулся сценарий, и в заголовок их пускать нельзя. */
function schJunkText(t) {
    return /^\d{1,2}:\d{2}$/.test(t)                 // 17:02
        || /^\d{1,3}\s*%$/.test(t)                   // 84 %
        || /^[А-Яа-яA-Za-z]{2},?\s*\d{1,2}\s/.test(t); // Вс, 13 сент.
}

function schObstacleLabel(o) {
    const пакет = o.package || '';
    const известный = SCH_KNOWN.find(([re]) => re.test(пакет));
    if (известный) return {title: известный[1], hint: известный[2]};

    const тексты = (o.texts || []).filter(t => t && !schJunkText(t));
    if (тексты.length) {
        return {title: тексты.slice(0, 2).join(' · '), hint: пакет};
    }
    /* Ни одного осмысленного текста — значит опознать экран нечем, и
       честнее сказать это прямо, чем показать «17:02» как название. */
    return {title: 'Экран без читаемого текста', hint: пакет};
}


/* Схема — постоянная панель, а не модалка: растёт по мере кликов по экрану
   устройства, а не открывается по отдельной команде. Холст (grRender)
   рисуем сразу и бесплатно — он строится из REC.steps на месте. Боковая
   часть (schSide — отводы и непокрытые преграды) требует сетевого похода
   за /api/detours и обновляется реже: на переключении вида и после
   заметных изменений записи, а не на каждый клик подряд. */
function recSetView(name) {
    REC.view = name;
    $('recScheme').hidden = name !== 'scheme';
    $('recSteps').hidden = name !== 'list';
    if (typeof stepSearchSync === 'function') stepSearchSync();
    /* Масштабировать нечего, пока смотрят список: кнопки, которые ни на
       что не влияют, читаются как сломанные. */
    const zoom = $('recZoom');
    if (zoom) zoom.hidden = name !== 'scheme';
    const schSel = $('recSchemeSel');
    if (schSel) schSel.innerHTML = name === 'scheme' ? recSelBar() : '';
    document.querySelectorAll('#recViewToggle .chip[data-view]').forEach(chip => {
        const on = chip.dataset.view === name;
        chip.classList.toggle('on', on);
        chip.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    /* Пока схема была скрыта, её могли перерисовать (правка в списке) —
       тогда ширина карточек посчиталась от нулевого холста и осталась
       минимальной: ResizeObserver этого не видит, ширина-то не менялась. */
    if (name === 'scheme') {
        recSchemeSpine();
        recSchemeRefresh();
        requestAnimationFrame(grRevealContent);
    }
}

/* --------------------------------------------------- масштаб холста

   Развилка на пять веток шире любой панели: без масштаба её концы просто
   уходили за край, и «посмотреть сюжет целиком» было нечем. Масштаб —
   transform на полотне, а не пересчёт координат: карточки хранят свои
   x,y в координатах сюжета, и ни раскладка, ни рёбра о зуме не знают. */
const GR_ZOOM_MIN = 0.3;
const GR_ZOOM_MAX = 2;
const GR_ZOOM_STEP = 1.2;
const GR_FIT_PAD = 32;

function grZoom() {
    return REC.zoom || 1;
}

function grZoomSet(value, anchor) {
    const view = $('recCanvas');
    const было = grZoom();
    const стало = Math.min(GR_ZOOM_MAX, Math.max(GR_ZOOM_MIN, value));
    if (стало === было) return;
    REC.zoom = стало;

    /* Точка под курсором (или центр окна) обязана остаться на месте:
       иначе зум колесом уводит взгляд с той карточки, к которой
       присматривались. */
    let keepX = 0, keepY = 0;
    if (view) {
        keepX = anchor ? anchor.x : view.clientWidth / 2;
        keepY = anchor ? anchor.y : view.clientHeight / 2;
    }
    const worldX = view ? (view.scrollLeft + keepX) / было : 0;
    const worldY = view ? (view.scrollTop + keepY) / было : 0;

    /* Карточки считают свою ширину от видимого места (grNodeW), поэтому
       холст перерисовывается целиком, а не только масштабируется. */
    recSchemeSpine();

    if (view) {
        view.scrollLeft = worldX * стало - keepX;
        view.scrollTop = worldY * стало - keepY;
    }
}

function grZoomBy(direction) {
    grZoomSet(direction > 0 ? grZoom() * GR_ZOOM_STEP : grZoom() / GR_ZOOM_STEP);
}

/* «Вписать» никогда не увеличивает: сюжет из трёх шагов, растянутый на
   двести процентов, читается как ошибка вёрстки, а не как помощь. */
/* Где на полотне стоят карточки: после перетаскивания они бывают далеко
   от левого верхнего угла, и «вписать» по всему полотну давало мелкую
   схему в углу пустого поля. */
function grContentBox(layout) {
    const pts = [...layout.pos.values()];
    if (!pts.length) return {x: 0, y: 0, w: layout.width, h: layout.height};
    const x = Math.min(...pts.map(p => p.x)), y = Math.min(...pts.map(p => p.y));
    const r = Math.max(...pts.map(p => p.x)) + layout.nodeW + 40;
    const b = Math.max(...pts.map(p => p.y)) + GR_NODE_H + 24;
    return {x, y, w: r - x, h: b - y};
}

function grZoomFit() {
    const view = $('recCanvas');
    if (!view || !REC.steps.length) return;
    const box = grContentBox(grLayout());
    const scale = Math.min(
        (view.clientWidth - GR_FIT_PAD) / box.w,
        (view.clientHeight - GR_FIT_PAD) / box.h,
        1);
    grZoomSet(scale);
    view.scrollTo({left: Math.max(0, box.x * scale - GR_FIT_PAD / 2), top: Math.max(0, box.y * scale - GR_FIT_PAD / 2)});
}

/* «Разложить по порядку»: забыть ручные позиции — карточки встают столбиком
   по порядку шагов, рамки блоков снова ровные. Отменяется ⌘Z. */
function grAutoLayout() {
    REC.steps.forEach(s => { delete s.pos; });
    recRender();
    recSave();
    requestAnimationFrame(grZoomFit);
}

/* Открыли схему, а в окне пусто (карточки дальше видимой части) — едем к ним. */
function grRevealContent() {
    const view = $('recCanvas');
    if (!view || !REC.steps.length) return;
    const zoom = grZoom();
    const box = grContentBox(grLayout());
    const seen = box.x * zoom < view.scrollLeft + view.clientWidth && (box.x + box.w) * zoom > view.scrollLeft
        && box.y * zoom < view.scrollTop + view.clientHeight && (box.y + box.h) * zoom > view.scrollTop;
    if (!seen) view.scrollTo({left: Math.max(0, box.x * zoom - 24), top: Math.max(0, box.y * zoom - 24)});
}

function grZoomSync() {
    const label = $('btnZoomLevel');
    if (label) setText(label, Math.round(grZoom() * 100) + '%');
}

function recSchemeSpine() {
    const box = document.querySelector('#recScheme .sch-spine');
    if (!box) return;
    box.innerHTML = grRender();
    const canvas = box.querySelector('.gr-canvas');
    const zoom = grZoom();
    if (canvas) {
        canvas.style.transform = `scale(${zoom})`;
        /* Размер полотна несёт обёртка: у масштабированного элемента
           прокрутка считается по исходной ширине, и уменьшенный сюжет
           оставлял бы за собой пустую полосу в полэкрана. */
        box.style.width = Math.round(canvas.offsetWidth * zoom) + 'px';
        box.style.height = Math.round(canvas.offsetHeight * zoom) + 'px';
    } else {
        box.style.width = '';
        box.style.height = '';
    }
    grZoomSync();
}

/* Колесо с Ctrl/⌘ — масштаб, без него — обычная прокрутка холста: тот же
   уговор, что в картах и редакторах схем, переучивать незачем. */
function grWheel(ev) {
    if (!ev.ctrlKey && !ev.metaKey) return;
    ev.preventDefault();
    const view = $('recCanvas');
    const rect = view.getBoundingClientRect();
    const anchor = {x: ev.clientX - rect.left, y: ev.clientY - rect.top};
    grZoomSet(ev.deltaY < 0 ? grZoom() * GR_ZOOM_STEP : grZoom() / GR_ZOOM_STEP, anchor);
}

/* Панорама: тянем пустое место холста. Карточка тащится сама (grDragStart
   гасит событие), поэтому проверка одна — что под курсором не она. */
function grPanStart(ev) {
    const view = $('recCanvas');
    if (!view || (ev.button !== 0 && ev.button !== 1)) return;
    if (ev.target.closest('.gr-node, .zoom, .selbar')) return;
    /* Пустое место левой кнопкой — рамка выделения (как на ферме и в
       графических редакторах). Двигать холст — зажатый пробел, средняя
       кнопка или колесо/тачпад. */
    if (ev.button === 0 && !GR_SPACE.down) return grMarquee(ev, view);
    ev.preventDefault();
    const startX = ev.clientX, startY = ev.clientY;
    const baseLeft = view.scrollLeft, baseTop = view.scrollTop;

    view.setPointerCapture(ev.pointerId);
    view.classList.add('panning');

    function onMove(e) {
        view.scrollLeft = baseLeft - (e.clientX - startX);
        view.scrollTop = baseTop - (e.clientY - startY);
    }
    function onUp() {
        view.removeEventListener('pointermove', onMove);
        view.removeEventListener('pointerup', onUp);
        view.classList.remove('panning');
    }
    view.addEventListener('pointermove', onMove);
    view.addEventListener('pointerup', onUp);
}

/* Пробел зажат — левая кнопка двигает холст вместо рамки. */
const GR_SPACE = {down: false};

/* Рамка выделения: общий механизм для схемы и списка. rows(el) — элементы,
   которые можно выделить, с data-id; пересечение считаем по экранным
   прямоугольникам — масштаб холста и прокрутка в них уже учтены. Shift или
   Ctrl/Cmd — добавить к выделенному, иначе выделение заменяется. */
function recMarquee(ev, box, rows) {
    const startX = ev.clientX, startY = ev.clientY;
    const add = ev.shiftKey || ev.ctrlKey || ev.metaKey;
    const before = new Set(REC.sel);
    let mq = null, moved = false;
    const ownsPointer = e => ev.pointerId == null || e.pointerId === ev.pointerId;
    function rect(e) {
        return {l: Math.min(startX, e.clientX), t: Math.min(startY, e.clientY),
            r: Math.max(startX, e.clientX), b: Math.max(startY, e.clientY)};
    }
    function hits(r) {
        return [...rows(box)].filter(el => {
            const q = el.getBoundingClientRect();
            return q.left < r.r && q.right > r.l && q.top < r.b && q.bottom > r.t;
        });
    }
    function onMove(e) {
        if (!ownsPointer(e)) return;
        if (!moved && Math.hypot(e.clientX - startX, e.clientY - startY) < 4) return;
        if (!moved) {
            moved = true;
            mq = document.createElement('div');
            mq.className = 'marquee';
            document.body.appendChild(mq);
            document.body.classList.add('marqueeing');
        }
        const r = rect(e);
        Object.assign(mq.style, {left: r.l + 'px', top: r.t + 'px', width: (r.r - r.l) + 'px', height: (r.b - r.t) + 'px'});
        const on = new Set(hits(r).map(el => Number(el.dataset.id)));
        rows(box).forEach(el => el.classList.toggle('mq-on', on.has(Number(el.dataset.id))));
    }
    function cleanup() {
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        window.removeEventListener('pointercancel', onCancel);
        if (mq) mq.remove();
        document.body.classList.remove('marqueeing');
        rows(box).forEach(el => el.classList.toggle('mq-on', false));
    }
    function onCancel(e) {
        if (ownsPointer(e)) cleanup();
    }
    function onUp(e) {
        if (!ownsPointer(e)) return;
        cleanup();
        if (!moved) {
            /* Щелчок по пустому месту без Shift/Cmd снимает выделение — как в
               Finder. Раньше галочки оставались, и непонятно было, как их снять. */
            if (!add && REC.sel.size && !ev.target.closest('[data-id]')) {
                REC.sel = new Set();
                recRender();
            }
            return;
        }
        /* Отпустили над строкой — её click (раскрыть шаг) не нужен. */
        const swallow = c => c.stopPropagation();
        window.addEventListener('click', swallow, {capture: true, once: true});
        setTimeout(() => window.removeEventListener('click', swallow, true), 0);
        REC.sel = add ? before : new Set();
        hits(rect(e)).forEach(el => REC.sel.add(Number(el.dataset.id)));
        recRender();
    }
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onCancel);
}

function grMarquee(ev, view) {
    ev.preventDefault();
    recMarquee(ev, view, v => v.querySelectorAll('.gr-node[data-id]'));
}

/* Список: рамка тянется с полей строки (номер, пустое место справа от
   подписи) и с пустого места под шагами — не с полей ввода, кнопок и ручки. */
function recListMarquee(ev) {
    // Touch moves scroll the list; checkboxes remain the explicit selection control.
    if (ev.button !== 0 || ev.pointerType === 'touch') return;
    /* Взялись за уже выделенную строку (не за поле и не за кнопку) — это
       перенос всей выделенной группы, а не новая рамка: строку делаем
       перетаскиваемой, дальше работает обычный recDragStart/recDrop. */
    const selRow = ev.target.closest('.rs.sel[data-id]');
    if (selRow && !ev.target.closest('input, select, textarea, button, a, label, .rs-body, details')) {
        recDragArm(selRow);
        return;
    }
    if (ev.target.closest('input, select, textarea, button, a, label, .rs-grip, .rs-body, .selbar, .rs-empty, details')) return;
    const box = $('recSteps');
    if (!box) return;
    recMarquee(ev, box, b => b.querySelectorAll('.rs[data-id]'));
}

/* Боковая часть дёргает сеть — не чаще раза в 400мс, даже если recRender()
   зовётся на каждый клик подряд: иначе активная запись била бы по
   /api/detours с той же частотой, что и по экрану устройства. */
/* Панель «Всплывающие окна» живёт под списком, а не на схеме: грузим её,
   только пока она открыта — закрытую никто не читает. */
function recSchemeRefresh() {
    const side = $('recSide');
    if (!side || !side.open || !$('modal').classList.contains('on')) return;
    clearTimeout(REC.schemeTimer);
    REC.schemeTimer = setTimeout(recSchemeSideLoad, REC_REFRESH_MS);
}

function recSideOpen() {
    $('mTitle').textContent = t('situations.known');
    $('mBody').innerHTML = '<section id="recSide" class="rec-situations-dialog"><div class="sch-side-wrap"></div></section>';
    $('mActs').innerHTML = '';
    $('recSide').open = true;
    modalSheet('wide', 'situations-sheet');
    openModal();
    recSchemeSideLoad();
}

async function recSchemeSideLoad() {
    const side = document.querySelector('#recSide .sch-side-wrap');
    if (!side) return;
    const request = REC.sideRequest = (REC.sideRequest || 0) + 1;
    const serial = S.active, edit = REC.edit;
    const current = () => request === REC.sideRequest && S.active === serial && REC.edit === edit
        && side === document.querySelector('#recSide .sch-side-wrap');
    const focusedAction = side.contains(document.activeElement) ? document.activeElement.getAttribute('onclick') : null;
    /* Раскрыли впервые — сразу заготовка, а не пустой подвал на время запроса. */
    if (!side.firstElementChild) {
        side.innerHTML = '<div class="pop"><span class="sk sk-line" style="--w:40%"></span>'
            + '<span class="sk sk-line" style="--w:90%;height:52px"></span><span class="sk sk-line" style="--w:90%;height:52px"></span></div>';
    }
    const контекст = typeof POP === 'undefined' ? null : POP.context;
    const пакет = (REC.situationSession && window.SITUATION?.session?.package) || (REC.teach && REC.teach.package) || recGuessPackage()
        || (контекст && контекст.serial === S.active && контекст.scenario === (REC.edit?.key || '') ? контекст.package : '');
    let карта = {rules: [], obstacles: []};
    try {
        карта = await api('/api/detours' + (пакет ? `?package=${encodeURIComponent(пакет)}` : ''));
    } catch (e) {
        if (!current()) return;
        setHTML(side, `<div class="pop"><p role="status">Не удалось загрузить правила автозакрытия.</p>
          <button class="sm" onclick="recSchemeSideLoad()">Повторить</button></div>`);
        return;
    }
    if (!current()) return;
    /* Зовётся после каждого шага записи — тот же список не пересобираем. */
    setHTML(side, (window.situationRulesLoad ? '<div id="recSituations"></div>' : '') + popSideHtml(карта, пакет));
    if (window.situationRulesLoad) situationRulesLoad(REC.edit?.key || (REC.situationSession && window.SITUATION?.session?.scenario) || '', пакет, 'recSituations');
    if (focusedAction && document.activeElement === document.body && !$('modal').classList.contains('on')) {
        [...side.querySelectorAll('button')].find(button => button.getAttribute('onclick') === focusedAction)?.focus();
    }
}

/* Пакет берём из шага запуска приложения: отводы хранятся по пакетам, и
   показывать чужие незачем. */
function recGuessPackage() {
    const step = REC.steps.find(s => s.kind === 'launch_app');
    return step ? (step.args.package || '') : '';
}

/* ------------------------------------------------------------- обучение */

/* Сценарий упал на незнакомом экране. Условие («как узнать эту преграду»)
   ферма сняла в момент падения — устройство к этому времени уже могла
   забрать следующая задача. Человек показывает только действие: как выйти.
   Поэтому здесь мы берём слепок из задачи, а шаги пишем заново, вживую. */
async function teachDetour(jobId, file, heldAt) {
    if (window.situationTeach && Number.isFinite(heldAt)
        && (S.jobs || []).some(j => j.id === jobId && j.status === 'held' && j.held_at === heldAt)) return situationTeach(jobId, heldAt);
    // Capture the waiting episode before loading the snapshot or teaching.
    const held = (S.jobs || []).find(j => j.id === jobId && j.status === 'held'
        && Number.isFinite(heldAt) && j.held_at === heldAt
        && (!file || j.held_obstacle === file));
    const resumeAt = held && held.held_at;
    let слепок;
    try {
        /* Слепков у задачи несколько: один от падения и по одному на каждый
           экран, обойдённый вслепую. Имя приходит из тревоги. */
        const имя = file ? `?name=${encodeURIComponent(file)}` : '';
        слепок = await api(`/api/jobs/${jobId}/obstacle${имя}`);
    } catch (e) {
        toast('снимок окна недоступен: ' + e.message, 'bad');
        return;
    }
    /* Запуск ещё ждёт на этом экране — после «Сохранить» он продолжится сам. */
    if (held) { слепок.resume = jobId; слепок.resumeAt = resumeAt; }
    if (!(слепок.candidates || []).length) {
        if (held) {
            openDevice(held.serial);
            toast('экран нечем запомнить — поправьте его и нажмите «я поправил — продолжить»', 'bad');
            return;
        }
        toast('окно нечем узнать: на экране не было надёжных признаков', 'bad');
        return;
    }
    const начатьОбучение = async () => {
        if (слепок.serial && S.active !== слепок.serial) openDevice(слепок.serial);

        /* Сценарий в конструкторе не стираем: откладываем в сторону и
           вернём после «Сохранить» или «Не учить» (recUnstash). Раньше
           обучение молча выбрасывало готовые шаги. */
        recStash();
        REC.steps = [];              // учим обходить, а не дописываем чужой сценарий
        REC.params = {};
        REC.nextId = 1;
        REC.edit = null;
        REC.teach = слепок;
        recOpen(true);   // шаги уже обнулены — черновик предлагать незачем
        await recStart();
        recRender();
        const где = (слепок.texts || []).slice(0, 2).join(' · ') || слепок.package;
        recBanner(слепок.resume
            ? `запуск ждёт: ${где}. Покажите, что делать, и «Сохранить» — запуск продолжится.`
            : `учим закрывать окно: ${где}. Покажите, как закрыть, и «Сохранить автозакрытие».`);
        recSync();
    };

    начатьОбучение();
}

/* Отложить сценарий конструктора на время обучения и вернуть после. */
function recStash() {
    if (REC.on) recPause();
    REC.stash = {
        steps: REC.steps, params: REC.params, situations: REC.situations, nextId: REC.nextId, open: REC.open, edit: REC.edit,
        command: REC.command, baseWidth: REC.baseWidth, base: REC.base, savedSig: REC.savedSig,
        banner: REC.bannerMsg || '', builder: REC.builder,
    };
}

function recUnstash() {
    const st = REC.stash;
    REC.stash = null;
    if (!st) {
        REC.steps = [];
        REC.params = {};
        REC.situations = [];
        REC.open = null;
        return false;
    }
    Object.assign(REC, {steps: st.steps, params: st.params, situations: st.situations || [], nextId: st.nextId, open: st.open, edit: st.edit,
        command: st.command, baseWidth: st.baseWidth, base: st.base, savedSig: st.savedSig});
    recBanner(st.banner);
    if (window.stHistReset) stHistReset();   // ⌘Z не должен вернуть шаги обучения
    return true;
}

/* Якорь вручную. Автоматика ставит якорь только при заметной смене экрана и
   только перед кликом — а проверить, где мы находимся, бывает нужно и там,
   где она промолчала: после запуска приложения, после свайпа внутри одного
   экрана, перед длинным блоком ввода. */
async function recAnchorHere() {
    if (!S.active) {
        toast('сначала выберите телефон', 'bad');
        return;
    }
    /* Дамп мог устареть после последнего действия, а якорь описывает экран
       «прямо сейчас» — берём свежий, иначе зафиксируем прошлый экран. */
    const serial = S.active, request = REC.editRequest, steps = REC.steps, after = REC.insertAfter;
    const pending = recLoadDump();
    const sequence = REC.dumpSeq;
    await pending;
    if (serial !== S.active || request !== REC.editRequest || steps !== REC.steps ||
        REC.insertAfter !== after || sequence !== REC.dumpSeq) return;
    if (!REC.dump) {
        toast('не удалось снять экран', 'bad');
        return;
    }
    const evidence = recBranchEvidence(REC.dump);
    const features = evidence.any;
    if (!features.length) {
        toast('Не удалось распознать экран. Дождитесь загрузки и попробуйте ещё раз.', 'bad');
        return;
    }
    REC.lastSig = recScreenSig(REC.dump);   // чтобы автоматика не задвоила якорь
    REC.screenN += 1;
    const step = recPush({
        kind: 'expect',
        args: {name: evidence.name && evidence.name !== t('rec.other_screen') ? evidence.name : 'screen' + REC.screenN},
        any: features,
        shot: REC.dump.screenshot,
    });
    REC.open = step.id;   // раскрываем сразу: имя экрана осмысленно задать здесь же
    recRender();
    toast(recFirstHint('anchor',
        'Проверка экрана добавлена: сценарий сверит, что дошёл сюда. Задайте имя экрана.',
        'проверка экрана добавлена — задайте имя экрана'));
}

/* Тексты цели для слоёв «текст по дереву» и OCR: на другой прошивке или
   локали селектор не совпадёт, а подпись кнопки чаще всего та же. */
function recTexts(target) {
    if (target.keyboard) return [];
    const seen = [];
    /* Счётчик или время («125», «12:45») к следующему прогону станет другим:
       искать по нему текстом — найти чужой элемент или ничего. */
    [target.textDynamic ? '' : target.text,
        target.descriptionDynamic ? '' : target.description].forEach(raw => {
        const value = (raw || '').trim();
        if (value && seen.indexOf(value) < 0) seen.push(value);
    });
    return seen.slice(0, REC_TEXTS_MAX);
}

/* Центр рамки — последний резерв резолвера, когда не сработало ничего. */
function recPoint(bounds) {
    if (!bounds) return null;
    const round = v => Math.round(v * 1e4) / 1e4;
    return [round((bounds[0] + bounds[2]) / 2), round((bounds[1] + bounds[3]) / 2)];
}

/* Кроп цели для слоя поиска по картинке — единственный слой, работающий там,
   где дерева нет вовсе (WebView, SurfaceView, игры).

   Декодирование скриншота асинхронное, поэтому кроп досыпается в уже
   добавленный шаг: запись не должна ждать раскодирования JPEG, иначе тап
   и шаг разъедутся во времени. */
function recCropStep(step) {
    if (step.skipCrop || !step.shot || !step.bounds) return;
    const img = new Image(), shot = step.shot, bounds = step.bounds;
    img.onload = () => {
        if (step.kind !== 'click' || step.shot !== shot || step.bounds !== bounds || !REC.steps.includes(step)) return;
        const [x1, y1, x2, y2] = bounds;
        const sw = Math.round((x2 - x1) * img.naturalWidth);
        const sh = Math.round((y2 - y1) * img.naturalHeight);
        if (sw < REC_CROP_MIN_PX || sh < REC_CROP_MIN_PX) return;
        const data = recCropData(
            img, x1 * img.naturalWidth, y1 * img.naturalHeight, sw, sh, 1);
        if (!data) return;
        step.crop = data;
        recRender();
        recSave();
    };
    img.onerror = () => { /* кроп необязателен: остальные слои работают без него */ };
    img.src = step.shot;
}

/* Не влез в потолок бэкенда — режем вдвое и пробуем снова. Не помогло —
   шаг остаётся без картинки, это не ошибка записи. */
function recCropData(img, sx, sy, sw, sh, scale) {
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(sw * scale));
    canvas.height = Math.max(1, Math.round(sh * scale));
    canvas.getContext('2d').drawImage(img, sx, sy, sw, sh, 0, 0, canvas.width, canvas.height);
    const data = (canvas.toDataURL('image/png').split(',')[1] || '');
    if (data.length * 0.75 <= REC_CROP_MAX_BYTES) return data;
    return scale > 0.25 ? recCropData(img, sx, sy, sw, sh, scale / 2) : '';
}

/* Живая клавиатура шлёт по символу — иначе «qwerty» это шесть строк кода. */
/* Приложение → соцсеть раздела «Аккаунты». */
const REC_PLATFORM_PKG = {
    'com.vkontakte.android': 'vk', 'com.instagram.android': 'inst',
    'com.zhiliaoapp.musically': 'tiktok', 'com.ss.android.ugc.trill': 'tiktok',
    'org.telegram.messenger': 'tg', 'org.telegram.messenger.web': 'tg',
};

/* Во что сейчас вводят: поле в фокусе на последнем разборе экрана. Пароль —
   по признаку поля (маскированное) или по словам в его id/подсказке; логин и
   телефон — по словам. Пустая строка — обычное поле. */
function recFieldKind(node) {
    if (!node) return '';
    const words = [node.resourceId, node.hint, node.text, node.description].join(' ').toLowerCase();
    if (node.password || /pass|парол/.test(words)) return 'password';
    if (/phone|телефон|номер/.test(words)) return 'phone';
    if (/login|email|e-mail|user|логин|почт|имя польз/.test(words)) return 'login';
    return '';
}

function recNoteType(payload) {
    /* Ввод в поле логина/пароля соцсети из раздела «Аккаунты» записывается
       не текстом, а ссылкой на аккаунт телефона: пароль не попадает в
       сценарий, и тот же сценарий входит на каждом телефоне в свой аккаунт. */
    const nodes = (REC.dump && REC.dump.nodes) || [];
    const field = nodes.find(n => n.focused);
    const kind = recFieldKind(field);
    const platform = field && REC_PLATFORM_PKG[field.package];
    if (kind && platform) {
        const prev = REC.steps[REC.steps.length - 1];
        if (prev && prev.kind === 'type' && prev.args.account === platform && prev.args.field === kind
            && prev.recordedSerial === S.active) return;
        recPush({kind: 'type', args: {value: '', clear: true, account: platform, field: kind}});
        toast(recFirstHint('acc-' + kind, t('rec.iz_akkaunta_zapisano', {
            pole: REC_ACC_FIELDS[kind], set: PLATFORM_NAMES[platform]}), t('rec.iz_akkaunta_korotko', {
            pole: REC_ACC_FIELDS[kind], set: PLATFORM_NAMES[platform]})));
        return;
    }
    if (kind === 'password') {
        toast(t('rec.parol_tekstom'), 'bad');
    }
    const last = REC.steps[REC.steps.length - 1];
    if (last && last.kind === 'type' && !payload.clear && !last.args.clear
        && !last.args.account && !last.param && (last.args.method || 'auto') === (payload.method || 'auto')
        && last.recordedSerial === S.active) {
        last.args.value += payload.value;
        recRender();
        recSave();
        REC.lastAt = Date.now();
        return;
    }
    const args = {value: payload.value, clear: !!payload.clear};
    if (['keyboard','clipboard'].includes(payload.method)) args.method = payload.method;
    recPush({kind: 'type', args});
}

function recArgs(kind, p) {
    switch (kind) {
        case 'long_tap':
            return {x: p.x, y: p.y, duration: p.duration || 0.8};
        case 'swipe':
            return {x1: p.x1, y1: p.y1, x2: p.x2, y2: p.y2, duration: p.duration || 0.25,
                ...(p.path?.length ? {path:p.path.map(pair => [...pair])} : {})};
        case 'key':
            return {name: p.name};
        case 'unlock':
            return {};
        case 'launch_app':
        case 'stop_app':
            return {package: p.package};
        case 'open_url':
            return {url: p.url};
        default:
            return {};
    }
}

function recNote(payload) {
    if (!REC.on) return;
    const kind = REC_KIND[payload.type];
    if (!kind) return;

    if (kind === 'tap' && REC.dump?.nodes?.some(n => n.modalRoot != null)) {
        const hit = recHit(payload.x, payload.y);
        const choice = hit && REC.dump.nodes[hit.target]?.selectors?.[0];
        if (!choice || choice.call !== 'click' || choice.oversized || REC.stale) {
            toast('Касание пропущено в записи. Откройте окно заново и выберите кнопку или запишите «Назад».', 'bad');
            recRefreshDump();
            return;
        }
    }
    recAutoPause();
    const stale = REC.stale ? 'экран изменился — проверьте, что шаг нажимает нужное' : '';

    if (kind === 'tap') {
        recNoteTap(payload);
        /* Дописываем к предупреждению об однозначности, а не затираем его:
           устаревший дамп и неоднозначный селектор — разные беды. */
        if (stale) {
            const last = REC.steps[REC.steps.length - 1];
            last.warn = last.warn ? `${last.warn}; ${stale}` : stale;
        }
    } else if (kind === 'type') {
        recNoteType(payload);
    } else {
        recPush({kind, args: recArgs(kind, payload)});
    }
    recRefreshDump();
}

/* --------------------------------------------------- библиотека скриптов */

/* Готовые скрипты объявлены на сервере (farm/recorder/presets.py) и
   добавляются в сценарий без устройства: команды уедут на телефон только
   при запуске. Поэтому библиотека работает даже с пустой фермой. */

/* Список пакетов запрашивается один раз на устройство: adb его выдаёт секунду,
   а форма открывается часто. Сбрасывается сменой устройства в setActive(). */
async function recPackages() {
    if (REC.packages) return REC.packages;
    if (!S.active) return [];
    try {
        REC.packages = await api(`/api/devices/${S.active}/packages`);
    } catch (e) {
        REC.packages = [];
    }
    return REC.packages;
}

let recLibraryRequest = 0;
async function recLibOpen() {
    const seq = ++recLibraryRequest, steps = REC.steps, active = S.active, edit = REC.edit;
    if (!REC.lib) {
        try {
            const list = await api('/api/recorder/presets');
            if (seq !== recLibraryRequest || REC.steps !== steps || REC.edit !== edit || active !== S.active) return;
            REC.lib = list;
        } catch (e) {
            toast(e.message, 'bad');
            return;
        }
    }
    $('mTitle').textContent = t('device.dobavit_shag');
    $('mBody').innerHTML = addStepHtml(addStepPlan(recAddCtx()), REC.lib);
    $('mActs').innerHTML = `<span class="sp"></span>
        <button class="sm" onclick="closeModal()">${esc(t('modal.zakryt'))}</button>`;
    modalSheet('wide', 'addpick-sheet');
    openModal();
}

/* ------------------------------------------------------------ логика */

/* Куда встанет новый шаг — туда же, куда встала бы запись (recPush): в
   конец сюжета или за шагом «записать после этого». Отсюда — глубина и
   «внутри повтора» для выбора в addStepPlan. */
function recAddCtx() {
    const branchAllowed = !REC.teach && !REC.situationSession && !REC.situationRuleEdit;
    const prev = REC.insertAfter ? recFind(REC.insertAfter) : null;
    const probe = {parent: prev ? (blockIsHead(prev) ? prev.id : (prev.parent ?? null)) : null};
    return {
        sel: REC.sel ? REC.sel.size : 0,
        depth: blockChain(probe).length,
        depthMax: BLOCK_DEPTH_MAX,
        inLoop: recBreakInLoop(probe),
        branchAllowed,
        forkAllowed: branchAllowed,
        phone: !!S.active,
    };
}

/* Карточки «Если на телефоне» → готовые аргументы блока. Приложение
   выбирают в открывшемся блоке: без него сохранение подскажет, чего нет. */
const PHONE_CARD_ARGS = {
    phone_app: {check: 'app_installed', negate: false, package: ''},
    phone_no_app: {check: 'app_installed', negate: true, package: ''},
    phone_older: {check: 'app_older', negate: false, package: '', version: ''},
    phone_battery: {check: 'battery_below', negate: false, percent: 20},
    phone_offline: {check: 'offline', negate: false},
    phone_space: {check: 'space_below', negate: false, gb: 1},
    phone_account: {check: 'no_account', negate: false, platform: 'vk'},
};

/* Account observation uses the selected raw text node, never its clickable parent.
   Only package/resourceId are persisted; the observed login remains transient. */
function recAccountTarget(node, dump) {
    if (!node || node.password || node.idObfuscated || !node.text || !node.text.trim()) return null;
    const pkg = node.package || '', rid = node.resourceId || '';
    if (!/^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$/.test(pkg)
        || !rid.startsWith(pkg + ':id/') || !/^[A-Za-z0-9_.]+$/.test(rid.slice(pkg.length + 4))) return null;
    if ((dump?.nodes || []).filter(n => n.resourceId === rid).length !== 1) return null;
    return {package: pkg, resource_id: rid};
}

function recAccountNew(id = null) {
    const step = id == null ? null : recFind(id);
    vpOpen({title: 'Проверить аккаунт на экране', mode: 'element', rawNodes: true, noCrop: true,
        accountStepId: id, accountPlatform: step?.args.platform || '',
        side: vp => {
            const target = recAccountTarget(vp.node, vp.dump);
            const platform = vp.opts.accountPlatform || REC_PLATFORM_PKG[target?.package] || '';
            vp.opts.accountPlatform = platform;
            const options = Object.entries(PLATFORM_NAMES).map(([key, name]) =>
                `<option value="${esc(key)}" ${key === platform ? 'selected' : ''}>${esc(name)}</option>`).join('');
            return `<p>На своём профиле выберите точный логин.</p>
              <p role="status">${target ? 'Уникальный элемент выбран. Его текст не сохраняется.' : 'Нажмите на строку с вашим @логином. Выберите строку, которая встречается на экране один раз.'}</p>
              <label for="accountCheckPlatform">Платформа аккаунта</label>
              <select data-platform-picker id="accountCheckPlatform" onchange="VP.opts.accountPlatform=this.value;vpRender()"><option value="">Выберите платформу</option>${options}</select>
              <p>Сверим с полем «Логин» каждого телефона. Несовпадение или ошибка чтения остановит запуск.</p>
              <details><summary>Что проверяем</summary><p>Нужен полный уникальный логин, не имя профиля или скрытый номер. Его текст не сохраняется. Совпадение на экране не подтверждает серверную сессию.</p></details>`;
        },
        acts: vp => `<button type="button" class="primary" onclick="recAccountCommit()" ${recAccountTarget(vp.node, vp.dump) && vp.opts.accountPlatform ? '' : 'disabled'}>${vp.opts.accountStepId == null ? 'Добавить проверку' : 'Сохранить элемент'}</button>`,
    });
}

function recAccountCommit() {
    if (VP.serial !== S.active) return toast('Телефон сменился — откройте выбор элемента заново', 'bad');
    const target = recAccountTarget(VP.node, VP.dump), platform = VP.opts.accountPlatform;
    if (!target || !Object.hasOwn(PLATFORM_NAMES, platform)) return;
    const id = VP.opts.accountStepId;
    let step = id == null ? null : recFind(id);
    if (id != null && (!step || step.kind !== 'account_check')) return;
    const args = {platform, ...target, timeout: step?.args.timeout ?? 10};
    if (step) step.args = args;
    else step = recPush({kind: 'account_check', args});
    REC.open = step.id;
    closeModal();
    VP.node = null; VP.dump = null; VP.crop = '';
    recRender(); recSave();
}

function recAccountSet(id, field, value) {
    const step = recFind(id);
    if (!step || step.kind !== 'account_check') return;
    if (field === 'platform' && Object.hasOwn(PLATFORM_NAMES, value)) step.args.platform = value;
    else if (field === 'timeout') step.args.timeout = Math.max(0, Math.min(60, Number(value) || 0));
    recRender(); recSave();
}

function recAccountEditor(step) {
    if (step.kind !== 'account_check') return '';
    const a = step.args;
    const options = Object.entries(PLATFORM_NAMES).map(([key, name]) =>
        `<option value="${esc(key)}" ${key === a.platform ? 'selected' : ''}>${esc(name)}</option>`).join('');
    return `<div class="blk-ed account-check-editor"><p>${esc(t('rec.dob_profile_d'))}</p>
      <div class="account-check-field"><label for="accountPlatform${step.id}">Платформа аккаунта</label>
      <select data-platform-picker id="accountPlatform${step.id}" onchange="recAccountSet(${step.id}, 'platform', this.value)">${options}</select></div>
      <div class="account-check-field"><label for="accountTimeout${step.id}">Ждать, секунд</label>
      <input id="accountTimeout${step.id}" type="number" min="0" max="60" value="${recNum(a.timeout ?? 10)}" onchange="recAccountSet(${step.id}, 'timeout', this.value)"></div>
      <button type="button" class="sm" onclick="recAccountNew(${step.id})">${esc(t('rec.change_field'))}</button>
      <details><summary>Что проверяем</summary><p>Точный логин на собственном профиле. Серверную сессию эта проверка не подтверждает.</p>
      <p>${esc(a.package)} · ${esc(a.resource_id)}</p></details></div>`;
}

function recRevealBlock(before) {
    closeModal();
    const step = REC.open !== before && recFind(REC.open);
    if (!step || REC.view !== 'list' || typeof stepReveal !== 'function') return;
    stepSearchReset();
    stepSearchSync();
    stepReveal(step, true, true);
}

function recAddPick(key) {
    if (key === 'screen_branch') { closeModal(); return recBranchHere(); }
    if (key === 'fork') { closeModal(); return forkOpen(); }
    if (key === 'account_check') { recAccountNew(); return; }
    if (key === 'anchor') {
        closeModal();
        recAnchorHere();
        return;
    }
    if (key === 'wait' || key === 'wait_gone') {
        recWaitNew(key);
        return;
    }
    if (PHONE_CARD_ARGS[key]) {
        const before = REC.open;
        if (REC.sel && REC.sel.size) recSelBlock('if_phone');
        else recBlockNew('if_phone');
        const head = REC.open !== before ? recFind(REC.open) : null;   // отказ — прежний блок не трогаем
        if (head && head.kind === 'if_phone') {
            head.args = Object.assign({}, PHONE_CARD_ARGS[key]);
            recRender();
            recSave();
        }
        recRevealBlock(before);
        return;
    }
    if (BLOCK_KINDS[key] || key === 'if_not') {
        const kind = key === 'if_not' ? 'if_seen' : key;
        const before = REC.open;
        if (REC.sel && REC.sel.size) recSelBlock(kind);
        else recBlockNew(kind);
        if (key === 'if_not') {
            const head = REC.open !== before ? recFind(REC.open) : null;
            if (head && head.kind === 'if_seen') {
                head.args.negate = true;
                recRender();
                recSave();
            }
        }
        recRevealBlock(before);
        return;
    }
    recLogicPick(key);
}

/* Новый блок без выделения. Блоку нужен хотя бы один шаг внутри — пауза-
   заготовка, её заменяют записью («записать после этого шага») или
   удаляют. Рамку ставит recBlockWrap — те же проверки, что у выделения. */
function recBlockNew(kind) {
    /* Пустая рамка, без паузы-заготовки: её приходилось удалять руками, а
       удаление уносило весь блок. Внутри — подсказка «запишите сюда». */
    if (recInsertDepth() >= BLOCK_DEPTH_MAX) {
        toast(t('rec.slishkom_gluboko', {n: BLOCK_DEPTH_MAX}), 'bad');
        return;
    }
    const head = recPush({kind, args: BLOCK_KINDS[kind].defaults()});
    if (kind === 'until' || kind === 'if_seen') head.any = [];
    REC.open = head.id;
    /* Запись не уходит внутрь молча: туда пишет только «Записать сюда». */
    toast(recFirstHint('block-' + kind, blockAddedHint(kind), t('rec.blok_dobavlen')));
    recRender();
    recSave();
}

function recScenName(key) {
    const sc = (S.scenarios || []).find(x => x.key === key);
    return sc ? sc.name : key;
}

function recLogicPick(key) {
    if (key === 'break') {
        const step = recPush({kind: 'break', args: {}});
        closeModal();
        if (!recBreakInLoop(step)) toast(t('rec.break_vne'), 'bad');
        return;
    }
    if (key === 'finish') {
        modalSheet();
        $('mTitle').textContent = t('rec.l_finish');
        $('mBody').innerHTML = `<div class="row"><label>${esc(t('rec.kak'))}</label>
            <select id="logFinRes" class="grow">
              <option value="ok">${esc(t('rec.zakonchit_uspeh'))}</option>
              <option value="fail">${esc(t('rec.kak_oshibku'))}</option></select></div>
          <div class="row"><label>${esc(t('rec.prichina'))}</label>
            <input type="text" id="logFinWhy" class="grow" placeholder="${esc(t('rec.prichina_primer'))}"></div>`;
        $('mActs').innerHTML = `<span class="sp"></span><button class="sm" onclick="closeModal()">${esc(t('rec.otmena'))}</button>
            <button class="sm primary" onclick="recLogicFinish()">${esc(t('rec.dobavit'))}</button>`;
        return;
    }
    if (key === 'budget') {
        const step = recPush({kind: 'budget', args: {name: '', limit: 50}});
        REC.open = step.id;
        closeModal();
        recRender();
        recSave();
        toast(t('rec.potolok_dobavlen'));
        return;
    }
    if (key === 'call') {
        return recBlockOpen();
    }
}

function recLogicFinish() {
    const result = $('logFinRes').value === 'fail' ? 'fail' : 'ok';
    recPush({kind: 'finish', args: {result, reason: $('logFinWhy').value.trim()}});
    closeModal();
}

const REC_BLOCKS = {seq: 0, blocks: [], selected: '', editId: null, values: {}, owner: null, panel: null};

function recBlockAlive() {
    const owner = REC_BLOCKS.owner;
    return owner && REC_BLOCKS.panel?.isConnected && $('recBlockCatalog') === REC_BLOCKS.panel
        && $('modal')?.classList.contains('on') && owner.steps === REC.steps
        && owner.edit === REC.edit && owner.key === (REC.edit?.key || '');
}

async function recBlockOpen(editId = null, selectedKey = '') {
    const step = editId == null ? null : recFind(editId);
    if (editId != null && step?.kind !== 'call') return;
    const seq = ++REC_BLOCKS.seq;
    Object.assign(REC_BLOCKS, {blocks: [], selected: step?.args.scenario || selectedKey, editId, values: {},
        owner: {steps: REC.steps, edit: REC.edit, key: REC.edit?.key || ''}});
    if (step) REC_BLOCKS.values[step.args.scenario] = {...(step.args.params || {})};
    $('mTitle').textContent = 'Переиспользуемые блоки';
    $('mBody').innerHTML = '<div class="rec-block-catalog" id="recBlockCatalog"><p role="status">Загружаю блоки и проверку версий…</p></div>';
    $('mActs').innerHTML = '<button onclick="closeModal()">Отмена</button>';
    modalSheet('wide'); openModal();
    REC_BLOCKS.panel = $('recBlockCatalog');
    try {
        const data = await api('/api/scenarios/blocks');
        if (seq !== REC_BLOCKS.seq || !recBlockAlive()) return;
        REC_BLOCKS.blocks = (data.blocks || []).filter(b => /^[a-z][a-z0-9_]{0,47}$/.test(b.key) && b.key !== REC_BLOCKS.owner.key);
        if (REC_BLOCKS.selected && REC_BLOCKS.blocks.some(b => b.key === REC_BLOCKS.selected)) recLogicCall(REC_BLOCKS.selected);
        else recBlockList();
    } catch (error) {
        if (seq !== REC_BLOCKS.seq || !recBlockAlive()) return;
        REC_BLOCKS.panel.innerHTML = `<p role="alert">Не удалось загрузить блоки: ${esc(error.message)}</p><button onclick="recBlockOpen(${editId == null ? 'null' : Number(editId)}, '${esc(/^[a-z][a-z0-9_]{0,47}$/.test(selectedKey) ? selectedKey : '')}')">Повторить</button>`;
    }
}

function recBlockBadge(block) {
    const verified = block.verification?.state === 'verified';
    return `<span class="rb-proof${verified ? ' rb-proof-ok' : ''}">${recIcon(verified ? 'check-circle' : 'shield')}${verified ? 'Версия проверена' : 'Не проверен'}</span>`;
}

function recBlockList() {
    if (!recBlockAlive()) return;
    REC_BLOCKS.selected = '';
    REC_BLOCKS.panel.innerHTML = `<div class="rb-intro">${recIcon('layers')}<p class="rb-hint">Любой сохранённый сценарий можно использовать как блок.</p></div>
      <label class="rb-search">Найти блок<input id="recBlockSearch" type="search" placeholder="Название или задача" oninput="recBlockFilter(this.value)"></label>
      <div class="rb-list" id="recBlockList"></div>
      <p class="rb-hint">Проверьте блок на своём телефоне.</p>`;
    $('mActs').innerHTML = '<button onclick="closeModal()">Отмена</button>';
    recBlockFilter('');
}

// Generated recorder metadata is not a description of the block's purpose.
function recBlockDescription(block) {
    const description = String(block.description || '').trim();
    return /^Записано конструктором фермы(?:\s+[\d.]+)?\.?$/i.test(description) ? '' : description;
}

function recBlockStepsPreview(block) {
    const source = Array.isArray(block.steps_text) ? block.steps_text
        : (S.scenarios || []).find(item => item.key === block.key)?.steps_text;
    if (!Array.isArray(source)) return '';
    const steps = source.filter(item => item && typeof item.text === 'string' && item.text.trim());
    if (!steps.length) return '';
    const list = (items, start) => `<ol start="${start}">${items.map(item => {
        const icon = typeof galleryStepIcon === 'function' ? galleryStepIcon(item.text) : 'list-checks';
        const tone = typeof galleryStepTone === 'function' ? galleryStepTone(icon) : 'app';
        return `<li><span class="rb-step-icon" data-tone="${esc(tone)}" aria-hidden="true">${recIcon(icon)}</span><span>${esc(item.text)}</span></li>`;
    }).join('')}</ol>`;
    return `<section class="rb-preview"><h4>${recIcon('list-checks')}${esc(t('scen.what_title'))}</h4>
      ${list(steps.slice(0, 4), 1)}${steps.length > 4 ? `<details><summary>${esc(t('rec.block_more_steps', {n: steps.length - 4}))}</summary>${list(steps.slice(4), 5)}</details>` : ''}</section>`;
}

function recBlockFilter(query) {
    if (!recBlockAlive() || !$('recBlockList')) return;
    const q = String(query || '').trim().toLocaleLowerCase();
    const blocks = REC_BLOCKS.blocks.filter(b => [b.name, b.key, b.description].join(' ').toLocaleLowerCase().includes(q));
    $('recBlockList').innerHTML = blocks.length ? blocks.map(b => `<button class="rb-item" onclick="recLogicCall('${esc(b.key)}')">
      <span class="rb-item-title"><span class="rb-item-name">${recIcon(b.command ? 'terminal' : 'layers')}<b>${esc(b.name || b.key)}</b></span>${recBlockBadge(b)}</span>
      ${recBlockDescription(b) ? `<span class="rb-description">${esc(recBlockDescription(b))}</span>` : ''}
      <small>${b.command ? 'Команда' : 'Сценарий'} · ${Object.keys(b.params || {}).length} параметров${b.needs_accounts?.length ? ' · аккаунты: ' + esc(b.needs_accounts.join(', ')) : ''}</small>
      ${b.error ? `<small class="rb-error">${esc(b.error)}</small>` : ''}</button>`).join('')
        : `<p class="rb-hint" role="status">${q ? 'По этому запросу блоков нет.' : 'Других сохранённых сценариев пока нет. Сохраните сценарий, чтобы использовать его здесь.'}</p>`;
}

function recLogicCall(key) {
    if (!recBlockAlive()) return;
    const block = REC_BLOCKS.blocks.find(b => b.key === key);
    if (!block) return;
    REC_BLOCKS.selected = key;
    const values = REC_BLOCKS.values[key] || {};
    const proof = block.verification || {};
    const forms = paramSpecs(block).map(([name, spec]) => {
        const value = name in values ? values[name] : spec.default;
        return value != null && typeof value === 'object'
            ? `<label class="bulk-row">${esc(spec.label || name)}<textarea id="rbp_${esc(name)}" rows="3">${esc(JSON.stringify(value, null, 2))}</textarea></label>`
            : paramsFormHtml({params: {[name]: spec}}, values, 'rbp_');
    }).join('');
    REC_BLOCKS.panel.innerHTML = `<button class="sm" onclick="recBlockBack()">${recIcon('back')}Все блоки</button>
      <header class="rb-detail-title"><span class="rb-detail-icon">${recIcon(block.command ? 'terminal' : 'layers')}</span><div class="rb-detail-copy"><h3>${esc(block.name || key)}</h3>${recBlockBadge(block)}${recBlockDescription(block) ? `<p class="rb-description">${esc(recBlockDescription(block))}</p>` : ''}</div></header>
      <p class="rb-error" id="recBlockError" role="alert"${block.error ? '' : ' hidden'}>${esc(block.error || '')}</p>
      ${recBlockStepsPreview(block)}
      ${forms ? `<div class="rb-params">${forms}</div>` : ''}
      <details class="rb-dependencies"><summary>${esc(t('rec.block_requirements'))}</summary>
        ${proof.state === 'verified' ? `<p>Чистый запуск этой версии: ${esc(new Date(proof.finished_at * 1000).toLocaleString())}${proof.job_id ? ` · <a href="/api/jobs/${encodeURIComponent(proof.job_id)}/report.html" target="_blank" rel="noopener">Отчёт</a>` : ''}</p>` : '<p>Для текущей версии нет подтверждённого чистого запуска в доступной истории.</p>'}
        <p>Аккаунты: ${esc(block.needs_accounts?.join(', ') || 'не объявлены')}${block.accounts_complete === false ? ' · в Python-коде могут быть дополнительные требования' : ''}</p>
        ${block.dependencies?.length ? `<p>Зависимости: ${esc(block.dependencies.join(', '))}</p>` : ''}
        <p>Отметка относится к коду и зависимостям, а не к новым параметрам или совместимости приложений.</p>
      </details>`;
    $('mActs').innerHTML = `<button onclick="closeModal()">Отмена</button><button class="primary" onclick="recBlockApply()"${block.error ? ' disabled' : ''}>${REC_BLOCKS.editId == null ? 'Добавить блок' : 'Применить параметры'}</button>`;
}

function recBlockRead(block) {
    const previous = REC_BLOCKS.values[block.key] || {};
    const values = {...previous, ...paramsRead(block, 'rbp_')};
    for (const [name, spec] of paramSpecs(block)) {
        if (name === 'key' || !/^[a-z][a-z0-9_]{0,31}$/.test(name)) throw Error(`Параметр «${name}» не поддерживается вызовом блока: нужно другое имя.`);
        const prior = name in previous ? previous[name] : spec.default;
        const raw = $('rbp_' + name).value;
        if (prior != null && typeof prior === 'object') {
            try { values[name] = JSON.parse(raw); }
            catch (_) { throw Error(`Параметр «${spec.label || name}»: нужен корректный JSON.`); }
        } else if (spec.type === 'bool' || typeof prior === 'boolean') values[name] = raw === 'true';
        else if (spec.type === 'number' || typeof prior === 'number') values[name] = raw === '' ? '' : Number(raw);
        else values[name] = raw;
        if (spec.required && (values[name] == null || values[name] === '')) throw Error(`Заполните «${spec.label || name}».`);
        if (typeof values[name] === 'number' && !Number.isFinite(values[name])) throw Error(`Параметр «${spec.label || name}»: нужно число.`);
        if (typeof values[name] === 'number' && spec.min != null && values[name] < spec.min) throw Error(`Параметр «${spec.label || name}»: не меньше ${spec.min}.`);
        if (typeof values[name] === 'number' && spec.max != null && values[name] > spec.max) throw Error(`Параметр «${spec.label || name}»: не больше ${spec.max}.`);
    }
    return values;
}

function recBlockError(error) {
    const box = $('recBlockError');
    if (box) { box.textContent = error.message; box.hidden = false; }
}

function recBlockBack() {
    if (!recBlockAlive()) return;
    const block = REC_BLOCKS.blocks.find(b => b.key === REC_BLOCKS.selected);
    try { if (block) REC_BLOCKS.values[block.key] = recBlockRead(block); }
    catch (error) { return recBlockError(error); }
    recBlockList();
}

function recBlockApply() {
    if (!recBlockAlive()) return;
    const block = REC_BLOCKS.blocks.find(b => b.key === REC_BLOCKS.selected);
    if (!block || block.error) return;
    let params;
    try { params = recBlockRead(block); } catch (error) { return recBlockError(error); }
    const args = {scenario: block.key, params};
    if (REC_BLOCKS.editId != null) {
        const step = recFind(REC_BLOCKS.editId);
        if (!step || step.kind !== 'call') return;
        step.args = args; recRender(); recSave();
    } else recPush({kind: 'call', args});
    closeModal();
}

function recCallEditor(step) {
    if (step.kind !== 'call') return '';
    const names = Object.keys(step.args.params || {});
    return `<div class="rec-call-settings"><button class="sm" onclick="recBlockOpen(${step.id})">Блок и параметры…</button>
      ${names.length ? `<small>${esc(names.join(', '))}</small>` : ''}</div>`;
}

function recBlockPyValue(value) {
    if (value == null) return 'None';
    if (typeof value === 'boolean') return value ? 'True' : 'False';
    if (Array.isArray(value)) return '[' + value.map(recBlockPyValue).join(', ') + ']';
    if (typeof value === 'object') return '{' + Object.entries(value).map(([k, v]) => `${JSON.stringify(k)}: ${recBlockPyValue(v)}`).join(', ') + '}';
    return JSON.stringify(value);
}

function recBreakInLoop(step) {
    const byId = blockById();
    return blockChain(step, byId).some(id => ['loop', 'until'].includes(byId.get(id).kind));
}

function recLibPick(index) {
    const preset = REC.lib[index];
    if (['home','back','recent_apps','next_field','enter','snapshot_back'].includes(preset.key) && (preset.inputs || []).every(input => input.name === 'repetitions')) {
        recLibAdd(preset, {repetitions: '1'});
        return;
    }
    if (!(preset.inputs || []).length) {
        recLibAdd(preset, {});
        return;
    }
    modalSheet();
    $('mTitle').textContent = preset.title;
    const appInputs = preset.inputs.filter(input => input.packages);
    const phones = (S.devices || []).filter(device => device.online);
    const requestedPhone = S.active || (S.selected?.size === 1 ? [...S.selected][0] : '');
    const phone = requestedPhone ? phones.find(device => device.serial === requestedPhone)?.serial || ''
        : phones.length === 1 ? phones[0].serial : '';
    const phoneChoice = appInputs.length ? `<div class="rec-lib-field"><label for="recLibPhone">Приложения с телефона</label>
      <select class="grow" id="recLibPhone"><option value=""${phone ? '' : ' selected'}>${phones.length ? 'Выберите телефон' : 'Нет подключённых телефонов'}</option>
        ${phones.map(device => `<option value="${esc(device.serial)}"${device.serial === phone ? ' selected' : ''}>${esc(device.name || device.serial)}</option>`).join('')}</select></div>` : '';
    const search = preset.key === 'search_enter';
    const plan = search ? 'Сначала добавьте нажатие на поле поиска. Эта команда введёт запрос и нажмёт Enter.' : preset.desc;
    $('mBody').innerHTML = `<p class="lib-plan">${esc(plan)}</p>` + phoneChoice + preset.inputs.map(input => input.choices ? `
      <div class="rec-lib-field"><label for="lib_${esc(input.name)}">${esc(input.label)}</label>
        <select class="grow" id="lib_${esc(input.name)}">${Object.entries(input.choices).map(([v, label]) =>
            `<option value="${esc(v)}">${esc(label)}</option>`).join('')}</select>
      </div>` : input.packages ? `
      <div class="rec-lib-field"><label for="lib_${esc(input.name)}_select">${esc(input.label)}</label>${appPickHtml('lib_' + input.name, input.default, null, preset.key !== 'ensure_app')}</div>` : `
      <div class="rec-lib-field"><label for="lib_${esc(input.name)}">${esc(input.label)}</label>
        <input type="${input.number ? 'number' : 'text'}" step="${input.integer ? '1' : 'any'}"${input.integer ? ` min="${esc(input.min)}" max="${esc(input.max)}"` : ''} class="grow"
               id="lib_${esc(input.name)}" placeholder="${esc(input.hint || '')}"
               value="${esc(input.default ?? '')}"
               onkeydown="if(event.key==='Enter')recLibSubmit(${index})">
      </div>${search && input.name === 'query' ? addStepTextOptions({clear:true}) : ''}`).join('') + '<p id="libError" role="alert" hidden></p>';
    if (search) addStepBindTextOptions();
    $('mActs').innerHTML = `<button class="sm" onclick="recLibOpen()">← ${esc(t('rec.dob_nazad'))}</button>`
        + '<span class="sp"></span>'
        + `<button class="primary" onclick="recLibSubmit(${index})">Добавить</button>`;
    preset.inputs.filter(i => i.packages).forEach(i => {
        const select = $('lib_' + i.name)?.querySelector('select');
        if (select) select.id = 'lib_' + i.name + '_select';
    });
    const first = recLibField(preset.inputs[0]);
    if (first) first.focus();
    const phoneSelect = $('recLibPhone');
    if (appInputs.length && phoneSelect) phoneSelect.onchange = () => {
        if ($('recLibPhone') !== phoneSelect) return;
        appInputs.forEach(input => appPickFill('lib_' + input.name, phoneSelect.value));
    };
    appInputs.forEach(input => appPickFill('lib_' + input.name, phone));
}

function recLibField(input) {
    const el = $('lib_' + input.name);
    return input.packages ? el?.querySelector('select:not([hidden]), input:not([hidden])') : el;
}

function recLibValueError(input, value) {
    if (input.number && !input.integer && value !== '' && value != null
        && (!Number.isFinite(Number(value)) || Number(value) < 0)) return t('rec.invalid_number');
    if (!input.integer) return '';
    const text = String(value ?? '').trim(), number = Number(text);
    return /^[0-9]{1,6}$/.test(text) && Number.isSafeInteger(number) && number >= input.min && number <= input.max
        ? '' : `${input.label}: целое число от ${input.min} до ${input.max}`;
}

function recLibSubmit(index) {
    const preset = REC.lib[index];
    const values = {};
    for (const input of preset.inputs) {
        const value = input.packages ? appPickValue('lib_' + input.name)
            : ($('lib_' + input.name).value || '').trim();
        const message = !value && !input.optional ? t('rec.required_field', {name: input.label}) : recLibValueError(input, value);
        if (message) {
            const field = recLibField(input), error = $('libError');
            if (error) { error.hidden = false; error.textContent = message; }
            if (field) {
                field.setAttribute('aria-invalid', 'true');
                field.setAttribute('aria-describedby', 'libError');
                field.focus();
            }
            toast(message, 'bad');
            return;
        }
        recLibField(input)?.removeAttribute('aria-invalid');
        recLibField(input)?.removeAttribute('aria-describedby');
        // Пробелы в начале и конце могут разделять части запроса. Обязательность проверяем выше.
        const literal = !input.packages && preset.steps.some(step => step.kind === 'type'
            && step.args?.value === '{' + input.name + '}');
        values[input.name] = literal ? $('lib_' + input.name).value : value;
    }
    if (values.lo != null && values.hi != null && Number(values.hi) < Number(values.lo)) {
        const error = $('libError');
        error.hidden = false;
        error.textContent = t('rec.range_error');
        $('lib_hi').focus();
        return;
    }
    if (preset.key === 'search_enter') {
        const options = addStepReadTextOptions();
        const steps = preset.steps.map(step => step.kind === 'type'
            ? {...step, args:{...step.args, ...options}} : step);
        recLibAdd({...preset, steps}, values);
    } else recLibAdd(preset, values);
}

/* Та же подстановка, что presets.fill на сервере: {имя} → значение формы. */
function recFill(preset, values) {
    values = {...Object.fromEntries((preset.inputs || []).filter(i => i.default != null).map(i => [i.name, i.default])), ...values};
    for (const input of preset.inputs || []) {
        const error = recLibValueError(input, values[input.name]);
        if (error) throw Error(error);
    }
    const filled = preset.steps.map(step => ({
        kind: step.kind,
        args: Object.fromEntries(Object.entries(step.args).map(([key, raw]) => {
            let value = raw;
            if (typeof value === 'string') {
                // Подставляем только исходные метки. Текст пользователя может сам содержать {second}.
                value = value.replace(/\{([a-z][a-z0-9_]*)\}/g, (token, key) =>
                    Object.hasOwn(values, key) ? String(values[key]) : token);
            }
            return [key, value];
        })),
    }));
    if ((preset.inputs || []).some(input => input.name === 'repetitions') && Number(values.repetitions) > 1) {
        filled.unshift({kind: 'loop', args: {span: filled.length, times: Number(values.repetitions)}});
    }
    return filled;
}

// Подготовить пробу только что добавленного фрагмента. Запуск остаётся явным.
function recLibraryTrial(added) {
    if (!REC.on || !added.length || REC.steps.at(-1) !== added.at(-1)
        || added.some(step => step.parent != null) || typeof recRunOpen !== 'function') return;
    const serial = S.active, capture = REC.capture, list = REC.steps;
    const start = list.length - added.length;
    return {label:'Проверить шаги', onClick() {
        if (S.view !== 'device' || !REC.on || serial !== S.active || REC.capture !== capture
            || list !== REC.steps || list.length !== start + added.length
            || added.some((step,i) => list[start+i] !== step)) {
            return toast('Запись изменилась. Выберите шаг в панели проверки.', 'bad');
        }
        if (capture?.pending || capture?.stopping || REC.runStarting || REC.run?.active) {
            return toast('Дождитесь завершения текущего действия.', 'bad');
        }
        recPause();
        recRunOpen();
        if (!REC.runOpen || !$('runFrom') || !$('runOnly')) return;
        $('runFrom').value = String(start);
        $('runOnly').checked = added.length === 1;
        stRunNote(true);
        $('btnRunGo')?.focus?.();
    }};
}

function recLibAdd(preset, values) {
    let steps;
    try { steps = recFill(preset, values); }
    catch (error) { toast(error.message, 'bad'); return; }
    const depth = recInsertDepth(), open = [];
    /* Проверяем всю пачку по span до первого recPush: отказ атомарный. */
    for (let i = 0; i < steps.length; i++) {
        while (open.length && i > open[open.length - 1]) open.pop();
        if (!blockIsHead(steps[i])) continue;
        if (depth + open.length + 1 > BLOCK_DEPTH_MAX) {
            toast(t('rec.slishkom_gluboko', {n: BLOCK_DEPTH_MAX}), 'bad');
            return;
        }
        open.push(i + (Number(steps[i].args.span) || 0));
    }
    const added = steps.map(step => recPush(step, {fromLibrary:true}));
    /* span относится только к пачке пресета, не к уже правленному сценарию.
       Верхний уровень пачки остаётся в блоке места вставки. */
    recBlocksFromSpan(added, added[0]?.parent ?? null);
    if (added.length === 1 && added[0].kind === 'swipe') REC.open = added[0].id;
    recRender();
    recSave();
    addStepRecentPush(preset.key);
    closeModal();
    if (typeof stepReveal === 'function' && REC.view === 'list') {
        stepSearchReset();
        stepSearchSync();
        stepReveal(added[0],true,true);
    }
    toast(REC.on ? 'Добавлено в сценарий. На телефоне пока не выполнено.' : `Добавлено · ${preset.title}`, 'ok', recLibraryTrial(added));
}

/* ------------------------------------------------------------------ список */

function recFind(id) {
    return REC.steps.find(step => step.id === Number(id));
}

function recNum(value) {
    return String(Math.round(Number(value) * 1000) / 1000);
}

/* Запасные селекторы шага click: надёжные альтернативы выбранному. Уезжают
   на сервер и превращаются в ctx.click_any — на другой прошивке или локали
   основной селектор может не совпасть, цепочка спасает прогон. */
function recFallbacks(step) {
    if (step.kind !== 'click' || !step.selector) return [];
    /* step.or — выбор человека («или по id, или по тексту»), включая свои
       варианты. Пока его нет, берём надёжные альтернативы из дампа. */
    if (Array.isArray(step.or)) return step.or.filter(args => args !== step.selector.args).slice(0, REC_OR_MAX);
    if (!step.alts) return [];
    // Unknown counts belong to saved recipes. Preserve these and manual
    // alternatives, but don't add a known multi-match fallback automatically.
    return step.alts
        .filter(alt => alt.call === 'click' && !alt.fragile && !alt.dynamic && !alt.oversized
            && (alt.matches == null || alt.matches === 1) && alt.args !== step.selector.args)
        .map(alt => alt.args)
        .slice(0, 3);
}

/* Повторяет таблицу генерации из farm/recorder/codegen.py — это предпросмотр
   строки прямо в списке, полный текст файла всё равно собирает сервер. */
/* Какие запасные слои записались у шага. Порядок — как их пробует резолвер. */
function recLayers(step) {
    const out = [];
    if (step.texts && step.texts.length) out.push(t('rec.sloy_tekst'));
    if (step.crop) out.push(t('rec.sloy_kartinka'));
    /* С местом поиска точка считается от него (point_rel); без смещения
       старая точка экрана для тапа не берётся — слоя нет. */
    if (step.within || step.near ? step.point_rel : step.point) out.push(t('rec.sloy_tochka'));
    return out;
}

function recCode(step, index) {
    const a = step.args;
    if (step.kind === 'account_check') return `ctx.check_account_screen(${JSON.stringify(a.platform)}, package=${JSON.stringify(a.package)}, resource_id=${JSON.stringify(a.resource_id)}, timeout=${a.timeout ?? 10}, step_id=${JSON.stringify(String(index + 1))})`;
    if (blockIsHead(step)) return blockCode(step);
    /* Зеркалит codegen._branch: единственный шаг, который занимает больше
       одной строки, — ветвление и есть несколько строк. */
    if (step.kind === 'branch') {
        const хвост = [];
        if (a.timeout != null) хвост.push(`timeout=${recNum(a.timeout)}`);
        if (step.report === false) хвост.push('report=False');
        if (a.on_unknown != null) хвост.push(`on_unknown=${JSON.stringify(a.on_unknown)}`);
        if (a.strict || a.on_unknown != null) хвост.push('strict=True');
        const ветви = (step.arms || []).map(arm =>
            `    ${JSON.stringify(arm.name)}: [`
            + (arm.any || []).map(args => `dict(${args})`).join(', ') + '],').join('\n');
        const блоки = (step.arms || []).filter(arm => arm.run).map(arm =>
            `if ветка == ${JSON.stringify(arm.name)}:\n    ctx.run(${JSON.stringify(arm.run)})`
        ).join('\n');
        return 'ветка = ctx.which_screen({\n' + ветви + '\n}'
            + (хвост.length ? ', ' + хвост.join(', ') : '') + ')'
            + (блоки ? '\n' + блоки : '');
    }
    if (step.kind === 'expect') {
        return `ctx.expect_screen(${JSON.stringify(a.name)}, any=[`
            + (step.any || []).map(args => `dict(${args})`).join(', ') + '])';
    }
    if (step.kind === 'click') {
        const fallbacks = recFallbacks(step);
        const chain = [step.selector.args].concat(fallbacks);
        /* Место поиска — хвостом к любому из трёх вызовов (codegen: место). */
        const место = step.within ? [`within=dict(${step.within})`]
            : step.near ? [`near=dict(${step.near})`] : [];
        if (step.scroll) место.push(`scroll_until=("${step.scroll.dir}", ${step.scroll.max})`);
        /* Зеркалит ветку click в farm/recorder/codegen.py: что здесь видно,
           то и попадёт в файл. Расхождение читалось бы как враньё. */
        if ((step.texts && step.texts.length) || step.crop || step.point
            || (step.point_rel && (step.within || step.near))) {
            const parts = ['sel=[' + chain.map(args => `dict(${args})`).join(', ') + ']'];
            if (step.texts && step.texts.length) {
                parts.push('text=[' + step.texts.map(t => JSON.stringify(t)).join(', ') + ']');
            }
            if (step.crop) parts.push(`img=${JSON.stringify(recAssetName(index || 0))}`);
            if (step.point) parts.push(`at=(${recNum(step.point[0])}, ${recNum(step.point[1])})`);
            if (step.point_rel && (step.within || step.near)) {
                parts.push(`at_rel=(${recNum(step.point_rel[0])}, ${recNum(step.point_rel[1])})`);
            }
            return 'ctx.click_target(' + parts.concat(место).join(', ') + ')';
        }
        if (fallbacks.length) {
            return 'ctx.click_any(' + chain.map(args => `dict(${args})`).concat(место).join(', ') + ')';
        }
        return `ctx.click(${[step.selector.args].concat(место).join(', ')})`;
    }

    if (step.kind === 'budget') {
        const parts = [JSON.stringify(a.name), String(a.limit)];
        if (a.platform) parts.push(`platform=${JSON.stringify(a.platform)}`);
        return `ctx.budget(${parts.join(', ')})`;
    }

    if (step.kind === 'ensure_app') {
        const parts = [step.param ? `ctx.params[${JSON.stringify(step.param)}]` : JSON.stringify(a.package)];
        if (a.min_version) parts.push(`min_version=${JSON.stringify(a.min_version)}`);
        if (a.install === false) parts.push('install=False');
        return `ctx.ensure_app(${parts.join(', ')})`;
    }

    if (step.kind === 'telegram_channel') return `ctx.open_telegram_channel(${step.param ? `ctx.params[${JSON.stringify(step.param)}]` : JSON.stringify(a.channel || '')})`;

    if (step.kind === 'double_tap') return `ctx.double_tap(${recNum(a.x)}, ${recNum(a.y)})`;
    if (step.kind === 'wait' || step.kind === 'wait_gone') {
        const цель = (step.any || []).map(x => `dict(${x})`).join(', ');
        /* Те же имена и значения по умолчанию, что у farm/recorder/codegen.py:
           предпросмотр не должен показывать код, которого сервер не напишет. */
        const метод = step.kind === 'wait' ? 'wait_for' : 'wait_for_gone';
        const тут = a.on_fail && a.on_fail !== 'fail' ? `, on_fail=${JSON.stringify(a.on_fail)}` : '';
        return `ctx.${метод}([${цель}], timeout=${recNum(a.timeout ?? 20)}${тут})`;
    }
    if (step.kind === 'proxy') return a.off ? 'ctx.proxy_off()' : `ctx.use_proxy(${JSON.stringify(a.account || '')})`;
    if (step.kind === 'sleep' && !step.param && a.seconds_max != null && Number(a.seconds_max) > Number(a.seconds)) {
        return `ctx.sleep_between(${recNum(a.seconds)}, ${recNum(a.seconds_max)})`;
    }
    const key = REC_VALUE_KEY[step.kind];
    if (key) {
        const value = step.param
            ? `ctx.params["${step.param}"]`
            : (step.kind === 'sleep' ? recNum(a.seconds) : JSON.stringify(a[key] ?? ''));
        if (step.kind === 'type') {
            /* Пароль из аккаунта не через ctx.phrase: скобка в пароле — знак
               пароля. Варианты разворачиваются на прогоне, а не здесь. */
            const src = a.account ? `ctx.account("${a.account}")["${a.field}"]`
                : (!step.param && phrCount(a.value) > 1) ? `ctx.phrase(${value})` : value;
            const method = !a.account && ['keyboard','clipboard'].includes(a.method)
                ? ', method=' + JSON.stringify(a.method) : '';
            return `ctx.type(${src}${a.clear ? ', clear=True' : ''}${method})`;
        }
        if (step.kind === 'screenshot' && !a.name && !step.param) return 'ctx.screenshot()';
        return `ctx.${step.kind}(${value})`;
    }

    switch (step.kind) {
        case 'break':
            return 'break';
        case 'finish':
            return a.result === 'fail'
                ? `ctx.fail(${JSON.stringify(a.reason || 'сценарий остановлен шагом')})`
                : `ctx.finish(${JSON.stringify(a.reason || '')})`;
        case 'call':
            return `ctx.run(${JSON.stringify(a.scenario)}${Object.keys(a.params || {}).length ? ', **' + recBlockPyValue(a.params) : ''})`;
        case 'tap':
            return `ctx.tap(${recNum(a.x)}, ${recNum(a.y)})`;
        case 'long_tap':
            return `ctx.long_tap(${recNum(a.x)}, ${recNum(a.y)}, ${recNum(a.duration ?? 0.8)})`;
        case 'swipe':
            return `ctx.swipe(${recNum(a.x1)}, ${recNum(a.y1)}, `
                + `${recNum(a.x2)}, ${recNum(a.y2)}, ${recNum(a.duration ?? 0.25)}${a.path?.length ? ', path=' + JSON.stringify(a.path) : ''})`;
        case 'key':
            return `ctx.key(${JSON.stringify(a.name)})`;
        default:
            return `ctx.${step.kind}()`;
    }
}

/* Предупреждение видно всегда — это повод вмешаться. Подтверждение («из
   файла», «✓ уникален») — только у раскрытого шага: под каждым вторым
   кликом оно давало зелёную строку, которая ничего не требует, но тянет на
   себя внимание сильнее самой подписи шага. */
function recFixTarget(id) {
    const step = recFind(id);
    if (!step || !REC.on || step !== REC.steps.at(-1)) return;
    if (!recTargetFrame(step)) return recToggle(id);
    howPick(id, 'button', false, true);
}

function recMark(step, open) {
    const warning = step.warn ? `<div class="rs-warn">⚠ ${esc(step.warn)}</div>` : '';
    if (!open && REC.on && ['tap','click'].includes(step.kind) && step === REC.steps.at(-1)) {
        const name = step.kind === 'tap' ? 'Нажатие в точку' : recFeatText(step.selector.args);
        const fix = step.shot && !REC.teach && !REC.situationSession && !REC.situationRuleEdit;
        return warning + `<button type="button" class="rec-just-picked" onclick="${fix ? 'recFixTarget' : 'recToggle'}(${step.id})">${recIcon('crosshair')}<span>${esc(name)}</span>Исправить</button>`;
    }
    return warning;
}

/* Признак поиска словами: description="Закрыть" → по подписи «Закрыть».
   Сырой вызов ctx.click(resourceId=…) человеку ничего не говорит. */
const REC_FEAT = {
    text: 'по тексту', textContains: 'по части текста', description: 'по подписи',
    descriptionContains: 'по части подписи', resourceId: 'по внутреннему имени',
    resourceIdMatches: 'по внутреннему имени',
    className: 'по типу элемента', packageName: 'в приложении', index: 'по номеру', instance: 'по номеру',
};

function recFriendlyTarget(id) {
    const key = String(id || '').split('/').pop().replace(/[_-]/g, '').toLowerCase();
    if (/^(?:searchinputfield(?:placeholder)?|searchbox|searchfield|searchbar|searchtoolbar)$/.test(key))
        return t('rec.search_field');
    return '';
}

function recFeatText(args) {
    const parts = [];
    String(args || '').replace(/(\w+)\s*=\s*(?:"([^"]*)"|(\S+?))(?=,|$)/g, (m, k, q, v) => {
        let val = q != null ? q : v;
        if (k === 'resourceIdMatches') val = val.replace(/^\.\*\//, '').replace(/\$$/, '').replace(/\\(.)/g, '$1');
        if (k === 'resourceId' && !recDebugMode() && recFriendlyTarget(val)) {
            parts.push(recFriendlyTarget(val));
            return m;
        }
        if (k === 'resourceId' || k === 'resourceIdMatches') val = val.split('/').pop().replace(/_/g, ' ');
        if (k === 'className') val = val.split('.').pop();
        /* instance считается с нуля: instance=1 — второй по счёту. */
        if (k === 'instance' && /^\d+$/.test(val)) {
            parts.push(t('rec.feat_nomer', {k: Number(val) + 1}));
            return m;
        }
        parts.push(`${REC_FEAT[k] || k} «${val}»`);
        return m;
    });
    return parts.join(' и ') || String(args);
}

const REC_OR_MAX = 3;   // = MAX_FALLBACKS в backend/farm/recorder/steps.py
const REC_OR_KINDS = ['resourceId', 'text', 'textContains', 'description', 'descriptionContains'];

function recOrKindName(k) {
    return k === 'resourceId' ? t('rec.feat_id') : k === 'text' ? t('rec.feat_text')
        : k === 'textContains' ? t('rec.feat_text_contains') : k === 'description' ? t('rec.feat_podpis')
            : t('rec.feat_opisanie');
}

/* «Как искать»: основной способ (радио) и «или так» — запасные (галочки).
   Шаг нажмёт первое, что найдёт: «или по id like_button, или по тексту
   «Нравится»». Свой вариант дописывается руками — на другой прошивке у
   кнопки бывает другой текст, а записать его с этого телефона нельзя. */
function recTargetMethods(step) {
    const choices = (step.alts || []).map((alt, index) => ({alt, index}))
        .filter(({alt}) => alt.call === 'click' && !alt.oversized);
    if (choices.length < 2) return '';
    return `<fieldset class="rec-methods">
        <legend>По чему искать</legend>
        ${choices.map(({alt, index}) => {
            const checked = step.selector.args === alt.args;
            const scoped = checked && (step.within || step.near);
            const note = scoped ? 'С ориентиром' : alt.nth ? `${alt.nth[0]}-й из ${alt.nth[1]}`
                : alt.dynamic ? 'Может измениться' : alt.matches > 1 ? `Совпадений · ${alt.matches}`
                : alt.fragile || alt.obfuscated ? 'Ненадёжно' : alt.matches === 1 ? 'Одно совпадение' : '';
            return `<label class="${!scoped && (alt.nth || alt.dynamic || alt.fragile || alt.obfuscated || alt.matches > 1) ? 'risky' : ''}">
              <input type="radio" name="sel${step.id}" ${checked ? 'checked' : ''} onchange="recPickSelector(${step.id}, ${index})">
              <span>${esc(recFeatText(alt.args))}${note ? `<small>${esc(note)}</small>` : ''}</span>
            </label>`;
        }).join('')}
    </fieldset>`;
}

function recAlts(step, showMain = true) {
    if (step.kind !== 'click' || !step.selector) return '';
    const main = step.selector.args;
    const alts = step.alts || [];
    const picked = recFallbacks(step);
    /* Координаты — не способ поиска, а последний слой шага (step.point):
       основной селектор click обязан быть вызовом click, иначе сохранение
       получит 400. Индекс в alts сохраняем — по нему recPickSelector
       берёт вариант. */
    const choices = alts.map((alt, index) => ({alt, index})).filter(c => c.alt.call === 'click');
    const radios = choices.length > 1 ? choices.map(({alt, index}) => `
      <label><input type="radio" name="sel${step.id}" ${alt.args === main ? 'checked' : ''}
             onchange="recPickSelector(${step.id}, ${index})">
        <span>${esc(recFeatText(alt.args))}</span>
        <span class="${alt.matches === 1 && !alt.dynamic ? 'rs-sel-ok' : 'rs-sel-bad'}">${esc(recSelMark(alt))}</span></label>`).join('') : `
      <span class="rs-feat">${esc(recFeatText(main))}</span>`;
    const others = [...new Set([...alts.filter(a => a.call === 'click' && !a.fragile && !a.dynamic).map(a => a.args), ...picked])]
        .filter(args => args !== main);
    const full = picked.length >= REC_OR_MAX;
    const checks = others.map(args => {
        const on = picked.includes(args);
        return `<label><input type="checkbox" ${on ? 'checked' : ''} ${!on && full ? 'disabled' : ''}
             onchange="recOrToggle(${step.id}, this.dataset.args, this.checked)" data-args="${esc(args)}">
        <span>${esc(recFeatText(args))}</span></label>`;
    }).join('');
    return `<div class="rs-alts">${showMain ? esc(t('rec.kak_iskat_dvoetochie')) + radios : ''}
      ${recScopeHtml(step)}
      <span class="rs-alts-k">${esc(t('rec.ili_tak'))}</span>${checks}
      ${full ? `<span class="dim">${esc(t('rec.ili_maks', {n: REC_OR_MAX}))}</span>` : `<div class="rs-or-add">
        <select id="orKind${step.id}" aria-label="${esc(t('rec.kak_iskat'))}">${REC_OR_KINDS.map(k =>
            `<option value="${k}">${esc(recOrKindName(k))}</option>`).join('')}</select>
        <input type="text" id="orVal${step.id}" placeholder="${esc(t('rec.svoy_variant'))}"
               onkeydown="if(event.key==='Enter')recOrAdd(${step.id})">
        <button class="sm" onclick="recOrAdd(${step.id})">${esc(t('rec.dobavit'))}</button>
      </div>`}
    </div>`;
}

function recOrToggle(id, args, on) {
    const step = recFind(id);
    if (!step) return;
    const cur = recFallbacks(step).filter(a => a !== args);
    step.or = on ? [...cur, args].slice(0, REC_OR_MAX) : cur;
    recRender();
    recSave();
}

function recOrAdd(id) {
    const step = recFind(id);
    const kind = ($('orKind' + id) || {}).value;
    const value = String(($('orVal' + id) || {}).value || '').trim();
    if (!step || !value || !REC_OR_KINDS.includes(kind)) return;
    /* Короткий id («like_button») без пакета не совпал бы с полным
       «com.vk:id/like_button» — ищем по окончанию. */
    const args = kind === 'resourceId' && !value.includes(':')
        ? `resourceIdMatches=${JSON.stringify('.*/' + value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '$')}`
        : `${kind}=${JSON.stringify(value)}`;
    if (args === step.selector.args) return;
    step.or = [...recFallbacks(step).filter(a => a !== args), args].slice(0, REC_OR_MAX);
    recRender();
    recSave();
}

/* Имя экрана правится отдельно, а не через REC_VALUE_KEY: тот механизм несёт
   с собой кнопку выноса в PARAMS, а бэкенд параметризовать expect не даёт
   (его нет в PARAMETRIZABLE) и ответил бы 400.

   Имя попадает в сообщение об ошибке прогона — «ожидал экран «вход», вижу
   com.app.main». Поэтому здесь же показываем, по каким признакам якорь
   опознаёт экран: без этого непонятно, что именно проверяется. */
function recAnchorEditor(step) {
    if (step.kind !== 'expect') return '';
    const признаки = (step.any || [])
        .map(args => `<span class="rs-feat">${esc(recFeatText(args))}</span>`).join('');
    return `<div class="row">
    <label>Имя экрана</label>
    <input type="text" value="${esc(step.args.name || '')}"
           placeholder="например: вход"
           oninput="recEditAnchor(${step.id}, this.value)">
  </div>
  <details class="rs-more"><summary>${esc(t('rec.screen_matches', {n: (step.any || []).length}))}</summary>
      <div class="rs-alts">${признаки}</div></details>`;
}

function recEditAnchor(id, value) {
    const step = recFind(id);
    /* Пустое имя дало бы «ожидал экран «»» — бесполезное сообщение ровно в
       тот момент, когда от него всё зависит. Пустое поле означает «верни
       автоматическое имя», а не «имени нет». */
    const имя = value.split('\n')[0].trim();
    step.args.name = имя || ('screen' + step.id);
    recSave();
    recBranchSyncText(step);
}

/* Что вводит шаг «Ввести»: свой текст или поле аккаунта этого телефона из
   раздела «Аккаунты». Записанный логин — частный случай одного телефона;
   с аккаунтом тот же сценарий работает на всей ферме. */
const REC_ACC_FIELDS = {login: 'логин', password: 'пароль', phone: 'телефон'};

/* «Что вводить»: свой текст или поле аккаунта ЭТОГО телефона. Раньше —
   список из двенадцати строк «пароль аккаунта TikTok…», который никто не
   находил. Теперь два режима кнопками, в режиме аккаунта — соцсеть и поле. */
function recTypeSource(step) {
    const a = step.args;
    const chip = (on, onclick, label) => `<button class="chip ${on ? 'on' : ''}" aria-pressed="${on}"
        onclick="${onclick}">${esc(label)}</button>`;
    const mode = `<div class="blk-ed-row">
      <span class="blk-ed-k">${esc(t('rec.chto_vvodit'))}</span>
      <div class="chips" role="group">
        ${chip(!a.account, `recSetTypeSource(${step.id}, '')`, t('rec.svoy_tekst'))}
        ${chip(!!a.account, `recSetTypeSource(${step.id}, '${a.account || 'vk'}:${a.field || 'login'}')`, t('rec.iz_akkaunta'))}
      </div></div>`;
    if (!a.account) return mode;
    const plat = Object.entries(PLATFORM_NAMES).map(([p, pn]) =>
        `<option value="${esc(p+':'+a.field)}" ${a.account === p ? 'selected' : ''}>${esc(pn)}</option>`).join('');
    const fields = Object.entries(REC_ACC_FIELDS).map(([f, fn]) =>
        chip(a.field === f, `recSetTypeSource(${step.id}, '${a.account}:${f}')`, fn)).join('');
    return mode + `<div class="blk-ed-row"><span class="blk-ed-k">${esc(t('rec.sotsset'))}</span>
        <select data-platform-picker aria-label="${esc(t('rec.sotsset'))}" onchange="recSetTypeSource(${step.id}, this.value)">${plat}</select></div>
      <div class="blk-ed-row"><span class="blk-ed-k">${esc(t('rec.pole'))}</span>
        <div class="chips" role="group">${fields}</div></div>
      <p class="blk-ed-hint">${esc(t('rec.iz_akkaunta_podskazka', {pole: REC_ACC_FIELDS[a.field] || a.field,
          set: PLATFORM_NAMES[a.account] || a.account}))}
        <a href="#" onclick="showView('accounts');return false">${esc(t('rec.otkryt_akkaunty'))}</a></p>`;
}

function recSetTypeSource(id, value) {
    const step = recFind(id);
    if (value) {
        const [account, field] = value.split(':');
        delete step.args.method;
        step.args.account = account;
        step.args.field = field;
        step.param = null;
    } else {
        delete step.args.account;
        delete step.args.field;
    }
    recRender();
    recSave();
}

function recTypeMethod(step) {
    return addStepTextOptions(step.args, step.id);
}

function recSetTypeMode(id, mode) {
    const step = recFind(id);
    if (!step || step.kind !== 'type' || step.args.account || !['replace','append'].includes(mode)) return;
    step.args.clear = mode === 'replace';
    recRender();
    recSave();
}

function recSetTypeMethod(id, method) {
    const step = recFind(id);
    if (!step || step.kind !== 'type' || step.args.account) return;
    if (method === 'auto') delete step.args.method;
    else if (['keyboard','clipboard'].includes(method)) step.args.method = method;
    else return;
    recRender();
    recSave();
}

function recValueEditor(step) {
    const {id, args} = step;
    if (step.kind === 'key') {
        const keys = Object.entries(REC_KEYS);
        if (!Object.hasOwn(REC_KEYS, args.name)) keys.unshift([args.name, recKeyLabel(args.name)]);
        return `<label class="blk-ed-row">Кнопка телефона
            <select onchange="recCommandEdit(${id},'name',this.value)">
            ${keys.map(([key,label]) => `<option value="${esc(key)}"${args.name === key ? ' selected' : ''}>${esc(label)}</option>`).join('')}
            </select></label>`;
    }
    if (step.kind === 'finish') {
        return `<div class="blk-ed">
           <label class="blk-ed-row">Завершить сценарий
             <select onchange="recCommandEdit(${id},'result',this.value)">
                <option value="ok"${args.result === 'fail' ? '' : ' selected'}>Успешно</option>
                <option value="fail"${args.result === 'fail' ? ' selected' : ''}>С ошибкой</option>
             </select></label>
           <label class="blk-ed-row">Причина в отчёте
             <input type="text" value="${esc(args.reason || '')}" placeholder="Необязательно"
                oninput="recCommandEdit(${id},'reason',this.value)"></label></div>`;
    }
    if (step.kind === 'double_tap' || step.kind === 'long_tap') {
        return `<div class="blk-ed-row"><button type="button" class="sm" onclick="howPick(${id},'point')">${recIcon('crosshair')}Изменить точку</button>
            ${step.kind === 'long_tap' ? `<label class="blk-ed-row">Удерживать, с
                <input type="number" step="any" min="0.1" max="10" value="${esc(args.duration ?? 0.8)}"
                    onchange="recCommandEdit(${id},'duration',this.value,this)"></label>` : ''}</div>`;
    }
    const key = REC_VALUE_KEY[step.kind];
    if (!key) return '';
    if (step.kind === 'sleep' && !step.param) return recSleepEditor(step);
    if (step.kind === 'shell' && !step.param && recSystemAction(args.cmd)) {
        return `<details class="rs-more"><summary>${esc(t('rec.system_settings'))}</summary>
            ${recValueEditorPlain(step, key)}</details>`;
    }
    if (step.kind === 'type') {
        if (step.args.account) return recTypeSource(step);
        if (step.param) return recTypeSource(step) + recValueEditorPlain(step,key) + recTypeMethod(step);
        return recValueEditorPlain(step,key) + recTypeMethod(step) + `<details class="rs-more rec-text-options" ontoggle="if(this.open && this.isConnected) $('recVariants${step.id}').innerHTML=recSpinHint(recFind(${step.id}))" ${phrCount(step.args.value || '')>1 ? 'open' : ''}>
            <summary>Источник и варианты текста</summary>${recTypeSource(step)}
            <div id="recVariants${step.id}">${recSpinHint(step)}</div></details>`;
    }
    return recValueEditorPlain(step, key);
}

/* Пример нужен, когда оператор настраивает варианты текста. */
function recSpinHint(step) {
    if (step.param) return '';
    const value = step.args.value || '';
    const n = phrCount(value);
    if (n > 1) {
        return `<p class="blk-ed-hint" id="spin${step.id}">${esc(t('rec.variantov', {n: n}))}
      <button class="sm ghost" onclick="recSpinSample(${step.id})">${esc(t('rec.variant_primer'))}</button>
      <span class="spin-ex" id="spinEx${step.id}">${esc(phrPick(value))}</span></p>`;
    }
    return `<p class="blk-ed-hint">${esc(t('rec.variant_sovet'))}
      <span class="fmt"><b>{</b>привет<b>|</b>здравствуй<b>}</b></span></p>`;
}

function recSpinSample(id) {
    const step = recFind(id);
    const box = step && $('spinEx' + id);
    if (box) setText(box, phrPick(step.args.value || ''));
}

/* «Приложение готово»: версия и «ставить ли». Нет в библиотеке — говорим
   об этом прямо под галочкой, а не выключаем её молча. */
function recEnsureEditor(step) {
    if (step.kind !== 'ensure_app') return '';
    const a = step.args;
    if (!APK_LIB.list) apkList().then(() => { if (REC.open === step.id) recRender(); }).catch(() => {});
    const lib = (APK_LIB.list || []).find(x => x.package === a.package);
    const note = lib ? t('rec.gotov_v_bib', {v: lib.version_name}) : t('rec.gotov_net_v_bib');
    return `<div class="row"><label for="ensVer${step.id}">${esc(t('rec.gotov_ne_nizhe'))}</label>
        <input type="text" id="ensVer${step.id}" class="grow" placeholder="${esc(t('rec.gotov_lyubaya'))}"
               value="${esc(a.min_version || '')}" oninput="recEnsureSet(${step.id}, 'min_version', this.value.trim())">
      </div>
      <label class="inline-check"><input type="checkbox" ${a.install !== false ? 'checked' : ''}
             onchange="recEnsureSet(${step.id}, 'install', this.checked)">
        <span>${esc(t('rec.gotov_stavit'))}<small class="ens-note">${esc(note)}</small></span></label>`;
}

/* «Потолок за сутки»: что считаем, сколько и по какому аккаунту. Платформа
   по умолчанию любая — у большинства телефонов аккаунт один. */
function recBudgetEditor(step) {
    if (step.kind !== 'budget') return '';
    const a = step.args;
    const plats = [['',t('rec.potolok_lyuboy')], ...Object.entries(PLATFORM_NAMES)].map(([p, pn]) =>
        `<option value="${esc(p)}" ${(a.platform || '') === p ? 'selected' : ''}>${esc(pn)}</option>`).join('');
    return `<div class="row"><label for="budName${step.id}">${esc(t('rec.potolok_chto'))}</label>
        <input type="text" id="budName${step.id}" class="grow" placeholder="${esc(t('rec.potolok_chto_primer'))}"
               value="${esc(a.name || '')}" oninput="recBudgetSet(${step.id}, 'name', this.value)"></div>
      <div class="row"><label for="budLim${step.id}">${esc(t('rec.potolok_skolko'))}</label>
        <input type="number" id="budLim${step.id}" min="1" max="10000" value="${esc(a.limit ?? 50)}"
               oninput="recBudgetSet(${step.id}, 'limit', this.value)"></div>
      <div class="blk-ed-row"><span class="blk-ed-k">${esc(t('rec.potolok_akkaunt'))}</span>
        <select data-platform-picker aria-label="${esc(t('rec.potolok_akkaunt'))}" onchange="recBudgetSet(${step.id}, 'platform', this.value)">${plats}</select></div>
      <p class="blk-ed-hint">${esc(t('rec.potolok_podskazka'))}</p>`;
}

function recBudgetSet(id, key, value) {
    const step = recFind(id);
    if (!step) return;
    if (key === 'limit') {
        const n = Math.round(Number(value));
        step.args.limit = Number.isFinite(n) && n >= 1 ? Math.min(n, 10000) : 1;
    } else if (key === 'platform') {
        if (value) step.args.platform = value; else delete step.args.platform;
        recRender();
    } else {
        step.args.name = value;
    }
    recSave();
}

function recEnsureSet(id, key, value) {
    const step = recFind(id);
    if (!step) return;
    if (key === 'min_version' && !value) delete step.args.min_version;
    else step.args[key] = value;
    recSave();
}

function recValueEditorPlain(step, key) {
    if (step.param) {
        return `<div class="rs-param">параметр <b>${esc(step.param)}</b>
      <button class="sm" onclick="recUnparam(${step.id})">вернуть значение</button></div>`;
    }
    if (key === 'package') {
        const pid = 'appStep' + step.id;
        setTimeout(() => appPickFill(pid), 0);
        return `<div class="row">${appPickHtml(pid, step.args.package, v => recEditValue(step.id, v))}
    <button class="sm" title="Спрашивать значение при запуске" onclick="recParam(${step.id})">${esc(t('rec.ask_at_run'))}</button>
  </div>`;
    }
    if (step.kind === 'type') {
        return `<div class="row rec-text-value">
           <textarea class="grow" rows="4" aria-label="Свой текст" oninput="recEditValue(${step.id}, this.value)">
${esc(step.args.value ?? '')}</textarea>
           <button class="sm ghost" onclick="recParam(${step.id})">Спрашивать текст при запуске</button></div>`;
    }
    const type = key === 'seconds' ? 'number' : 'text';
    const label = {name:t('rec.shot_name'), url:t('rec.link_address'), channel:t('rec.channel_name'),
        cmd:t('rec.command_text'), seconds:t('rec.pause_length')}[key];
    return `<div class="row">
    <input type="${type}" step="any" aria-label="${esc(label)}" placeholder="${esc(label)}" value="${esc(step.args[key] ?? '')}"
           oninput="recEditValue(${step.id}, this.value)">
    <button class="sm" title="Спрашивать значение при запуске" onclick="recParam(${step.id})">${esc(t('rec.ask_at_run'))}</button>
  </div>`;
}

function recThumb(step, inBranch = false) {
    // Кадр относится к моменту записи развилки, а не к каждой из её веток.
    if (step.kind === 'branch') {
        if (!inBranch || (!step.shot && !step.crop)) return '';
        const src = step.shot || 'data:image/png;base64,' + step.crop;
        return `<img class="rs-branch-preview" src="${esc(src)}" alt="Экран при записи" title="Экран при записи">`;
    }
    /* У шага из файла скриншота экрана нет, но есть кроп цели — он и отвечает
       на вопрос «по чему это был тап». */
    if (!step.shot && step.crop) {
        return `<div class="rs-thumb"><img src="data:image/png;base64,${step.crop}" alt=""></div>`;
    }
    if (!step.shot) return '';
    const frame = step.bounds
        ? `<div class="rs-box" style="left:${step.bounds[0] * 100}%;top:${step.bounds[1] * 100}%;
             width:${(step.bounds[2] - step.bounds[0]) * 100}%;
             height:${(step.bounds[3] - step.bounds[1]) * 100}%"></div>`
        : '';
    return `<div class="rs-thumb"><img src="${step.shot}" alt="">${frame}</div>`;
}

/* Что сделано в шаге — картинкой, как в «Сценариях»: вырезка кнопки, по
   которой жали, или схема телефона с точкой/стрелкой. Без неё строка была
   просто подписью, и «Нажать «…»» среди десяти таких же не узнавалось. */
function recRowVis(step) {
    if (step.crop) {
        return `<span class="rs-vis"><img class="sc-crop" alt="" src="data:image/png;base64,${step.crop}"></span>`;
    }
    const a = step.args || {};
    const frac = (...v) => v.every(n => typeof n === 'number' && n >= 0 && n <= 1);
    const coords = (step.kind === 'tap' || step.kind === 'long_tap') ? frac(a.x, a.y)
        : step.kind === 'swipe' && frac(a.x1, a.y1, a.x2, a.y2);
    if (coords && window.scStepVisual) return `<span class="rs-vis">${scStepVisual(step, {})}</span>`;
    return grIcon(schIcon(step)[1]);
}

/* ---------------------------------------------------- карточки шагов
   Категория задаёт цвет значка-чипа: действие — акцент, ожидание — голубой,
   система/сеть — янтарь, остальное — нейтральное. */
const REC_CAT = {
    click: 'act', tap: 'act', long_tap: 'act', double_tap: 'act', swipe: 'act', loop: 'act',
    wait: 'wait', wait_gone: 'wait', sleep: 'wait', until: 'wait',
    proxy: 'sys', launch_app: 'sys', stop_app: 'sys', open_url: 'sys', shell: 'sys', unlock: 'sys',
    ensure_app: 'sys', budget: 'sys', call: 'sys', finish: 'sys', break: 'sys', screenshot: 'sys', chance: 'sys',
};

function recCat(step) {
    return REC_CAT[step.kind] || 'plain';
}

/* Вторая строка карточки: как найдено / чем кончится. Чистая функция от
   данных шага; пусто — строки нет. */
function recStepSub(step) {
    const a = step.args || {};
    switch (step.kind) {
        case 'click': {
            const args = step.selector && typeof step.selector.args === 'string' ? step.selector.args : '';
            if (/^text/.test(args)) return t('rec.sub_text');
            if (/^description/.test(args)) return t('rec.sub_desc');
            if (/^resourceId/.test(args)) return t('rec.sub_id');
            if (step.crop && !step.selector) return t('rec.sub_image');
            return step.point ? t('rec.sub_point') : '';
        }
        case 'sleep':
            return a.seconds_max != null && Number(a.seconds_max) > Number(a.seconds) ? t('rec.sub_random') : '';
        case 'wait':
        case 'wait_gone': {
            const n = recNum(a.timeout ?? 20);
            if (a.on_fail === 'skip') return t('rec.sub_wait_skip', {n});
            if (a.on_fail === 'ask') return t('rec.sub_wait_ask', {n});
            return t('rec.sub_wait_fail', {n});
        }
        case 'type':
            return a.account ? '' : [a.clear ? t('rec.sub_clear') : '',
                a.method === 'keyboard' ? 'Клавиатура' : a.method === 'clipboard' ? 'Буфер Android' : ''].filter(Boolean).join(' · ');
        default:
            return '';
    }
}

/* «1 шаг / 2 шага / 5 шагов» — чип на шапке блока. */
function recStepsCount(n) {
    const m10 = n % 10, m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return t('rec.sub_steps_1', {n});
    return m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? t('rec.sub_steps_2', {n}) : t('rec.sub_steps_5', {n});
}

/* Свёрнутые блоки помним в памяти страницы (REC.fold), не в рецепте. */
function recFolded(step) {
    return !!(REC.fold && REC.fold.size && blockChain(step).some(id => REC.fold.has(id)));
}

function recFoldToggle(id) {
    REC.fold = REC.fold || new Set();
    if (REC.fold.has(id)) REC.fold.delete(id); else REC.fold.add(id);
    recRender();
}

function recRowHead(step) {
    const vis = recRowVis(step);
    const chip = vis.startsWith('<span class="rs-vis"') ? vis
        : `<span class="rs-chip rs-cat-${recCat(step)}">${vis}</span>`;
    const sub = recStepSub(step);
    let fold = '', count = '';
    if (blockIsHead(step)) {
        const closed = !!(REC.fold && REC.fold.has(step.id));
        const label = esc(closed ? t('rec.sub_unfold') : t('rec.sub_fold'));
        fold = `<button type="button" class="rs-fold ${closed ? 'closed' : ''}" title="${label}" aria-label="${label}"
                aria-expanded="${closed ? 'false' : 'true'}"
                onclick="event.stopPropagation();recFoldToggle(${step.id})">${recIcon('down')}</button>`;
        count = `<span class="rs-count">${esc(recStepsCount(blockInside(step).length))}</span>`;
    }
    return {chip, fold, count, text: `<button type="button" class="rs-text" aria-expanded="${REC.open === step.id}"><span class="rs-label">${esc(REC.open === step.id && step.kind === 'type' && !step.args.account ? 'Ввести текст' : recLabel(step))}</span>${
        sub ? `<span class="rs-sub">${esc(sub)}</span>` : ''}</button>`};
}

/* Главное в строке — проверить шаг; остальное (записать после, дублировать,
   двигать, удалить) живёт в «⋯»: семь иконок без подписей подряд читались
   как шум, а корзина рядом со стрелкой «вниз» ловила промахи. */
function recRow(step, index) {
    const open = REC.open === step.id;
    const sel = REC.sel && REC.sel.has(step.id);
    const hd = recRowHead(step);
    return `<div class="rs ${open ? 'open' : ''} ${sel ? 'sel' : ''} ${blockRowClass(step)} rs-cat-${recCat(step)}${recFolded(step) ? ' rs-folded' : ''}"
       data-id="${step.id}"
       ondragstart="recDragStart(event, ${step.id})" ondragend="recDragEnd(event)"
       ondragover="recDragOver(event, ${step.id})" ondragleave="recDragLeave(event)"
       ondrop="recDrop(event, ${step.id})">
    <div class="rs-head" onclick="(event.shiftKey || event.ctrlKey || event.metaKey) ? recSelToggle(${step.id}, event) : recToggle(${step.id})">
      <span class="rs-grip" onmousedown="recDragOn(event)"
            title="${esc(t('rec.m_peretaschite'))}">${recIcon('grip')}</span>
      <input type="checkbox" class="rs-sel" aria-label="${esc(t('rec.m_vybrat', {n: index + 1}))}"
             ${sel ? 'checked' : ''}
             onclick="event.stopPropagation();recSelToggle(${step.id}, event)">
      <span class="rs-n">${index + 1}</span>
      ${hd.fold}${hd.chip}
      ${hd.text}
      ${hd.count}${recBadges(step)}
      <span class="rs-acts">
        <button class="sm ghost" title="${esc(t('rec.m_proverit'))}" aria-label="${esc(t('rec.m_proverit'))}"
                onclick="event.stopPropagation();recRunStep(${index})">${recIcon('play')}</button>
        <button class="sm ghost rs-more-btn" title="${esc(t('rec.m_esche'))}" aria-label="${esc(t('rec.m_esche'))}"
                aria-haspopup="dialog"
                onclick="event.stopPropagation();recRowMenu(event, ${step.id})">${recIcon('more')}</button>
      </span>
    </div>
    <div class="rs-body">${recMark(step, open)}${open ? recStepBody(step, index) : ''}</div>
  </div>${blockEmptyRow(step)}`;
}

// Технический просмотр доступен только при явном включении ?debug.
function recDebugMode() {
    return typeof ACT_DEBUG !== 'undefined' && ACT_DEBUG;
}

function recStepBody(step, index) {
    /* A recorded tap is ready to use. Its target and count answer the daily
       questions; selector fallbacks and recovery are only needed for tuning.
       Keep the existing editors mounted inside details: opening it never
       resets the recipe, and keepUi preserves it through editor refreshes. */
    if (step.kind === 'click' || step.kind === 'tap') {
        const point = step.kind === 'tap';
        const methods = !point && step.selector ? recTargetMethods(step) : '';
        const preview = recThumb(step) || `<span class="rec-target-icon">${recIcon(point ? 'target' : 'pointer')}</span>`;
        const target = point ? 'Нажатие в точку' : step.note || 'Как найти кнопку';
        const detail = methods ? '' : point ? recWhere({x: step.args.x, y: step.args.y}) : recFeatText(step.selector?.args || '');
        const settings = [];
        if (step.scroll) settings.push(`поиск с прокруткой: до ${step.scroll.max}`);
        if (typeof stFailGet === 'function') {
            const fail = stFailGet(step);
            if (fail.tries > 1) settings.push(`попыток при сбое: ${fail.tries}`);
            if (fail.skip) settings.push('пропустить при сбое');
        }
        const extra = step.kind === 'click' ? recFallbacks(step).length : 0;
        return `<div class="rec-target-card"><div class="rec-target-overview">${preview}<div class="rec-target-copy">
          <strong>${esc(target)}</strong>
          ${detail && detail !== target ? `<span>${esc(detail)}</span>` : ''}
          <button type="button" class="sm" onclick="howPick(${step.id}, '${point ? 'point' : 'button'}')">${recIcon('crosshair')}${point ? 'Изменить точку' : 'Изменить цель'}</button>
          ${point ? `<button type="button" class="sm" onclick="howPick(${step.id}, 'button')">${recIcon('pointer')}Выбрать элемент</button>` : ''}
        </div></div>${recRepeatEditor(step)}</div>${methods}
        <details class="rec-step-settings">
          <summary><span>Если цель не найдена</span>${settings.length ? `<small>${esc(settings.join(' · '))}</small>` : ''}</summary>
          <div class="rec-step-settings-body"><div class="rec-recovery-fields">${recScrollEditor(step, index)}${recFlexEditor(step, true)}</div>
          </div>
        </details>
        <details class="rec-step-settings rec-search-methods"><summary>Другие способы поиска${extra ? ` · способов: ${extra + 1}` : ''}</summary>
            ${recHowHtml(step)}
            <details class="rs-more"><summary>Технические настройки</summary>
              ${recAlts(step, !methods)}${recDebugMode() ? `<div class="rs-code">${esc(recCode(step, index))}</div>` : ''}
            </details>
        </details>`;
    }
    const main = recThumb(step) + (step.kind === 'swipe' ? recSwipeEditor(step) : '') + recHowHtml(step) + recAnchorEditor(step) + recBranchEditor(step)
        + recAccountEditor(step) + recValueEditor(step) + recEnsureEditor(step) + recBudgetEditor(step) + recCallEditor(step) + recBlockEditor(step) + recScrollEditor(step, index)
        + recNewKindEditor(step) + recExecutionOptions(step);
    if (!recDebugMode()) return main;
    return main + `<details class="rs-more">
      <summary>${esc(t('device.pokazat_kod_stsenariya'))}</summary>
      <div class="rs-code">${esc(recCode(step, index))}</div>
    </details>`;
}

function recExecutionOptions(step) {
    const repeat = recRepeatEditor(step);
    const recovery = recFlexEditor(step);
    if (!repeat && !recovery) return '';
    const count = repeat && blockRepeatHead(step)?.args.times;
    const failure = recovery && stFailGet(step);
    const status = [];
    if (count > 1) status.push(t('rec.run_count', {n: count}));
    if (failure?.tries > 1) status.push(t('rec.attempt_count', {n: failure.tries}));
    if (failure?.skip) status.push(t('rec.skip_failure'));
    const label = repeat && recovery ? t('rec.repeat_failure') : repeat ? t('rec.repeat_step') : t('rec.nenashel');
    return `<details class="rs-more"><summary>${esc([label, ...status].join(' · '))}</summary>${repeat}${recovery}</details>`;
}

function recRepeatEditor(step) {
    if (!blockCanRepeat(step)) return '';
    const count = blockRepeatHead(step)?.args.times ?? 1;
    return `<div class="rec-command-repeat"><label for="recRepeat${step.id}">Сколько раз выполнить</label>
      <input id="recRepeat${step.id}" type="number" min="1" max="100" step="1" value="${esc(count)}"
        oninput="this.setCustomValidity('')" onchange="recSetRepeat(${step.id}, this.value, this)"></div>`;
}

/* Подписи — t() прямо здесь, а не ключи: test_strings ищет ключи по t('…'). */
const REC_ROW_MENU = step => [
    /* Меню в три группы вместо десяти строк подряд: дальше глазами не
       перебирают, а видят «куда записывать / как двигать / во что обернуть». */
    {items: [
        [t('rec.m_zapisat_posle'), 'plus', (id) => recRecordAfter(id)],
        ...(step && typeof stageGroup === 'function' && !REC.teach && !REC.situationSession
            && !REC.situationRuleEdit && step.parent == null && stageUnits().length > 1
            ? [['В другой этап', 'layers', id => stageGroup(undefined,id)]] : []),
        [t('rec.m_zapustit_otsyuda'), 'play', (id, index) => recRunFrom(index)],
    ]},
    {tiles: [
        [t('rec.mm_kopiya'), 'copy', (id) => recDup(id)],
        [t('rec.mm_vyshe'), 'up', (id) => recMove(id, -1)],
        [t('rec.mm_nizhe'), 'down', (id) => recMove(id, 1)],
    ]},
    {title: t('rec.mm_obernut'), tiles: [
        [t('rec.mm_povtor'), 'repeat', (id) => recBlockWrap('loop', [id])],
        [t('rec.mm_poka'), 'search', (id) => recBlockWrap('until', [id])],
        [t('rec.mm_esli'), 'eye', (id) => recBlockWrap('if_seen', [id])],
        [t('rec.mm_inogda'), 'dices', (id) => recBlockWrap('chance', [id])],
    ], wide: true},
    {items: [
        [t('rec.m_udalit'), 'trash', (id) => recDelete(id), 'danger'],
    ]},
];

// A sheet is independent of the scrollable list. It stays accessible even
// when the phone and the trial panel leave room for just a single row.
function recRowMenu(ev, id) {
    const step = recFind(id);
    if (!step) return;
    const index = REC.steps.indexOf(step);
    const block = recWhole(step);
    $('mTitle').textContent = 'Шаг ' + (index + 1);
    $('mActs').replaceChildren();
    $('mBody').innerHTML = `<div class="row-actions-sheet"><strong>${esc(recLabel(step))}</strong></div>`;
    const box = $('mBody').firstElementChild;
    for (const group of REC_ROW_MENU(step)) {
        const part = document.createElement(group.title ? 'details' : 'div');
        if (group.title) part.innerHTML = `<summary>${recIcon('branch')}${esc(group.title)}</summary>`;
        const buttons = document.createElement('div');
        buttons.className = group.tiles ? (group.wide ? 'selection-grid' : 'step-move') : 'step-commands';
        for (const [label,icon,run,kind] of (group.tiles || group.items)) {
            const item = document.createElement('button');
            item.type = 'button';
            item.className = kind || '';
            item.disabled = (icon === 'up' && block[0] === REC.steps[0])
                || (icon === 'down' && block.at(-1) === REC.steps.at(-1));
            item.innerHTML = recIcon(icon) + `<span>${esc(label)}</span>`;
            item.onclick = () => {
                closeModal();
                if (REC.steps[index] !== step) return toast('Шаг изменился. Откройте его заново.', 'bad');
                run(id,index);
            };
            buttons.appendChild(item);
        }
        part.appendChild(buttons);
        box.appendChild(part);
    }
    openModal();
}

function recRender() {
    recStepControlsSync();
    recBlocksFix();
    if (typeof blockCursorSync === 'function') blockCursorSync();
    recSchemeSpine();
    recSchemeRefresh();
    const box = $('recSteps');
    if (!box) return;
    if (!REC.steps.length) {
        box.innerHTML = recEmptySteps();
        if (typeof stepSearchSync === 'function') stepSearchSync();
        return;
    }
    box.classList.toggle('has-sel', !!(REC.sel && REC.sel.size));
    /* Список пересобирается и без участия человека — например, когда
       селектор записанного нажатия приехал с опозданием. Раскрытое «ещё» у
       шага и фокус в поле при этом не должны пропадать (uikeep.js). Без
       пропуска одинаковой разметки: поле с отвергнутым вводом обязано
       вернуться к сохранённому значению. */
    const html = recSelBar() + (typeof stageRows === 'function' ? stageRows() : REC.steps.map(recRow).join(''));
    /* Схема: та же панель действий над выделенным — над холстом. */
    const schSel = $('recSchemeSel');
    if (schSel) schSel.innerHTML = REC.view === 'scheme' ? recSelBar() : '';
    if (window.keepUi) keepUi(box, () => { box.innerHTML = html; });
    else box.innerHTML = html;
    if (typeof accPlatformPicker === 'function') {
        for (const select of box.querySelectorAll('select[data-platform-picker]')) accPlatformPicker(select);
    }
    if (typeof stepSearchSync === 'function') stepSearchSync();
}

/* ------------------------------------------------------------------ правка */

function recToggle(id) {
    const focus = document.activeElement?.classList?.contains('rs-text');
    const before = $('recSteps')?.querySelector(`.rs[data-id="${id}"]`)?.getBoundingClientRect();
    REC.open = REC.open === id ? null : id;
    recRender();
    const list = $('recSteps');
    const row = list?.querySelector(`.rs[data-id="${id}"]`);
    if (!row) return;
    if (focus) row.querySelector('.rs-text')?.focus({preventScroll: true});
    // Показываем раскрытые поля, не прокручивая телефон вместе с редактором.
    const panel = list.getBoundingClientRect();
    const item = row.getBoundingClientRect();
    const top = panel.top + (list.querySelector('.selbar')?.offsetHeight || 0);
    // Keep the clicked row under the pointer when the previous row collapses.
    const preferred = before?.top ?? item.top;
    const target = Math.max(top,Math.min(preferred,panel.bottom - item.height));
    list.scrollTop += item.top - target;
}

/* Без «Вы уверены?»: подтверждение на каждое удаление приучает жать «Да»
   не читая. Ошибку чинит «Вернуть» в тосте — та же отмена, что Ctrl+Z. */
function recCanDelete(steps) {
    const uids = new Set(steps.map(step => step.uid).filter(Boolean));
    if ((REC.situations || []).some(rule => rule.step_uid && uids.has(rule.step_uid))) {
        toast(t('situations.bound_step'), 'bad');
        return false;
    }
    return true;
}

function recWhole(step) {
    return step?.args?.pair_id ? blockPairGroup(step) : blockOf(step);
}

function recMoveBreaksPair(snap) {
    if (!REC.steps.some(s => s.args?.pair_id && !blockPairOther(s))) return false;
    REC.steps = snap.map(([s,parent]) => { s.parent = parent; return s; });
    toast('Нельзя разрывать «Если / иначе». Переместите обе ветки вместе.', 'bad');
    return true;
}

function recDelete(id, confirmed = null) {
    const item = recFind(id);
    if (!item) return;
    const group = typeof blockIsHead === "function" && blockIsHead(item) ? recWhole(item) : [item];
    if (!recCanDelete(group)) return;
    if (group.length > 1 && (!confirmed || confirmed.length !== group.length || group.some((s,i) => s !== confirmed[i]))) {
        return confirmModal('Удалить весь блок?', '<p>Будут удалены заголовки и все вложенные шаги. Всего ' + group.length + '.</p>',
            'Удалить блок', () => recDelete(id, group), true);
    }
    const index = REC.steps.indexOf(group[0]);
    REC.steps = REC.steps.filter(step => !group.includes(step));
    group.forEach(s => REC.sel?.delete(s.id));
    recPrune();
    recRender();
    recSave();
    if (index >= 0) toast(t('rec.shag_udalen', {n: index + 1}), '', {label: t('rec.vernut'), onClick: recUndo});
}

function recMove(id, delta) {
    const step = recFind(id);
    if (!step) return;
    const block = recWhole(step), index = REC.steps.indexOf(block[0]);
    const target = delta < 0 ? index - 1 : index + block.length;
    if (target < 0 || target >= REC.steps.length) return;
    const destination = REC.steps[target];
    const snap = blockSnap();
    REC.steps.splice(index, block.length);
    REC.steps.splice(delta < 0 ? target : target - block.length + 1, 0, ...block);
    blockPlace(block[0], delta < 0, block.length);
    if (block[0].args?.pair_id) {
        const second = block[blockOf(block[0]).length];
        if (second) second.parent = block[0].parent ?? null;
    }
    if (recMoveBreaksPair(snap) || blockUndoIfTooDeep(snap)) return recRender();
    if (typeof stageAdopt === 'function') stageAdopt(block, destination);
    recRender();
    recSave();
}

/* ------------------------------------------------- перетаскивание шагов

   Кнопки ↑↓ остаются: с клавиатуры и на пятнадцати шагах они быстрее, чем
   тащить мышью через весь список. Но собирать сюжет удобнее руками, поэтому
   шаг можно взять за ручку и уронить куда надо.

   Тащим только за ручку, а не за всю строку: внутри строки живут поля ввода
   и селекты, и строка, которую можно схватить в любом месте, отняла бы у них
   выделение текста. HTML5 DnD стартует от ближайшего draggable-предка, кто бы
   ни был под курсором, — поэтому draggable включается на mousedown по ручке и
   гасится по окончании.

   Если тащат шаг, отмеченный галочкой среди нескольких выбранных (REC.sel),
   едет вся пачка галочек сразу, а не один шаг под курсором — собирать сюжет
   руками иначе было бы по одному шагу на бросок. */
function recDragOn(ev) {
    const row = ev.target.closest('.rs');
    if (row) recDragArm(row);
}

/* Строка перетаскиваемая только на время жеста: отпустили, не потащив, —
   draggable снимаем. Иначе строка так и оставалась «хваталкой»: текст в ней
   не выделялся, а ручка ⠿ висела, пока не уйдёт курсор. */
function recDragArm(row) {
    row.draggable = true;
    window.addEventListener('pointerup', () => {
        if (REC.drag == null) row.draggable = false;
    }, {once: true});
}

/* Что едет при перетаскивании id: вся отметка галочками, если id в ней
   состоит (плюс содержимое отмеченных блоков-заголовков — блок не рвём),
   иначе как раньше — один шаг или его блок целиком. Порядок — как в
   REC.steps, даже если отметка разбросана по списку не подряд. */
function recDragBlock(id) {
    if (REC.sel && REC.sel.size > 1 && REC.sel.has(id)) {
        const ids = new Set(REC.sel);
        for (const s of REC.steps) {
            if (ids.has(s.id) && blockIsHead(s)) recWhole(s).forEach(c => ids.add(c.id));
        }
        return REC.steps.filter(s => ids.has(s.id));
    }
    return recWhole(recFind(id));
}

function recDragStart(ev, id) {
    REC.drag = id;
    ev.dataTransfer.effectAllowed = 'move';
    /* Без setData часть браузеров не начинает перетаскивание вообще. */
    ev.dataTransfer.setData('text/plain', String(id));
    const pack = recDragBlock(id);
    for (const s of pack) {
        const row = document.querySelector(`#recSteps .rs[data-id="${s.id}"]`);
        if (row) row.classList.add('dragging');
    }
    /* Под курсором — вся пачка, а не одна строка: браузер по умолчанию рисует
       только строку, за которую взялись, и казалось, что едет один шаг. */
    if (pack.length > 1 && ev.dataTransfer.setDragImage) {
        const ghost = document.createElement('div');
        ghost.className = 'rs-ghost';
        ghost.innerHTML = `<b>${esc(t('rec.tashchim_shagov', {n: pack.length}))}</b>`
            + pack.slice(0, 4).map(s => `<span>${esc(recLabel(s))}</span>`).join('')
            + (pack.length > 4 ? `<span class="dim">…</span>` : '');
        document.body.appendChild(ghost);
        ev.dataTransfer.setDragImage(ghost, 16, 16);
        setTimeout(() => ghost.remove(), 0);
    }
}

/* Длинный список: тащишь к верхнему/нижнему краю — список прокручивается
   сам, тем быстрее, чем ближе к краю. Без этого шаг нельзя было перенести
   дальше видимого экрана. */
function recDragAutoScroll(ev) {
    const box = $('recSteps');
    if (!box || REC.drag == null) return;
    const r = box.getBoundingClientRect();
    const edge = 70;
    let dy = 0;
    if (ev.clientY < r.top + edge) dy = -(r.top + edge - ev.clientY);
    else if (ev.clientY > r.bottom - edge) dy = ev.clientY - (r.bottom - edge);
    if (dy) box.scrollTop += Math.max(-28, Math.min(28, dy * 0.4));
}

function recDragEnd(ev) {
    REC.drag = null;
    const row = ev.target.closest('.rs');
    if (row) row.draggable = false;
    document.querySelectorAll('#recSteps .rs')
        .forEach(el => el.classList.remove('dragging', 'over-up', 'over-down'));
}

/* Куда уронить — выше или ниже цели, по половине её высоты. Это не
   украшение: без показанной границы человек не знает, встанет шаг до или
   после, и первое перетаскивание всегда получается не туда. */
function recDragOver(ev, id) {
    if (REC.drag == null || REC.drag === id) return;
    if (recDragBlock(REC.drag).some(s => s.id === id)) return;   // над своей же пачкой
    ev.preventDefault();
    ev.dataTransfer.dropEffect = 'move';
    const row = ev.currentTarget;
    const rect = row.getBoundingClientRect();
    const выше = (ev.clientY - rect.top) < rect.height / 2;
    row.classList.toggle('over-up', выше);
    row.classList.toggle('over-down', !выше);
}

function recDragLeave(ev) {
    ev.currentTarget.classList.remove('over-up', 'over-down');
}

function recDrop(ev, id) {
    ev.preventDefault();
    const row = ev.currentTarget;
    const выше = row.classList.contains('over-up');
    row.classList.remove('over-up', 'over-down');
    if (REC.drag == null || REC.drag === id) return;

    const block = recDragBlock(REC.drag);
    REC.drag = null;
    recMovePack(block, id, выше);
}

/* Переставить пачку шагов (или блок) к шагу id — выше или ниже его. Общая
   для списка (recDrop) и схемы (grDragStart): порядок в списке — это и есть
   порядок выполнения. */
function recMovePack(block, id, выше) {
    if (!block.length || block.some(s => s.id === id) || !recFind(id)) return false;
    const blockIds = new Set(block.map(s => s.id));
    const snap = blockSnap();
    REC.steps = REC.steps.filter(s => !blockIds.has(s.id));
    /* Цель ищем ПОСЛЕ изъятия: индексы за вырезанным шагом сдвинулись, и
       поиск до splice ставил бы шаг на позицию мимо на единицу. */
    const to = REC.steps.findIndex(s => s.id === id);
    const цель = REC.steps[to];
    REC.steps.splice(выше ? to : to + 1, 0, ...block);
    /* Бросили под строку блока — значит, в блок. */
    blockPlace(block[0], !выше && (blockIsHead(цель) || цель.parent != null), block.length);
    /* В пачке бывает несколько «корней» — шагов, чей родитель остался не в
       пачке (выбрали вразнобой пару шагов верхнего уровня, или вытащили шаг
       из чужого блока). Все они садятся туда же, куда встал первый. */
    const корень = block[0].parent ?? null;
    for (const s of block) if (!blockIds.has(s.parent)) s.parent = корень;
    if (recMoveBreaksPair(snap) || blockUndoIfTooDeep(snap)) {
        recRender();
        return false;
    }
    if (typeof stageAdopt === 'function') stageAdopt(block, цель);
    recRender();
    recSave();
    return true;
}

function recCommandEdit(id, field, value, input) {
    const step = recFind(id);
    if (!step) return;
    if (step.kind === 'key' && field === 'name' && Object.hasOwn(REC_KEYS, value)) {
        step.args.name = value;
    } else if (step.kind === 'finish' && field === 'result' && ['ok','fail'].includes(value)) {
        step.args.result = value;
    } else if (step.kind === 'finish' && field === 'reason') {
        step.args.reason = value;
        const row = document.querySelector(`#recSteps .rs[data-id="${step.id}"]`);
        const label = row?.querySelector('.rs-label'), code = row?.querySelector('.rs-code');
        if (label) label.textContent = recLabel(step);
        if (code) code.textContent = recCode(step, REC.steps.indexOf(step));
        if (typeof stepSearchSync === 'function') stepSearchSync();
        return recSave();
    } else if (step.kind === 'long_tap' && field === 'duration') {
        const seconds = Number(value);
        if (!Number.isFinite(seconds) || seconds < 0.1 || seconds > 10) {
            if (input) input.value = step.args.duration ?? 0.8;
            return toast('Укажите длительность от 0,1 до 10 секунд.', 'bad');
        }
        step.args.duration = seconds;
    } else return;
    recRender();
    recSave();
}

function recEditValue(id, value) {
    const step = recFind(id);
    const key = REC_VALUE_KEY[step.kind];
    step.args[key] = key === 'seconds' ? Number(value) || 0 : value;
    if (step.kind === 'type' && !step.param && !step.args.account) {
        const row = document.querySelector(`#recSteps .rs[data-id="${step.id}"]`);
        const label = row?.querySelector('.rs-label'), code = row?.querySelector('.rs-code');
        if (label && REC.open !== step.id) label.textContent = recLabel(step);
        if (typeof stepSearchSync === 'function') stepSearchSync();
        if (code) code.textContent = recCode(step, REC.steps.indexOf(step));
        const variants = row?.querySelector('.rec-text-options[open] [id^="recVariants"]');
        if (variants) variants.innerHTML = recSpinHint(step);
    }
    recSave();
}

function recPickSelector(id, index) {
    const step = recFind(id);
    const alt = step && (step.alts || [])[index];
    if (!alt || alt.call !== 'click' || alt.oversized || step.selector?.args === alt.args) return;
    step.selector = {call: alt.call, args: alt.args};
    step.warn = recSelWarn(alt);
    /* Место поиска подбиралось к прежнему способу — с другим оно врёт. */
    delete step.within;
    delete step.near;
    delete step.point_rel;
    step.scopeMatches = null;
    recRender();
    recSave();
}

/* Два поля сразу, а не два prompt() подряд: подпись почти всегда выводится
   из имени, и вводить её вслепую вторым окном неудобно. */
function recParam(id) {
    const step = recFind(id);
    const key = REC_VALUE_KEY[step.kind];

    let name = step.kind === 'type' ? 'caption' : 'value', n = 1;
    const prefix = name;
    while (name in REC.params) name = prefix + '_' + (++n);
    const compatible = Object.keys(REC.params).filter(k => REC.steps.some(s => s.param === k && s.kind === step.kind));
    $('mTitle').textContent = 'Спрашивать при запуске';
    $('mBody').innerHTML = (compatible.length ? '<label>Поле <select id="pmUse" onchange="$(\'pmNew\').hidden=!!this.value"><option value="">Новое поле</option>'
        + compatible.map(k => '<option value="' + esc(k) + '">' + esc(REC.params[k].label || k) + ' · ' + esc(k) + '</option>').join('') + '</select></label>' : '') + `
    <div id="pmNew"><label for="pmLabel">Название в форме запуска</label>
      <input type="text" id="pmLabel" maxlength="80" value="${step.kind === 'type' ? 'Подпись' : 'Значение'}${n > 1 ? ' ' + n : ''}">
      <p>Если ничего не менять, останется текущее значение шага.</p>
      <details><summary>Имя для кода</summary>
      <input aria-label="Имя для кода" type="text" id="pmName" value="${name}" maxlength="32"></details></div>`;
    $('mActs').innerHTML = `<button onclick="closeModal()">Отмена</button>
        <button class="primary" onclick="recParamSubmit(${id})">Применить</button>`;
    openModal();
    $('pmLabel').select();
}

function recParamSubmit(id) {
    const step = recFind(id);
    const key = REC_VALUE_KEY[step.kind];
    const existing = $('pmUse')?.value;
    if (existing && Object.hasOwn(REC.params, existing) && REC.steps.some(s => s.param === existing && s.kind === step.kind)) {
        step.param = existing;
        closeModal(); recRender(); recSave(); return;
    }
    const name = $('pmName').value.trim();
    if (name in REC.params) return toast('Это имя уже занято. Выберите поле из списка или измените имя для кода.', 'bad');
    if (!/^[a-z][a-z0-9_]{0,31}$/.test(name)) {
        toast('имя настройки — только маленькие латинские буквы, цифры и _, например login_text', 'bad');
        $('pmName').focus();
        return;
    }
    REC.params[name] = {label: $('pmLabel').value.trim() || name, default: step.args[key]};
    step.param = name;
    closeModal();
    recRender();
    recSave();
}

function recUnparam(id) {
    const step = recFind(id);
    const key = REC_VALUE_KEY[step.kind];
    const spec = REC.params[step.param];
    if (spec) step.args[key] = spec.default;
    step.param = null;
    recPrune();
    recRender();
    recSave();
}

/* Параметр без единого шага-владельца сервер отвергнет с 400. */
function recPrune() {
    const used = new Set(REC.steps.map(step => step.param).filter(Boolean));
    for (const name of Object.keys(REC.params)) {
        if (!used.has(name)) delete REC.params[name];
    }
}

/* ------------------------------------------------------------------ черновик */

/* Каждый редактор меняет только ту версию, которую сам восстановил или записал.
   Старые ключи остаются читаемыми. Отложенная работа и другая вкладка получают
   разные слоты без копирования и удаления исходного черновика. */
function recDraftOwner() {
    return REC.draftOwner?.edit === REC.edit ? REC.draftOwner : null;
}

function recDraftKey() {
    return recDraftOwner()?.key || (REC.edit ? REC_DRAFT_KEY + '.' + REC.edit.key : REC_DRAFT_KEY);
}

function recDraftDetach() {
    REC.draftOwner = null;
    REC.draftForm = null;
    REC.draftError = false;
}

function recDraftChanged() {
    toast(t('draft.changed'), 'bad');
    window.scDraftRefresh?.();
}

function recDraftCurrent(entry) {
    try {
        if (entry && localStorage.getItem(entry.key) === entry.raw) return true;
    } catch (e) { toast(t('draft.unavailable'), 'bad'); return false; }
    recDraftChanged();
    return false;
}

function recDraftDelete(entry) {
    if (!recDraftCurrent(entry)) return false;
    try {
        localStorage.removeItem(entry.key);
    } catch (e) { toast(t('draft.delete_error'), 'bad'); return false; }
    REC_DRAFT_SNOOZED.delete(entry.key);
    if (recDraftOwner()?.key === entry.key && REC.draftOwner.raw === entry.raw && !REC.draftError) {
        recDraftDetach();
        // Удалённая из списка работа не должна воскреснуть при входе через пульт.
        if (S.view === 'scen' && !recDraftBusy()) {
            Object.assign(REC, {edit:null, steps:[], params:{}, situations:[], open:null, insertAfter:null,
                baseWidth:null, base:null, savedSig:null, builder:false, command:false, nextId:1});
            REC.editRequest++;
            REC.fold?.clear();
            window.stAfterExit?.();
        }
    }
    toast(t('draft.udalen'));
    return true;
}

function recDraftClear() {
    const owner = recDraftOwner();
    try {
        if (owner && localStorage.getItem(owner.key) === owner.raw) {
            localStorage.removeItem(owner.key);
            REC_DRAFT_SNOOZED.delete(owner.key);
        }
    } catch (e) { toast(t('draft.delete_error'), 'bad'); }
    recDraftDetach();
}

function recDraftEntry(key, raw) {
    if (!raw) return null;
    let d;
    try { d = JSON.parse(raw); } catch (e) { return null; }
    if (!d || !Array.isArray(d.steps) || d.steps.some(s => !s || typeof s.kind !== 'string')) return null;
    const editKey = d.edited === false ? '' : d.editKey || (key.startsWith(REC_DRAFT_KEY + '.') ? key.slice(REC_DRAFT_KEY.length + 1) : '');
    if (editKey) d.edited = true;
    if (draftPlan(d, Date.now(), false) === 'drop') return null;
    const serial = d.serial || d.steps.find(s => s.recordedSerial)?.recordedSerial || '';
    const phone = S.devices?.find(device => device.serial === serial)?.name || d.phone || serial;
    const scenario = editKey && S.scenarios?.find(sc => sc.key === editKey);
    const title = d.form?.name?.trim?.() || scenario?.name || d.title || editKey
        || (d.command ? t('draft.new_command') : t('draft.new_story'));
    return {key, raw, title, serial, phone, editKey, count:d.steps.length, command:!!d.command, savedAt:d.savedAt || 0};
}

// У одноимённых копий показываем первое различие. Произвольный текст,
// поля аккаунта и системные команды из шагов не выводим.
function recDraftVariants(entries) {
    const groups = new Map();
    for (const entry of entries) {
        const name = JSON.stringify([entry.title, entry.serial, entry.count]);
        if (!groups.has(name)) groups.set(name, []);
        groups.get(name).push(entry);
    }
    for (const group of groups.values()) {
        if (group.length < 2) continue;
        const variants = group.map(entry => JSON.parse(entry.raw).steps);
        const first = variants[0].findIndex((step,i) => {
            const shape = JSON.stringify([step.kind,step.args,step.selector]);
            return variants.some(steps => JSON.stringify([steps[i].kind,steps[i].args,steps[i].selector]) !== shape);
        });
        group.forEach((entry,index) => {
            const step = variants[index][first];
            const label = step?.kind === 'key' && Object.hasOwn(REC_KEYS, step.args?.name)
                ? REC_KEYS[step.args.name] : '';
            entry.variant = [t('draft.variant_number', {n:index+1}),
                first < 0 ? '' : t('draft.step_number', {n:first+1}), label].filter(Boolean).join(' · ');
        });
    }
    return entries;
}

function recDraftList() {
    const entries = [];
    try {
        for (let i = 0; i < localStorage.length; i++) {
            const key = localStorage.key(i);
            if (key !== REC_DRAFT_KEY && !key?.startsWith(REC_DRAFT_KEY + '.') && !key?.startsWith(REC_DRAFT_KEY + ':')) continue;
            const entry = recDraftEntry(key, localStorage.getItem(key));
            if (entry) entries.push(entry);
        }
    } catch (e) { /* запись сообщает об ошибке отдельно */ }
    return recDraftVariants(entries.sort((a,b) => b.savedAt - a.savedAt));
}

function recDraftBusy() {
    return REC.situationSession || REC.situationRuleEdit || REC.teach || REC.on || REC.submitting
        || REC.runStarting || REC.run?.active || REC.runPending;
}

function recDraftCanLeave() {
    if (recDraftBusy()) { toast(t('draft.busy'), 'bad'); return false; }
    if (REC.draftError && !recSave()) { toast(t('draft.write_error'), 'bad'); return false; }
    return true;
}

function recSave() {
    if (REC.teach) return;
    if (REC.situationSession) { if (window.situationRemember) situationRemember(); return; }
    if (REC.situationRuleEdit) return;
    const owner = recDraftOwner();
    const empty = !REC.steps.length && !Object.keys(REC.params || {}).length && !REC.situations?.length;
    if (!REC.edit && empty && !REC.draftForm) {
        if (owner) recDraftClear();
        return true;
    }
    // Не создавать правку от одного входа и остановки записи.
    if (REC.edit && REC.savedSig && !REC.draftForm && typeof stCurSig === 'function' && stCurSig() === REC.savedSig) {
        if (owner) recDraftClear();
        return true;
    }
    // Не сохранять кадры экрана в хранилище браузера. Кропы из файла
    // восстанавливаются по имени только для той же версии рецепта.
    const steps = REC.steps.map(s => ({...s, shot:null, crop:null,
        ...(s._click ? {_click:{...s._click, crop:null}} : {})}));
    try {
        let key = recDraftKey();
        const previous = localStorage.getItem(key);
        const conflict = owner && previous !== owner.raw;
        if (conflict || (!owner && previous !== null)) key = REC_DRAFT_KEY + ':' + recStepUid();
        const deviceState = typeof S === 'undefined' ? null : S;
        const serial = deviceState?.active || '';
        const raw = JSON.stringify({steps, params:REC.params, situations:REC.situations || [],
            nextId:REC.nextId, command:!!REC.command, edited:!!REC.edit, editKey:REC.edit?.key,
            revision:REC.edit?.revision, title:REC.edit?.meta?.name, form:REC.draftForm,
            serial, phone:deviceState?.devices?.find(d => d.serial === serial)?.name, baseWidth:REC.baseWidth,
            missingCrop:REC.steps.some(s => s.crop && !s.cropName), savedAt:Date.now()});
        localStorage.setItem(key,raw);
        REC.draftOwner = {key,raw,edit:REC.edit};
        REC_DRAFT_SNOOZED.delete(key);
        if (conflict) toast(t('draft.separate'));
        if (REC.draftError) toast(t('draft.recovered'), 'ok');
        REC.draftError = false;
        return true;
    } catch (e) {
        if (!REC.draftError) toast(t('draft.write_error'), 'bad');
        REC.draftError = true;
        return false;
    }
}

function recDraftApply(entry, assets = {}, missing = false) {
    if (!recDraftCurrent(entry) || (!missing && (REC.edit?.key || '') !== entry.editKey)) return false;
    const d = JSON.parse(entry.raw);
    const changed = missing || d.revision && REC.edit?.revision && d.revision !== REC.edit.revision;
    if (changed) {
        // Не связываем старый набор шагов с новой версией файла.
        REC.edit = REC.base = REC.savedSig = null;
        assets = {};
        d.form = {...d.form, name:entry.title + ' · ' + t('draft.copy'), key:''};
    }
    REC.steps = d.steps;
    REC.params = d.params || {};
    REC.situations = d.situations || [];
    REC.draftForm = d.form || null;
    REC.draftError = false;
    REC.draftOwner = {...entry, edit:REC.edit};
    REC.baseWidth = d.baseWidth || (REC.edit ? REC.baseWidth : null);
    if (typeof d.command === 'boolean') REC.command = d.command;
    REC.nextId = REC.steps.reduce((n,s) => Math.max(n, (Number(s.id) || 0) + 1), d.nextId || 1);
    REC.open = REC.insertAfter = REC.lastSig = null;
    REC.sel?.clear();
    REC.issues = new Map();
    for (const step of REC.steps) {
        if (step.cropName && assets[step.cropName]) step.crop = assets[step.cropName];
    }
    window.stHistReset?.();
    recRender();
    recSync();
    if (changed) toast(t('draft.version_changed'), 'bad');
    else if (d.missingCrop) toast(t('draft.check_images'));
    return true;
}

function recDraftSnoozed(storageKey) {
    return REC_DRAFT_SNOOZED.has(storageKey);
}

function recDraftOffer(storageKey, title, onRestore) {
    let entry;
    try { entry = recDraftEntry(storageKey, localStorage.getItem(storageKey)); }
    catch (e) { return; }
    if (!entry || entry.editKey !== (REC.edit?.key || '') || recDraftSnoozed(storageKey)) return;

    const edit = REC.edit, request = REC.editRequest, steps = REC.steps, serial = S.active;
    const current = () => REC.edit === edit && request === REC.editRequest && REC.steps === steps && serial === S.active;
    const meta = [entry.phone, draftAgo(entry.savedAt, Date.now())].filter(Boolean).join(' · ');
    $('mTitle').textContent = title;
    $('mBody').innerHTML = `<p><b>${esc(entry.title)}</b> · ${esc(t('draft.steps_count',{n:entry.count}))}</p>
        <p>${esc(meta)}</p><p class="dim">${esc(entry.serial && serial !== entry.serial ? t('draft.different_phone') : t('draft.podskazka'))}</p>`;
    $('mActs').innerHTML = `<button class="danger sm" id="mDraftDel">${esc(t('draft.udalit'))}</button>
        <span class="sp"></span><button class="sm" id="mDraftLater">${esc(t('draft.ne_seychas'))}</button>
        <button class="primary" id="mDraftOk">${esc(t('draft.vosstanovit'))}</button>`;
    $('mDraftLater').onclick = () => {
        if (!current()) return;
        REC_DRAFT_SNOOZED.add(storageKey);
        closeModal();
    };
    $('mDraftDel').onclick = () => {
        if (!current() || !armConfirm($('mDraftDel'), t('draft.udalit_tochno'))) return;
        if (recDraftDelete(entry)) closeModal();
    };
    $('mDraftOk').onclick = () => {
        if (!current()) return;
        closeModal();
        if (recDraftApply(entry, REC.edit?.draftAssets)) onRestore?.();
    };
    openModal();
    $('mDraftOk').focus();
}

function recRestore() {
    if (REC.steps.length || REC.edit || REC.teach || REC.situationSession || REC.situationRuleEdit) return;
    const drafts = recDraftList();
    const latest = drafts.find(d => !d.editKey && d.command === !!REC.command);
    if (latest || !drafts.length) recDraftOffer(latest?.key || REC_DRAFT_KEY, t('draft.vosstanovit_title'));
}

function recDraftResume(entry) {
    if (!recDraftCurrent(entry) || !recDraftCanLeave()) return;
    const view = S.view, request = REC.editRequest, steps = REC.steps;
    closeModal();
    const resume = async serial => {
        if (S.view !== view || REC.editRequest !== request || REC.steps !== steps || !recDraftCurrent(entry) || !recDraftCanLeave()) return;
        setActive(serial);
        if (recDraftOwner()?.raw === entry.raw && REC.draftOwner.key === entry.key) {
            recOpen(true);
            if (serial !== entry.serial) recSave();
            return;
        }
        if (entry.editKey) {
            const editor = await editScenario(entry.editKey, null, entry);
            if (!editor || editor !== REC.edit || S.active !== serial || S.view !== 'device') return;
            if (recDraftApply(entry, editor.draftAssets) && serial !== entry.serial) recSave();
        } else {
            recNew(entry.command, true);
            if (!REC.edit && REC.builder && S.active === serial && S.view === 'device'
                && recDraftApply(entry) && serial !== entry.serial) recSave();
        }
    };
    const previous = S.devices.find(d => d.serial === entry.serial && d.online && !d.busy_job && d.enabled !== false
        && !d.lab_only && !d.lab_state_error && !S.hidden.has(d.serial));
    if (previous) return resume(previous.serial);
    pickPhone(t('draft.choose_phone'), resume, !!entry.serial);
}


/* ------------------------------------------------------------------ оверлей */

/* Слой позиционируется по прямоугольнику картинки, а не .stage: #screen
   центрируется во flex-контейнере и ужат max-width/max-height — рамки,
   посчитанные по .stage, уехали бы на её поля. */
function recOverlaySync() {
    const layer = $('recLayer'), img = $('screen');
    if (!layer || !img) return;
    const image = img.getBoundingClientRect();
    const stage = img.parentElement.getBoundingClientRect();
    layer.style.left = (image.left - stage.left) + 'px';
    layer.style.top = (image.top - stage.top) + 'px';
    layer.style.width = image.width + 'px';
    layer.style.height = image.height + 'px';
}

function recOverlayOff() {
    const layer = $('recLayer');
    if (!layer) return;
    layer.style.display = 'none';
    REC.hover = null;
    layer.innerHTML = '';
}

function recOverlayRender() {
    const layer = $('recLayer');
    if (!layer) return;
    if (!REC.on || REC.stale || !REC.dump || !REC.dump.nodes.length) {
        recOverlayOff();
        return;
    }
    recOverlaySync();
    layer.style.display = 'block';
    /* Рамку получает и кликабельный узел без подписи: Compose-плитки часто
       не несут ни text, ни resourceId, но по ним нужно уметь записать шаг.
       Прятать их — «не видно всё дерево» глазами пользователя. */
    layer.innerHTML = REC.dump.nodes
        .filter(node => node.clickable || node.text || node.resourceId || node.description)
        .map(node => {
            const [x1, y1, x2, y2] = node.bounds;
            const anon = (node.text || node.resourceId || node.description) ? '' : ' anon';
            return `<div class="rb${anon}" data-node="${node.id}" style="left:${x1 * 100}%;top:${y1 * 100}%;`
                + `width:${(x2 - x1) * 100}%;height:${(y2 - y1) * 100}%"></div>`;
        })
        .join('');
}

/* Only the resolved target changes as the cursor moves. Do not rebuild
   the whole Android tree on each pointer transition. */
function recHoverTarget(hit) {
    const layer = $('recLayer');
    if (!layer) return;
    const target = hit && REC.dump?.nodes[hit.target];
    const id = target?.id ?? null;
    if (id === REC.hover) return;
    REC.hover = id;
    layer.querySelector('.hov')?.classList.remove('hov');
    layer.querySelector('.rec-hover-tip')?.remove();
    if (!target) return;
    layer.querySelector(`[data-node="${id}"]`)?.classList.add('hov');
    const sel = target.selectors?.[0];
    const point = !sel || sel.call !== 'click' || sel.oversized;
    const choice = !point && recClickChoice(target, REC.dump.nodes);
    const anchor = choice && choice.scopes[0];
    const text = point ? 'Запишется точка' : recFeatText(choice.selector.args);
    const tip = document.createElement('span');
    tip.className = 'rec-hover-tip';
    const shaky = !anchor && (point || sel.matches !== 1 || sel.dynamic || sel.fragile || sel.obfuscated);
    if (shaky) tip.classList.add('risky');
    tip.textContent = anchor ? text + ' · ' + anchor.name : text + (point ? '' : shaky ? ' · проверьте цель' : ' · одно совпадение');
    const [, top, , bottom] = target.bounds;
    if (top + bottom > 1) tip.style.bottom = 'calc(' + Math.min(87, (1-top)*100) + '% + 5px)';
    else tip.style.top = 'calc(' + Math.min(87, bottom*100) + '% + 5px)';
    layer.appendChild(tip);
}

/* Подсветка под курсором. Слушаем .stage, а не слой: у слоя выключена мышь,
   а узел #screen пересоздаётся при каждом startStream(). */
(function initRecorderHover() {
    const stage = document.querySelector('.stage');
    if (!stage) return;

    stage.addEventListener('mousemove', ev => {
        if (!REC.on || REC.stale) return;
        const rect = $('screen').getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        const hit = recHit((ev.clientX - rect.left) / rect.width,
            (ev.clientY - rect.top) / rect.height);
        recHoverTarget(hit);
    });

    stage.addEventListener('mouseleave', () => {
        if (REC.hover != null) recHoverTarget(null);
    });

    if (window.ResizeObserver) new ResizeObserver(recOverlaySync).observe(stage);
    window.addEventListener('resize', recOverlaySync);

    /* Холст тоже зависит от ширины окна: карточка считает свою ширину от
       ширины #recScheme (grNodeW). Перерисовываем не на каждый пиксель
       ресайза, а по его окончании — раскладка всего сюжета не стоит того,
       чтобы считаться сотню раз за одно перетаскивание края окна. */
    let schemeResize;
    let lastNodeW = null;
    const host = $('recScheme');
    if (host && window.ResizeObserver) {
        new ResizeObserver(() => {
            clearTimeout(schemeResize);
            schemeResize = setTimeout(() => {
                if (REC.view !== 'scheme') return;
                /* Перерисовываем, только если ширина карточки правда
                   изменилась. recSchemeSpine() пересобирает innerHTML
                   целиком, и без этой проверки каждый тик ресайза
                   создавал узлы заново — вместе с ними заново
                   проигрывались анимации появления (рисунок заглушки
                   моргал на всю ширину экрана). grNodeW() к тому же
                   меняется ступенькой, а не на каждый пиксель: между
                   ступеньками перерисовывать нечего. */
                const w = grNodeW();
                if (w === lastNodeW) return;
                lastNodeW = w;
                recSchemeSpine();
            }, 120);
        }).observe(host);
    }
})();

/* ------------------------------------------------------------------ сохранение */

/* На сервер уезжает только то, что нужно генератору: миниатюры,
   альтернативы селекторов и метки уникальности остаются в браузере. */
/* Имя файла кропа. Только латиница: бэкенд проверяет имя регуляркой, а
   подписи элементов русские, и транслитерация тут ненадёжна. Номер берётся
   от текущей позиции шага, а не от момента записи, — шаги переставляют и
   удаляют, и иначе имена разъехались бы со своими шагами. */
function recAssetName(index) {
    return String(index + 1).padStart(2, '0') + '_click.png';
}

/* Финальный экран — только явное ожидание текста в конкретном приложении.
   Этот шаг проходит тот же серверный контракт, что и проверка из ИИ-мастера. */
function recExactScreenWait(steps) {
    const index = steps.length - 1, step = steps[index];
    if (!step || step.kind !== 'wait' || step.args?.timeout !== 20 || step.args?.on_fail !== 'fail'
        || step.optional || step.retries || step.param || step.any?.length !== 1) return null;
    if (steps.some((s, i) => i < index && Number.isInteger(s.args?.span) && i + s.args.span >= index)) return null;
    const match = /^(text|packageName)=("(?:[^"\\]|\\.)*"), (text|packageName)=("(?:[^"\\]|\\.)*")$/.exec(step.any[0]);
    if (!match || match[1] === match[3]) return null;
    try {
        const value = {[match[1]]: JSON.parse(match[2]), [match[3]]: JSON.parse(match[4])};
        if (!value.text?.trim() || !/^[A-Za-z]\w*(\.[A-Za-z]\w*)+$/.test(value.packageName)) return null;
        return {text: value.text, package: value.packageName};
    } catch (_) { return null; }
}

function recExpectedRead(steps) {
    return steps[steps.length - 1]?.expected_screen === true ? recExactScreenWait(steps) : null;
}

function recExpectedSteps(steps, expected, meta) {
    if (expected === undefined) return steps;
    const marked = recExpectedRead(steps);
    if (meta?.resume && marked?.text === expected.text && marked.package === expected.package) return steps;
    const base = marked ? steps.slice(0, -1) : steps.slice();
    if (expected.text?.trim()) {
        const exact = recExactScreenWait(base);
        if (exact?.text === expected.text.trim() && exact.package === expected.package.trim()) {
            base[base.length - 1] = {...base[base.length - 1], expected_screen: true};
        } else if (!meta?.resume) {
            base.push({kind: 'wait', args: {timeout: 20, on_fail: 'fail'}, expected_screen: true,
                any: [`text=${JSON.stringify(expected.text.trim())}, packageName=${JSON.stringify(expected.package.trim())}`]});
        }
    }
    return base;
}

function recExpectedFormValue() {
    const text = $('recExpectedText')?.value, app = $('recExpectedApp')?.value;
    return typeof text === 'string' && typeof app === 'string'
        ? {text: text.trim(), package: app.trim()} : undefined;
}

async function recExpectedUsePhone() {
    const form = $('recSaveDialogForm'), input = $('recExpectedApp');
    const button = $('recExpectedPhone'), status = $('recExpectedAppStatus');
    if (!form || !input || !button || !status || button.disabled) return;
    const serial = form.dataset.serial;
    if (!serial || S.active !== serial || !S.devices.some(d => d.serial === serial && d.online)) {
        status.textContent = 'Откройте подключённый телефон и снова откройте сохранение.';
        return;
    }
    const owner = {view: S.view, steps: REC.steps, edit: REC.edit, value: input.value, edits: input.dataset.edits};
    const current = () => $('recSaveDialogForm') === form && $('recExpectedApp') === input
        && $('modal').classList.contains('on') && S.active === serial && S.view === owner.view
        && REC.steps === owner.steps && REC.edit === owner.edit;
    button.disabled = true;
    status.textContent = 'Читаем приложение, открытое на телефоне…';
    try {
        const device = await api('/api/devices/' + encodeURIComponent(serial));
        if (!current()) return;
        if (input.value !== owner.value || input.dataset.edits !== owner.edits) {
            status.textContent = 'Поле изменено — введённое значение сохранено.';
            return;
        }
        if (device?.serial !== serial || device.online !== true || typeof device.current_app !== 'string'
            || !/^[A-Za-z]\w*(\.[A-Za-z]\w*)+$/.test(device.current_app)) throw Error('unmeasured');
        input.value = device.current_app;
        status.textContent = 'Взято приложение, открытое на телефоне сейчас. Проверьте, что это нужное приложение.';
    } catch (_) {
        if (current()) status.textContent = input.value !== owner.value || input.dataset.edits !== owner.edits
            ? 'Поле изменено — введённое значение сохранено.'
            : 'Не удалось определить приложение. Откройте его на телефоне и повторите или укажите код вручную.';
    } finally {
        if ($('recSaveDialogForm') === form) button.disabled = false;
    }
}

function recExpectedError(expected, steps, meta) {
    const marked = recExpectedRead(steps);
    if (!expected?.text) return meta?.resume && marked
        ? 'Для продолжения нельзя удалить последний контрольный экран' : '';
    if (!/^[A-Za-z]\w*(\.[A-Za-z]\w*)+$/.test(expected.package))
        return 'Укажите код приложения, например com.example.app';
    if (steps.some(s => s.kind === 'finish'))
        return 'После шага завершения финальный экран проверить нельзя';
    const base = marked ? steps.slice(0, -1) : steps;
    if (meta?.resume) {
        if (marked?.text === expected.text && marked.package === expected.package) return '';
        const exact = recExactScreenWait(base);
        if (exact?.text !== expected.text || exact.package !== expected.package)
            return 'Для продолжения используйте текст и приложение последнего шага «Ждать»';
    }
    if (base.some((s, i) => Number.isInteger(s.args?.span) && i + s.args.span >= base.length))
        return 'Закройте блок шагов перед проверкой финального экрана';
    return '';
}

function recPayload(meta, expected) {
    const assets = {};
    const steps = REC.steps.map((step, index) => {
        const out = {
            uid: step.uid || (step.uid = recStepUid()),
            kind: step.kind,
            args: step.args,
            selector: step.selector
                ? Object.assign({}, step.selector, {fallbacks: recFallbacks(step)})
                : null,
            param: step.param || null,
            note: step.kind === 'click' ? step.note : '',
        };
        if (step.stage) out.stage = {...step.stage};
        if (step.window_key) out.window_key = step.window_key;
        if (step.kind === 'expect') out.any = step.any || [];
        if (blockIsHead(step)) out.args = blockPayloadArgs(step);
        if (step.kind === 'until' || step.kind === 'if_seen') out.any = (step.args?.otherwise ? blockPairHead(step)?.any : step.any) || [];
        if (step.kind === 'wait' || step.kind === 'wait_gone') out.any = step.any || [];
        if (step.kind === 'wait' && step.expected_screen === true) out.expected_screen = true;
        if (step.kind === 'branch') {
            out.arms = (step.arms || []).map(arm => ({
                name: arm.name, any: arm.any || [], run: arm.run || '',
            }));
            out.report = step.report !== false;
        }
        if (step.kind === 'click') {
            if (step.texts && step.texts.length) out.texts = step.texts;
            if (step.point) out.point = step.point;
            if (step.within) out.within = step.within;
            else if (step.near) out.near = step.near;
            if ((step.within || step.near) && step.point_rel) out.point_rel = step.point_rel;
            if (step.scroll) out.scroll = {dir: step.scroll.dir, max: step.scroll.max};
            if (step.crop && Object.keys(assets).length < REC_ASSETS_MAX) {
                out.crop = recAssetName(index);
                assets[out.crop] = step.crop;
            }
        }
        if (step.pos) out.pos = step.pos;
        if (step.optional) out.optional = true;
        if (step.retries) out.retries = step.retries;
        return out;
    });

    const body = {meta: meta, params: REC.params, steps: recExpectedSteps(steps, expected, meta)};
    if (REC.situations?.length) body.situations = REC.situations;
    if (Object.keys(assets).length) {
        body.assets = assets;
        /* При правке масштаб считается от устройства ЗАПИСИ: кропы приехали с
           него, а правят сценарий часто с другого телефона. */
        body.screen_width = REC.baseWidth || REC.screenWidth || null;
    }
    return body;
}

function recMeta() {
    const resume = $('recResume') ? $('recResume').checked : !!REC.edit?.meta?.resume;
    return {
        ...(resume ? {resume: {schema: 1, scope: 'screen'}} : {}),
        name: ($('recName') && $('recName').value.trim()) || 'Записанный сценарий',
        description: ($('recDesc') && $('recDesc').value.trim()) || '',
        watch_popups: $('recPopups') ? $('recPopups').checked : resume ? !!REC.edit?.meta?.watch_popups : true,
        human: $('recHuman') ? $('recHuman').checked : !!REC.edit?.meta?.human,
        command: $('recCmd') ? $('recCmd').checked : !!REC.command,
    };
}

async function recPreview() {
    if (!REC.steps.length) {
        toast('ещё нет ни одного шага', 'bad');
        return;
    }
    try {
        const source = await api('/api/recorder/preview', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(recPayload(recMeta())),
        });
        $('mTitle').textContent = 'Сгенерированный код';
        $('mBody').innerHTML = `<pre class="log" style="max-height:60vh">${esc(source)}</pre>`;
        $('mActs').innerHTML = '<span class="sp"></span>'
            + '<button class="sm" onclick="closeModal()">Закрыть</button>';
        openModal();
    } catch (e) {
        toast(e.message, 'bad');
    }
}

const REC_TRANSLIT = {
    а: 'a', б: 'b', в: 'v', г: 'g', д: 'd', е: 'e', ё: 'e', ж: 'zh', з: 'z',
    и: 'i', й: 'y', к: 'k', л: 'l', м: 'm', н: 'n', о: 'o', п: 'p', р: 'r',
    с: 's', т: 't', у: 'u', ф: 'f', х: 'h', ц: 'c', ч: 'ch', ш: 'sh', щ: 'sch',
    ъ: '', ы: 'y', ь: '', э: 'e', ю: 'yu', я: 'ya',
};

/* Имя файла — подсказка, не защита: ключ всё равно проверяется на сервере. */
function recSlug(name) {
    const latin = String(name).toLowerCase().split('')
        .map(ch => (ch in REC_TRANSLIT ? REC_TRANSLIT[ch] : ch)).join('');
    const key = latin.replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 48);
    return /^[a-z]/.test(key) ? key : ('s_' + key).slice(0, 48);
}

function recSaveForm() {
    if (REC.situationSession || REC.situationRuleEdit) return situationReview();
    if (REC.teach) return recTeachForm();   // учим обходить, а не пишем сценарий
    if (!REC.steps.length) {
        toast('ещё нет ни одного шага', 'bad');
        return;
    }
    if (!blockEmptyCheck()) return;
    if (REC.on) recPause();

    /* При правке форма не спрашивает заново то, что уже известно: она
       показывает нынешние название, описание и флаги файла. Имя файла
       менять нельзя — смена ключа означала бы «сохранить копию», а нажали
       «править». */
    const правка = REC.edit;
    const meta = {...(правка && REC.edit.meta), ...REC.draftForm};
    const command = meta.command === undefined ? !!REC.command : !!meta.command;
    const baseName = meta.name || (command ? 'Новая команда' : 'Записанный сценарий');
    let имя = baseName, ключ = правка ? REC.edit.key : recSlug(имя);
    // Suggest an unused default for a fresh recording, even when the slug was clipped.
    // The server still checks collisions, including changes made in another tab.
    if (!правка) {
        const keys = new Set((S.scenarios || []).map(s => s.key));
        const names = new Set((S.scenarios || []).map(s => s.name));
        for (let n = 2; keys.has(ключ) || names.has(имя); n++) {
            имя = baseName + ' · ' + n;
            const suffix = '_' + n;
            ключ = recSlug(baseName).slice(0,48-suffix.length) + suffix;
        }
    }
    if (REC.draftForm) {
        имя = meta.name;
        if (!правка) ключ = meta.key || recSlug(имя);
    }
    const popups = meta.watch_popups === undefined ? true : !!meta.watch_popups;
    const human = !!meta.human;
    const canBeCommand = command || REC.steps.length <= 8;
    const runAfter = !!recRunAfterPending();
    const lastApp = [...REC.steps].reverse().find(s => s.kind === 'launch_app' && !s.param && s.args?.package);
    const expected = REC.draftForm?.expected || recExpectedRead(REC.steps) || {text: '', package: lastApp?.args.package || ''};

    const saveTitle = asCommand => {
        $('mTitle').textContent = правка ? 'Сохранить изменения' : asCommand ? 'Сохранить команду' : 'Сохранить сценарий';
    };
    saveTitle(command);
    $('mBody').innerHTML = `
    <form id="recSaveDialogForm" class="rec-save-form" data-serial="${esc(S.active || '')}" onsubmit="event.preventDefault();recSubmit(${правка ? 'true' : 'false'})">
    <div class="rec-save-field rec-save-name"><label for="recName">Название</label>
      <input type="text" id="recName" value="${esc(имя)}" autocomplete="off"
             ${правка ? '' : `oninput="$('recKey').value = recSlug(this.value)"`}></div>
    <input type="text" id="recDesc" aria-label="${command ? 'Описание команды' : 'Описание сценария'}" value="${esc(meta.description || '')}"
           placeholder="Описание по желанию">
        ${canBeCommand ? `<label class="kb rec-save-check" title="${esc(t('cmd.hint'))}"><input type="checkbox" id="recCmd" ${command ? 'checked' : ''}>
          <span>Команда на пульте <small>${REC.steps.length > 8 ? 'Больше 8 шагов. Снимите отметку для сохранения сценария.' : 'до 8 шагов'}</small></span></label>` : '<input type="checkbox" id="recCmd" hidden>'}
    <details class="rec-save-expected"${expected.text ? ' open' : ''}>
      <summary>${recIcon('check-circle')}<span>Проверка экрана</span>
        <small id="recExpectedFlag" ${expected.text ? '' : 'hidden'}>Вкл.</small></summary>
      <div class="rec-save-expected-fields">
        <div class="rec-save-field"><label for="recExpectedText">Какой текст появится в конце?</label>
          <input type="text" id="recExpectedText" value="${esc(expected.text)}" maxlength="500" autocomplete="off" placeholder="Например, Готово"
            oninput="$('recExpectedFlag').hidden = !this.value.trim()">
          <small>Без личных данных. Оставьте пустым, чтобы отключить проверку.</small></div>
        <div class="rec-save-field"><label for="recExpectedApp">Код приложения</label>
          <div class="rec-save-app"><input type="text" id="recExpectedApp" value="${esc(expected.package)}" autocomplete="off" spellcheck="false" placeholder="com.example.app"
            aria-describedby="recExpectedAppStatus" oninput="this.dataset.edits = String(Number(this.dataset.edits || 0) + 1)">
            <button type="button" class="sm" id="recExpectedPhone" onclick="recSaveReadApp()">Взять с телефона</button></div>
          <small id="recExpectedAppStatus" role="status" aria-live="polite">Откройте приложение на телефоне, чтобы взять его код.</small></div>
        <p>Проверка подтверждает только текст на экране. Результат в сервисе нужно сверить отдельно.</p>
      </div>
    </details>
    <details class="rec-save-options">
      <summary>${recIcon('sliders')}<span>Запуск и файл</span></summary>
      <div class="rec-save-advanced">
        ${правка
            ? `<input type="hidden" id="recKey" value="${esc(ключ)}"><p class="rec-save-file">Файл <span>${esc(ключ)}.py</span></p>`
            : `<div class="rec-save-field"><label for="recKey">Имя файла</label><input type="text" id="recKey" value="${esc(ключ)}" autocomplete="off" spellcheck="false"></div>`}
        <fieldset class="rec-save-execution"><legend>При запуске</legend>
          <label class="kb rec-save-check"><input type="checkbox" id="recPopups" ${popups ? 'checked' : ''}><span>Закрывать всплывающие окна</span></label>
          <label class="kb rec-save-check" title="Паузы, разброс тапов, живые свайпы и печать"><input type="checkbox" id="recHuman" ${human ? 'checked' : ''}><span>Естественные паузы и движения</span></label>
        </fieldset>
        ${typeof recResumeOption === 'function' ? recResumeOption(meta) : ''}
      </div>
    </details>
    ${runAfter && !правка ? `<p class="rec-save-hint">${esc(t('rec.sohranit_dlya_proverki'))}</p>` : ''}
    ${правка ? '<p class="rec-save-notice">' + recIcon('alert') + '<span>Ручные правки в коде Python будут заменены.</span></p>' : ''}
      <div id="recSaveError" role="alert" hidden></div>
    </form>`;
    $('mActs').innerHTML = `<label class="kb rec-save-stay"><input type="checkbox" id="recStay" form="recSaveDialogForm" ${runAfter ? 'checked' : ''}><span>Остаться в редакторе</span></label><span class="sp"></span>`
        + '<button type="submit" form="recSaveDialogForm" class="primary">Сохранить</button>';
    openModal();
    if (!правка) $('recName')?.select?.();
    $('recCmd')?.addEventListener?.('change', event => {
        const checked = event.target.checked;
        saveTitle(checked);
        $('recDesc').setAttribute('aria-label', checked ? 'Описание команды' : 'Описание сценария');
    });
    const form = $('recSaveDialogForm');
    form?.addEventListener('input', recSaveClearError);
    const steps = REC.steps;
    form?.addEventListener('input', () => {
        if (form !== $('recSaveDialogForm') || REC.steps !== steps || REC.edit !== правка) return;
        REC.draftForm = {...recMeta(), name:$('recName').value, key:$('recKey')?.value,
            expected:{text:$('recExpectedText').value, package:$('recExpectedApp').value}};
        recSave();
    });
    if (typeof recResumeToggle === 'function' && $('recResume')?.checked) recResumeToggle();
}

/* Диалог сохранения отвода. Условие человек выбирает сам: идентификатор
   переживает смену языка, но бывает пуст; текст нагляднее, но ломается на
   другой локали. Какой признак действительно отличает эту преграду, знает
   только тот, кто её видел. */
function recTeachForm() {
    if (!REC.teach) return;
    if (!REC.steps.length) {
        toast('сначала покажите кликами, как выйти', 'bad');
        return;
    }
    if (REC.on) recPause();

    const варианты = REC.teach.candidates.map((c, i) =>
        `<label class="kb"><input type="radio" name="teachWhen" value="${i}"
           ${i === 0 ? 'checked' : ''} style="accent-color:var(--accent)">
         ${esc(c.label)}</label>`).join('');

    $('mTitle').textContent = 'Сохранить автозакрытие';
    $('mBody').innerHTML = `
    <form id="recTeachDialogForm" onsubmit="event.preventDefault();recTeachSubmit()">
    <div class="row"><label>Название</label>
      <input type="text" id="teachName" value="Закрыть всплывающее окно"
             oninput="$('teachKey').value = recSlug(this.value)"></div>
    <div class="row"><label>Имя файла</label>
      <input type="text" id="teachKey" value="${esc(recSlug('Закрыть всплывающее окно'))}"></div>
    <div class="row"><label>Как узнать окно</label></div>
    <div class="rs-alts">${варианты}</div>
    <div class="row"><label class="kb">
      <input type="checkbox" id="teachGlobal" style="accent-color:var(--accent)">
      применять во всех приложениях, не только в ${esc(REC.teach.package ? recApp(REC.teach.package) : '—')}</label></div>
    </form>`;
    $('mActs').innerHTML = '<span class="sp"></span>'
        + '<button type="button" class="sm" onclick="closeModal()">Отмена</button>'
        + '<button type="submit" form="recTeachDialogForm" class="primary">Сохранить автозакрытие</button>';
    openModal();
}

async function recTeachSubmit() {
    const teach = REC.teach;
    if (!teach || teach.saving) return;
    const form = $('recTeachDialogForm'), steps = REC.steps, params = REC.params;
    const serial = S.active, view = S.view;
    const revision = JSON.stringify(recPayload(recMeta()));
    const formSignature = () => JSON.stringify([$('teachKey')?.value, $('teachName')?.value,
        $('teachGlobal')?.checked, document.querySelector('input[name="teachWhen"]:checked')?.value]);
    const formRevision = formSignature();
    const current = () => REC.teach === teach && REC.steps === steps && REC.params === params
        && S.active === serial && S.view === view && $('recTeachDialogForm') === form
        && formSignature() === formRevision
        && JSON.stringify(recPayload(recMeta())) === revision;
    const выбран = document.querySelector('input[name="teachWhen"]:checked');
    const body = recPayload(recMeta());
    body.key = $('teachKey').value.trim();
    body.name = $('teachName').value.trim();
    body.when = teach.candidates[Number(выбран.value)].selector;
    body.package = $('teachGlobal').checked ? '' : (teach.package || '');

    teach.saving = true;
    try {
        await post('/api/detours', body);
    } catch (e) {
        toast(e.message, 'bad');
        return;
    } finally {
        delete teach.saving;
    }
    if (!current()) {
        await loadScenarios(true);
        return;
    }
    closeModal();
    const resume = teach.resume;
    const resumeAt = teach.resumeAt;
    REC.teach = null;
    recBanner('');
    /* Вернуть отложенный сценарий; черновик переписываем им же, а не
       шагами обучения (их recSave успел туда положить). */
    if (recUnstash() && REC.steps.length) recSave();

    recRender();
    recSync();
    if (resume) {
        /* Человек уже прошёл экран руками, пока показывал, — запуск
           пересверится и пойдёт дальше; в следующий раз отвод сработает сам. */
        const resumed = await decideJob(resume, 'retry', resumeAt);
        if (resumed) toast('запомнил — запуск продолжается', 'ok');
        else toast('автозакрытие сохранено; запуск не возобновлён — проверьте его состояние', 'bad');
    } else {
        toast('автозакрытие сохранено', 'ok');
    }
    await loadScenarios(true);
}

function recSaveClearError() {
    $('recSaveError').hidden = true;
    $('recName')?.removeAttribute?.('aria-invalid');
    $('recExpectedAppStatus').hidden = false;
    $('recExpectedApp').removeAttribute('aria-invalid');
    $('recExpectedText').removeAttribute('aria-invalid');
}

async function recSaveReadApp() {
    const status = $('recExpectedAppStatus');
    recSaveClearError();
    await recExpectedUsePhone();
    if (status === $('recExpectedAppStatus') && status.getClientRects().length)
        status.scrollIntoView({block:'nearest'});
}

async function recSubmit(overwrite) {
    if (REC.submitting) return;
    const key = REC.edit ? REC.edit.key : $('recKey').value.trim();
    const meta = recMeta();
    const expected = typeof recExpectedFormValue === 'function' ? recExpectedFormValue() : undefined;
    const errorBox = $('recSaveError');
    const nameField = $('recName');
    if (nameField && !nameField.value.trim()) {
        if (errorBox) {
            errorBox.textContent = t('rec.name_missing');
            errorBox.hidden = false;
            nameField.closest?.('.rec-save-field')?.append(errorBox);
        }
        nameField.setAttribute?.('aria-invalid', 'true');
        nameField.focus?.();
        errorBox?.scrollIntoView?.({block:'nearest'});
        return;
    }
    const expectedError = expected && recExpectedError(expected, REC.steps, meta);
    if (expectedError) {
        if (errorBox) { errorBox.hidden = false; errorBox.textContent = expectedError; }
        const section = document.querySelector('.rec-save-expected');
        if (section) section.open = true;
        const badApp = !/^[A-Za-z]\w*(\.[A-Za-z]\w*)+$/.test(expected.package);
        const field = $(badApp && expected.text ? 'recExpectedApp' : 'recExpectedText');
        if (errorBox && field?.closest) {
            if (field.id === 'recExpectedApp') $('recExpectedAppStatus').hidden = true;
            field.closest('.rec-save-field')?.append(errorBox);
            field.setAttribute('aria-invalid','true');
        }
        field?.focus?.();
        errorBox?.scrollIntoView?.({block:'nearest'});
        return;
    }
    if (errorBox) $('recSaveDialogForm')?.append?.(errorBox);
    const body = recPayload(meta, expected);
    /* Пока запрос идёт, Escape разрешает вернуться в редактор или открыть
       другой сценарий. Ответ сохраняет отправленную версию, не нынешнюю:
       ни чужой черновик, ни более новые правки сбрасывать нельзя. */
    const revision = JSON.stringify(body);
    const owner = {edit: REC.edit, teach: REC.teach, steps: REC.steps, params: REC.params,
        builder: REC.builder, form: $('recName'),
        view: typeof S !== 'undefined' ? S.view : null,
        serial: typeof S !== 'undefined' ? S.active : null};
    const current = () => REC.edit === owner.edit && REC.teach === owner.teach
        && REC.steps === owner.steps && REC.params === owner.params && REC.builder === owner.builder
        && $('recName') === owner.form
        && (REC.edit ? REC.edit.key : $('recKey').value.trim()) === key
        && (typeof S === 'undefined' || S.view === owner.view && S.active === owner.serial)
        && JSON.stringify(recPayload(recMeta(), typeof recExpectedFormValue === 'function'
            ? recExpectedFormValue() : undefined)) === revision;
    body.key = key;
    body.overwrite = !!overwrite;
    const правка = !!REC.edit;
    if (правка && REC.edit.revision) body.expected_revision = REC.edit.revision;
    const stay = !!($('recStay') && $('recStay').checked);
    const buttons = [...$('mActs').querySelectorAll('button'), ...(errorBox ? errorBox.querySelectorAll('button') : [])];
    REC.submitting = true;
    buttons.forEach(b => { b.disabled = true; });
    if (errorBox) errorBox.hidden = true;
    let saved;
    try {
        saved = await post('/api/recorder/save', body);
    } catch (e) {
        if (!current()) {
            toast(e.message, 'bad');
            return;
        }
        if (!overwrite && /уже существует/.test(e.message)) {
            const options = document.querySelector('.rec-save-options');
            if (options) options.open = true;
            $('recKey')?.focus?.();
            if (errorBox) {
                errorBox.hidden = false;
                errorBox.innerHTML = `<p>${esc(e.message)} Измените имя файла, чтобы сохранить отдельно.</p><button type="button" class="danger" onclick="recSubmit(true)">${esc(t('device.zamenit'))}</button>`;
                errorBox.scrollIntoView?.({block:'nearest'});
            }
            return;
        }
        if (errorBox) { errorBox.hidden = false; errorBox.textContent = e.message; }
        toast(e.message, 'bad');
        return;
    } finally {
        REC.submitting = false;
        buttons.forEach(b => { b.disabled = false; });
    }

    if (!current()) {
        await loadScenarios(true);
        return;
    }
    if (stay) {
        if (expected) {
            const prior = recExpectedRead(REC.steps);
            if (prior?.text !== expected.text || prior.package !== expected.package) {
                if (prior) REC.steps.pop();
                if (expected.text) {
                    const exact = recExactScreenWait(REC.steps);
                    if (exact?.text === expected.text && exact.package === expected.package)
                        REC.steps[REC.steps.length - 1].expected_screen = true;
                    else REC.steps.push(recAdopt(body.steps[body.steps.length - 1], {}));
                }
            }
        }
        await recStayAfterSave(key, body.meta, правка, saved?.revision);
        return;
    }
    closeModal();
    recDraftClear();   // до сброса REC.edit: ключ зависит от него
    REC.steps = [];
    REC.params = {};
    REC.open = null;
    REC.edit = null;
    REC.situations = [];
    REC.command = false;
    REC.baseWidth = null;
    recBanner('');
    recRender();
    recSync();
    recDone();
    await loadScenarios(true);
    pickScenario(key);
    toast(правка ? 'изменения сохранены' : meta.command ? 'Команда сохранена на пульте' : 'сценарий сохранён', 'ok',
        {label: 'Запустить на ферме →', onClick: () => openRunDialog({scenario: key})});
}

/* Выйти из режима, ничего не сохранив. Без этого режим был ловушкой:
   попал в него — и единственный выход перезагрузить страницу. */
function recModeOff(confirmed) {
    if (REC.situationSession || REC.situationRuleEdit) return situationCancel();
    const учили = !!REC.teach;
    const грязно = REC.draftForm || window.stCurSig && stCurSig() !== REC.savedSig;
    if (!confirmed && (грязно || учили && REC.steps.length)) {
        return confirmModal(учили ? 'Прервать обучение?' : 'Выйти без сохранения?',
            '<p>Несохранённые шаги пропадут. Файл сценария не изменится.</p>',
            'Выйти без сохранения', () => recModeOff(true), true);
    }
    /* Правка бросается вместе со шагами: они пришли из файла, и оставить их
       в конструкторе значило бы предложить сохранить копию под новым именем —
       не то, о чём просили. Черновик правки тоже стираем: он относится к
       сценарию, из которого мы только что вышли. */
    if (учили) {
        REC.teach = null;
        recBanner('');
        if (recUnstash() && REC.steps.length) recSave();
        recRender();
        recSync();
        toast(t('rec.obuchenie_prervano_vernuli'));
        return;
    }
    const editKey = REC.edit && REC.edit.key;
    if (REC.on) recPause();
    if (REC.edit) {
        recDraftClear();
        REC.situations = [];
        REC.command = false;
        REC.edit = null;
        REC.steps = [];
        REC.params = {};
        REC.open = null;
        REC.baseWidth = null;
        recRender();
    }
    REC.teach = null;
    recBanner('');
    recSync();
    if (editKey) {
        REC.builder = false;
        recDone();
        pickScenario(editKey);
    }
    toast('Правка закрыта, файл сценария не изменён');
}

/* ------------------------------------------------------------------ правка файла */

/* Сгенерированный .py в шаги обратно не разбирается — это односторонняя
   сборка. Поэтому конструктор сохраняет рядом рецепт (шаги в том виде, в
   каком их прислал браузер), и правка открывает именно его. */
async function editScenario(key, recovery = null, fromList = null) {
    if (REC.situationSession || REC.situationRuleEdit) return situationPending();
    if (REC.draftError && !recDraftCanLeave()) return;
    const steps = REC.steps, builder = REC.builder, pultEpoch = REC.pultEpoch || 0, on = REC.on;
    const before = REC.draftOwner;
    const request = ++REC.editRequest;
    const serial = S.active, view = S.view, editor = REC.edit;
    const current = () => request === REC.editRequest && S.active === serial
        && S.view === view && REC.edit === editor && REC.steps === steps && REC.on === on
        && REC.draftOwner === before && REC.builder === builder && (REC.pultEpoch || 0) === pultEpoch;
    let рецепт;
    try {
        рецепт = await api('/api/recorder/recipe/' + encodeURIComponent(key));
    } catch (e) {
        if (current() && fromList && e.status === 404 && recDraftCurrent(fromList)) {
            recNew(fromList.command, true);
            if (REC.builder && !REC.edit && S.active === serial && S.view === 'device') recDraftApply(fromList, {}, true);
            return;
        }
        if (current()) toast(e.message, 'bad');
        return;
    }
    if (!current() || (fromList && !recDraftCurrent(fromList))) return;
    if (!S.active) {
        return pickPhone('На каком телефоне править?', serial => {
            if (!current()) return;
            openDevice(serial);
            editScenario(key, recovery, fromList);
        });
    }

    if (REC.on) recPause();
    recDraftDetach();
    REC.insertAfter = null;
    REC.sel?.clear();
    REC.fold?.clear();
    REC.issues = new Map();
    REC.teach = null;
    REC.nextId = 1;
    REC.params = рецепт.params || {};
    REC.situations = рецепт.situations || [];
    REC.steps = (рецепт.steps || []).map(шаг => recAdopt(шаг, рецепт.assets || {}));
    recBlocksFromSpan();
    REC.open = null;
    REC.edit = {key, meta: рецепт.meta || {}};
    if (рецепт.revision) REC.edit.revision = рецепт.revision;
    Object.defineProperty(REC.edit, 'draftAssets', {value:рецепт.assets || {}});
    REC.command = !!(рецепт.meta && рецепт.meta.command);
    /* Ширина устройства записи: кропы приехали с него, и масштаб шаблона на
       прогоне считается от неё. Устройство, на котором правят, может быть
       другим — тогда новые кропы окажутся в чужом масштабе, поэтому дописывать
       картиночные шаги лучше на том же экране, что и записывали. */
    REC.baseWidth = рецепт.screen_width || null;

    recOpen(true);
    recBanner('');
    recSync();
    if (!fromList) recEditRestore(key);
    if (recovery && typeof jobFocusEditor === 'function') jobFocusEditor(recovery);
    return REC.edit;
}

function recRecipeName(рецепт) {
    return (рецепт.meta && рецепт.meta.name) || рецепт.key || '';
}

/* Шаг из рецепта в шаг конструктора. Рецепт хранит то, что уедет в файл, а
   конструктору нужно чуть больше: свой id и цепочка alts под радиокнопки
   выбора селектора. Скриншота и рамки цели в рецепте нет — миниатюры у
   загруженных шагов не будет, пока их не перезапишут записью. */
function recAdopt(шаг, assets) {
    const out = {
        id: REC.nextId++,
        uid: шаг.uid || recStepUid(),
        ...(шаг.stage ? {stage: {...шаг.stage}} : {}),
        ...(шаг.window_key ? {window_key: шаг.window_key} : {}),
        kind: шаг.kind,
        args: Object.assign({}, шаг.args || {}),
        selector: шаг.selector
            ? {call: шаг.selector.call, args: шаг.selector.args}
            : null,
        param: шаг.param || null,
        note: шаг.note || '',
        warn: '',
        adopted: true,
        texts: шаг.texts || [],
        point: шаг.point || null,
        any: шаг.any || null,
        arms: шаг.arms || null,
        pos: шаг.pos || null,
        optional: шаг.optional || false,
        retries: шаг.retries || 0,
        expected_screen: шаг.expected_screen === true,
        /* report значим только у развилки — у остальных шагов его нет ни в
           рецепте, ни в payload. */
        report: шаг.kind === 'branch' ? шаг.report !== false : undefined,
        crop: (шаг.crop && assets[шаг.crop]) || null,
        within: шаг.within || undefined,
        near: шаг.near || undefined,
        point_rel: шаг.point_rel || undefined,
        scroll: шаг.scroll ? {dir: шаг.scroll.dir, max: шаг.scroll.max} : undefined,
        cropName: шаг.crop || null,   // по нему кроп находится после черновика
    };
    /* Запасные селекторы живут в alts: recFallbacks() собирает их оттуда, и
       без восстановления цепочка терялась бы при первой же перезаписи. */
    if (шаг.selector) {
        out.alts = [{call: шаг.selector.call, args: шаг.selector.args}].concat(
            (шаг.selector.fallbacks || []).map(
                args => ({call: 'click', args: args})));
    }
    return out;
}

function recEditRestore(key) {
    const latest = recDraftList().find(d => d.editKey === key);
    recDraftOffer(latest?.key || REC_DRAFT_KEY + '.' + key, t('draft.pravka_title'));
}
