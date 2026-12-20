'use strict';

/* Модальное окно с подробностями об устройстве.

   Открытие идёт через openModal() из core.js — там ловушка фокуса и Escape,
   общие для всех диалогов приложения. */

function closeModal() {
    $('toast')?.querySelectorAll?.('.toast[data-context="modal"]').forEach(el => el.remove());
    if ($('aiSet') && typeof apDialogReset === 'function') apDialogReset();
    $('modal').classList.remove('on');
    /* Размер листа (modalSheet) — только для своего диалога: следующий
       обязан открыться обычной ширины. */
    $('modal').querySelector('.sheet').className = 'sheet';
    modalSized = false;
    if (modalReturn && modalReturn.isConnected) modalReturn.focus();
    modalReturn = null;
}

function formatTime(seconds) {
    return seconds ? new Date(seconds * 1000).toLocaleString('ru-RU') : '—';
}

function currentAppName(device) {
    const value = device.current_app;
    if (value && typeof value === 'object') {
        return value.package || JSON.stringify(value);
    }
    return value;
}

function deviceRows(device) {
    const rows = [
        ['Серийный номер', device.serial],
        [device.lab_only || device.lab_state_error ? t('zone.lab') : '', device.lab_state_error ? t('zone.failure') : device.lab_only ? t('zone.isolated') : ''],
        ['Android SDK', device.sdk],
        ['Запись шагов', device.u2 ? 'Готова' : ''],
        ['Подключение ADB', device.state && device.state !== 'device' ? device.state : ''],
        ['Запуск', device.busy_job],
        ['Впервые замечен', device.first_seen > 0 ? formatTime(device.first_seen) : ''],
        ['Последний раз в сети', device.last_seen > 0 ? formatTime(device.last_seen) : ''],
    ];
    return rows.filter(([, value]) => value !== undefined && value !== null && String(value).trim());
}

function modalActions(device) {
    const serial = esc(JSON.stringify(device.serial));
    const visibility = S.hidden.has(device.serial)
        ? `<button type="button" class="sm ghost" onclick="unhideDevice(${serial})">
             <svg class="ic" aria-hidden="true"><use href="#i-undo"/></svg>Показать в списке</button>`
        : `<button type="button" class="sm ghost" onclick="hideDevice(${serial})">
             <svg class="ic" aria-hidden="true"><use href="#i-eye-off"/></svg>Скрыть из списка</button>`;
    return `
    <details class="recmore device-info-more"><summary class="btn sm" aria-label="Другие действия с телефоном">Имя и видимость</summary><div class="recmore-pop">
      <button type="button" class="sm ghost" onclick="closeModal();renameDevice(${serial})">
        <svg class="ic" aria-hidden="true"><use href="#i-pencil"/></svg>Переименовать</button>
      ${visibility}
    </div></details>
    <button type="button" class="sm" onclick="phoneCenterOpen('prepare',[${serial}])">${esc(t('fleet.diagnostics'))}</button>
    ${device.online
        ? `<button type="button" class="primary" onclick="closeModal();openDevice(${serial})">Открыть телефон</button>`
        : ''}`;
}

function deviceBody(device, {loading = false, detailsOpen = false} = {}) {
    const model = [device.brand, device.model].filter(Boolean).join(' ');
    const status = device.online === true ? 'В сети'
        : device.state === 'unauthorized' ? 'Нет доступа'
        : device.online === false ? 'Не в сети' : '';
    const app = device.current_app && (typeof device.current_app !== 'object' || device.current_app.package)
        ? currentAppName(device) : '';
    const currentApp = typeof app === 'string' && !/^[—…]/.test(app.trim()) ? app.trim() : '';
    const job = (S.jobs || []).find(item => item.id === device.busy_job);
    const warnings = Array.isArray(device.warnings) ? device.warnings.filter(Boolean) : [];
    const metrics = [];
    if (Number.isFinite(device.battery)) metrics.push(`<div><dt><svg class="ic" aria-hidden="true"><use href="#i-${device.charging ? 'zap' : 'battery'}"/></svg>Заряд</dt><dd>${device.battery}<small>%</small></dd>${device.charging ? '<span>Заряжается</span>' : ''}</div>`);
    if (Number.isFinite(device.temperature)) metrics.push(`<div><dt><svg class="ic" aria-hidden="true"><use href="#i-thermo"/></svg>Температура</dt><dd>${device.temperature.toLocaleString('ru-RU', {maximumFractionDigits: 1})}<small> °C</small></dd></div>`);
    const rows = deviceRows(device);
    return `<div class="device-info" data-serial="${esc(device.serial)}">
      <div class="device-info-overview">
        <div class="device-info-visual${device.online ? ' online' : ''}" aria-hidden="true"><svg class="ic"><use href="#i-phone"/></svg></div>
        <div class="device-info-identity">${model && model !== device.name ? `<p class="device-info-model">${esc(model)}</p>` : ''}${device.android ? `<p class="device-info-platform">Android ${esc(device.android)}</p>` : ''}</div>
        ${status ? `<span class="device-info-status-badge${device.online ? ' online' : ''}"><i aria-hidden="true"></i>${status}</span>` : ''}
      </div>
      ${metrics.length ? `<dl class="device-info-metrics">${metrics.join('')}</dl>` : ''}
      ${currentApp || device.busy_job || device.group || (device.width > 0 && device.height > 0) ? `<dl class="device-info-activity">
        ${device.group ? `<div><dt>Группа</dt><dd>${esc(device.group)}</dd></div>` : ''}
        ${device.width > 0 && device.height > 0 ? `<div><dt>Экран</dt><dd>${esc(device.width)} × ${esc(device.height)}</dd></div>` : ''}
        ${currentApp ? `<div><dt>На экране</dt><dd>${esc(currentApp)}</dd></div>` : ''}
        ${device.busy_job ? `<div><dt>Идёт запуск</dt><dd>${esc(job?.scenario_name || 'Выполняется на телефоне')}</dd></div>` : ''}
      </dl>` : ''}
      ${warnings.length ? `<div class="device-info-warnings" role="status"><svg class="ic" aria-hidden="true"><use href="#i-alert"/></svg><ul>${warnings.map(warning => `<li>${esc(warning)}</li>`).join('')}</ul></div>` : ''}
      <div class="device-info-status" data-device-info-status role="status"${loading ? '' : ' hidden'}>${loading ? 'Загрузка сведений…' : ''}</div>
      ${rows.length ? `<details class="device-info-details"${detailsOpen ? ' open' : ''}>
        <summary><span>Технические сведения</span><svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary>
        <dl>${rows.map(([key, value]) => `<div><dt>${esc(key)}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl>
      </details>` : ''}
    </div>`;
}

/* Окно открывается сразу по данным из списка, а подробности догружаются.

   Полный /api/devices/{serial} спрашивает у телефона текущее приложение через
   adb, и это занимает секунды — на спящем эмуляторе замерено 11. Ждать ответа
   перед показом окна нельзя: клик по «ⓘ» выглядел бы как промах. Поэтому
   сначала рисуем то, что уже известно из опроса фермы, а медленное поле
   подставляем по приезде. */
let deviceInfoRequest = 0;
async function deviceInfo(serial) {
    const request = ++deviceInfoRequest;
    const known = S.devices.find(d => d.serial === serial);
    $('mTitle').textContent = known?.name || 'Телефон';
    $('mBody').innerHTML = deviceBody(known || {serial}, {loading: !known});
    $('mActs').innerHTML = known ? modalActions(known)
        : '';
    modalSheet('device-info-sheet');
    openModal();
    const owner = $('mBody').firstElementChild;
    const current = () => request === deviceInfoRequest && $('mBody').firstElementChild === owner
        && owner.dataset.serial === serial && $('modal').classList.contains('on');

    let device;
    try {
        device = await api('/api/devices/' + encodeURIComponent(serial));
    } catch (e) {
        if (!current()) return;
        const status = owner.querySelector('[data-device-info-status]');
        status.hidden = false;
        status.innerHTML = `<span>${known ? 'Не удалось обновить сведения.' : 'Не удалось загрузить сведения.'} ${esc(e.message)}</span><button type="button" class="sm" onclick="deviceInfo(${esc(JSON.stringify(serial))})">Повторить</button>`;
        return;
    }

    if (!current() || device.serial !== serial) return;
    const detailsOpen = !!owner.querySelector('details')?.open;
    $('mTitle').textContent = device.name;
    $('mBody').innerHTML = deviceBody(device, {detailsOpen});
    // При медленном ответе сохраняем открытое меню и фокус на действии.
    if (!known || known.online !== device.online) $('mActs').innerHTML = modalActions(device);
}

/* Диалог подтверждения и ввода строки — замена нативным confirm()/prompt().

   Нативные окна блокируют поток, не стилизуются и в части браузеров молча
   подавляются. Здесь же работает общая ловушка фокуса, а текст можно
   разметить. */

function confirmModal(title, html, okLabel, onOk, danger) {
    $('mTitle').textContent = title;
    $('mBody').innerHTML = html;
    $('mActs').innerHTML = `
    <span class="sp"></span>
    <button class="sm" id="mCancel">Отмена</button>
    <button class="${danger ? 'danger' : 'primary'}" id="mOk">${esc(okLabel)}</button>`;
    $('mCancel').onclick = closeModal;
    $('mOk').onclick = () => {
        closeModal();
        onOk();
    };
    openModal();
    $(danger ? 'mCancel' : 'mOk').focus();
}

function promptModal(title, label, value, okLabel, onOk, hint = '') {
    $('mTitle').textContent = title;
    $('mBody').innerHTML = `<div class="prompt-field">
      <label for="mInput">${esc(label)}</label>
      <input type="text" id="mInput" value="${esc(value)}"${hint ? ' aria-describedby="mInputHint"' : ''}>
      ${hint ? `<p class="field-hint" id="mInputHint">${esc(hint)}</p>` : ''}
    </div>`;
    $('mActs').innerHTML = `
    <span class="sp"></span>
    <button class="sm" id="mCancel">Отмена</button>
    <button class="primary" id="mOk">${esc(okLabel)}</button>`;

    const submit = () => {
        const text = $('mInput').value.trim();
        closeModal();
        onOk(text);
    };
    $('mCancel').onclick = closeModal;
    $('mOk').onclick = submit;
    $('mInput').onkeydown = ev => {
        if (ev.key === 'Enter') submit();
    };
    openModal();
    $('mInput').select();
}
