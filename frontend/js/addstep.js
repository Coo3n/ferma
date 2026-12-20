/* «Добавить шаг» — один выбор, разложенный по тому, что человек хочет
   сделать: действие, повторять, если на экране, иногда, другое. Раньше
   блоки жили в трёх местах (выделение, раскрытый шаг, «Логика» в
   библиотеке), и найти «повторять» можно было, только зная, где искать.

   addStepPlan — чистая: по месту вставки решает, какие пункты показать и
   какие выключить (с причиной). Её проверяет backend/tests/test_addstep_js.py.

   c = {sel: сколько шагов выбрано, inLoop: место вставки внутри повтора,
        depth: глубина места вставки, depthMax, phone: открыт ли телефон}

   Выбраны шаги — пункты-блоки берут их внутрь (recSelBlock), а действия и
   «другое» не показываются: им нечего делать с выделением. */
function addStepPlan(c) {
    const wrap = (c.sel || 0) > 0;
    const deep = !wrap && (c.depth || 0) >= c.depthMax ? 'deep' : null;
    const item = (key, off) => ({key, off: off || null});
    /* Разделы слева, карточки справа — порядок меню: сначала то, что
       добавляют чаще всего (действия и свои команды), потом логика. */
    const groups = [];
    if (!wrap) groups.push({key: 'action', items: [item('presets'), item('wait'), item('wait_gone')]});
    if (!wrap) groups.push({key: 'mine', items: [item('mine')]});
    const repeat = [item('loop', deep), item('until', deep)];
    if (!wrap && c.inLoop) repeat.push(item('break'));
    groups.push({key: 'repeat', items: repeat});
    /* «Условия» — один пункт слева, внутри подзаголовки (sub): на экране,
       на телефоне, по шансу. Факты о телефоне телефон не требуют —
       проверка идёт на прогоне. */
    const sub = (s, it) => Object.assign(it, {sub: s});
    const cond = [sub('seen', item('if_seen', deep)), sub('seen', item('if_not', deep))];
    if (!wrap && c.branchAllowed) cond.push(sub('seen', item('screen_branch', c.phone ? null : 'phone')));
    if (!wrap && c.forkAllowed) cond.push(sub('seen', item('fork', deep)));
    if (!wrap) cond.push(sub('seen', item('anchor', c.phone ? null : 'phone')),
        sub('seen', item('account_check', c.phone ? null : 'phone')));
    ['phone_app', 'phone_no_app', 'phone_older', 'phone_battery', 'phone_offline', 'phone_space', 'phone_account']
        .forEach(k => cond.push(sub('phone', item(k, deep))));
    cond.push(sub('chance', item('chance', deep)));
    groups.push({key: 'cond', items: cond});
    if (!wrap) groups.push({key: 'other', items: [item('budget'), item('finish')]});
    return {wrap, groups};
}

/* Ключи строк — буквально: test_strings ищет t('…') в коде. */
function addStepGroupName(key) {
    return key === 'action' ? t('rec.dob_deystvie') : key === 'mine' ? t('rec.dob_moi')
        : key === 'repeat' ? t('rec.dob_povtoryat')
        : key === 'phone' ? addStepSubName('phone') : key === 'cond' ? t('rec.dob_usl') : t('rec.dob_drugoe');
}

function addStepSubName(key) {
    return key === 'seen' ? t('rec.dob_sub_screen') : key === 'phone' ? t('rec.dob_sub_phone') : t('rec.dob_sub_chance');
}

const ADD_STEP_GROUP_ICON = {action: 'pointer', mine: 'zap', repeat: 'repeat', cond: 'eye', phone: 'phone', other: 'layers'};

function addStepItemText(key) {
    switch (key) {
        case 'loop': return {icon: 'repeat', title: t('rec.dob_loop'), desc: t('rec.dob_loop_d')};
        case 'until': return {icon: 'search', title: t('rec.dob_until'), desc: t('rec.dob_until_d')};
        case 'break': return {icon: 'stop', title: t('rec.vyyti_iz_povtora'), desc: t('rec.l_break_d')};
        case 'if_seen': return {icon: 'eye', title: t('rec.l_esli'), desc: t('rec.l_esli_d')};
        case 'if_not': return {icon: 'eye-off', title: t('rec.l_esli_net'), desc: t('rec.l_esli_net_d')};
        case 'account_check': return {icon: 'shield', title: t('rec.dob_profile'),
            desc: t('rec.dob_profile_d')};
        case 'screen_branch': return {icon: 'branch', title: t('device.razvilka'), desc: t('device.esli_na_ekrane_to')};
        case 'fork': return {icon: 'branch', title: t('rec.dob_fork'), desc: t('rec.dob_fork_d')};
        case 'anchor': return {icon: 'crosshair', title: t('device.proverka_ekrana'),
            desc: t('device.stsenariy_proverit_chto_doshel')};
        case 'chance': return {icon: 'dices', title: t('rec.dob_chance'), desc: t('rec.dob_chance_d')};
        case 'wait': return {icon: 'eye', title: t('rec.dob_wait'), desc: t('rec.dob_wait_d')};
        case 'wait_gone': return {icon: 'eye-off', title: t('rec.dob_wait_gone'), desc: t('rec.dob_wait_gone_d')};
        case 'call': return {icon: 'layers', title: t('rec.l_call'), desc: t('rec.l_call_d')};
        case 'phone_app': return {icon: 'phone', title: t('rec.dob_tel_app'), desc: t('rec.dob_tel_app_d')};
        case 'phone_no_app': return {icon: 'phone', title: t('rec.dob_tel_no_app'), desc: t('rec.dob_tel_no_app_d')};
        case 'phone_older': return {icon: 'refresh', title: t('rec.dob_tel_older'), desc: t('rec.dob_tel_older_d')};
        case 'phone_battery': return {icon: 'battery', title: t('rec.dob_tel_battery'), desc: t('rec.dob_tel_battery_d')};
        case 'phone_offline': return {icon: 'wifi', title: t('rec.dob_tel_offline'), desc: t('rec.dob_tel_offline_d')};
        case 'phone_space': return {icon: 'download', title: t('rec.dob_tel_space'), desc: t('rec.dob_tel_space_d')};
        case 'phone_account': return {icon: 'shield', title: t('rec.dob_tel_account'), desc: t('rec.dob_tel_account_d')};
        case 'budget': return {icon: 'shield', title: t('rec.dob_budget'), desc: t('rec.dob_budget_d')};
        default: return {icon: 'check', title: t('rec.l_finish'), desc: t('rec.l_finish_d')};
    }
}

function addStepOffText(off) {
    return off === 'phone' ? t('rec.dob_off_phone') : t('rec.dob_off_gluboko');
}

/* Значок готового действия — по первому шагу: так «Открыть приложение» и
   «Пауза» различаются глазом, не читая. */
const ADD_STEP_PRESET_ICON = {
    launch_app: 'app', stop_app: 'app-close', shell: 'terminal', open_url: 'external', unlock: 'unlock',
    key: 'home', sleep: 'timer', screenshot: 'camera', swipe: 'swipe', type: 'text-input', ensure_app: 'check-square',
    double_tap: 'pointer', wait: 'eye', wait_gone: 'eye-off', proxy: 'wifi',
};

/* Значок по самому действию, а не по его первому шагу: «Свайп влево» с
   вертикальной стрелкой и «Тап по краю» с плюсом (запасной значок) читались
   как ошибка. Первый шаг остаётся запасным путём для новых действий. */
const ADD_STEP_PRESET_KEY_ICON = {
    back:'left', recent_apps:'layers', next_field:'right', enter:'check',
    fill_two_fields:'text-input', snapshot_back:'camera', check_installed:'check-square',
    launch_app: 'app', stop_app: 'app-close', restart_app: 'refresh', clear_app: 'trash',
    ensure_app: 'check-square', open_url: 'external', unlock: 'unlock', home: 'home',
    sleep: 'timer', sleep_range: 'timer', screenshot: 'camera',
    scroll_down: 'down', scroll_up: 'up', next_page: 'right',
    swipe_up: 'up', swipe_down: 'down', swipe_left: 'left', swipe_right: 'right',
    pull_refresh: 'refresh', tap_right_edge: 'right', tap_left_edge: 'left', double_like: 'target',
    scroll_feed_minutes: 'repeat', watch_video: 'video',
    search_enter: 'search', login_fields: 'shield', type_variants: 'text-input', clear_field: 'x',
    new_ip: 'refresh', wifi_on: 'wifi', wifi_off: 'wifi', airplane_on: 'moon', airplane_off: 'wifi',
    proxy_account: 'plug', proxy_off: 'plug', mute: 'volume-low', screen_rotate_lock: 'rotate',
    shell: 'terminal',
};

/* Встроенное пояснение доступно и с касанием, и с клавиатуры. */
function addStepCard(onclick, icon, title, desc, off, compact, sec) {
    const note = off ? addStepOffText(off) : desc;
    return `<button type="button" class="addpick-card ${compact ? 'compact' : ''}" onclick="${onclick}"${off ? ' disabled' : ''}>
        <span class="addpick-ic">${recIcon(icon)}</span>
        <span class="addpick-tx"><b>${esc(title)}</b>${note && note !== title ? `<span>${esc(note)}</span>` : ''}${sec ? `<span class="addpick-sec">${esc(sec)}</span>` : ''}</span>
      </button>`;
}

/* «Мои»: свои команды и сценарии — вставить шагом «Запустить сценарий»
   (call). Раньше это пряталось в «Другое → Запустить сценарий» вторым окном. */
function addStepOwn() {
    return (S.scenarios || []).filter(x => /^[a-z][a-z0-9_]{0,47}$/.test(x.key)
        && x.key !== (REC.edit ? REC.edit.key : null) && !x.error && !x.template);
}

function addStepMineCard(x, sec) {
    return addStepCard(`recBlockOpen(null, '${esc(x.key)}')`, x.command ? 'zap' : 'layers',
        x.name || x.key, x.command ? t('rec.dob_komanda') : t('rec.dob_stsenariy'), null, true, sec);
}

function addStepMineHtml() {
    const own = addStepOwn();
    const card = x => addStepMineCard(x);
    const cmds = own.filter(x => x.command), rest = own.filter(x => !x.command);
    if (!own.length) return `<p class="addpick-empty">${recIcon('layers')}${esc(t('rec.dob_moi_pusto'))}</p>`;
    return (cmds.length ? '' : `<p class="addpick-hint">${esc(t('rec.dob_komand_net'))}</p>`) + (cmds.length ? `<h5 class="addpick-sub">${esc(t('cmd.komandy'))}</h5><div class="addpick-grid">${cmds.map(card).join('')}</div>` : '')
        + (rest.length ? `<h5 class="addpick-sub">${esc(t('rec.dob_stsenarii'))}</h5><div class="addpick-grid">${rest.map(card).join('')}</div>` : '');
}

const ADD_STEP_TAB_KEY = 'farm.addstep.tab';
const ADD_STEP_RECENT_KEY = 'farm.addstep.recent';
const ADD_STEP_RECENT_MAX = 4;
const ADD_STEP_CHIP_KEY = 'farm.addstep.chip';
/* Сначала источники шагов, затем недавние и базовые действия. */
const ADD_STEP_PINNED = ['launch_app', 'capture', 'plain_text', 'sleep'];
const ADD_STEP_ADVANCED = new Set(['shell','clear_app','new_ip','wifi_off','wifi_on','airplane_on','airplane_off','proxy_account','proxy_off']);
const ADD_STEP_POPULAR = ['back', 'search_enter', 'scroll_down', 'screenshot', 'capture_video', 'swipe_up', 'home'];
const ADD_STEP_FREQ_MAX = 8;

/* Разделы вкладки «Действие» — в этом порядке; старый ответ сервера без
   поля group целиком попадает в «Система». */
const ADD_STEP_SECTIONS = ['apps', 'gestures', 'input', 'wait', 'media', 'system', 'feed', 'network', 'advanced'];

function addStepSectionName(key) {
    switch (key) {
        case 'media': return t('scen.recording');
        case 'apps': return t('rec.grp_apps');
        case 'gestures': return t('rec.grp_gestures');
        case 'feed': return t('rec.grp_feed');
        case 'input': return t('rec.grp_input');
        case 'advanced': return t('rec.advanced');
        case 'network': return t('rec.grp_network');
        case 'wait': return t('rec.grp_wait');
        default: return t('rec.grp_system');
    }
}

/* Слова для поиска: названия в интерфейсе одни, а ищут по-разному. */
const ADD_STEP_KEYWORDS = {
    loop: 'повторить повторять повтор циклы круг раз минут снова по кругу',
    until: 'повторять пока до элемента не найдёшь циклы искать ждать появится крутить',
    break: 'выйти из повтора прервать остановить цикл хватит',
    if_seen: 'ветвление ветка условный переход если есть видно виден на экране кнопка надпись условие',
    if_not: 'ветвление ветка условный переход если нет не видно пропало отсутствует на экране условие',
    screen_branch: 'развилка ветка условие выбрать сценарий по экрану',
    fork: 'развилка ветки если иначе элемент найден',
    anchor: 'проверка экрана убедиться тот экран якорь',
    chance: 'иногда шанс вероятность случайно процент не каждый раз',
    phone_app: 'если приложение есть установлено телефон',
    phone_no_app: 'если приложения нет не установлено телефон',
    phone_older: 'версия ниже старое обновить приложение телефон',
    phone_battery: 'заряд батарея аккумулятор мало телефон',
    phone_offline: 'интернет сеть нет связи вайфай телефон',
    phone_space: 'место память мало свободно телефон',
    phone_account: 'аккаунт не привязан вк инстаграм тикток телеграм телефон',
    budget: 'потолок лимит сутки не больше ограничение',
    finish: 'закончить завершить остановить стоп ошибка успех конец',
    wait: 'ждать ожидание появится дождаться пока',
    wait_gone: 'ждать ожидание исчезнет пропадёт убрать дождаться пока',
};

/* ё и е считаем одной буквой, регистр не важен. */
function addStepNorm(text) {
    return String(text == null ? '' : text).toLowerCase().replace(/ё/g, 'е');
}

/* Чистая: cards [{key, group, title, desc, words}] → те, где нашлись ВСЕ слова
   запроса (подстрокой в названии, пояснении или ключевых словах; короткие — по началу слова), в исходном
   порядке. Пустой запрос — пустой список: вкладки показывает вызывающий. */
function addStepSearch(query, cards) {
    const words = addStepNorm(query).split(/[^\p{L}\p{N}_]+/u).filter(Boolean);
    if (!words.length) return [];
    return (cards || []).filter(c => {
        const hay = addStepNorm([c.title, c.desc, c.words].filter(Boolean).join(' '));
        const hayWords = hay.split(/[^a-zа-я0-9]+/).filter(Boolean);
        /* Короткое слово ищем по началу слова: «ip» — подстрока в «swipe», и
           «Свайп вверх» выскакивал бы на запрос про IP. От четырёх букв
           подстрока безопасна и ловит формы слова («лайк» в «лайкнуть»). */
        return words.every(w => hayWords.some(h => h.startsWith(w)) || (w.length >= 4 && hay.includes(w)));
    });
}

/* Все карточки окна — одним списком: из него и вкладки, и поиск. */
let ADD_STEP_CARDS = [];

function addStepRecentKeys() {
    const list = window.store ? store.get(ADD_STEP_RECENT_KEY, []) : [];
    return Array.isArray(list) ? list.filter(k => typeof k === 'string') : [];
}

function addStepRecentPush(key) {
    if (!window.store || !key) return;
    try {
        store.set(ADD_STEP_RECENT_KEY, [key, ...addStepRecentKeys().filter(k => k !== key)].slice(0, ADD_STEP_RECENT_MAX));
    } catch (e) { /* без памяти обходимся */ }
}

function addStepBuildCards(plan, presets) {
    const out = [];
    function action(key, group, title, desc, icon, onclick, words) {
        out.push({key, group, tab:'action', preset:key, title, desc, words, sec:addStepSectionName(group),
            html: sec => addStepCard(onclick, icon, title, desc, null, false, sec)});
    }
    if (!plan.wrap) {
        action('plain_text', 'input', 'Ввести текст', 'В выбранное поле', 'text-input', 'addStepTextOpen()',
            'написать ввести напечатать надпись вставить ввод подпись сообщение текст комментарий');
        if (typeof captureAvailable === 'function' && captureAvailable()) {
            if (S.active) action('capture', 'gestures', 'Нажать на элемент', 'Найти по надписи или фото', 'scan', 'captureOpen()',
                'тап нажать кнопку кнопка касание экран телефон фрагмент снимок картинка скриншот id текст клик');
            action('capture_video', 'media', t('scen.from_recording'), t('scen.recording_hint'), 'video', "captureOpen(null,'video')",
                'запись экрана свайп ии распознать распознавание разобрать разбор нейросеть автоматически касание жест импорт');
        }
    }
    for (const group of plan.groups) {
        for (const it of group.items) {
            if (it.key === 'presets') {
                (presets || []).forEach((preset, index) => {
                    const first = (preset.steps || [])[0];
                    const icon = ADD_STEP_PRESET_KEY_ICON[preset.key]
                        || (first && ADD_STEP_PRESET_ICON[first.kind]) || 'plus';
                    const sect = ADD_STEP_ADVANCED.has(preset.key) ? 'advanced'
                        : ADD_STEP_SECTIONS.includes(preset.group) ? preset.group : 'system';
                    out.push({key: 'p:' + preset.key, preset: preset.key, group: sect, tab: 'action', title: preset.title, desc: preset.desc,
                        words: [...(preset.keywords || []), ...({
                            screenshot:['снимок экрана', 'сделать скрин', 'снять экран'],
                            snapshot_back:['снимок экрана и назад', 'скриншот и вернуться'],
                            search_enter:['ввести запрос', 'поиск по тексту', 'найти товар'],
                            swipe_up:['прокрутить вниз', 'прокрутка вниз', 'листать вниз'],
                            swipe_down:['прокрутить вверх', 'прокрутка вверх', 'листать вверх'],
                            enter:['подтвердить ввод', 'ввод с клавиатуры'],
                        }[preset.key] || [])].join(' '), sec: addStepSectionName(sect),
                        html: sec => addStepCard(`recLibPick(${index})`, icon, preset.title,
                            preset.key === 'type_variants' ? t('rec.variants_short') : preset.desc, null, true, sec)});
                });
            } else if (it.key === 'mine') {
                addStepOwn().forEach(x => out.push({key: 'm:' + x.key, group: 'mine', tab: 'mine', title: x.name || x.key,
                    desc: x.command ? t('rec.dob_komanda') : t('rec.dob_stsenariy'), words: x.key,
                    sec: addStepGroupName('mine'), html: sec => addStepMineCard(x, sec)}));
            } else {
                const text = addStepItemText(it.key);
                const inWait = it.key === 'wait' || it.key === 'wait_gone';
                out.push({key: it.key, group: inWait ? 'wait' : group.key, tab: it.sub === 'phone' ? 'phone' : group.key, title: text.title, desc: text.desc,
                    words: ADD_STEP_KEYWORDS[it.key] || '', off: it.off,
                    sec: inWait ? addStepSectionName('wait') : it.sub ? addStepSubName(it.sub) : addStepGroupName(group.key),
                    sub: it.sub,
                    html: sec => addStepCard(`recAddPick('${it.key}')`, text.icon, text.title, text.desc, it.off, false, sec)});
            }
        }
    }
    return out;
}

/* Настройки едины в диалоге добавления, готовом поиске и карточке шага. */
function addStepTextOptions(args, stepId = null) {
    const edit = stepId != null;
    const attrs = edit ? `onchange="recSetTypeMode(${stepId}, this.value)"` : 'id="addTextMode"';
    const route = edit ? `onchange="recSetTypeMethod(${stepId}, this.value)"` : 'id="addTextMethod"';
    const method = args.method || 'auto';
    return `<div class="rec-text-choices">
        <label>Текст в поле
            <select ${attrs}>
                <option value="replace"${args.clear ? ' selected' : ''}>Заменить</option>
                <option value="append"${args.clear ? '' : ' selected'}>Дописать</option>
            </select>
        </label>
        <label>Способ ввода
            <select ${route} aria-label="Способ ввода шага">
                ${[['auto','Прямой ввод'],['keyboard','Клавиатура'],['clipboard','Буфер Android']].map(([key,title]) =>
                    `<option value="${key}"${key === method ? ' selected' : ''}>${title}</option>`).join('')}
            </select>
        </label>
        <small role="status"${edit ? '' : ' id="addTextWarning"'}${method === 'clipboard' ? '' : ' hidden'}>Буфер телефона будет заменён. Android может показать уведомление о вставке.</small>
    </div>`;
}

function addStepBindTextOptions() {
    const method = $('addTextMethod'), warning = $('addTextWarning');
    if (method && warning) method.onchange = () => { warning.hidden = method.value !== 'clipboard'; };
}

function addStepReadTextOptions() {
    const method = $('addTextMethod')?.value;
    return {clear: $('addTextMode')?.value === 'replace',
        ...(['keyboard','clipboard'].includes(method) ? {method} : {})};
}

/* Только шаг сценария. Не отправляем введённый текст на устройство. */
function addStepTextOpen() {
    const steps = REC.steps, cursor = REC.insertAfter, serial = S.active, edit = REC.edit;
    modalSheet('add-text-sheet');
    $('mTitle').textContent = 'Ввести текст';
    $('mBody').innerHTML = `<label for="addTextValue">Текст для ввода</label>
        <textarea id="addTextValue" rows="4" placeholder="Например, синий термос" aria-describedby="addTextHint"></textarea>
        ${addStepTextOptions({clear:false})}
        <p id="addTextHint">Перед этим шагом нажмите на поле ввода. Не указывайте пароли и коды.</p>`;
    $('mActs').innerHTML = `<button type="button" class="sm ghost" onclick="recLibOpen()">${recIcon('left')}Назад</button>
        <button type="button" class="primary" id="addTextApply" disabled>Добавить шаг</button>`;
    const input=$('addTextValue'), apply=$('addTextApply');
    addStepBindTextOptions();
    input.oninput=()=>{ apply.disabled=!input.value.trim(); };
    apply.onclick=()=>{
        if (input!==$('addTextValue') || !input.value.trim()) return;
        if (steps!==REC.steps || edit!==REC.edit || cursor!==REC.insertAfter || serial!==S.active || REC.sel?.size || REC.runStarting || REC.run?.active) {
            toast('Редактор изменился. Откройте добавление шага заново.', 'bad');
            return;
        }
        recLibAdd({key:'plain_text', title:'Ввести текст', steps:[{kind:'type', args:{value:input.value, ...addStepReadTextOptions()}}]}, {});
    };
    openModal();
}

function addStepFrequent(mine) {
    const out = [];
    for (const k of [...ADD_STEP_PINNED, ...addStepRecentKeys().slice(0, ADD_STEP_RECENT_MAX), ...ADD_STEP_POPULAR]) {
        const c = mine.find(x => x.preset === k);
        if (c && !ADD_STEP_ADVANCED.has(k) && !out.includes(c) && out.length < ADD_STEP_FREQ_MAX) out.push(c);
    }
    return out;
}

/* Вкладка «Действие»: ряд чипов-фильтров и одна сетка выбранной группы —
   не простыня из сорока карточек. */
function addStepActionLists(cards) {
    const mine = cards.filter(c => c.tab === 'action');
    const frequent = addStepFrequent(mine);
    const lists = frequent.length ? [{key: 'freq', name: t('rec.dob_chastye'), list: frequent}] : [];
    for (const sect of ADD_STEP_SECTIONS) {
        const list = mine.filter(c => c.group === sect);
        if (list.length) lists.push({key: sect, name: addStepSectionName(sect), list});
    }
    return lists;
}

function addStepActiveList(lists, fresh) {
    const saved = window.store && !fresh ? store.get(ADD_STEP_CHIP_KEY, '') : '';
    if (saved === 'advanced') return lists[0]?.key;
    return lists.some(l => l.key === saved) ? saved : lists[0]?.key;
}

function addStepActionPane(cards, lists = addStepActionLists(cards), active = addStepActiveList(lists)) {
    /* Вкладки в один ряд с подчёркиванием, без цифр: восемь «таблеток» со
       счётчиками в два ряда читались как россыпь, а число карточек выбору не
       помогает. */
    const chips = lists.map(l => `<button type="button" class="addpick-chip" role="tab" data-chip="${l.key}"
        id="addChip-${l.key}" aria-controls="addGrid-${l.key}" tabindex="${l.key === active ? 0 : -1}" aria-selected="${l.key === active}" onclick="addStepChip('${l.key}', true)">${esc(l.name)}</button>`).join('');
    const grids = lists.map(l => `<div class="addpick-grid" role="tabpanel" id="addGrid-${l.key}" aria-labelledby="addChip-${l.key}" data-chipgrid="${l.key}"${l.key === active ? '' : ' hidden'}>${l.list.map(c => c.html()).join('')}</div>`).join('');
    const current = lists.find(l => l.key === active);
    if (!current) return grids;
    return `<details class="addpick-categories" id="addCategories" onkeydown="addStepCategoryKey(event)">
        <summary><svg class="ic" aria-hidden="true"><use href="#i-filter"/></svg>Категория · <span>${esc(current.name)}</span><svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary>
        <div class="addpick-chips" role="tablist" aria-label="${esc(t('bulk.category_label'))}" onkeydown="addStepChipKey(event)">${chips}</div>
    </details>${grids}`;
}

function addStepCategoryKey(ev) {
    if (ev.key !== 'Escape' || !ev.currentTarget.open) return;
    ev.preventDefault();
    ev.stopPropagation();
    ev.currentTarget.open = false;
    ev.currentTarget.querySelector('summary').focus();
}

function addStepChip(key, close = false) {
    const menu = document.getElementById('addCategories');
    document.querySelectorAll('.addpick-chip').forEach(b => {
        const on = b.dataset.chip === key;
        b.tabIndex = on ? 0 : -1;
        b.setAttribute('aria-selected', String(on));
        if (on && menu) menu.querySelector('summary span').textContent = b.textContent;
    });
    if (menu && close) {
        menu.open = false;
        menu.querySelector('summary').focus();
    }
    document.querySelectorAll('[data-chipgrid]').forEach(g => { g.hidden = g.dataset.chipgrid !== key; });
    const select = document.getElementById('addCategory');
    if (select) select.value = 'action/' + key;
    try { if (window.store) store.set(ADD_STEP_CHIP_KEY, key); } catch (e) { /* без памяти обходимся */ }
}

/* Стрелки ←→ листают вкладки групп: ряд длиннее окна, и мышью до дальних неудобно. */
function addStepChipKey(ev) {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(ev.key)) return;
    const tabs = [...document.querySelectorAll('.addpick-chip')];
    const at = tabs.findIndex(b => b.getAttribute('aria-selected') === 'true');
    const next = tabs[ev.key === 'Home' ? 0 : ev.key === 'End' ? tabs.length - 1 : (at + (ev.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length];
    if (!next) return;
    ev.preventDefault();
    addStepChip(next.dataset.chip);
    next.focus();
}

/* На телефоне один список вместо двух рядов навигации. Выбор сохраняется
   и при изменении ширины окна: карточки в обоих режимах общие. */
function addStepCategories(groups, lists, active, category) {
    const options = groups.map(g => {
        const label = esc(addStepGroupName(g.key));
        if (g.key !== 'action') return `<option value="${g.key}"${active === g.key ? ' selected' : ''}>${label}</option>`;
        const choices = lists.map(l => `<option value="action/${l.key}"${active === 'action' && category === l.key ? ' selected' : ''}>${esc(l.name)}</option>`).join('');
        return `<optgroup label="${label}">${choices}</optgroup>`;
    });
    return `<select id="addCategory" aria-label="${esc(t('bulk.category_label'))}" onchange="addStepCategory(this.value)">${options.join('')}</select>`;
}

function addStepCategory(value) {
    const [tab, chip] = value.split('/');
    addStepTab(tab);
    if (chip) addStepChip(chip);
}

function addStepHtml(plan, presets) {
    const head = plan.wrap
        ? `<p class="addpick-note">${esc(t('rec.dob_vybrano', {n: REC.sel.size}))}</p>` : '';
    // Проверки телефона всегда доступны без прокрутки мимо веток и проверок экрана.
    const groups = plan.groups.flatMap(g => g.key === 'cond' && g.items.some(i => i.sub === 'phone')
        ? [g, {key:'phone'}] : [g]);
    const keys = groups.map(g => g.key);
    const fresh = !plan.wrap && !REC.steps.length;
    const saved = window.store && !fresh ? store.get(ADD_STEP_TAB_KEY, '') : '';
    const active = keys.includes(saved) ? saved : keys[0];
    ADD_STEP_CARDS = addStepBuildCards(plan, presets);
    const lists = addStepActionLists(ADD_STEP_CARDS);
    const category = addStepActiveList(lists, fresh);
    const nav = groups.map(g => `<button type="button" role="tab" data-tab="${g.key}"
        id="addTab-${g.key}" aria-controls="addPane-${g.key}" tabindex="${g.key === active ? 0 : -1}" aria-selected="${g.key === active}" onclick="addStepTab('${g.key}')">${recIcon(ADD_STEP_GROUP_ICON[g.key])}
        <span>${esc(addStepGroupName(g.key))}</span></button>`).join('');
    const panes = groups.map(group => {
        const cards = ADD_STEP_CARDS.filter(c => c.tab === group.key);
        const hint = group.key === 'action' && S.active ? ` aria-description="${esc(t('rec.dob_deystvie_d'))}"` : '';
        const body = group.key === 'mine' ? addStepMineHtml()
            : group.key === 'action' ? addStepActionPane(ADD_STEP_CARDS, lists, category)
            : `<div class="addpick-grid">${cards.map(c => c.html()).join('')}</div>`;
        return `<section class="addpick-g" role="tabpanel" id="addPane-${group.key}" aria-labelledby="addTab-${group.key}" data-pane="${group.key}"${hint}${group.key === active ? '' : ' hidden'}>
        <h4>${esc(addStepGroupName(group.key))}</h4>${body}</section>`;
    }).join('');
    const search = `<div class="addpick-search">${recIcon('search')}
        <input type="search" id="addSearch" autocomplete="off" spellcheck="false"
               placeholder="${esc(t('rec.dob_poisk_ph'))}" aria-label="${esc(t('rec.dob_poisk_aria'))}"
               oninput="addStepFind(this.value)" onkeydown="addStepSearchKey(event)">
        <button type="button" class="addpick-clear" id="addSearchClear" hidden
                aria-label="${esc(t('rec.dob_poisk_clear'))}" onclick="addStepSearchReset()">${recIcon('x')}</button></div>`;
    return `${head}${search}<div class="addpick" id="addMain">${addStepCategories(groups, lists, active, category)}<nav class="addpick-nav" role="tablist" aria-orientation="vertical" onkeydown="addStepTabKey(event)">${nav}</nav>
      <div class="addpick-pane">${panes}</div></div><div class="addpick-found" id="addFound" onkeydown="addStepResultKey(event)" hidden></div>`;
}

function addStepTab(key) {
    document.querySelectorAll('.addpick-nav [data-tab]').forEach(b => {
        b.setAttribute('aria-selected', String(b.dataset.tab === key));
        b.tabIndex = b.dataset.tab === key ? 0 : -1;
    });
    document.querySelectorAll('.addpick-g[data-pane]').forEach(p => { p.hidden = p.dataset.pane !== key; });
    const pane = document.querySelector('#addMain .addpick-pane');
    if (pane) pane.scrollTop = 0;
    const select = document.getElementById('addCategory');
    if (select) select.value = key === 'action' ? 'action/' + document.querySelector('#addMain [data-chipgrid]:not([hidden])')?.dataset.chipgrid : key;
    if (window.store) store.set(ADD_STEP_TAB_KEY, key);
}

function addStepTabKey(ev) {
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(ev.key)) return;
    const tabs = [...document.querySelectorAll('.addpick-nav [data-tab]')];
    const at = tabs.indexOf(ev.target);
    if (at < 0) return;
    ev.preventDefault();
    const next = tabs[ev.key === 'Home' ? 0 : ev.key === 'End' ? tabs.length - 1 : (at + (['ArrowDown', 'ArrowRight'].includes(ev.key) ? 1 : -1) + tabs.length) % tabs.length];
    next.click();
    next.focus();
}

/* Пока в поле есть текст — вместо вкладок один плоский список. */
function addStepFind(value) {
    const main = document.getElementById('addMain'), found = document.getElementById('addFound');
    const clear = document.getElementById('addSearchClear');
    if (!main || !found) return;
    const on = String(value || '').trim() !== '';
    if (clear) clear.hidden = !String(value || '');
    main.hidden = on;
    found.hidden = !on;
    found.scrollTop = 0;
    if (!on) { found.innerHTML = ''; return; }
    const list = addStepSearch(value, ADD_STEP_CARDS);
    // Названия действий важнее случайных совпадений в описаниях и ключевых словах.
    const query = addStepNorm(value).trim();
    const priority = c => addStepNorm(c.title).startsWith(query) ? 0 : addStepNorm(c.title).includes(query) ? 1 : 2;
    list.sort((a,b)=>priority(a)-priority(b));
    found.innerHTML = list.length
        ? `<h4 role="status">${esc(t('rec.dob_najdeno', {n: list.length}))}</h4>
           <div class="addpick-grid">${list.map(c => c.html(c.tab === 'mine' ? '' : c.sec)).join('')}</div>`
        : `<p class="addpick-empty" role="status">${recIcon('search')}${esc(t('rec.dob_nichego'))}</p>
           <button type="button" class="sm" onclick="addStepSearchReset()">${esc(t('rec.dob_sbrosit'))}</button>`;
}

function addStepSearchReset() {
    const input = document.getElementById('addSearch');
    if (!input) return;
    input.value = '';
    addStepFind('');
    input.focus();
}

function addStepSearchKey(ev) {
    if (ev.key === 'Escape' && ev.target.value) {
        /* Первый Esc очищает поле, диалог остаётся. */
        ev.preventDefault();
        ev.stopPropagation();
        addStepSearchReset();
    } else if (ev.key === 'ArrowDown' && !ev.isComposing) {
        const first = document.querySelector('#addFound .addpick-card:not(:disabled)');
        if (first) { ev.preventDefault(); first.focus(); }
    } else if (ev.key === 'Enter' && !ev.isComposing && !ev.repeat) {
        // Если первое совпадение недоступно, Enter не должен выбирать другую команду.
        const first = document.querySelector('#addFound .addpick-card');
        if (first) { ev.preventDefault(); if (!first.disabled) first.click(); }
    }
}

function addStepResultKey(ev) {
    if (ev.key === 'Escape') {
        ev.preventDefault();
        ev.stopPropagation();
        return addStepSearchReset();
    }
    if (!['ArrowDown', 'ArrowUp'].includes(ev.key)) return;
    const cards = [...ev.currentTarget.querySelectorAll('.addpick-card:not(:disabled)')];
    const index = cards.indexOf(ev.target);
    if (index < 0) return;
    ev.preventDefault();
    const next = index + (ev.key === 'ArrowDown' ? 1 : -1);
    if (next < 0) document.getElementById('addSearch').focus();
    else cards[next]?.focus();
}
