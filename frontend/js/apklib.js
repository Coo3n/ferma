'use strict';

/* Библиотека APK: приложения, которые сценарий ставит сам (шаг «Приложение
   готово»). Одно приложение — один файл: новый APK того же приложения
   заменяет старый, и сценарии сразу ставят новую версию. */

const APK_LIB = {list: null, busy: false, file: null, error: '', message: '', loadSeq: 0, query: ''};

async function apkList(force) {
    if (APK_LIB.list && !force) return APK_LIB.list;
    const seq = ++APK_LIB.loadSeq;
    try {
        const list = await api('/api/apks');
        if (seq === APK_LIB.loadSeq) APK_LIB.list = list;
        return list; // каждый читатель получает свой результат, даже пока свежий запрос ещё идёт
    } catch (e) {
        if (seq === APK_LIB.loadSeq) throw e;
    }
    return APK_LIB.list;
}

function apkShow() {
    if (APK_LIB.list) apkRender();
    const pending = apkList(true);
    const seq = APK_LIB.loadSeq;
    const loading = !APK_LIB.list && typeof setTimeout === 'function' ? setTimeout(() => {
        if (seq === APK_LIB.loadSeq && !APK_LIB.list) apkRender();
    }, 180) : null;
    return pending.then(() => {
        if (seq !== APK_LIB.loadSeq) return;
        if (!APK_LIB.file) APK_LIB.error = '';
        apkRender();
    }).catch(e => {
        if (!APK_LIB.list) setHTML($('apkList'), emptyBig({
            art: 'scenario', title: t('common.load_error'), text: t('common.load_error_hint'),
            action: {label: t('common.retry'), icon: 'refresh', onClick: 'apkShow()'},
        }));
        else toast(e.message, 'bad');
    }).finally(() => { if (loading != null) clearTimeout(loading); });
}

function apkSize(bytes) {
    return t('apk.mb', {n: Math.max(1, Math.round((bytes || 0) / 1048576))});
}

/* Подробная инструкция по запросу; пустой экран сразу ведёт к загрузке. */
function apkHowHtml() {
    return `<button type="button" class="sm ghost apk-help-link" onclick="apkHelpOpen()">${esc(t('apk.how_title'))}</button>`;
}

function apkHelpOpen() {
    const step = (title, text) => `<li><b>${esc(title)}</b> <span>${esc(text)}</span></li>`;
    $('mTitle').textContent = t('apk.how_title');
    $('mBody').innerHTML = `<ol class="apk-how">
        ${step(t('apk.how1_t'), t('apk.how1'))}
        ${step(t('apk.how2_t'), t('apk.how2'))}
        ${step(t('apk.how3_t'), t('apk.how3'))}
      </ol>`;
    $('mActs').innerHTML = '';
    modalSheet('apk-help-sheet');
    openModal();
}

function apkStatusHtml() {
    if (APK_LIB.busy) return `<p class="apk-status" role="status">${esc(t('apk.uploading_file', {name: APK_LIB.file ? APK_LIB.file.name : ''}))}</p>`;
    if (APK_LIB.error) return `<div class="apk-status" role="alert"><p>${esc(APK_LIB.error)}</p>
        <button class="sm" onclick="${APK_LIB.file ? 'apkRetryUpload()' : 'apkShow()'}">${esc(t('common.retry'))}</button></div>`;
    return APK_LIB.message ? `<p class="apk-status" role="status">${esc(APK_LIB.message)}</p>` : '';
}

function apkRetryUpload() {
    return apkUpload(APK_LIB.file);
}

/* Скрываем строки на месте. Во время ввода сохраняются поле, каретка и
   привязка действий к конкретному пакету. */
function apkFilter(value, resetScroll = true) {
    APK_LIB.query = value;
    const box = $('apkList');
    const terms = value.toLowerCase().split(/\s+/).filter(Boolean);
    let shown = 0;
    for (const row of box.querySelectorAll('.apk-row')) {
        const match = terms.every(word => row.dataset.search.includes(word));
        if (row.hidden === match) row.hidden = !match;
        if (match) shown++;
        else {
            const menu = row.querySelector('details[open]');
            if (menu) menu.open = false;
        }
    }
    const total = APK_LIB.list.length;
    setText($('apkCount'),t('apps.search_count',{n:shown,total}));
    $('apkNoResults').hidden = !!shown;
    if (resetScroll) box.scrollTop = 0;
}

function apkRender() {
    const box = $('apkList');
    if (!box) return;
    const list = APK_LIB.list;
    const status = apkStatusHtml();
    box.classList.toggle('apk-list-empty', Boolean(list && !list.length));
    document.querySelectorAll('[data-count="apps"]').forEach(el => setText(el, list && list.length ? String(list.length) : ''));
    if (!list) {
        setHTML(box, status || `<p class="apk-status" role="status">${esc(t('common.loading'))}</p>`);
        return;
    }
    if (!list.length) {
        APK_LIB.query = '';
        setHTML(box, `<div class="apk-empty">${emptyBig({
            intro: true, image: 'assets/illustrations/farm-package.svg',
            title: t('apk.pusto'), text: t('apk.pusto_d'),
            action: APK_LIB.busy ? null : {label: t('apk.dobavit'), icon: 'upload', onClick: 'apkPick()'},
        })}${status ? `<div class="apk-support">${status}</div>` : ''}</div>`);
        return;
    }
    const avatar = a => window.pultAvatar ? pultAvatar(a.name, a.package) : '';
    const searchable = list.length >= 8 || !!APK_LIB.query;
    const previous = box.querySelector?.('#apkSearch');
    const focused = previous && document.activeElement === previous;
    const caret = focused ? [previous.selectionStart,previous.selectionEnd] : null;
    setHTML(box, `<div class="apk-wrap"><p class="apk-description">${esc(t('apk.library_description'))}</p>${status}
      ${searchable ? `<div class="apps-search apk-search">
        <input type="search" id="apkSearch" placeholder="${esc(t('apps.search_hint'))}" aria-label="${esc(t('apps.search_hint'))}" oninput="apkFilter(this.value)" autocomplete="off">
        <span id="apkCount" role="status">${esc(t('apps.search_count',{n:list.length,total:list.length}))}</span></div>
        <p id="apkNoResults" role="status" hidden>${esc(t('apps.search_none'))}</p>` : ''}
      <div class="apk-list">${list.map(a => `
      <div class="apk-row" data-search="${esc([a.name,a.package,a.version_name,a.version_code].join(' ').toLowerCase())}">
        <details class="apk-menu" name="apk-maintenance" onkeydown="apkMenuKey(event, this)"><summary aria-label="${esc(t('apk.actions_for', {name: a.name}))}">
        <span class="apk-av">${avatar(a)}</span>
        <span class="apk-main">
          <b>${esc(a.name)}</b>
          <span class="apk-package">${esc(a.package)}</span>
          </span><span class="apk-meta">${esc(t('apk.versiya', {v: a.version_name || a.version_code}))}
            · ${esc(apkSize(a.size))}${a.used ? ' · ' + esc(t('apk.v_stsenariyah', {n: a.used})) : ''}</span>
        </summary>
        <div class="apk-acts" role="group" aria-label="${esc(t('apk.actions'))}">
          <button class="sm ghost" onclick="apkRename('${esc(a.package)}')">${esc(t('apk.pereimenovat'))}</button>
          <button class="sm ghost danger" onclick="apkRemove(this, '${esc(a.package)}')"><span>${esc(t('apk.udalit'))}</span></button>
        </div></details>
      </div>`).join('')}</div><p class="apk-replace-note">${esc(t('apk.replace_via_add'))}</p>${apkHowHtml()}</div>`);
    const search = box.querySelector?.('#apkSearch');
    if (search && search !== previous) {
        search.value = APK_LIB.query;
        if (search.value) apkFilter(search.value,false);
        if (focused) {
            search.focus({preventScroll:true});
            search.setSelectionRange(...caret);
        }
    }
}

function apkMenuKey(event, menu) {
    if (event.key !== 'Escape' || !menu.open) return;
    event.preventDefault();
    event.stopPropagation();
    menu.open = false;
    menu.querySelector('summary').focus();
}

function apkPick() {
    if (APK_LIB.busy) return toast(t('apk.uzhe_gruzim'), 'bad');
    $('apkFile').click();
}

function apkDrop(ev) {
    ev.preventDefault();
    const file = [...((ev.dataTransfer && ev.dataTransfer.files) || [])].find(f => /\.apk$/i.test(f.name));
    if (!file) return toast(t('apk.tolko_apk'), 'bad');
    apkUpload(file);
}

async function apkUpload(file) {
    if (!file) return;
    if (APK_LIB.busy) return toast(t('apk.uzhe_gruzim'), 'bad');
    if (!/\.apk$/i.test(file.name)) return toast(t('apk.tolko_apk'), 'bad');
    const active = document.activeElement;
    const hadFocus = active && active.closest && active.closest('#view-apps');
    APK_LIB.busy = true;
    APK_LIB.file = file;
    APK_LIB.error = '';
    APK_LIB.message = '';
    apkRender();
    const btn = $('btnApkAdd');
    disableWithReason(btn, true, t('apk.gruzim'));
    try {
        const res = await api('/api/apks?name=' + encodeURIComponent(file.name), {method: 'POST', body: file});
        const words = {name: res.name, v: res.version_name};
        APK_LIB.message = res.replaced ? t('apk.zamenen', words) : t('apk.dobavlen', words);
        APK_LIB.file = null; // upload committed: a failed list refresh must not offer a second POST
        toast(APK_LIB.message, 'ok');
        try {
            await apkList(true);
        } catch (e) {
            APK_LIB.error = t('apk.refresh_failed') + ' ' + e.message;
        }
    } catch (e) {
        APK_LIB.error = t('apk.upload_failed', {name: file.name}) + ' ' + e.message;
        toast(e.message, 'bad');
    } finally {
        APK_LIB.busy = false;
        disableWithReason(btn, false);
        apkRender();
        if (hadFocus && document.activeElement === document.body && $('view-apps')?.classList.contains('on')) {
            ($('apkList').querySelector('.apk-status button, .emptybig button') || $('btnApkAdd'))?.focus();
        }
    }
}

function apkRename(pkg) {
    const a = (APK_LIB.list || []).find(x => x.package === pkg);
    promptModal(t('apk.nazvanie_title'), t('apk.nazvanie'), a ? a.name : '', t('apk.sohranit'), async name => {
        if (!name) return;
        try {
            await api('/api/apks/' + encodeURIComponent(pkg), {
                method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name}),
            });
            apkShow();
        } catch (e) {
            toast(e.message, 'bad');
        }
    });
}

async function apkRemove(btn, pkg) {
    if (btn.disabled) return;
    const a = (APK_LIB.list || []).find(x => x.package === pkg);
    if (!armConfirm(btn, a && a.used ? t('apk.udalit_used', {n: a.used}) : t('apk.udalit_tochno'))) return;
    disableWithReason(btn, true, t('apk.udalit'));
    try {
        await api('/api/apks/' + encodeURIComponent(pkg), {method: 'DELETE'});
        APK_LIB.message = '';
        toast(t('apk.udaleno', {name: a ? a.name : pkg}), 'ok');
        await apkShow();
    } catch (e) {
        toast(e.message, 'bad');
    } finally {
        disableWithReason(btn, false);
    }
}
