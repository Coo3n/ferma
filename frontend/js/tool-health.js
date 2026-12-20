'use strict';

/* Инструмент «Здоровье телефонов»: заряд, температура, место, оперативная
   память и загрузка процессора по всей ферме. Данные уже приходят с опросом
   /api/devices, отдельного запроса нет. Пороги те же, что на сервере
   (config.py: TEMP_ALERT_C, BATTERY_LOW, ROM_ALERT_PCT, RAM_ALERT_FREE_PCT). */

const HEALTH_LIMITS = {temp: 42, battery: 20, rom: 92, ramFree: 8};

function healthRows(devices) {
    return devices.filter(d => d.online).map(d => {
        const bad = [];
        if (d.temperature != null && d.temperature >= HEALTH_LIMITS.temp) bad.push('temp');
        if (d.battery != null && d.battery <= HEALTH_LIMITS.battery) bad.push('battery');
        if (d.rom_used != null && d.rom_used >= HEALTH_LIMITS.rom) bad.push('rom');
        if (d.ram_free != null && d.ram_free <= HEALTH_LIMITS.ramFree) bad.push('ram');
        return {serial: d.serial, name: d.name || d.serial, battery: d.battery, temp: d.temperature,
                rom: d.rom_used, ram: d.ram_free, cpu: d.cpu, bad};
    }).sort((a, b) => b.bad.length - a.bad.length || String(a.name).localeCompare(String(b.name), 'ru', {numeric: true}));
}

function healthFilter() {
    const table = $('healthTable');
    const words = $('healthSearch').value.toLowerCase().replaceAll('ё','е').trim().split(/\s+/).filter(Boolean);
    const alerts = $('healthAlerts')?.checked;
    const rows = table.querySelectorAll('tbody tr');
    let n = 0;
    for (const row of rows) {
        row.hidden = (alerts && !row.hasAttribute('data-alert')) || !words.every(word => row.dataset.search.replaceAll('ё','е').includes(word));
        if (!row.hidden) n++;
    }
    table.hidden = n === 0;
    $('healthMatches').textContent = n ? t('health.matches', {n, total:rows.length}) : t('health.no_match');
    $('mBody').scrollTop = 0;
}

function healthOpen() {
    const rows = healthRows(S.devices || []);
    const alerts = rows.filter(r => r.bad.length).length;
    const columns = [
        ['battery', t('health.battery'), '%'], ['temp', t('health.temperature'), '°C'],
        ['rom', t('health.storage'), '%'], ['ram', t('health.memory'), '%'],
        ['cpu', t('health.cpu'), '%'],
    ].filter(([key]) => rows.some(row => row[key] != null));
    const warnings = {battery: t('health.low_battery'), temp: t('health.hot'),
        rom: t('health.low_storage'), ram: t('health.low_memory')};
    const advice = {battery: t('health.advice_battery'), temp: t('health.advice_temp'),
        rom: t('health.advice_rom'), ram: t('health.advice_ram')};
    const cell = (row, key, value, suffix, title) =>
        `<td data-stat="${esc(title)}"${row.bad.includes(key) ? ' class="bad"' : ''}><span class="health-label">${esc(title)}</span>${value == null ? '—' : esc(value) + suffix}${
            row.bad.includes(key) ? `<span class="health-warning">${esc(warnings[key])}</span>` : ''}</td>`;
    $('mTitle').textContent = t('health.title');
    $('mBody').innerHTML = rows.length ? `
      ${rows.length > 6 ? `<div class="health-tools">
        <input type="search" id="healthSearch" placeholder="${esc(t('health.search'))}" aria-label="${esc(t('health.search'))}" oninput="healthFilter()">
        ${alerts ? `<label><input id="healthAlerts" type="checkbox" onchange="healthFilter()">${esc(t('health.alert_only',{n:alerts}))}</label>` : ''}
        <span id="healthMatches" role="status">${esc(t('health.matches',{n:rows.length,total:rows.length}))}</span></div>` : ''}
      <div class="tool-table-scroll" role="region" aria-label="${t('health.title')}">
      <table class="tool-table health-list" id="healthTable">
        <thead><tr><th scope="col">${t('health.phone')}</th>${columns.map(([, title]) => `<th scope="col">${esc(title)}</th>`).join('')}</tr></thead>
        <tbody>${rows.map(r => `<tr data-search="${esc((r.name+' '+r.serial).toLowerCase())}"${r.bad.length?' data-alert':''}><td><button class="sm" data-serial="${esc(r.serial)}" onclick="closeModal();openDevice(this.dataset.serial)"><span>${esc(r.name)}</span><svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></button>${r.bad.map(k => `<span class="health-warning">${esc(advice[k])}</span>`).join('')}</td>
          ${columns.map(([key, title, suffix]) => cell(r, key, r[key], suffix, title)).join('')}</tr>`).join('')}</tbody>
      </table></div>`
        : `<div class="health-empty"><img class="dialog-art" src="assets/illustrations/farm-connect.png" alt="" width="120" height="120">
          <b>${esc(t('health.empty'))}</b><p>${esc(t('health.first_hint'))}</p>
          <button class="primary" onclick="closeModal();showView('fleet')">${esc(t('health.to_fleet'))}</button></div>`;
    $('mActs').innerHTML = `${toolsBackButton()}<span class="sp"></span><button onclick="closeModal()">${t('health.close')}</button>`;
    modalSheet('wide');
    openModal();
}

toolsRegister({id: 'health', icon: 'sliders', title: t('health.title'),
               sub: t('health.subtitle'), open: healthOpen});
