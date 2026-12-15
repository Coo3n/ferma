'use strict';

/* Explicit diagnostics and saved network targets; no restart, pairing or polling. */
const DC = {session: 0, req: 0, mode: 'usb', networkPath: 'first', address: '', label: '', port: 5555,
    scan: null, devices: [], registrySnapshot: null, targets: [], target: null, error: '', busy: false};

function dcCurrent() {
    const panel = $('deviceConnect'), session = DC.session, mode = DC.mode, request = ++DC.req;
    return () => panel && panel === $('deviceConnect') && $('modal').classList.contains('on')
        && session === DC.session && mode === DC.mode && request === DC.req;
}

function dcAddress() {
    const address = DC.address.trim().replace(/^tcp:\/\//, '').replace(/\/$/, '');
    return address && !/\]:\d+$|^[^:]+:\d+$/.test(address) ? `${address}:${DC.port}` : address;
}

function dcMatchTarget() {
    DC.target = DC.targets.find(target => target.address === dcAddress()) || null;
}

function dcReady(serial) {
    return !DC.error && !!DC.scan?.scan_ok
        && DC.scan.devices.some(d => d.serial === serial && d.state === 'device')
        && DC.devices.some(d => d.serial === serial && d.online === true);
}

function deviceConnectOpen(mode = 'usb') {
    DC.session++; DC.req++;
    Object.assign(DC, {mode: mode === 'network' ? 'network' : 'usb', networkPath: DC.address.trim() ? 'configured' : 'first', scan: null,
        devices: [], target: null, error: '', busy: false});
    $('mTitle').textContent = t('connect.title');
    $('mBody').innerHTML = '<div id="deviceConnect" class="device-connect"></div>';
    $('mActs').innerHTML = ''; // The modal header already has a close control.
    dcRender();
    modalSheet('device-connect-sheet');
    openModal();
    if (DC.mode === 'network') $('dcSetupPath')?.focus();
    if (DC.mode === 'network') return DC.networkPath === 'configured' ? dcLoadNetwork() : undefined;
    return dcScan();
}

function deviceConnectMode(mode) {
    if (!['usb', 'network'].includes(mode) || mode === DC.mode) return;
    DC.req++;
    Object.assign(DC, {mode, scan: null, devices: [], target: null, error: '', busy: false});
    dcRender();
    if (mode === 'network' && DC.networkPath === 'configured') return dcLoadNetwork();
    if (mode === 'usb') return dcScan();
}

function dcNetworkPath(path) {
    if (!['configured', 'first'].includes(path) || path === DC.networkPath) return;
    DC.req++;
    Object.assign(DC, {networkPath: path, scan: null, devices: [], target: null, error: '', busy: false});
    dcRender();
    if (path === 'configured') return dcLoadNetwork();
}

function dcInput(field, value) {
    if (DC.busy || !['address', 'label'].includes(field)) return;
    DC[field] = value;
    if (field === 'address') {
        DC.req++; DC.scan = null; DC.devices = []; DC.error = '';
        dcMatchTarget();
    }
    dcRender();
}

async function dcReadTargets(current) {
    const result = await api('/api/network');
    if (!current()) return;
    if (!Array.isArray(result.targets)) throw new Error(t('connect.invalid_reply'));
    DC.targets = result.targets;
    DC.port = Number(result.port) || 5555;
    dcMatchTarget();
    if (DC.target?.label && !DC.label) DC.label = DC.target.label;
}

async function dcLoadNetwork() {
    const current = dcCurrent();
    DC.busy = true; DC.error = ''; dcRender();
    try { await dcReadTargets(current); }
    catch (e) { if (current()) DC.error = e.message; }
    finally { if (current()) { DC.busy = false; dcRender(); } }
}

async function dcObserve(current) {
    const result = await api('/api/connection/status');
    if (!current()) return;
    if (typeof result.scan_ok !== 'boolean' || !Array.isArray(result.devices)) throw new Error(t('connect.invalid_reply'));
    DC.scan = result;
    DC.devices = [];
    if (!result.scan_ok) return;
    const registrySnapshot = S.devices;
    const devices = await api('/api/devices');
    if (!current()) return;
    if (!Array.isArray(devices)) throw new Error(t('connect.invalid_reply'));
    DC.devices = devices;
    DC.registrySnapshot = registrySnapshot;
}

async function dcScan() {
    if (DC.busy) return;
    const current = dcCurrent();
    DC.busy = true; DC.error = ''; DC.scan = null; DC.devices = []; dcRender();
    try {
        if (DC.mode === 'network' && DC.networkPath === 'configured') await dcReadTargets(current);
        if (current()) await dcObserve(current);
    } catch (e) { if (current()) DC.error = e.message; }
    finally { if (current()) { DC.busy = false; dcRender(); } }
}

function dcIsRetry() {
    return DC.target && DC.target.address === dcAddress() && (DC.target.label || '') === DC.label.trim();
}

async function dcSubmit() {
    if (DC.busy || DC.mode !== 'network' || DC.networkPath !== 'configured') return;
    if (!DC.address.trim()) { DC.error = t('connect.address_required'); dcRender(); $('dcAddress')?.focus(); return; }
    const current = dcCurrent(), address = DC.address.trim(), label = DC.label.trim();
    const retry = dcIsRetry(), path = retry ? '/api/network/' + encodeURIComponent(DC.target.address) + '/connect' : '/api/network';
    DC.busy = true; DC.error = ''; DC.scan = null; DC.devices = []; dcRender();
    try {
        const result = await api(path, {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(retry ? {} : {address, label})});
        if (!current()) return;
        if (!result.target?.address) throw new Error(t('connect.invalid_reply'));
        DC.target = result.target;
        DC.targets = DC.targets.filter(target => target.address !== result.target.address).concat(result.target);
        // ok/connected acknowledge the request; only observed device + registry permits Open.
        await dcObserve(current);
    } catch (e) { if (current()) DC.error = e.message; }
    finally { if (current()) { DC.busy = false; dcRender(); } }
}

function dcAdoptDevice(serial) {
    if (DC.busy || !dcReady(serial) || !$('modal').classList.contains('on') || !$('deviceConnect')) return;
    // Carry the observed record into the pult, including a reconnected phone.
    // Preserve a background poll that replaced the list during/after this scan.
    const observed = DC.devices.find(device => device.serial === serial);
    if (!S.devices.some(device => device.serial === serial)) {
        S.devices = S.devices.concat(observed);
    } else if (S.devices === DC.registrySnapshot) {
        S.devices = S.devices.map(device => device.serial === serial ? observed : device);
    }
    return true;
}

function dcOpenDevice(serial) {
    if (!dcAdoptDevice(serial)) return;
    closeModal();
    openDevice(serial);
    if (typeof pollDevices === 'function') pollDevices();
}

function dcCanStartTask(serial) {
    const current = S.devices.find(device => device.serial === serial);
    // A newer background poll owns the registry. Otherwise the verified scan
    // is the record dcAdoptDevice will hand to the wizard.
    const device = current && S.devices !== DC.registrySnapshot
        ? current : DC.devices.find(item => item.serial === serial);
    return S.devicesLoaded === true && S.scenariosLoaded === true
        && !S.devicesError && !S.scenariosError && Array.isArray(S.scenarios)
        && S.scenarios.length === 0 && typeof startTaskOpen === 'function'
        && device?.online === true && device.enabled !== false && !S.hidden?.has(serial);
}

function dcStartTask(serial) {
    if (!$('modal')?.classList.contains('on') || !$('deviceConnect') || DC.busy) return;
    if (!dcCanStartTask(serial) || !dcReady(serial) || !dcAdoptDevice(serial)) {
        // The button may outlive a background device/scenario refresh. Keep
        // its original meaning instead of silently opening another screen.
        DC.error = 'Состояние фермы изменилось. Проверьте подключение и выберите действие снова.';
        dcRender();
        return;
    }
    closeModal();
    startTaskOpen('fleet', serial);
    if (typeof pollDevices === 'function') pollDevices();
}

function dcDeviceHtml(device) {
    const ready = dcReady(device.serial), known = DC.devices.find(d => d.serial === device.serial);
    let title, hint;
    if (ready) { title = t('connect.ready'); hint = ''; }
    else if (device.state === 'unauthorized') { title = t('connect.unauthorized'); hint = t('connect.unauthorized_hint'); }
    else if (device.state === 'offline') { title = t('connect.offline'); hint = t('connect.offline_hint'); }
    else if (device.state === 'device') { title = t('connect.registry_wait'); hint = t('connect.registry_wait_hint'); }
    else { title = t('connect.unavailable'); hint = device.state || ''; }
    return `<li class="dc-device"><div><b>${esc(known?.name || device.model || device.serial)}</b>
      <small>${esc(device.serial)}</small><p class="dc-state${ready ? ' ready' : ''}">${esc(title)}</p>
      ${hint ? `<p class="dc-note">${esc(hint)}</p>` : ''}</div>
      ${ready ? (dcCanStartTask(device.serial)
          ? `<button type="button" class="sm primary" onclick="dcStartTask(${esc(JSON.stringify(device.serial))})">${typeof startHasDraft === 'function' && startHasDraft() ? 'Продолжить черновик' : esc(t('start.step_describe'))}</button>`
          : `<button type="button" class="sm primary" onclick="dcOpenDevice(${esc(JSON.stringify(device.serial))})">${esc(t('connect.open'))}</button>`) : ''}</li>`;
}

function dcErrorHtml(message) {
    return `<div class="dc-error" role="alert"><svg class="ic" aria-hidden="true"><use href="#i-alert"/></svg>
      <div><b>${esc(t('connect.error_title'))}</b><details><summary>${esc(t('connect.error_details'))}</summary><p>${esc(message)}</p></details></div>
      <button type="button" class="sm" id="dcScanButton" onclick="dcScan()" ${DC.busy ? 'disabled' : ''}>${esc(t('connect.scan_again'))}</button></div>`;
}

function dcResultHtml() {
    let html = DC.error ? dcErrorHtml(DC.error) : '';
    const preparing = DC.mode === 'network' && DC.networkPath === 'first';
    const target = DC.mode === 'network' && !preparing && DC.target;
    if (target && !dcReady(target.address)) {
        const status = target.state === 'failed' ? t('connect.failed')
            : target.enabled === false ? t('connect.disabled') : t('connect.pending');
        html += `<div class="dc-saved"><b>${esc(t('connect.saved'))}</b><span>${esc(target.address)}</span>
          <p>${esc(status)}</p>${target.error ? `<p class="dc-note">${esc(target.error)}</p>` : ''}</div>`;
    }
    if (DC.busy) return html + `<p class="dc-note" role="status">${esc(t('connect.checking'))}</p>`;
    const scan = DC.scan;
    if (!scan) return html;
    if (!scan.scan_ok) return html + dcErrorHtml(scan.message || t('connect.scan_failed'));
    const devices = DC.mode === 'network' && !preparing ? scan.devices.filter(d => d.serial === (target?.address || dcAddress())) : scan.devices;
    if (devices.length) html += `${preparing ? `<p class="dc-note">${esc(t('connect.all_devices'))}</p>` : ''}<ul class="dc-devices">${devices.map(dcDeviceHtml).join('')}</ul>`;
    else if (preparing) html += `<div class="dc-empty" role="status"><b>${esc(t('connect.scan_empty'))}</b><p>${esc(t('connect.wifi_empty_hint'))}</p></div>`;
    else if (DC.mode === 'usb') html += `<div class="dc-empty" role="status"><b>${esc(t('connect.scan_empty'))}</b><p>${esc(t('connect.scan_empty_hint'))}</p></div>`;
    else if (!target) html += `<p class="dc-note">${esc(t('connect.unconfirmed'))}</p>`;
    return html;
}

function dcWifiPreparationHtml() {
    return `<div class="dc-wifi-guide">
      <p class="dc-note">${esc(t('connect.wifi_boundary'))}</p>
      <details class="dc-wifi-help" open><summary>${esc(t('connect.wifi_help'))}</summary><ol class="dc-wifi-steps">
        <li><b>${esc(t('connect.wifi_settings_title'))}</b><span>${esc(t('connect.wifi_settings'))}</span></li>
        <li><b>${esc(t('connect.wifi_pair_title'))}</b><span>${esc(t('connect.wifi_pair'))} <a href="https://developer.android.com/tools/adb#connect-to-a-device-over-wi-fi" target="_blank" rel="noopener noreferrer">${esc(t('connect.wifi_docs'))}</a></span></li>
      </ol></details>
      <div class="dc-actions"><button type="button" class="primary" onclick="dcScan()" ${DC.busy ? 'disabled' : ''}>${esc(t('connect.wifi_scan'))}</button></div>
    </div>`;
}

function dcRender() {
    const panel = $('deviceConnect');
    if (!panel) return;
    const focused = panel.contains(document.activeElement) ? document.activeElement : null;
    const focusId = focused?.id, selection = focused && typeof focused.selectionStart === 'number'
        ? [focused.selectionStart, focused.selectionEnd] : null;
    const network = DC.mode === 'network';
    const wifiHelpOpen = panel.querySelector?.('.dc-wifi-help')?.open;
    panel.innerHTML = `<div class="dc-modes" role="group" aria-label="${esc(t('connect.method'))}">
        <button type="button" id="dcModeUsb" aria-pressed="${!network}" onclick="deviceConnectMode('usb')"><svg class="ic" aria-hidden="true"><use href="#i-usb"/></svg>${esc(t('connect.usb'))}</button>
        <button type="button" id="dcModeNetwork" aria-pressed="${network}" onclick="deviceConnectMode('network')"><svg class="ic" aria-hidden="true"><use href="#i-wifi"/></svg>${esc(t('connect.network'))}</button>
      </div>
      ${network ? `<div class="dc-network-intro"><img src="assets/illustrations/farm-ready.png" alt="" width="96" height="96"><div><b>${esc(t('connect.wifi_title'))}</b><p class="dc-note">${esc(t('connect.wifi_network'))}</p></div></div>
      <div class="dc-network-path">
        <select id="dcSetupPath" aria-label="${esc(t('connect.network_setup'))}" onchange="dcNetworkPath(this.value)">
          <option value="first" ${DC.networkPath === 'first' ? 'selected' : ''}>${esc(t('connect.network_first'))}</option>
          <option value="configured" ${DC.networkPath === 'configured' ? 'selected' : ''}>${esc(t('connect.network_configured'))}</option>
        </select></div>` : ''}
      ${network ? (DC.networkPath === 'first' ? dcWifiPreparationHtml() : `<form class="dc-form" onsubmit="event.preventDefault();dcSubmit()">
        <p class="dc-note">${esc(t('connect.network_hint'))}</p>
        <label for="dcAddress">${esc(t('connect.address'))}</label>
        <input id="dcAddress" value="${esc(DC.address)}" placeholder="192.168.1.50:5555" maxlength="255" autocomplete="off" spellcheck="false" oninput="dcInput('address',this.value)" ${DC.busy ? 'disabled' : ''}>
        <label for="dcLabel">${esc(t('connect.label'))}</label>
        <input id="dcLabel" value="${esc(DC.label)}" maxlength="80" autocomplete="off" oninput="dcInput('label',this.value)" ${DC.busy ? 'disabled' : ''}>
        <div class="dc-actions"><button type="submit" class="primary" ${DC.busy ? 'disabled' : ''}>${esc(dcIsRetry() ? t('connect.retry') : t('connect.submit'))}</button>
          ${DC.address.trim() && !DC.error && DC.scan?.scan_ok !== false ? `<button type="button" onclick="dcScan()" ${DC.busy ? 'disabled' : ''}>${esc(t('connect.check_state'))}</button>` : ''}</div>
      </form>`) : `<p class="dc-usb-intro">${esc(t('connect.usb_intro'))}</p>
        <div class="dc-usb-guide"><img class="dc-usb-illustration" src="assets/illustrations/farm-connect.png" alt="" width="220" height="220">
        <ol class="dc-instructions" role="list">
          <li><span class="dc-step-number" aria-hidden="true">1</span><div><b>${esc(t('connect.usb_cable_title'))}</b><p>${esc(t('connect.usb_cable'))}</p></div></li>
          <li><span class="dc-step-number" aria-hidden="true">2</span><div><b>${esc(t('connect.usb_debug_title'))}</b><p>${esc(t('connect.usb_debug'))}</p></div></li>
          <li><span class="dc-step-number" aria-hidden="true">3</span><div><b>${esc(t('connect.usb_allow_title'))}</b><p>${esc(t('connect.usb_allow'))}</p></div></li>
        </ol></div>`}
      <div class="dc-results" aria-busy="${DC.busy}">${dcResultHtml()}</div>
      ${network || DC.busy || DC.error || !DC.scan?.scan_ok ? '' : `<div class="dc-usb-check">
        ${DC.scan.devices.length ? `<p class="dc-note">${esc(t('connect.all_devices'))}</p>` : ''}
        <div class="dc-actions"><button type="button" id="dcScanButton" onclick="dcScan()"><svg class="ic" aria-hidden="true"><use href="#i-refresh"/></svg>${esc(t('connect.scan_again'))}</button></div></div>`}`;
    const wifiHelp = panel.querySelector?.('.dc-wifi-help');
    if (wifiHelp && wifiHelpOpen === false) wifiHelp.open = false;
    if (focusId) {
        const el = $(focusId);
        if (el && !el.disabled) { el.focus({preventScroll: true}); if (selection) el.setSelectionRange(...selection); }
    }
}
