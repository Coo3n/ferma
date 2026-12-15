'use strict';

/* Инструмент «Уведомления»: что пришло на телефоны. Видна только шторка
   уведомлений, не содержимое приложений. Текст по умолчанию скрыт. */

function notifSummary(results) {
    const per = new Map();
    for (const r of Object.values(results || {})) {
        const mine = new Map();
        for (const item of (r && r.items) || []) mine.set(item.pkg, (mine.get(item.pkg) || 0) + 1);
        for (const [pkg, n] of mine) {
            const g = per.get(pkg) || {pkg, phones: 0, total: 0};
            g.phones += 1;
            g.total += n;
            per.set(pkg, g);
        }
    }
    return [...per.values()].sort((a, b) => b.phones - a.phones || b.total - a.total);
}

let notifWatchBlocked = false;

async function notifOpen() {
    notifWatchBlocked = true;
    $('mTitle').textContent = 'Уведомления телефона';
    $('mBody').innerHTML = `<p class="tool-note" role="status">${esc(t('agent.zagruzka'))}</p>`;
    $('mActs').innerHTML = `${toolsBackButton()}<span class="sp"></span><button onclick="closeModal()">Закрыть</button>`;
    modalSheet('wide');
    openModal();
    const loading = $('mBody').firstElementChild;
    let watch = {packages: []};
    try {
        watch = await api('/api/notifications/watch');
    } catch (e) {
        if (!$('modal').classList.contains('on') || $('mBody').firstElementChild !== loading) return;
        $('mBody').innerHTML = `<p class="tool-warn" role="alert">${esc(t('notify.watch_error'))}</p>
          <p class="tool-note">${esc(e.message)}</p>
          <button class="sm" onclick="notifOpen()">${esc(t('notify.retry'))}</button>`;
        return;
    }
    if (!$('modal').classList.contains('on') || $('mBody').firstElementChild !== loading) return;
    const serials = (S.devices || []).filter(d => d.online).map(d => d.serial);
    let apps = [], appsError = '';
    try {
        if (serials.length) {
            const res = await api('/api/bulk/packages?serials=' + encodeURIComponent(serials.join(',')));
            apps = appDistinct(res.apps.map(a => Object.assign({label: appLabel(a.package)}, a)));
        }
    } catch (e) { appsError = e.message; }
    if (!$('modal').classList.contains('on') || $('mBody').firstElementChild !== loading) return;
    const selected = new Set(watch.packages || []);
    const extras = [...selected].filter(pkg => !apps.some(a => a.package === pkg));
    notifWatchBlocked = false;
    $('mBody').innerHTML = `
      <div class="phone-notices">
      ${serials.length ? `<p class="tool-note">Видны только сообщения из шторки Android.</p>`
        : `<div class="health-empty"><img class="dialog-art" src="assets/illustrations/farm-phone-search-empty.png" alt="" width="120" height="120">
          <b>${esc(t('health.empty'))}</b>
          <p>Подключите телефон для проверки уведомлений.</p>
          <button class="primary" onclick="closeModal();showView('fleet')">${esc(t('health.to_fleet'))}</button></div>
          <details><summary>Приложения для проверки</summary>`}
      ${apps.length ? `
      <fieldset id="notifApps"><legend>${esc(t('notify.choose_apps'))}</legend>
        <div class="notif-app-list">${apps.map(a => `<label style="display:block" title="${esc(a.package)}"><input type="checkbox" value="${esc(a.package)}" data-label="${esc(a.label)}" ${selected.has(a.package) ? 'checked' : ''}> ${esc(a.label)}</label>`).join('')}</div>
      </fieldset>` : serials.length ? `<p class="tool-note">${esc(appsError || t('notify.no_apps'))}</p>` : ''}
      <p class="tool-note">${esc(t('notify.all_if_empty'))}</p>
      <details${!serials.length || extras.length || appsError ? ' open' : ''}><summary>${esc(t('notify.manual_packages'))}</summary>
        <label>${esc(t('notify.package_lines'))}<textarea id="notifPkgs" rows="3"
          placeholder="com.whatsapp">${esc(extras.join('\n'))}</textarea></label></details>
      <div class="bp-row">
        <label${serials.length ? '' : ' hidden'}><input type="checkbox" id="notifText"> Показать текст без кодов и банковских данных</label>
        <button id="notifScanBtn" class="sm primary" onclick="notifScan(${!serials.length})">${serials.length ? 'Сохранить и проверить' : 'Сохранить выбор'}</button></div>
      <div id="notifOut" role="status"></div>
      ${serials.length ? '' : '</details>'}</div>`;
    modalSheet('wide');
    openModal();
}

async function notifScan(saveOnly = false) {
    const btn = $('notifScanBtn');
    if (!btn || btn.disabled || notifWatchBlocked) return;
    const choices = [...document.querySelectorAll('#notifApps input:checked')];
    const pkgs = [...new Set([...choices.map(el => el.value), ...$('notifPkgs').value.split(/\s+/).map(s => s.trim()).filter(Boolean)])];
    const labels = Object.fromEntries(choices.map(el => [el.value, el.dataset.label]));
    const withText = $('notifText').checked;
    const out = $('notifOut');
    const ownsDialog = () => $('notifOut') === out && $('modal').classList.contains('on');
    btn.disabled = true;
    out.textContent = saveOnly ? 'Сохраняю…' : 'Проверяю телефоны…';
    try {
        const saved = await api('/api/notifications/watch', {
            method: 'PUT', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({packages: pkgs})});
        if (!ownsDialog()) return;
        if (saveOnly) {
            out.textContent = 'Выбор сохранён.';
            return;
        }
        const res = await api(`/api/notifications?packages=${encodeURIComponent(saved.packages.join(','))}&text=${withText ? 1 : 0}`);
        if (!ownsDialog()) return;
        const results = Object.values(res);
        if (!results.length) {
            out.innerHTML = '<p class="tool-note" role="status">Нет телефонов в сети. Подключите телефон и повторите проверку.</p>';
            return;
        }
        const failures = results.filter(r => r.error);
        const collected = results.filter(r => !r.error);
        const sum = notifSummary(collected);
        out.innerHTML = sum.length
            ? `<table class="tool-table"><thead><tr><th>Приложение</th><th>Телефонов</th><th>Всего</th></tr></thead><tbody>
                ${sum.map(g => `<tr><td title="${esc(g.pkg)}">${esc(labels[g.pkg] || appLabel(g.pkg))}</td><td>${g.phones}</td><td>${g.total}</td></tr>`).join('')}</tbody></table>`
              + collected.filter(r => (r.items || []).some(i => i.title)).map(r =>
                  `<p><b>${esc(r.name)}</b>: ` + r.items.filter(i => i.title)
                      .map(i => `${esc(i.title)} — ${esc(i.text || '')}`).join('; ') + '</p>').join('')
            : failures.length
                ? (collected.length ? `<p class="tool-note">${esc(t('notify.empty_collected'))}</p>` : '')
                : '<p class="tool-note">Новых уведомлений нет.</p>';
        if (failures.length) out.innerHTML += `<div role="alert"><p class="tool-warn">${esc(t('notify.scan_errors'))}</p>
          <ul>${failures.map(r => `<li>${esc(r.name)} — ${esc(r.error)}</li>`).join('')}</ul></div>`;
    } catch (e) {
        if (ownsDialog()) out.textContent = e.message;
    } finally {
        btn.disabled = false;
    }
}

toolsRegister({id: 'notify', icon: 'info', title: 'Уведомления телефона',
               sub: 'Сообщения из шторки', open: notifOpen});
