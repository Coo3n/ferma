'use strict';

/* Local navigation only. Keep the target identifiers out of the DOM and never
   index account records, scenario inputs, descriptions or screen contents. */
function deskSearchRows(query) {
    const sections = [
        ['fleet', t('section.fleet'), 'fleet', 'устройства ферма'],
        ['accounts', t('section.accounts'), 'tag', 'профили'],
        ['scen', t('section.scen'), 'scroll', 'сюжеты'],
        ['gallery', t('gallery.tab'), 'grid', 'готовые галерея'],
        ['schedule', t('section.schedule'), 'timer', 'календарь'],
        ['jobs', t('nav.zapuski'), 'runs', 'история результаты'],
        ['deviations', t('section.deviations'), 'alert-circle', 'ошибки'],
        ['apps', t('section.apps'), 'layers', 'приложения апк'],
        ['start', t('start.task_label'), 'sparkle', 'начало помощник'],
    ];
    const rows = sections.map(([id,name,icon,alias]) => ({
        kind:'section', id, name, icon, alias, label:t('desk.section')
    }));
    const normalize = value => String(value).toLowerCase().replace(/ё/g, 'е').trim();
    const text = normalize(query);
    if (!text) return rows;
    const words = text.split(/\s+/);
    for (const phone of S.devices) {
        if (!phone.online || phone.enabled === false || S.hidden.has(phone.serial)) continue;
        rows.push({kind:'device', id:phone.serial, name:phone.name || t('desk.device'),
            icon:'phone', label:t('desk.device')});
    }
    for (const item of S.scenarios) {
        if (item.name) rows.push({kind:'scenario', id:item.key, name:item.name,
            icon:'scroll', label:t('desk.scenario')});
    }
    return rows.filter(row => {
        const name = normalize(row.name);
        const haystack = name + ' ' + normalize(row.label + ' ' + (row.alias || ''));
        row.rank = name === text ? 0 : name.startsWith(text) ? 1 : name.includes(text) ? 2 : 3;
        return words.every(word => haystack.includes(word));
    }).sort((a,b) => a.rank - b.rank);
}

function deskSearchBlock(row) {
    const rec = window.REC;
    if (rec?.on || rec?.runOpen) return t('desk.recording');
    if (row.kind === 'device' && rec?.builder && row.id !== S.active) return t('desk.builder');
    if (row.kind === 'scenario' && $('view-scen').classList.contains('ai-on')) return t('desk.ai');
    return '';
}

function deskSearchOpen() {
    if (document.querySelector('#modal.on, dialog[open], [role="dialog"][aria-modal="true"]:not(.modal):not([hidden])')) return;
    $('mTitle').textContent = t('desk.search');
    $('mActs').replaceChildren();
    $('mBody').innerHTML = `<input type="search" role="combobox" id="deskQuery" autocomplete="off" spellcheck="false"
        aria-label="${esc(t('desk.query'))}" placeholder="${esc(t('desk.query'))}"
        aria-controls="deskResults" aria-autocomplete="list" aria-expanded="true">
        <div id="deskResults" role="listbox" aria-label="${esc(t('desk.search'))}"></div>
        <div id="deskNotice" role="status" hidden></div>`;
    const field = $('deskQuery'), results = $('deskResults'), notice = $('deskNotice');
    let rows = [], index = -1;
    const message = text => {
        notice.hidden = !text;
        notice.textContent = text;
    };
    function select(i) {
        if (!rows.length) return;
        results.children[index]?.setAttribute('aria-selected', 'false');
        index = i;
        const row = results.children[index];
        row.setAttribute('aria-selected', 'true');
        field.setAttribute('aria-activedescendant', row.id);
        row.scrollIntoView({block:'nearest'});
    }
    function paint() {
        rows = deskSearchRows(field.value);
        index = -1;
        field.removeAttribute('aria-activedescendant');
        results.innerHTML = rows.map((row,i) => `<div id="deskRow${i}" role="option" tabindex="-1" aria-selected="false" data-row="${i}">
            <svg class="ic" aria-hidden="true"><use href="#i-${row.icon}"/></svg>
            <span>${esc(row.name)}</span>${field.value.trim() ? `<small>${esc(row.label)}</small>` : ''}
        </div>`).join('');
        results.hidden = !rows.length;
        message(rows.length ? '' : t('desk.none'));
        results.scrollTop = 0;
        select(0);
    }
    function jump(row) {
        if (!row) return;
        // A poll can hide a phone or remove a scenario while the list is open.
        if (!deskSearchRows(field.value).some(item => item.kind === row.kind && item.id === row.id && item.name === row.name)) {
            paint();
            message(t('desk.gone'));
            return;
        }
        const blocked = deskSearchBlock(row);
        if (blocked) return message(blocked);
        closeModal();
        if (row.kind === 'section') showView(row.id);
        if (row.kind === 'device') {
            if (window.REC?.builder) showView('device');
            else openDevice(row.id);
        }
        if (row.kind === 'scenario') {
            showView('scen');
            pickScenario(row.id);
        }
    }
    field.oninput = paint;
    field.onkeydown = event => {
        if (event.isComposing || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        if (!['ArrowDown', 'ArrowUp', 'Enter'].includes(event.key)) return;
        event.preventDefault();
        event.stopPropagation();
        if (!rows.length) return;
        if (event.key === 'Enter') {
            if (!event.repeat) jump(rows[index]);
            return;
        }
        message('');
        select((index + (event.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length);
    };
    results.onmousedown = e => e.preventDefault();
    results.onclick = event => {
        const option = event.target.closest('[data-row]');
        if (option) jump(rows[Number(option.dataset.row)]);
    };
    paint();
    modalSheet('desk-search');
    openModal();
    $('dialogMark')?.querySelector('use')?.setAttribute('href', '#i-search');
}

document.addEventListener('keydown', event => {
    if (event.defaultPrevented || event.repeat || event.isComposing || event.altKey || event.shiftKey
        || !(event.metaKey || event.ctrlKey) || (event.code !== 'KeyK' && event.key.toLowerCase() !== 'k')) return;
    if (event.target.isContentEditable || event.target.closest?.('input, textarea, select, [role="textbox"], [role="combobox"]')
        || document.querySelector('#modal.on, dialog[open]') || window.liveKeysOn?.()) return;
    event.preventDefault();
    document.querySelectorAll('body > header details[open]').forEach(menu => menu.open = false);
    deskSearchOpen();
});
