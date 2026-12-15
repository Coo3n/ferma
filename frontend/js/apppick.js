'use strict';

/* Выбор приложения по названию. Людям незачем знать, что у VK пакет
   com.vkontakte.android: показываем «VK», а пакет оставляем в подсказке.
   Для редкого случая есть «Другое приложение…» — там можно вписать вручную. */

const APP_PICK = {byDevice: {}, cb: {}};
const APP_OTHER = '__other__';

/* [{package, label}] по телефону + приложения из библиотеки APK: шагу
   «Приложение готово» нужно выбрать и то, чего на телефоне ещё нет.
   Кэш на телефон: форма открывается часто. */
/* Подписи приложений без повторов — везде одним способом: выбор приложения
   в шаге, массовые действия, пульт. Настоящие имена бывают одинаковыми (у
   Яндекса несколько «Яндекс»): тогда дописываем слово из пакета. */
function appTail(pkg) {
    const parts = String(pkg).split('.').filter(p => p.length > 1 && !REC_PKG_NOISE.has(p.toLowerCase()));
    const w = parts[parts.length - 1] || String(pkg);
    return w[0].toUpperCase() + w.slice(1);
}

function appDistinct(list) {
    const count = new Map(), tails = new Map();
    for (const a of list) {
        const name = a.label.toLowerCase();
        count.set(name,(count.get(name) || 0) + 1);
    }
    const entries = list.map(a => {
        if (count.get(a.label.toLowerCase()) === 1) return a;
        const label = `${a.label} · ${appTail(a.package)}`;
        tails.set(label,(tails.get(label) || 0) + 1);
        return {...a,label};
    });
    // Разные приложения могут иметь и одинаковое имя, и одно окончание кода.
    return entries.map((a,i) => tails.get(a.label) > 1
        ? {...a, label:`${list[i].label} · ${a.package}`} : a);
}

/* Настоящее имя, если его уже где-то узнали (пульт, выбор приложения). */
function appKnownLabel(pkg) {
    for (const map of Object.values((window.PULT && PULT.labels) || {})) if (map[pkg]) return map[pkg];
    for (const entry of Object.values(APP_PICK.byDevice)) {
        const hit = (entry.rows || []).find(a => a.package === pkg && a.real);
        if (hit) return hit.label;
    }
    return '';
}

function appLabel(pkg) {
    return appKnownLabel(pkg) || recApp(pkg).replace(/[«»]/g, '');
}

async function appChoices(serial, installedOnly = false) {
    let lib = [];
    try {
        lib = (installedOnly ? [] : await apkList()).map(a => ({package: a.package, label: a.name}));
    } catch (e) {
        lib = [];
    }
    if (!serial) return appDistinct(lib);
    const cached = APP_PICK.byDevice[serial];
    /* Сервер отдаёт названия, какие успел; остальные доберёт — неполный
       список через 5 с спрашиваем снова, а не держим «Yandex» навсегда. */
    if (!cached || Date.now() - cached.at > 30000 || (cached.partial && Date.now() - cached.at > 5000)) {
        let rows = [];
        try {
            rows = await api(`/api/devices/${encodeURIComponent(serial)}/apps`);
        } catch (e) {
            try {
                rows = (await api(`/api/devices/${encodeURIComponent(serial)}/packages`)).map(pkg => ({package: pkg}));
            } catch (e2) {
                throw e2;
            }
        }
        const mapped = rows.map(r => ({
            package: r.package,
            label: r.label || appLabel(r.package),
            real: !!r.label,
        }));
        if (!rows.length) return appDistinct(mergeApps(mapped, lib));   // сбой не запоминаем
        APP_PICK.byDevice[serial] = {rows: mapped, at: Date.now(), partial: mapped.some(a => !a.real)};
    }
    return appDistinct(mergeApps(APP_PICK.byDevice[serial].rows, lib));
}

function mergeApps(base, lib) {
    const list = [], known = new Set();
    for (const a of [...base,...lib]) {
        if (known.has(a.package)) continue;
        known.add(a.package);
        list.push(a);
    }
    return list.sort((a, b) => (REC_APPS[a.package] ? 0 : 1) - (REC_APPS[b.package] ? 0 : 1)
        || a.label.localeCompare(b.label, 'ru'));
}

function appLabelOf(serial, pkg) {
    const hit = (((APP_PICK.byDevice[serial] || {}).rows) || []).find(a => a.package === pkg);
    return hit ? hit.label : appLabel(pkg);
}

/* Разметка: список приложений + поле «другое», пока скрытое. Заполняется
   appPickFill(id) — список приходит с телефона не сразу. */
function appPickHtml(id, value, onchange, installedOnly = false) {
    APP_PICK.cb[id] = onchange || null;
    return `<span class="apppick grow" id="${esc(id)}" data-installed-only="${installedOnly}" data-value="${esc(value || '')}">
      <span class="apps-search" hidden>
        <input type="search" hidden class="apppick-search" placeholder="${esc(t('apps.search_hint'))}" aria-label="${esc(t('apps.search_hint'))}" autocomplete="off">
        <span class="apppick-count" role="status"></span>
      </span>
      <small class="apppick-match" role="status" hidden></small>
      <select class="grow" aria-label="${esc(t('app.prilozhenie'))}" onchange="appPickChanged('${esc(id)}')"></select>
      <input type="text" class="grow apppick-manual" hidden placeholder="${esc(t('app.kod_prilozheniya'))}"
             aria-label="${esc(t('app.kod_prilozheniya'))}" oninput="appPickChanged('${esc(id)}', true)">
      <small class="apppick-selected" hidden></small>
      <small class="apppick-status" role="status" aria-live="polite"></small>
      <button type="button" class="sm apppick-retry" hidden onclick="appPickFill('${esc(id)}')">Обновить список</button>
    </span>`;
}

function appPickInfo(box) {
    const pkg = box.querySelector('select').value;
    const hint = box.querySelector('.apppick-selected');
    if (!hint) return;
    hint.hidden = !pkg || pkg === APP_OTHER;
    hint.textContent = hint.hidden ? '' : pkg;
}

async function appPickFill(id, serialOverride) {
    const box = $(id);
    if (!box) return;
    // A creation form can choose a list source without opening/changing the
    // globally active phone. Existing edit forms retain their original scope.
    if (serialOverride !== undefined) box.dataset.appSerial = serialOverride || '';
    const sourceSerial = () => Object.hasOwn(box.dataset, 'appSerial') ? box.dataset.appSerial : S.active;
    const select = box.querySelector('select');
    const input = box.querySelector('.apppick-manual') || box.querySelector('input');
    const status = box.querySelector('.apppick-status');
    const search = box.querySelector('.apppick-search');
    const count = box.querySelector('.apppick-count');
    const hint = box.querySelector('.apppick-match');
    const retry = box.querySelector('.apppick-retry');
    const initial = box._appPickRequest ? select.value : (box.dataset.value || '');
    const request = box._appPickRequest = (box._appPickRequest || 0) + 1;
    const serial = sourceSerial();
    const phoneName = (S.devices || []).find(device => device.serial === serial)?.name || serial;
    const draw = (list, current) => {
        const query = search?.value.trim().toLowerCase() || '';
        const terms = query.split(/\s+/).filter(Boolean);
        const rows = terms.length ? list.filter(a => {
            const text = (a.label + ' ' + a.package).toLowerCase();
            return terms.every(word => text.includes(word));
        }) : list.slice();
        if (count) count.textContent = t('apps.search_count',{n:rows.length,total:list.length});
        const onlyMatch = rows.length === 1 ? rows[0].package : '';
        if (hint) {
            hint.hidden = !query || rows.length > 1;
            hint.textContent = hint.hidden ? '' : onlyMatch ? 'Enter → ' + rows[0].label : t('apps.search_none');
        }
        if (current && current !== APP_OTHER && !rows.some(a => a.package === current)) {
            const existing = list.find(a => a.package === current);
            const label = existing ? t('apps.search_chosen',{name:existing.label}) : appLabel(current) + ' · сохранённый пакет';
            rows.unshift({package:current,label});
        }
        select.innerHTML = (current ? '' : `<option value="" disabled selected>${esc(t('app.vyberite'))}</option>`)
            + rows.map(a => `<option value="${esc(a.package)}" title="${esc(a.package)}"
                ${a.package === current ? 'selected' : ''}>${esc(a.label)}</option>`).join('')
            + `<option value="${APP_OTHER}" ${current === APP_OTHER ? 'selected' : ''}>Указать пакет вручную…</option>`;
        input.hidden = current !== APP_OTHER;
        appPickInfo(box);
        return onlyMatch;
    };
    box._clearAppSearch = null;
    if (search) {
        search.hidden = search.parentElement.hidden = true;
        search.value = '';
        search.oninput = search.onkeydown = null;
    }
    draw([], initial);
    if (status) status.textContent = serial ? `Загружаем приложения выбранного телефона: ${phoneName}…` : 'Выберите телефон, чтобы увидеть его приложения. Пакет можно указать вручную.';
    if (retry) retry.hidden = true;
    let list;
    try {
        list = await appChoices(serial, box.dataset.installedOnly === 'true');
    } catch (e) {
        if ($(id) !== box || !box.isConnected || box._appPickRequest !== request || sourceSerial() !== serial) return;
        if (status) status.textContent = 'Не удалось загрузить приложения. Проверьте подключение телефона и повторите.';
        if (retry) retry.hidden = false;
        return;
    }
    if ($(id) !== box || !box.isConnected || box._appPickRequest !== request || sourceSerial() !== serial) return;
    // The response supplies options, not a new choice: preserve typing during loading.
    draw(list, select.value);
    if (search && list.length >= 8) {
        search.hidden = search.parentElement.hidden = false;
        let match = '';
        search.oninput = () => { match = draw(list,select.value); };
        search.onkeydown = event => {
            if (event.isComposing || event.key !== 'Enter') return;
            event.preventDefault();
            event.stopPropagation();
            if (!match) return select.focus();
            select.value = match;
            select.focus();
            appPickChanged(id);
        };
        box._clearAppSearch = () => {
            if (!search.value) return;
            search.value = '';
            match = '';
            draw(list,select.value);
        };
    } else box._clearAppSearch = null;
    if (status && serial) status.textContent = list.length
        ? (box.dataset.installedOnly === 'true' ? `Приложения выбранного телефона: ${phoneName}` : `Приложения телефона ${phoneName} и библиотеки APK`)
        : 'Приложения не найдены. Обновите список или укажите пакет вручную.';
    if (retry) retry.hidden = !serial || !!list.length;
}

function appPickValue(id) {
    const box = $(id);
    if (!box) return '';
    const select = box.querySelector('select');
    const input = box.querySelector('.apppick-manual') || box.querySelector('input');
    return select.value === APP_OTHER ? input.value.trim() : select.value;
}

function appPickChanged(id, typing) {
    const box = $(id);
    const select = box.querySelector('select');
    const input = box.querySelector('.apppick-manual') || box.querySelector('input');
    if (!typing) box._clearAppSearch?.();
    appPickInfo(box);
    input.hidden = select.value !== APP_OTHER;
    if (!typing && !input.hidden) input.focus();
    const handler = APP_PICK.cb[id];
    if (handler && (select.value !== APP_OTHER || typing)) handler(appPickValue(id), !!typing);
}
