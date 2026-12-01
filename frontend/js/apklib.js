'use strict';

/* Библиотека APK: приложения, которые сценарий ставит сам (шаг «Приложение
   готово»). Одно приложение — один файл: новый APK того же приложения
   заменяет старый, и сценарии сразу ставят новую версию. */

const APK_LIB = {list: null, busy: false, file: null, error: '', message: '', loadSeq: 0};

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
    apkRender();
    return apkList(true).then(() => {
        if (!APK_LIB.file) APK_LIB.error = '';
        apkRender();
    }).catch(e => {
        if (!APK_LIB.list) setHTML($('apkList'), emptyBig({
            art: 'scenario', title: t('common.load_error'), text: t('common.load_error_hint'),
            action: {label: t('common.retry'), icon: 'refresh', onClick: 'apkShow()'},
        }));
        else toast(e.message, 'bad');
    });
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
        setHTML(box, `<div class="apk-empty">${emptyBig({
            image: 'assets/illustrations/farm-ready.png', title: esc(t('apk.pusto')), text: esc(t('apk.pusto_d')),
            action: APK_LIB.busy ? null : {label: esc(t('apk.dobavit')), icon: 'upload', onClick: 'apkPick()'},
        })}${status ? `<div class="apk-support">${status}</div>` : ''}</div>`);
        return;
    }
    const avatar = a => window.pultAvatar ? pultAvatar(a.name, a.package) : '';
    setHTML(box, `<div class="apk-wrap"><p class="apk-description">${esc(t('apk.library_description'))}</p>${status}<div class="apk-list">${list.map(a => `
      <div class="apk-row">
        <span class="apk-av">${avatar(a)}</span>
        <div class="apk-main">
          <b>${esc(a.name)}</b>
          <span title="${esc(a.package)}">${esc(t('apk.versiya', {v: a.version_name || a.version_code}))}
            · ${esc(apkSize(a.size))}${a.used ? ' · ' + esc(t('apk.v_stsenariyah', {n: a.used})) : ''}</span>
        </div>
        <details class="apk-menu"><summary aria-label="${esc(t('apk.actions_for', {name: a.name}))}">${esc(t('apk.actions'))}</summary><div class="apk-acts">
          <button class="sm ghost" onclick="apkRename('${esc(a.package)}')">${esc(t('apk.pereimenovat'))}</button>
          <button class="sm ghost danger" onclick="apkRemove(this, '${esc(a.package)}')"><span>${esc(t('apk.udalit'))}</span></button>
        </div></details>
      </div>`).join('')}</div><p class="apk-replace-note">${esc(t('apk.replace_via_add'))}</p>${apkHowHtml()}</div>`);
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
