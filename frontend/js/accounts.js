/* Аккаунты: список + постоянный редактор. Черновики живут в памяти до
   явного сохранения. Массовый выбор независим от открытого аккаунта. */

const ACC = window.ACC = {items: [], platform: '', query: '', status: '', sel: new Set(), rows: new Map(),
    active: '', prepareBlockedId: '', drafts: new Map(), errors: new Map(), saving: new Set(), binding: new Set(),
    revision: 0, proxyEditRevision: 0, loadSeq: 0, bulkBusy: false, bulkResult: null, newDraft: null, importDraft: null,
    newRequests: new Map(), importRequests: new Map(), expanded: new Set()};

function accPublicItem(item) {
    const {password, proxy, ...publicItem} = item;
    return {...publicItem, has_password: item.has_password ?? !!password,
        has_proxy: item.has_proxy ?? !!proxy};
}

// The native select remains the source of truth for forms, drafts and keyboard fallback.
let accNetId = 0;
const ACC_NET_ALIASES = {
    vk: t('accounts.alias_vk'), inst: t('accounts.alias_inst'), tiktok: t('accounts.alias_tiktok'),
    tg: t('accounts.alias_tg'), youtube: t('accounts.alias_youtube'), wb: t('accounts.alias_wb'),
    ozon: t('accounts.alias_ozon'), ok: t('accounts.alias_ok'), rutube: t('accounts.alias_rutube'),
    max: t('accounts.alias_max'), likee: t('accounts.alias_likee'), yappy: t('accounts.alias_yappy'),
    vc: t('accounts.alias_vc'), bluesky: t('accounts.alias_bluesky'), discord: t('accounts.alias_discord'),
    facebook: t('accounts.alias_facebook'), line: t('accounts.alias_line'), linkedin: t('accounts.alias_linkedin'),
    mastodon: t('accounts.alias_mastodon'), medium: t('accounts.alias_medium'), pinterest: t('accounts.alias_pinterest'),
    reddit: t('accounts.alias_reddit'), signal: t('accounts.alias_signal'), snapchat: t('accounts.alias_snapchat'),
    threads: t('accounts.alias_threads'), tumblr: t('accounts.alias_tumblr'), twitch: t('accounts.alias_twitch'),
    viber: t('accounts.alias_viber'), wechat: t('accounts.alias_wechat'), weibo: t('accounts.alias_weibo'),
    whatsapp: t('accounts.alias_whatsapp'), x: t('accounts.alias_x'), other: t('accounts.alias_other'),
};

function accNetMatches(options, query) {
    const fold = value => value.toLowerCase().replace(/ё/g, 'е').replace(/[^\p{L}\p{N}]+/gu,'');
    const q = fold(query);
    const rows = [...options].filter(o => !o.disabled && !o.hidden).map(o => {
        const key = o.value.split(':')[0], label = o.label;
        const words = [key, label, ...(ACC_NET_ALIASES[key] || '').split(' ')].map(fold);
        const rank = !q || words.includes(q) ? 0 : words.some(w => w.startsWith(q)) ? 1
            : words.some(w => w.includes(q)) ? 2 : 3;
        return {value:o.value, key, label, rank};
    });
    const matches = rows.filter(r => r.rank < 3).sort((a,b) => a.rank-b.rank);
    // In a creation form, a missing service can be entered by its own name.
    return matches.length ? matches : rows.filter(r => r.value === 'other');
}

function accPlatformPicker(select) {
    if (!select?.showPopover || !select.isConnected) return;
    if (select._accSync) return select._accSync();
    const id = 'accNet' + (++accNetId);
    const title = select.getAttribute('aria-label') || t('accounts.platforma');
    const btn = document.createElement('button'), panel = document.createElement('div');
    btn.type = 'button';
    btn.className = 'acc-net-btn';
    btn.id = id + 'Button';
    btn.setAttribute('aria-haspopup','listbox');
    btn.setAttribute('aria-controls',id);
    btn.setAttribute('aria-expanded','false');
    panel.className = 'acc-net-panel';
    panel.popover = 'auto';
    panel.innerHTML = `<input type="search" role="combobox" autocomplete="off" spellcheck="false"
        placeholder="${esc(t('accounts.find_platform'))}" aria-label="${esc(t('accounts.find_platform'))}"
        aria-autocomplete="list" aria-expanded="true" aria-controls="${id}">
        <div id="${id}" class="acc-net-list" role="listbox" aria-label="${esc(title)}"></div>
        <div class="acc-net-empty" role="status" hidden>${esc(t('accounts.net_none'))}</div>`;
    select.before(btn);
    (select.closest('label') || select).after(panel);
    select.hidden = true;
    select.classList.add('acc-net-native');
    btn.popoverTargetElement = panel;
    const field = panel.firstElementChild, list = panel.children[1], empty = panel.lastElementChild;
    const icon = key => key ? accSocialIcon(key) : '';
    let rows = [], index = -1, expanded = false;
    function sync() {
        const label = select.selectedOptions[0]?.label || title;
        btn.disabled = select.disabled;
        btn.setAttribute('aria-label', title + ' · ' + label);
        setHTML(btn, `${icon(select.value.split(':')[0])}<span class="acc-net-name">${esc(label)}</span>
            <svg class="ic" aria-hidden="true"><use href="#i-down"/></svg>`);
        if (panel.matches(':popover-open')) paint();
    }
    function position() {
        const rect = btn.getBoundingClientRect(), viewport = window.visualViewport;
        const top = viewport?.offsetTop || 0, bottom = top + (viewport?.height || window.innerHeight);
        const left = viewport?.offsetLeft || 0, width = viewport?.width || window.innerWidth;
        const w = Math.min(width-16, Math.max(rect.width, select.options.length>8 ? 396 : 280));
        panel.classList.toggle('net-wide', w>=338 && select.options.length>8);
        const up = rect.top-top, down = bottom-rect.bottom;
        const available = Math.max(up, down);
        const height = Math.min(310, available < 175 ? bottom-top-16 : available-14);
        const above = available>=175 && up>down && down<324;
        const y = available < 175 ? top+8 : rect.bottom+6;
        Object.assign(panel.style,{
            width:w+'px', maxHeight:height+'px',
            left:Math.max(left+8,Math.min(rect.left,left+width-w-8))+'px',
            top:above?'auto':Math.max(top+8, Math.min(y, bottom-height-8))+'px',
            bottom:above?Math.max(8,window.innerHeight-rect.top+6)+'px':'auto',
        });
    }
    function highlight(i) {
        list.children[index]?.classList.remove('current');
        index = i;
        const item = list.children[index];
        if (!item) return field.removeAttribute('aria-activedescendant');
        item.classList.add('current');
        field.setAttribute('aria-activedescendant',item.id);
        const y = item.offsetTop, end = y + item.offsetHeight;
        if (y < list.scrollTop) list.scrollTop = y;
        else if (end > list.scrollTop + list.clientHeight) list.scrollTop = end - list.clientHeight;
    }
    function paint() {
        rows = accNetMatches(select.options,field.value);
        if (!expanded && !field.value && rows.length>8) {
            const count = rows.length;
            const used = new Set(ACC.items.map(accPlatformKey));
            const weight = r => r.value===select.value ? 0 : !r.value ? 1 : used.has(r.key) ? 2 : 3;
            const other = rows.find(r=>r.value==='other' || r.value==='off');
            rows = rows.filter(r=>r!==other).sort((a,b)=>weight(a)-weight(b)).slice(0,other?7:8);
            if(other)rows.push(other);
            rows.push({more:true,label:t('accounts.net_more',{n:count})});
        }
        list.classList.toggle('net-query',!!field.value);
        list.innerHTML = rows.map((r,i) => `<div id="${id}Row${i}" role="option" class="${r.more?'net-more':''}" title="${esc(r.label)}" data-i="${i}" aria-selected="${r.value===select.value}">
           ${icon(r.key)}<span class="acc-net-name">${esc(r.label)}</span>
           ${r.value===select.value ? '<svg class="ic" aria-hidden="true"><use href="#i-check"/></svg>' : ''}</div>`).join('');
        empty.hidden = !!rows.length;
        list.hidden = !rows.length;
        list.scrollTop = 0;
        highlight(field.value ? 0 : Math.max(0,rows.findIndex(r=>r.value===select.value)));
    }
    function choose(row) {
        if (!row || select.matches(':disabled')) return;
        if(row.more){
            expanded=true; paint(); field.focus({preventScroll:true}); return;
        }
        if (![...select.options].some(o => !o.disabled && o.value===row.value)) return paint();
        panel.hidePopover();
        btn.focus({preventScroll:true});
        if (select.value !== row.value) {
            select.value = row.value;
            select.dispatchEvent(new Event('input',{bubbles:true}));
            select.dispatchEvent(new Event('change',{bubbles:true}));
        }
        if (row.value === 'other' && select.isConnected) {
            const custom = $(select.dataset.edit ? 'accEdit-platform_name' : select.id+'Name');
            if (custom && !custom.value && field.value && row.rank===3) {
                custom.value = field.value.trim().slice(0,64);
                custom.dispatchEvent(new Event('input',{bubbles:true}));
            }
            custom?.focus();
        }
    }
    panel.onbeforetoggle = ev => {
        const open = ev.newState==='open';
        btn.setAttribute('aria-expanded',String(open));
        if (open) { expanded=false; field.value=''; position(); paint(); }
    };
    panel.ontoggle = () => {
        if (!panel.matches(':popover-open')) return;
        field.focus({preventScroll:true});
        highlight(index);
    };
    list.onmousedown = e => e.preventDefault();
    list.onclick = e => {
        const option = e.target.closest('[data-i]');
        if (option) choose(rows[Number(option.dataset.i)]);
    };
    btn.onkeydown = e => {
        if (!['ArrowDown','ArrowUp'].includes(e.key)) return;
        e.preventDefault();
        panel.showPopover();
    };
    field.oninput = e => { e.stopPropagation(); paint(); };
    field.onchange = e => e.stopPropagation();
    field.onkeydown = e => {
        if (e.key === 'Tab') {
            panel.hidePopover();
            btn.focus({preventScroll:true});
            return;
        }
        const grid=panel.classList.contains('net-wide') && !field.value;
        if (e.isComposing || !['Escape','Enter','ArrowDown','ArrowUp'].includes(e.key) &&
                !(grid && ['ArrowRight','ArrowLeft'].includes(e.key))) return;
        e.preventDefault();
        e.stopPropagation();
        if (e.key === 'Escape') { panel.hidePopover(); btn.focus({preventScroll:true}); }
        else if (e.key === 'Enter') { if (!e.repeat) choose(rows[index]); }
        else if (rows.length) {
            const step=grid && (e.key==='ArrowDown'||e.key==='ArrowUp')?2:1;
            const next=index+(['ArrowDown','ArrowRight'].includes(e.key)?step:-step);
            highlight(next<0?rows.length-1:next>=rows.length?(index===rows.length-1?0:rows.length-1):next);
        }
    };
    panel.onfocusout = e => {
        if (e.relatedTarget && !panel.contains(e.relatedTarget) && e.relatedTarget!==btn) panel.hidePopover();
    };
    panel._accPosition = position;
    select._accSync = sync;
    select.addEventListener('change',sync);
    sync();
}

function accPositionPicker(event) {
    if (event.target?.closest?.('.acc-net-panel')) return;
    document.querySelectorAll('.acc-net-panel:popover-open').forEach(p => p._accPosition());
}
if (window.HTMLElement?.prototype.showPopover) {
    window.addEventListener('resize',accPositionPicker);
    window.visualViewport?.addEventListener('resize',accPositionPicker);
    document.addEventListener('scroll',accPositionPicker,true);
}


function accPlatformOptions() {
    return Object.entries(PLATFORM_NAMES)
        .map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')
        + `<option value="other">${esc(t('accounts.other'))}</option>`;
}

function accPlatformLabel(item) {
    return item.platform === 'other' ? item.platform_name || t('accounts.other')
        : PLATFORM_NAMES[item.platform] || item.platform;
}

// A custom platform must not match other custom platforms during bulk assignment.
function accPlatformKey(a) {
    return a.platform === 'other' ? 'other:' + (a.platform_name || '').trim().toLowerCase() : a.platform;
}

function accFilterPlatform() {
    return ACC.platform.startsWith('other:')
        ? {platform:'other', platform_name:ACC.items.find(a => accPlatformKey(a) === ACC.platform)?.platform_name || ''}
        : {platform:ACC.platform};
}

function accFilterPlatforms() {
    const choices = new Map(ACC.items.map(a => [accPlatformKey(a), accPlatformLabel(a)]));
    if (ACC.loaded && !choices.has(ACC.platform)) ACC.platform = '';
    setHTML($('accPlatform'), `<option value="">${t('accounts.vse_platformy')}</option>` +
        [...choices].sort((a,b) => a[1].localeCompare(b[1], 'ru')).map(([k,v]) =>
            `<option value="${esc(k)}">${esc(v)}</option>`).join(''));
    $('accPlatform').value = ACC.platform;
    accPlatformPicker($('accPlatform'));
}

function accPhotoSrc(src) {
    return /^\/api\/accounts\/[a-f0-9]{10}\/avatar\?v=[a-f0-9]{16}$/.test(src)
        || /^data:image\/jpeg;base64,[a-zA-Z0-9+/]{1,32768}={0,2}$/.test(src) ? src : '';
}

function accPhoto(a) {
    const src = accPhotoSrc(a.avatar);
    return src ? `<img class="acc-social acc-photo" src="${src}" loading="lazy" alt="">` : accSocialIcon(a.platform);
}

function accPhotoPicker(a, prefix) {
    const src = accPhotoSrc(a.avatar), label = src ? t('accounts.photo_change') : t('accounts.photo_add');
    const fresh = prefix === 'accNew';
    return `<div class="acc-photo-picker" id="${prefix}Picker">
        <input type="file" id="${prefix}File" accept="image/jpeg,image/png,image/webp" hidden
           onchange="accReadPhoto(this,'${prefix}')">
        <button type="button" class="acc-photo-edit ghost" aria-label="${label}" title="${label}"
            onclick="$('${prefix}File').click()">
            ${fresh && !src ? '<span class="acc-photo-empty"><svg class="ic"><use href="#i-camera"/></svg></span>' : accPhoto(a)}
            ${fresh ? esc(label) : '<span class="acc-camera"><svg class="ic"><use href="#i-camera"/></svg></span>'}
        </button>
        ${src ? `<button type="button" class="acc-photo-delete ghost danger" aria-label="${t('accounts.photo_remove')}"
           title="${t('accounts.photo_remove')}" onclick="accSetPhoto('${prefix}', '')"><svg class="ic"><use href="#i-x"/></svg></button>` : ''}
    </div>`;
}

function accSetPhoto(prefix, avatar) {
    const fresh = prefix === 'accNew';
    if (fresh) {
        $('accNewAvatar').value = avatar;
        accRememberNew();
    } else {
        accDraftSet('avatar', avatar);
    }
    const a = fresh ? {avatar} : {...ACC.items.find(a => a.id === ACC.active), ...ACC.drafts.get(ACC.active)};
    $(prefix+'Picker').outerHTML = accPhotoPicker(a, prefix);
    $(prefix+'Picker').querySelector('.acc-photo-edit').focus({preventScroll:true});
}

async function accPhotoData(file) {
    if (!['image/jpeg','image/png','image/webp'].includes(file.type) || file.size > 10 * 1024 * 1024)
        throw Error();
    const image = await createImageBitmap(file);
    try {
        const canvas = document.createElement('canvas');
        canvas.width = canvas.height = 128;
        const ctx = canvas.getContext('2d', {alpha:false});
        const side = Math.min(image.width, image.height);
        ctx.imageSmoothingQuality = 'high';
        ctx.drawImage(image, (image.width-side)/2, (image.height-side)/2, side, side, 0, 0, 128, 128);
        for (const quality of [.88, .7, .5]) {
            const src = canvas.toDataURL('image/jpeg',quality);
            if (src.length <= 32768 + 'data:image/jpeg;base64,'.length && accPhotoSrc(src)) return src;
        }
        throw Error();
    } finally { image.close(); }
}

async function accReadPhoto(input, prefix) {
    const file = input.files[0];
    if (!file || input.disabled) return;
    const fresh = prefix === 'accNew', id = ACC.active;
    const refresh = fresh ? accNewFeedback : accEditorFeedback;
    const active = () => input === $(prefix+'File') && (fresh ? $('modal').classList.contains('on') : ACC.active === id);
    input.value = '';
    input.disabled = true;
    refresh();
    try {
        const avatar = await accPhotoData(file);
        if (!active() || (!fresh && (ACC.saving.has(id) || ACC.binding.has(id) || ACC.bulkBusy))) return;
        accSetPhoto(prefix, avatar);
        refresh();
    } catch {
        if (active()) toast(t('accounts.photo_error'), 'bad');
    } finally {
        if (active()) {
            input.disabled = false;
            refresh();
        }
    }
}

const ACC_STATUS = {
    new: t('accounts.st_new'),
    active: t('accounts.st_active'),
    login: t('accounts.st_login'),
    banned: t('accounts.st_banned'),
};

/* Фильтр статуса: «свободные» и «на телефоне» — про привязку, а «бан» и
   «нужен вход» — про сам аккаунт; это то, что ищут на сотнях строк. */
const ACC_FILTERS = [
    {key: '', label: t('accounts.f_vse'), test: () => true},
    {key: 'review', label: t('accounts.f_review'), test: accNeedsReview},
    {key: 'selected', label: t('accounts.selected_filter'), test: a => ACC.sel.has(a.id)},
    {key: 'free', label: t('accounts.f_svobodnye'), test: a => !a.serial},
    {key: 'bound', label: t('accounts.f_na_telefone'), test: a => !!a.serial},
    {key: 'active', label: t('accounts.st_active'), test: a => a.status === 'active'},
    {key: 'new', label: t('accounts.st_new'), test: a => a.status === 'new'},
    {key: 'banned', label: t('accounts.f_ban'), test: a => a.status === 'banned'},
    {key: 'login', label: t('accounts.f_nuzhen_vhod'), test: a => a.status === 'login'},
];

/* Разбор явно переданной строки прокси. Общий список её не содержит. */
function accProxySecret(p) {
    p = String(p || '');
    return p.includes('@') || p.split(':').length >= 4;
}

function accProxyHost(p) {
    p = String(p || '').replace(/^[a-z0-9+.-]+:\/\//i, '');
    if (p.includes('@')) return p.slice(p.lastIndexOf('@') + 1);
    const parts = p.split(':');
    return parts.length >= 4 ? parts.slice(0, 2).join(':') : p;
}

/* На узком экране список и данные аккаунта — два экрана по очереди. */
function accSyncPane() {
    const view = $('view-accounts');
    if (view && view.classList) view.classList.toggle('acc-detail-on', !!ACC.opened && !!ACC.active);
}

function accLoadFeedback(error = '') {
    const box = $('accLoadError');
    if (!box) return;
    box.hidden = !error;
    setHTML(box, error ? `<div><strong>Не удалось обновить аккаунты</strong><p>Показаны последние полученные данные. ${esc(error)}</p></div><button class="sm" onclick="loadAccounts()">${t('accounts.retry')}</button>` : '');
}

async function loadAccounts() {
    const seq = ++ACC.loadSeq, revision = ACC.revision;
    const skeleton = !ACC.loaded && $('accList')?.querySelector?.('.acc-skeleton');
    const loading = skeleton && typeof setTimeout === 'function' ? setTimeout(() => {
        if (seq === ACC.loadSeq) skeleton.classList.add('loading');
    }, 180) : null;
    let items;
    try {
        items = await api('/api/accounts');
    } catch (e) {
        if (seq !== ACC.loadSeq || revision !== ACC.revision) return;
        if (!ACC.loaded) {
            setHTML($('accList'), `<div class="acc-list-empty acc-list-error" role="alert"><h2>${t('accounts.error_title')}</h2><p>${esc(e.message)}</p><button class="sm primary" onclick="loadAccounts()">${t('accounts.retry')}</button></div>`);
            renderAccDetail();
        } else accLoadFeedback(e.message);
        return toast(e.message, 'bad');
    } finally {
        if (loading != null) clearTimeout(loading);
    }
    if (seq !== ACC.loadSeq || revision !== ACC.revision) return;
    ACC.items = items.map(accPublicItem);
    ACC.loaded = true;
    accLoadFeedback();
    /* Выбор переживает обновление списка; исчезнувшие ID требуют явного исключения. */
    const ids = new Set(ACC.items.map(a => a.id));
    // A selected record removed elsewhere stays explicit until the operator clears it.
    // Preparation will show its ID as unavailable, never silently shrink the scope.
    for (const id of ACC.drafts.keys()) if (!ids.has(id)) ACC.drafts.delete(id);
    renderAccounts();
}

function accDevice(serial) {
    return S.devices.find(x => x.serial === serial);
}

/* Имя телефона для человека. Серийник на экран не выводим: телефона нет
   в ферме — так и пишем, а серийник — только в подсказке. */
function accDeviceName(serial, devices) {
    if (!serial) return '';
    const d = devices ? devices.get(serial) : accDevice(serial);
    if (d) return d.name;
    if (!S.devicesLoaded) return 'Загружаем телефон…';
    if (S.devicesError) return 'Телефон не проверен';
    return t('accounts.telefon_ne_v_ferme');
}

/* Платформа и поиск — общая часть: по ней же считаются числа на чипах. */
function accDeviceIndex() {
    return new Map((S.devices || []).map(d => [d.serial,d]));
}

function accBaseRows(devices = accDeviceIndex()) {
    const terms = ACC.query.toLowerCase().split(/\s+/).filter(Boolean);
    return ACC.items.filter(a => {
        if (ACC.platform && accPlatformKey(a) !== ACC.platform) return false;
        if (!terms.length) return true;
        const d = devices.get(a.serial);
        const words = [a.login,a.phone,a.note,a.serial,accPlatformLabel(a),a.platform,
            accDeviceName(a.serial,devices),d?.group,...(d?.tags || [])].join(' ').toLowerCase();
        return terms.every(word => words.includes(word));
    });
}

function accNeedsReview(a) {
    return !a.serial || a.status !== 'active';
}

function accShownRows(base = accBaseRows()) {
    const f = ACC_FILTERS.find(x => x.key === ACC.status) || ACC_FILTERS[0];
    return base.filter(f.test);
}

function renderAccFilters(base, rows = accShownRows(base)) {
    const n = rows.filter(a => ACC.sel.has(a.id)).length;
    setHTML($('accFilters'), rows.length ? `<label class="acc-select-all">
        <input type="checkbox" id="accSelAll" onchange="accSelAll(this.checked)"
          aria-label="${t('accounts.vybrat_vse_pokazannye')}" ${rows.length && n === rows.length ? 'checked' : ''}>
        <span>${t('accounts.vybrat_vse_pokazannye')} (${rows.length})</span></label>
        <small id="accReviewCount" hidden></small>
        <span class="acc-result-help"><kbd>Enter</kbd>${t('accounts.open_first')}</span>` : '');
    setHTML($('accStatusFilter'), ACC_FILTERS.map(f => `<option value="${f.key}"${f.key === ACC.status ? ' selected' : ''}${f.key === 'selected' && !ACC.sel.size ? ' disabled' : ''}>${f.label} (${base.filter(f.test).length})</option>`).join(''));
    $('accStatusFilter').value = ACC.status;
    const review = $('accReviewCount');
    if (review) {
        const count = base.filter(accNeedsReview).length;
        review.hidden = !!ACC.status || !count;
        if (!review.hidden) setText(review,t('accounts.review_count',{n:count}));
    }
    $('accFilters').hidden = !rows.length;
    const all = $('accSelAll');
    if (all) {
        all.checked = rows.length > 0 && n === rows.length;
        all.indeterminate = n > 0 && n < rows.length;
    }
}

function renderAccounts() {
    const focusedId = document.activeElement?.closest?.('#accList [data-open], #accList [data-sel]')?.closest('.acc-item')?.dataset.id;
    const focusedCheckbox = document.activeElement?.hasAttribute?.('data-sel');
    $('view-accounts').classList.toggle('acc-empty', !!ACC.loaded && !ACC.items.length);
    accFilterPlatforms();
    disableWithReason($('btnAccAutobind'), !ACC.platform || ACC.bulkBusy, ACC.bulkBusy ? t('accounts.saving') : t('accounts.snachala_platforma'));
    if (ACC.status === 'selected' && !ACC.sel.size) ACC.status = '';
    const devices = accDeviceIndex();
    const base = accBaseRows(devices);
    const rows = accShownRows(base);
    $('accBindingAction').hidden = !ACC.platform || !ACC.items.length;
    $('btnAccExport').hidden = !rows.length;
    renderAccFilters(base, rows);
    setText($('accSummary'), t('accounts.pokazano', {n: rows.length, all: ACC.items.length}));

    const box = $('accList');
    if (!ACC.loaded) return;   // заготовки из разметки — до первого ответа
    if (!ACC.items.length) {
        ACC.rows.clear();
        setHTML(box, startPanel({
            image: 'assets/illustrations/farm-accounts.png',
            title: t('accounts.pusto_title'), text: t('accounts.pusto_text'),
            actions: [{label: t('accounts.empty_add'), icon:'plus', onClick: 'accAdd()'}, {label: t('accounts.import'), icon:'upload', onClick: 'accImport()'}],
        }));
        renderAccSelBar();
        ACC.active = '';
        ACC.opened = false;
        accSyncPane();
        renderAccDetail();
        return;
    }

    if (!rows.some(a => a.id === ACC.active)) {
        ACC.active = rows[0]?.id || '';
        ACC.opened = false;
    }
    accSyncPane();
    if (rows.length) accRenderRows(box,rows,devices);
    else {
        ACC.rows.clear();
        setHTML(box, `<div class="acc-list-empty acc-search-empty"><img src="/assets/illustrations/farm-search-empty.png" width="128" height="96" alt=""><h2>${t('accounts.nichego_title')}</h2><p>${t('accounts.nichego')}</p><button class="sm" onclick="accResetFilters()">${t('accounts.sbrosit_filtry')}</button></div>`);
    }
    renderAccSelBar(rows, devices);
    renderAccDetail();
    if (focusedId) {
        const row = ACC.rows.get(focusedId)?.node
            || box.querySelector('.acc-item:has([aria-current="true"])');
        row?.querySelector(focusedCheckbox ? '[data-sel]' : '[data-open]')?.focus({preventScroll: true});
    }
}

function accSocialIcon(platform) {
    const logo = typeof window.platformMark === 'function' && window.platformMark(platform);
    if (logo) return `<span class="acc-social acc-platform-mark" aria-hidden="true">${logo}</span>`;
    if (!['vk', 'inst', 'tiktok', 'tg'].includes(platform)) {
        const mark = platform === 'other' ? '+' : (platform === 'wb' ? 'WB' : (PLATFORM_NAMES[platform] || '?').slice(0,2).toUpperCase());
        return `<span class="acc-social acc-monogram" aria-hidden="true">${esc(mark)}</span>`;
    }
    const known = platform;
    return `<span class="acc-social acc-social--${known}" aria-hidden="true"><span></span></span>`;
}

/* Смена активной строки или выбор не пересоздают список, а новый ответ
   сервера меняет только затронутые строки. Индекс содержит публичные поля. */
function accRowFocus(row, active, reachable = active) {
    const tab = reachable ? 0 : -1;
    if (row.open.getAttribute('aria-current') !== String(active)) row.open.setAttribute('aria-current',String(active));
    if (row.open.tabIndex !== tab) row.open.tabIndex = tab;
    if (row.check.tabIndex !== tab) row.check.tabIndex = tab;
}

function accRenderRows(box, rows, devices) {
    let list = box.querySelector('.acc-items');
    if (!list) {
        box._html = null;
        list = document.createElement('ul');
        list.className = 'acc-items';
        box.replaceChildren(list);
        ACC.rows.clear();
    }
    const ids = new Set(rows.map(a => a.id));
    for (const [id,row] of ACC.rows) if (!ids.has(id)) {
        row.node.remove();
        ACC.rows.delete(id);
    }
    let next = list.firstElementChild;
    const template = document.createElement('template');
    rows.forEach((a,index) => {
        const phone = accDeviceName(a.serial,devices);
        const key = JSON.stringify([a.login,a.platform,a.platform_name,a.avatar,a.status,a.has_proxy,!!a.serial,phone]);
        let row = ACC.rows.get(a.id);
        if (!row || row.key !== key) {
            template.innerHTML = accRowHtml(a,index,phone);
            const node = template.content.firstElementChild;
            if (row) {
                if (next === row.node) next = next.nextElementSibling;
                row.node.remove();
            }
            row = {node,key,open:node.querySelector('[data-open]'),check:node.querySelector('[data-sel]'),mark:node.querySelector('[data-draft]')};
            ACC.rows.set(a.id,row);
        } else {
            const checked = ACC.sel.has(a.id);
            if (row.check.checked !== checked) row.check.checked = checked;
            row.node.classList.toggle('sel', checked);
            accRowFocus(row, a.id === ACC.active);
            setText(row.mark,accDraftLabel(a.id));
        }
        if (row.node !== next) list.insertBefore(row.node,next);
        next = row.node.nextElementSibling;
    });
}

// Похожие длинные имена часто отличаются только номером в конце.
function accRowLogin(login) {
    const chars = Array.from(login || '');
    const title = esc(login);
    if (chars.length <= 18) return `<strong title="${title}" data-tip-trunc="1">${title}</strong>`;
    return `<strong class="acc-long-name" title="${title}"><span>${esc(chars.slice(0,-6).join(''))}</span><span>${esc(chars.slice(-6).join(''))}</span></strong>`;
}

function accRowHtml(a, index, phone = accDeviceName(a.serial)) {
    const reachable = a.id === ACC.active || (!ACC.active && index === 0);
    return `<li data-id="${a.id}" class="acc-item${ACC.sel.has(a.id) ? ' sel' : ''}">
      <label class="acc-check"><input type="checkbox" data-sel="${a.id}" tabindex="${reachable ? 0 : -1}" aria-label="${t('accounts.vybrat')} ${esc(a.login)}"
        ${ACC.sel.has(a.id) ? 'checked' : ''}></label>
      <button class="acc-item-open" data-open="${a.id}" tabindex="${reachable ? 0 : -1}" aria-current="${a.id === ACC.active}" onclick="accOpen('${a.id}', true)">
        ${accPhoto(a)}
        <span class="acc-identity">${accRowLogin(a.login)}<span class="acc-row-meta"><span class="acc-platform-label" title="${esc(accPlatformLabel(a))}">${esc(accPlatformLabel(a))}</span>${a.has_proxy ? ` <i class="acc-dot" aria-hidden="true"></i><span class="acc-row-proxy">${t('accounts.proxy_saved')}</span>` : ''} <span class="acc-draft-mark" data-draft="${a.id}">${accDraftLabel(a.id)}</span></span>
</span>
        <span class="acc-row-facts"><span class="acc-status acc-status--${esc(a.status)}">${esc(ACC_STATUS[a.status] || a.status)}</span>
        ${a.serial ? `<span class="acc-row-phone" title="${esc(phone)}"><svg class="ic" aria-hidden="true"><use href="#i-phone"/></svg><span>${esc(phone)}</span></span>` : `<span class="acc-row-phone none">${t('accounts.f_svobodnye')}</span>`}</span>
      </button></li>`;
}

function accDraftLabel(id) {
    return ACC.errors.has(id) ? t('accounts.save_error') : ACC.drafts.has(id) ? t('accounts.unsaved_short') : '';
}

function accRefreshDraftMarks() {
    const mark = ACC.rows.get(ACC.active)?.mark;
    if (mark) setText(mark,accDraftLabel(ACC.active));
}

function accOpen(id, user) {
    const previous = ACC.rows.get(ACC.active);
    const first = $('accList')?.querySelector?.('.acc-item')?.dataset.id;
    if (previous) accRowFocus(previous,false);
    else if (ACC.rows.has(first)) accRowFocus(ACC.rows.get(first),false);
    ACC.active = id;
    if (user) ACC.opened = true;
    if (!id) ACC.opened = false;
    const row = ACC.rows.get(id || first);
    if (row) accRowFocus(row,!!id,true);
    accSyncPane();
    renderAccDetail();
    if (user && window.matchMedia && matchMedia('(max-width: 640px)').matches) {
        $('accDetail').querySelector('.acc-close')?.focus();
    }
}

function accCloseDetail() {
    const id = ACC.active;
    accOpen('');
    const button = ACC.rows.get(id)?.open;
    if (button) button.focus();
}

function accDraftSet(field, value) {
    const item = ACC.items.find(a => a.id === ACC.active);
    if (!item || ACC.saving.has(item.id) || ACC.binding.has(item.id) || ACC.bulkBusy) return;
    if (field === 'platform') {
        $('accEditCustom').hidden = value !== 'other';
    }
    if (field === 'proxy') ACC.proxyEditRevision++;
    const draft = {...ACC.drafts.get(item.id), [field]: value};
    if (['password', 'proxy'].includes(field) && !value) delete draft[field];
    if (!['password', 'proxy'].includes(field) && value === (item[field] || '')) delete draft[field];
    if (field === 'platform' && value !== 'other') delete draft.platform_name;
    if (Object.keys(draft).length) ACC.drafts.set(item.id, draft);
    else ACC.drafts.delete(item.id);
    ACC.errors.delete(item.id);
    accEditorFeedback();
    if (field === 'proxy') accProxyFeedback();
    if (field === 'status') accUpdateLink(item);
    accRefreshDraftMarks();
}

function accEditorFeedback() {
    const dirty = ACC.drafts.has(ACC.active), busy = ACC.saving.has(ACC.active) || ACC.binding.has(ACC.active) || ACC.bulkBusy;
    if (!ACC.sel.has(ACC.prepareBlockedId) || !ACC.drafts.has(ACC.prepareBlockedId)) ACC.prepareBlockedId = '';
    $('btnAccAdd').className = dirty ? 'sm' : 'sm primary';
    const prepareHint = ACC.prepareBlockedId === ACC.active && dirty && !ACC.errors.has(ACC.active);
    const error = ACC.errors.get(ACC.active) || (prepareHint
        ? 'Сохраните или отмените изменения этого аккаунта, затем снова нажмите «Подготовить сценарий».' : '');
    setText($('accSaveState'), busy ? t('accounts.saving') : dirty ? t('accounts.unsaved') : '');
    $('accSaveState').className = prepareHint && !busy ? 'acc-status-sr' : '';
    setText($('accEditError'), error);
    $('accEditError').hidden = !error;
    if ($('accEditFile')?.disabled && !busy) setText($('accSaveState'), t('accounts.photo_processing'));
    $('accSave').disabled = busy || !dirty || !!$('accEditFile')?.disabled;
    $('accSave').title = busy ? t('accounts.saving') : !dirty ? t('accounts.no_changes') : '';
    $('accReset').hidden = !dirty;
    $('accReset').disabled = busy;
    if ($('accDelete')) { $('accDelete').disabled = busy; $('accDelete').hidden = dirty; }
    $('accEditFields').disabled = busy;
    $('accDetail').setAttribute('aria-busy', String(busy));
}

// Device telemetry and the user-supplied account status are independent.
function accPhoneInfo(item, device) {
    if (!item.serial) return {state:'unbound', label:t('accounts.f_svobodnye'), hint:t('accounts.link_guide')};
    if (S.devicesError || !device) return {state:'unknown', label:'', hint:!S.devicesError && !S.devicesLoaded
        ? t('accounts.inventory_pending') : t('accounts.phone_missing')};
    if (!device.online) return {state:'offline', label:t('accounts.phone_offline'), hint:t('accounts.phone_reconnect')};
    const reason = accPhoneBlock(device);
    if (reason && reason !== t('zone.busy')) return {state:'unknown', label:reason, hint:t('accounts.pick_alternative')};
    const busy = reason === t('zone.busy');
    const state = busy ? 'busy' : 'online';
    const label = busy ? t('accounts.phone_busy') : t('accounts.phone_online');
    const battery = Number.isFinite(device.battery) && device.battery >= 0 && device.battery <= 100
        ? Math.round(device.battery) : null;
    const hint = busy ? t('accounts.phone_wait') : item.status === 'login' ? t('accounts.login_help')
        : item.status === 'banned' ? t('accounts.banned_help')
        : item.status === 'new' ? t('accounts.first_login') : t('desk.account_session');
    return {state,label,battery,hint};
}

function accUpdateLink(item) {
    const panel = $('accLink');
    if (!panel?.dataset) return;
    const info = accPhoneInfo({...item, status:ACC.drafts.get(item.id)?.status ?? item.status},accDevice(item.serial));
    panel.dataset.link = info.state;
    const meter = $('accPhoneCharge');
    if (meter) {
        meter.hidden = info.battery == null;
        if (!meter.hidden) {
            meter.value = info.battery;
            setText($('accChargeText'), info.battery + '%');
        } else setText($('accChargeText'), '');
    }
    setText($('accOnline'), info.label);
    setText($('accNext'), info.hint);
}

function renderAccDetail(force = false) {
    const box = $('accDetail');
    const item = ACC.items.find(a => a.id === ACC.active);
    if (!item) {
        $('btnAccAdd').className = 'sm primary';
        box.dataset.account = '';
        box.removeAttribute('aria-busy');
        box.innerHTML = `<div class="acc-detail-empty"><div class="acc-empty-platforms" aria-hidden="true">${['vk', 'inst', 'tiktok', 'tg'].map(accSocialIcon).join('')}</div>
          <h2>${t('accounts.empty_detail_title')}</h2><p>${t('accounts.empty_detail_text')}</p>
          <span class="acc-empty-key"><kbd>↑</kbd><kbd>↓</kbd><span>${t('accounts.list_hint')}</span></span></div>`;
        return;
    }
    const signature = JSON.stringify(accPublicItem(item));
    if (!force && box.dataset.account === item.id && box.dataset.signature === signature) {
        setText($('accBoundName'), accDeviceName(item.serial) || t('accounts.ne_privyazan'));
        $('accOpenPhone').hidden = !item.serial || !accDevice(item.serial);
        accUpdateLink(item);
        accEditorFeedback();
        return;
    }
    const focused = box.dataset.account === item.id
        ? document.activeElement?.closest('#accDetail [data-edit], #accDetail button, #accDetail summary') : null;
    const focusName = focused?.dataset.edit;
    const focusId = focused?.id;
    const focusAction = focused?.getAttribute?.('onclick');
    const focusSummary = focused?.tagName === 'SUMMARY';
    const caret = focused && typeof focused.selectionStart === 'number' ? focused.selectionStart : null;
    if (box.dataset.account !== item.id) box.scrollTop = 0;
    box.dataset.account = item.id;
    box.dataset.signature = signature;
    const a = {...accPublicItem(item), ...ACC.drafts.get(item.id)};
    const extraOpen = ACC.expanded.has(item.id) || ['platform', 'platform_name', 'phone', 'proxy', 'note'].some(key => key in (ACC.drafts.get(item.id) || {}));
    const input = (key, type = 'text') => `<input id="accEdit-${key}" name="${key}" data-edit="${key}" type="${type}"
        value="${esc(a[key] || '')}" autocomplete="${type === 'password' ? 'new-password' : 'off'}" spellcheck="false"
        ${key === 'login' ? 'required aria-describedby="accEditError"' : key === 'password' ? 'aria-describedby="accPasswordHint"' : key === 'proxy' ? 'aria-describedby="accProxyHint"' : ''}>`;
    box.innerHTML = `<form class="acc-editor" onsubmit="event.preventDefault();accSaveDetail()" novalidate>
      <fieldset id="accEditFields">
        <header class="acc-detail-head">${accPhotoPicker(a, 'accEdit')}<div class="acc-detail-identity"><h2>${esc(item.login)}</h2><span>${esc(accPlatformLabel(item))}</span></div>
        <label class="acc-state-field">${t('accounts.status')}<select name="status" data-edit="status">${Object.entries(ACC_STATUS).map(([k,v]) => `<option value="${k}"${k === a.status ? ' selected' : ''}>${v}</option>`).join('')}</select></label>
          <button type="button" class="ghost acc-close" onclick="accCloseDetail()" aria-label="${t('accounts.close_detail')}"><svg class="ic acc-dismiss" aria-hidden="true"><use href="#i-x"/></svg><svg class="ic acc-back" aria-hidden="true"><use href="#i-back"/></svg><span class="acc-close-label">${t('accounts.back')}</span></button></header>
        <section class="acc-binding" id="accLink">
          <div class="acc-link-state">
            <span class="acc-phone-frame" aria-hidden="true"><span>${accSocialIcon(item.platform)}</span></span>
            <div class="acc-link-meta"><h3>${t('accounts.binding_section')}</h3>
            <span id="accOnline"></span>
            <meter min="0" max="100" low="20" high="100" optimum="100" id="accPhoneCharge" aria-label="${t('accounts.battery')}" hidden></meter>
            <span id="accChargeText"></span></div>
          </div>
          <div class="acc-phone-controls">
          <button type="button" class="acc-binding-button" onclick="accPickPhone('${item.id}')">
          <span id="accBoundName">${esc(accDeviceName(item.serial) || t('accounts.ne_privyazan'))}</span><span class="acc-binding-change">${item.serial ? t('accounts.change') : t('accounts.vybrat')}<svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></span></button>
          <button id="accOpenPhone" type="button" class="sm acc-open-phone" ${item.serial && accDevice(item.serial) ? '' : 'hidden'} onclick="openDevice('${esc(item.serial || '')}')"><svg class="ic" aria-hidden="true"><use href="#i-expand"/></svg>${t('accounts.open_phone')}</button>
          </div><p class="acc-session-hint" id="accNext"></p>
        </section>
        <section class="acc-data"><div class="acc-section-heading"><h3 class="acc-section-title"><svg class="ic" aria-hidden="true"><use href="#i-shield"/></svg>${t('accounts.data_section')}</h3></div>
        <div class="acc-form-grid">
          <label>${t('accounts.login')}${input('login')}</label>
          <div class="acc-password-field"><label for="accEdit-password">${t('accounts.parol')}</label><div class="acc-password-input">
            ${input('password', 'password')}<button type="button" class="ghost" aria-label="${t('accounts.pokazat_parol')}" onclick="accShowPw('${item.id}', this)"><svg class="ic" aria-hidden="true"><use href="#i-eye-off"/></svg></button></div>
            <small id="accPasswordHint">${item.has_password ? t('accounts.password_keep') : t('accounts.ne_zadan')}</small></div>
        </div>
        <details class="acc-extra" ${extraOpen ? 'open' : ''} ontoggle="if(this.isConnected) accExtraToggle('${item.id}', this.open)">
          <summary><span>${t('accounts.extra')}</span><small>${t('desk.account_fields')}</small></summary>
          <div class="acc-form-grid">
          <label>${t('accounts.platforma')}<select id="accEditPlatform" name="platform" data-edit="platform">${accPlatformOptions().replace(`value="${a.platform}"`, `value="${a.platform}" selected`)}</select></label>
          <label id="accEditCustom" ${a.platform === 'other' ? '' : 'hidden'}>${t('accounts.custom_name')}
            <input id="accEdit-platform_name" data-edit="platform_name" maxlength="64" value="${esc(a.platform_name || '')}"></label>
          <label>${t('accounts.phone_number')}${input('phone')}</label>
          <div class="acc-password-field acc-full"><label for="accEdit-proxy">Прокси (необязательно)</label><div class="acc-password-input">
            ${input('proxy', 'password')}<button type="button" class="ghost" aria-pressed="false" aria-label="${t('accounts.show_proxy')}" onclick="accShowProxy(this)"><svg class="ic" aria-hidden="true"><use href="#i-eye-off"/></svg></button></div>
            <small id="accProxyHint"></small><details class="acc-proxy-help"><summary>Что такое прокси?</summary><p>Промежуточный сервер для подключения к интернету. Если вам не выдали его адрес, оставьте поле пустым.</p><p id="accProxyUsageHint">${t('accounts.proxy_usage_hint')}</p></details><button type="button" class="sm ghost" id="btnAccClearProxy" onclick="accClearProxy()">Удалить прокси</button></div>
          <label class="acc-full">${t('accounts.zametka')}<textarea name="note" data-edit="note" rows="2">${esc(a.note || '')}</textarea></label>
          </div>
          <button id="accDelete" type="button" class="sm danger" onclick="accDelete('${item.id}', this)"><svg class="ic" aria-hidden="true"><use href="#i-trash"/></svg>${t('accounts.udalit_akkaunt')}</button>
        </details>
        </section>
      </fieldset>
      <footer class="acc-editor-footer"><p id="accEditError" class="acc-edit-error" role="alert" hidden></p>
        <div class="acc-save-actions"><span id="accSaveState" role="status"></span>
        <button id="accReset" type="button" onclick="accResetDetail(this)">${t('accounts.discard')}</button>
        <button class="primary" id="accSave" type="submit" aria-describedby="accSaveState">${t('accounts.save')}</button></div>
      </footer>
    </form>`;
    accUpdateLink(item);
    accPlatformPicker($('accEditPlatform'));
    $('accEdit-password').placeholder = item.has_password ? '••••••••' : '';
    $('accEdit-proxy').placeholder = item.has_proxy ? 'Сохранённый прокси скрыт' : '';
    accProxyFeedback();
    accEditorFeedback();
    // Capture at render time, not when the request starts: a late response must
    // not pull focus back from search, another account or an open dialog.
    if (focused && document.activeElement === document.body) {
        const target = focusName ? box.querySelector(`[data-edit="${focusName}"]`)
            : focusId ? $(focusId)
            : focusSummary ? box.querySelector('.acc-extra > summary')
            : focusAction ? [...box.querySelectorAll('button')].find(btn => btn.getAttribute('onclick') === focusAction) : null;
        if (target && !target.disabled) {
            target.focus({preventScroll: true});
            if (caret !== null && target.type !== 'password') target.setSelectionRange(caret, caret);
        }
    }
}

function accExtraToggle(id, open) {
    if (open) ACC.expanded.add(id); else ACC.expanded.delete(id);
}

function accResetDetail(btn) {
    if (btn && !armConfirm(btn, t('accounts.discard_confirm'))) return;
    ACC.drafts.delete(ACC.active);
    ACC.errors.delete(ACC.active);
    accRefreshDraftMarks();
    renderAccDetail(true);
    $('accEdit-login').focus();
    toast(t('accounts.discarded'));
}

function accProxyFeedback() {
    const item = ACC.items.find(a => a.id === ACC.active), draft = ACC.drafts.get(ACC.active);
    const clearing = draft?.proxy === '';
    $('accEdit-proxy').placeholder = !clearing && item?.has_proxy ? 'Сохранённый прокси скрыт' : '';
    setText($('accProxyHint'), clearing ? 'Сохранённый прокси будет удалён. Настройка телефона не изменится.'
        : item?.has_proxy ? 'Адрес сохранён. Пустое поле оставит его без изменений.'
        : 'Нет отдельного адреса для подключения? Оставьте пустым.');
    $('btnAccClearProxy').hidden = clearing || !(item?.has_proxy || draft?.proxy);
}

function accClearProxy() {
    const id = ACC.active, item = ACC.items.find(a => a.id === id);
    if (!item || ACC.saving.has(id) || ACC.binding.has(id) || ACC.bulkBusy) return;
    const draft = {...ACC.drafts.get(id)};
    if (item.has_proxy) draft.proxy = ''; else delete draft.proxy;
    if (Object.keys(draft).length) ACC.drafts.set(id, draft); else ACC.drafts.delete(id);
    ACC.errors.delete(id);
    renderAccDetail(true);
    accRefreshDraftMarks();
    $('accEdit-proxy').focus();
}

/* Сохранённый прокси запрашивается только по явному показу одного аккаунта. */
async function accShowProxy(btn) {
    const id = ACC.active;
    const input = $('accEdit-proxy');
    if (input.type === 'text') {
        input.type = 'password';
        if (ACC.drafts.get(id)?.proxy === undefined) input.value = '';
        btn.setAttribute('aria-pressed', 'false');
        btn.setAttribute('aria-label', t('accounts.show_proxy'));
        return;
    }
    const show = value => {
        input.type = 'text'; input.value = value;
        btn.setAttribute('aria-pressed', 'true');
        btn.setAttribute('aria-label', t('accounts.hide_proxy'));
    };
    if (ACC.drafts.get(id)?.proxy !== undefined || input.value) return show(input.value);
    if (!ACC.items.find(a => a.id === id)?.has_proxy) return show('');
    const before = input.value, revision = ACC.proxyEditRevision;
    const current = () => btn.isConnected && ACC.active === id && $('accEdit-proxy') === input
        && ACC.drafts.get(id)?.proxy === undefined && input.value === before && ACC.proxyEditRevision === revision;
    btn.disabled = true;
    try {
        const {proxy} = await api(`/api/accounts/${id}/proxy`);
        if (!current()) return;
        show(proxy);
    } catch (e) {
        if (!current()) return;
        ACC.errors.set(id, e.message);
        if (ACC.active === id) accEditorFeedback();
        toast(e.message, 'bad');
    } finally { btn.disabled = false; }
}

async function accSaveDetail() {
    const id = ACC.active, draft = ACC.drafts.get(id);
    if (!draft || ACC.saving.has(id) || ACC.binding.has(id) || ACC.bulkBusy) return;
    const item = ACC.items.find(a => a.id === id);
    if (!(draft.login ?? item.login).trim()) {
        ACC.errors.set(id, t('accounts.vpishite_login'));
        accEditorFeedback();
        $('accEdit-login').setAttribute('aria-invalid', 'true');
        $('accEdit-login').focus();
        return;
    }
    if ($('accEditFile')?.disabled) return;
    if ((draft.platform ?? item.platform) === 'other' && !(draft.platform_name ?? item.platform_name ?? '').trim()) {
        ACC.errors.set(id,t('accounts.custom_missing'));
        accEditorFeedback();
        $('accEdit-platform_name').setAttribute('aria-invalid','true');
        $('accEdit-platform_name').focus();
        return;
    }
    const actionFocus = document.activeElement === $('accSave') ? document.activeElement : null;
    ACC.saving.add(id);
    ACC.revision++;
    accEditorFeedback();
    try {
        const saved = await api(`/api/accounts/${id}`, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(draft)});
        const current = ACC.items.find(a => a.id === id);
        if (current) Object.assign(current, accPublicItem(saved));
        ACC.drafts.delete(id);
        ACC.errors.delete(id);
        toast(t('accounts.sohraneno'), 'ok');
    } catch (e) {
        ACC.errors.set(id, e.message);
    } finally {
        // Disabling Save and replacing the editor can leave keyboard focus on
        // body. Restore only if the user has not moved to another control/view.
        const restoreAction = actionFocus && ACC.active === id && S.view === 'accounts'
            && (document.activeElement === actionFocus || document.activeElement?.tagName === 'BODY')
            && !document.querySelector?.('.modal.on, dialog[open]');
        ACC.saving.delete(id);
        ACC.revision++;
        renderAccounts();
        if (ACC.active === id) renderAccDetail(true);
        if (restoreAction && ACC.active === id) {
            (ACC.errors.has(id) ? $('accSave') : $('accEdit-login'))?.focus({preventScroll: true});
        }
    }
}

document.addEventListener('input', ev => {
    const field = ev.target.closest('#accDetail [data-edit]');
    if (field) {
        field.removeAttribute('aria-invalid');
        accDraftSet(field.dataset.edit, field.value);
        if (field.dataset.edit === 'platform' && field.value === 'other')
            accDraftSet('platform_name', $('accEdit-platform_name').value);
    }
});

document.addEventListener('keydown', ev => {
    if (ev.key === 'Escape' && S.view === 'accounts') {
        for (const id of ['accGroups', 'accRecipients']) {
            const disclosure = $(id);
            if (!disclosure?.open) continue;
            disclosure.open = false;
            disclosure.querySelector('summary')?.focus();
            ev.preventDefault();
            return;
        }
    }
    if (ev.key === 'Escape' && $('accMore')?.open) {
        accMoreClose(true);
        ev.preventDefault();
        return;
    }
    if (ev.key === 'Escape' && !$('accAddMenu').hidden) {
        accAddMenuToggle(false);
        $('btnAccAdd').focus();
        ev.preventDefault();
        return;
    }
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 's' && S.view === 'accounts') {
        if (document.querySelector('.modal.on, dialog[open]')) return;
        ev.preventDefault();
        accSaveDetail();
    }
    if (S.view !== 'accounts' || ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey) return;
    if (ev.target === $('accSearch') && ev.key === 'Enter' && !ev.isComposing && !ev.repeat) {
        if (document.querySelector('.modal.on, dialog[open]')) return;
        const first = $('accList').querySelector('[data-open]');
        if (!first) return;
        ev.preventDefault();
        first.focus({preventScroll:true});
        first.scrollIntoView({block:'nearest'});
        accOpen(first.dataset.open, true);
        return;
    }
    const row = ev.target.closest('#accList .acc-item');
    const btn = row?.querySelector('[data-open]');
    if (btn && ev.target === btn && ev.key === ' ') {
        ev.preventDefault();
        const box = btn.closest('.acc-item').querySelector('input');
        box.checked = !box.checked;
        accToggleSel(box);
        return;
    }
    if (!['ArrowDown', 'ArrowUp', 'PageUp', 'PageDown', 'Home', 'End'].includes(ev.key)) return;
    const fromSearch = ev.target === $('accSearch') && ['ArrowDown', 'ArrowUp'].includes(ev.key);
    const fromPage = ev.target === document.body || ev.target === $('view-accounts') || ev.target === $('accList')
        || ev.target.closest('[data-view="accounts"]');
    if (!btn && !fromSearch && !fromPage) return;
    if (document.querySelector('.modal.on, dialog[open]')) return;
    ev.preventDefault();
    const buttons = [...document.querySelectorAll('#accList [data-open]')];
    if (!buttons.length) return;
    const current = btn ? buttons.indexOf(btn) : buttons.findIndex(el => el.dataset.open === ACC.active);
    const delta = ev.key.startsWith('Page') ? Math.max(1,Math.floor($('accList').clientHeight / Math.max(1,buttons[0].offsetHeight))) : 1;
    const index = ev.key === 'Home' || (fromSearch && ev.key === 'ArrowDown') ? 0
        : ev.key === 'End' || (fromSearch && ev.key === 'ArrowUp') ? buttons.length - 1
        : Math.max(0, Math.min(buttons.length - 1, current + (ev.key.endsWith('Down') ? delta : -delta)));
    buttons[index].focus({preventScroll:true});
    buttons[index].scrollIntoView({block: 'nearest'});
    accOpen(buttons[index].dataset.open);
});

function accAddMenuToggle(open = $('accAddMenu').hidden) {
    $('accAddMenu').hidden = !open;
    $('btnAccAdd').setAttribute('aria-expanded', String(open));
    if (open) $('accAddMenu').querySelector('button').focus();
}

document.addEventListener('click', ev => {
    if (!ev.target.closest('.acc-add-control')) accAddMenuToggle(false);
    if (!ev.target.closest('#accMore')) accMoreClose();
    for (const id of ['accGroups', 'accRecipients']) {
        const disclosure = $(id);
        if (disclosure?.open && !ev.target.closest('#' + id)) disclosure.open = false;
    }
});

function accMoreClose(restoreFocus = false) {
    const menu = $('accMore');
    if (!menu?.open) return;
    menu.open = false;
    if (restoreFocus) $('btnAccMore')?.focus();
}

document.addEventListener('focusout', ev => {
    if (ev.target.closest('#accMore') && ev.relatedTarget && !ev.relatedTarget.closest('#accMore'))
        accMoreClose();
});

/* Drafts stay in memory only, including passwords; never localStorage. */
if (window.addEventListener) window.addEventListener('beforeunload', ev => {
    if (!ACC.drafts.size && !ACC.newDraft && !ACC.importDraft?.text) return;
    ev.preventDefault();
    ev.returnValue = '';
});

/* ------------------------------------------------------------ фильтры */

function accSetStatus(key) {
    ACC.status = key;
    renderAccounts();
    $('accList').scrollTop = 0;
}

function accResetFilters() {
    ACC.status = '';
    ACC.query = '';
    ACC.platform = '';
    $('accSearch').value = '';
    renderAccounts();
    $('accList').scrollTop = 0;
    $('accSearch').focus();
}

function accFilter() {
    // When the list is a separate mobile pane, typing must reveal the results.
    if (ACC.opened && document.activeElement === $('accSearch')) ACC.opened = false;
    ACC.platform = $('accPlatform').value;
    ACC.query = $('accSearch').value.trim().toLowerCase();
    renderAccounts();
    $('accList').scrollTop = 0;
}

/* ------------------------------------------------------------ выбор */

function accSelAll(on) {
    accShownRows().forEach(a => (on ? ACC.sel.add(a.id) : ACC.sel.delete(a.id)));
    renderAccounts();
}

function accSelClear() {
    const restoreFocus = !!document.activeElement?.closest?.('#accSelBar');
    ACC.sel.clear();
    ACC.bulkResult = null;
    renderAccounts();
    if (restoreFocus) ($('accSelAll') || $('accSearch'))?.focus();
}

/* Панель выбора — только когда что-то выбрано: на пустом выборе ей нечего
   предложить. Считает и выбранные вне фильтра — удалятся и они, поэтому
   об этом говорим прямо. */
function accSelectionGroups() {
    const groups = new Map();
    for (const item of ACC.items) {
        if (!ACC.sel.has(item.id) || !item.platform) continue;
        const key = accPlatformKey(item);
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(item);
    }
    return groups;
}

function accPrepareScenario(platform = '') {
    if (!ACC.sel.size) return;
    if (ACC.bulkBusy || ACC.saving.size || ACC.binding.size)
        return toast('Дождитесь сохранения аккаунтов и привязок.', 'bad');
    const groups = accSelectionGroups();
    if (groups.size > 1 && !platform) return toast('Подготовьте каждую платформу отдельно.', 'bad');
    const ids = platform ? (groups.get(platform) || []).map(item => item.id) : [...ACC.sel];
    if (!ids.length) return;
    const dirtyId = ids.find(id => ACC.drafts.has(id));
    if (dirtyId) {
        if (!ACC.items.some(a => a.id === dirtyId))
            return toast('Аккаунт с несохранёнными изменениями недоступен. Обновите список аккаунтов.', 'bad');
        ACC.prepareBlockedId = dirtyId;
        // Reveal only the blocking draft; never shrink or auto-submit the selected scope.
        if (!accShownRows().some(a => a.id === dirtyId)) {
            ACC.platform = ''; ACC.query = ''; ACC.status = '';
            $('accSearch').value = '';
            renderAccounts();
        }
        accOpen(dirtyId, true);
        const draft = ACC.drafts.get(dirtyId);
        const field = [...document.querySelectorAll('#accDetail [data-edit]')]
            .find(el => Object.hasOwn(draft, el.dataset.edit));
        (field || $('accSave'))?.focus();
        return;
    }
    ACC.prepareBlockedId = '';
    const accountTargets = ids.map(id => {
        const item = ACC.items.find(a => a.id === id);
        return item ? {account_id: item.id, serial: item.serial || '', platform: item.platform || ''}
            : {account_id: id, serial: '', platform: '', missing: true};
    });
    openRunDialog({accountTargets});
}

function renderAccSelBar(rows, devices) {
    const bar = $('accSelBar');
    const n = ACC.sel.size;
    const focused = document.activeElement?.closest?.('#accSelBar button, #accSelBar summary')?.id;
    const moreOpen = !!$('accMore')?.open;
    bar.hidden = !n && !ACC.bulkResult;
    if (bar.hidden) return setHTML(bar, '');
    const shown = new Set((rows || accShownRows()).map(a => a.id));
    devices ||= accDeviceIndex();
    const hidden = [...ACC.sel].filter(id => !shown.has(id)).length;
    const selected = ACC.items.filter(item => ACC.sel.has(item.id));
    const bound = selected.filter(item => item.serial).length;
    const groups = accSelectionGroups();
    const platforms = [...groups.keys()];
    const busy = ACC.bulkBusy || ACC.saving.size > 0 || ACC.binding.size > 0;
    const available = platform => !Array.isArray(S.scenarios) || S.scenarios.some(sc =>
        sc.needs_accounts?.length === 1 && sc.needs_accounts[0] === platform);
    const platformLabel = key => accPlatformLabel(groups.get(key)[0]);
    const unsupported = platforms.length > 0 && !platforms.some(available);
    setHTML(bar, `${n ? `<div class="acc-selection-count"><span class="selbar-n">${t('accounts.vybrano', {n})}</span>
      <span>${bound === n ? "Все на телефонах" : `Без телефона · ${n - bound}`}</span>
      ${selected.length ? `<details class="acc-recipients" id="accRecipients"><summary>Кто выбран</summary>
        <ul>${selected.map(item => `<li>${esc(item.login || item.id)} · ${esc(accPlatformLabel(item))} · ${esc(item.serial ? accDeviceName(item.serial,devices) || item.serial : 'Без телефона')}</li>`).join('')}</ul></details>` : ''}
      ${hidden ? `<span class="dim">${t('accounts.iz_nih_skryto', {n: hidden})}</span>` : ''}</div>
      <button class="sm ghost acc-selection-clear" id="btnAccClear" onclick="accSelClear()">${t('accounts.snyat_vybor')}</button>
      <div class="acc-selection-actions">
        ${unsupported ? `<span role="status">${t('accounts.none_compatible')}</span>`
          : groups.size > 1 ? `<details class="acc-groups" id="accGroups">
          <summary>${t('accounts.by_platform')}</summary>
          <div class="acc-group-list"><span role="status">Разные платформы. Подготовьте каждую отдельно.</span>
          ${platforms.map(platform => available(platform)
            ? `<button class="sm" data-platform="${esc(platform)}" onclick="accPrepareScenario(this.dataset.platform)" ${busy ? 'disabled' : ''}>Подготовить ${esc(platformLabel(platform))} · ${groups.get(platform).length}</button>`
            : `<span class="acc-no-scenario">${esc(platformLabel(platform))} · ${groups.get(platform).length} — нет сценария</span>`).join('')}</div></details>`
          : `<button class="sm primary" id="btnAccPrepare" onclick="accPrepareScenario()">Подготовить сценарий</button>`}
        <details class="acc-more" id="accMore"${moreOpen ? ' open' : ''}>
          <summary id="btnAccMore" aria-controls="accMoreActions">Действия</summary>
          <div class="acc-more-actions" id="accMoreActions" role="group" aria-label="Другие действия с выбранными аккаунтами">
            <button class="sm ghost" id="btnAccUnbindSel" onclick="accUnbindSel(this)">
              <svg class="ic" aria-hidden="true"><use href="#i-phone"/></svg>${t('accounts.otvyazat_ot_telefonov')}</button>
            <button class="sm ghost danger" id="btnAccDelSel" onclick="accDeleteSel(this)">
              <svg class="ic" aria-hidden="true"><use href="#i-trash"/></svg><span>${t('accounts.udalit_vybrannye', {n})}</span></button>
          </div>
        </details>
      </div>` : ''}
      ${ACC.bulkResult ? `<p id="accBulkResult" tabindex="-1" class="acc-bulk-result${ACC.bulkResult.error ? ' acc-bulk-error' : ''}" role="${ACC.bulkResult.error ? 'alert' : 'status'}">${esc(ACC.bulkResult.message)}${ACC.bulkResult.error ? ' ' + t('accounts.bulk_retry') : ''}</p>` : ''}`);
    disableWithReason($('btnAccUnbindSel'), !bound || busy, busy ? t('accounts.saving') : t('accounts.nikto_ne_privyazan'));
    disableWithReason($('btnAccDelSel'), busy, t('accounts.saving'));
    if ($('btnAccPrepare')) disableWithReason($('btnAccPrepare'), busy || unsupported, busy ? t('accounts.saving') : 'Нет совместимого сценария');
    if (focused) {
        const target = $(focused);
        (target && !target.disabled ? target : $('btnAccMore') || $('accBulkResult'))?.focus({preventScroll: true});
    }
}

async function accDeleteSel(btn) {
    if (ACC.bulkBusy || ACC.saving.size || ACC.binding.size) return;
    const ids = [...ACC.sel];
    if (!armConfirm(btn, t('accounts.udalit_tochno', {n: ids.length}))) return;
    btn.disabled = true;
    ACC.bulkBusy = true;
    ACC.bulkResult = null;
    ACC.revision++;
    if (ACC.active) accEditorFeedback();
    try {
        const res = await post('/api/accounts/delete', {ids});
        ACC.revision++;
        const deleted = new Set(ids);
        ACC.items = ACC.items.filter(a => !deleted.has(a.id));
        for (const id of ids) {
            ACC.drafts.delete(id);
            ACC.errors.delete(id);
        }
        ACC.sel.clear();
        ACC.bulkResult = {message: t('accounts.udaleno_n', {n: res.deleted})};
        toast(t('accounts.udaleno_n', {n: res.deleted}), 'ok');
        await loadAccounts();
    } catch (e) {
        btn.disabled = false;
        ACC.bulkResult = {error: true, message: t('accounts.udalit_vybrannye', {n: ids.length}) + ': ' + e.message};
        toast(e.message, 'bad');
    } finally {
        ACC.bulkBusy = false;
        renderAccounts();
        if (ACC.active) accEditorFeedback();
    }
}

async function accUnbindSel(btn) {
    if (ACC.bulkBusy || ACC.saving.size || ACC.binding.size) return;
    const ids = [...ACC.sel];
    btn.disabled = true;
    ACC.bulkBusy = true;
    ACC.bulkResult = null;
    ACC.revision++;
    if (ACC.active) accEditorFeedback();
    try {
        const res = await post('/api/accounts/unbind', {ids});
        ACC.revision++;
        const unbound = new Set(ids);
        ACC.items.forEach(a => {if (unbound.has(a.id)) a.serial = '';});
        ACC.bulkResult = {message: t('accounts.otvyazano_n', {n: res.unbound})};
        toast(t('accounts.otvyazano_n', {n: res.unbound}), 'ok');
        await loadAccounts();
    } catch (e) {
        btn.disabled = false;
        ACC.bulkResult = {error: true, message: t('accounts.otvyazat_ot_telefonov') + ': ' + e.message};
        toast(e.message, 'bad');
    } finally {
        ACC.bulkBusy = false;
        renderAccounts();
        if (ACC.active) accEditorFeedback();
    }
}

/* CSV сохраняет прокси по явному экспорту показанных строк. Секреты
   не попадают в общий список или редактор; пароли аккаунтов не экспортируются. */
async function accCsv() {
    if (ACC.exporting) return;
    const rows = accShownRows();
    if (!rows.length) return;
    const button = $('btnAccExport');
    ACC.exporting = true;
    if (button) button.disabled = true;
    try {
        const {proxies} = await post('/api/accounts/export', {ids: rows.map(a => a.id)});
        if (!proxies || rows.some(a => !Object.prototype.hasOwnProperty.call(proxies, a.id) || typeof proxies[a.id] !== 'string')) {
            throw new Error('Экспорт не выполнен: получены не все прокси. Обновите список и повторите.');
        }
        /* Ячейка с = + - @ в начале Excel считает формулой — гасим апострофом. */
        const cell = v => {
            let s = String(v ?? '');
            if (/^[=+\-@]/.test(s)) s = "'" + s;
            return /[",;\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
        };
        const lines = [t('accounts.csv_head')].concat(rows.map(a => [
            accPlatformLabel(a), a.login, proxies[a.id],
            ACC_STATUS[a.status] || a.status, accDeviceName(a.serial),
        ].map(cell).join(',')));
        /* BOM — чтобы Excel узнал UTF-8 и не показал кракозябры. */
        const blob = new Blob(['﻿' + lines.join('\r\n') + '\r\n'], {type: 'text/csv;charset=utf-8'});
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = 'accounts.csv';
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        toast(t('accounts.csv_gotovo', {n: rows.length}), 'ok');
    } catch (e) {
        toast(e.message, 'bad');
    } finally {
        ACC.exporting = false;
        if (button) button.disabled = false;
    }
}

/* ------------------------------------------------------------ строка */

async function accShowPw(id, btn) {
    const input = $('accEdit-password');
    if (input.type === 'text') {
        input.type = 'password';
        btn.setAttribute('aria-label', t('accounts.pokazat_parol'));
        return;
    }
    if (ACC.drafts.get(id)?.password !== undefined || input.value) {
        input.type = 'text';
        btn.setAttribute('aria-label', t('accounts.hide_password'));
        return;
    }
    btn.disabled = true;
    try {
        const {password} = await api(`/api/accounts/${id}/password`);
        if (!btn.isConnected || ACC.active !== id || ACC.drafts.get(id)?.password !== undefined) return;
        input.type = 'text';
        input.value = password;
        btn.setAttribute('aria-label', t('accounts.hide_password'));
    } catch (e) {
        ACC.errors.set(id, e.message);
        if (ACC.active === id) accEditorFeedback();
        toast(e.message, 'bad');
    } finally {
        btn.disabled = false;
    }
}

// Статус помогает выбрать телефон, но привязка не запускает сценарий.
function accPhoneBlock(device) {
    if (S.devicesError) return t('accounts.phone_unknown');
    if (!device.online) return t('accounts.phone_offline');
    if (device.lab_state_error) return t('zone.failure');
    if (device.lab_only) return t('zone.isolated');
    if (device.busy_job || device.busy_action) return t('zone.busy');
    if (device.enabled === false || device.available === false || device.start_block_reason ||
        device.power_observation_error || device.rest) return t('accounts.phone_blocked');
    return '';
}

function accPhoneChoices(item) {
    const platform = accPlatformKey(item);
    const taken = new Set(ACC.items.filter(a => a.id !== item.id && a.serial &&
        accPlatformKey(a) === platform).map(a => a.serial));
    const visible = S.devices.filter(d => !S.hidden.has(d.serial));
    const names = new Map();
    for (const d of visible) names.set(d.name, (names.get(d.name) || 0) + 1);
    return visible.map(d => {
        const current = d.serial === item.serial, dup = taken.has(d.serial);
        const reason = accPhoneBlock(d);
        const rank = current ? 0 : reason ? 3 : dup ? 2 : 1;
        const name = d.name || d.model || d.serial;
        const number = (!d.name || names.get(d.name) > 1) && name !== d.serial ? d.serial : '';
        const search = [name, d.model, d.brand, d.group, d.serial, ...(d.tags || [])]
            .filter(Boolean).join(' ').toLowerCase();
        return {d, current, dup, reason, rank, name, number, search};
    }).sort((a,b) => a.rank - b.rank);
}

function accPickPhone(id) {
    const item = ACC.items.find(a => a.id === id);
    if (!item) return;
    if (accPlatformKey({...item, ...ACC.drafts.get(id)}) !== accPlatformKey(item)) {
        ACC.errors.set(id, t('accounts.save_platform_first'));
        accEditorFeedback();
        return;
    }
    const pname = accPlatformLabel(item);
    const devices = accPhoneChoices(item);
    const limit = devices.length > 8 ? 5 : devices.length;
    $('mTitle').textContent = `Телефон для ${item.login}`;
    $('mBody').innerHTML = `<div class="acc-phone-dialog">
      <label class="acc-phone-search" ${devices.length > 1 ? '' : 'hidden'}>${t('accounts.phone_search')}<input placeholder="${esc(t('accounts.find_device'))}" id="accPhoneSearch" type="search" oninput="accFilterPhones(this.value)" autocomplete="off"></label>
      ${item.serial ? `<div class="acc-phone-context"><span>Сейчас привязан: <b>${esc(accDeviceName(item.serial) || item.serial)}</b></span>
        <button type="button" class="sm ghost" onclick="closeModal();accBind('${id}', '')">Без телефона</button></div>` : ''}
      <p id="accPhoneEmpty" role="status" ${devices.length ? 'hidden' : ''}>${devices.length ? t('accounts.phone_not_found') : 'Нет телефонов для выбора. Подключите устройство или верните скрытый телефон в список.'}</p>
      ${devices.length || item.serial ? `<small class="acc-save-note">${t('accounts.binding_saved')}</small>` : ''}
      <div class="acc-phone-pick">
      ${devices.map(({d, current, dup, reason, name, number, search}, i) => {
        const hint = [reason || t('device.picker_ready'), dup ? t('accounts.uzhe_est', {p: pname}) : '', d.group, number].filter(Boolean).join(' · ');
        return `<button type="button" data-phone-search="${esc(search)}" data-serial="${esc(d.serial)}" aria-pressed="${current}" ${i >= limit ? 'hidden' : ''} class="${current ? 'on' : ''}${dup ? ' acc-dup' : ''}"
            onclick="accPickGo(this, '${id}', this.dataset.serial)">
        <span class="dot ${reason ? '' : 'on'}" aria-hidden="true"></span>
        <span class="acc-phone-copy"><b>${esc(name)}</b><span class="acc-hint">${esc(hint)}</span></span>
        ${current ? '<span class="acc-phone-selected">Выбран</span>' : ''}</button>`;
    }).join('')}</div>
    ${devices.length > limit ? `<button type="button" class="ghost" id="accPhoneMore" data-limit="${limit}" onclick="accFilterPhones($('accPhoneSearch').value, true)">${t('accounts.show_phones', {n: devices.length})}</button>` : ''}</div>`;
    $('mActs').innerHTML = devices.length ? '' : `<button class="primary" onclick="closeModal();showView('fleet')">К телефонам</button>`;
    if (typeof modalSheet === 'function') modalSheet('acc-phone-sheet');
    openModal();
}

function accFilterPhones(query, expand = false) {
    const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
    const buttons = [...document.querySelectorAll('#mBody [data-phone-search]')];
    const more = $('accPhoneMore');
    const limit = Number(more?.dataset?.limit) || Infinity;
    const matches = buttons.filter(button => terms.every(w => button.dataset.phoneSearch.includes(w)));
    const shown = new Set(expand ? matches : matches.slice(0, limit));
    buttons.forEach(button => {button.hidden = !shown.has(button);});
    if (more) {
        more.hidden = shown.size === matches.length;
        more.textContent = t('accounts.show_phones', {n: matches.length});
    }
    if (expand) matches[limit]?.focus();
    else if (buttons[0]?.parentElement) buttons[0].parentElement.scrollTop = 0;
    $('accPhoneEmpty').hidden = !!matches.length;
}

function accPickGo(btn, id, serial) {
    const item = ACC.items.find(a => a.id === id);
    if (!item || item.serial === serial) return closeModal();
    const choice = accPhoneChoices(item).find(c => c.d.serial === serial);
    if (!choice) return accPickPhone(id);
    if (choice.dup && !armConfirm(btn, '')) {
        const hint = btn.querySelector('.acc-hint');
        const was = hint.textContent;
        hint.textContent = t('accounts.eshche_raz_dva', {p: accPlatformLabel(item)});
        setTimeout(() => { hint.textContent = was; }, 4000);
        return;
    }
    closeModal();
    accBind(id, serial);
}

async function accBind(id, serial) {
    if (ACC.binding.has(id) || ACC.saving.has(id) || ACC.bulkBusy) return;
    const restoreFocus = !!document.activeElement?.closest?.('#accDetail .acc-binding-button');
    ACC.binding.add(id);
    ACC.revision++;
    if (ACC.active === id) accEditorFeedback();
    try {
        const item = await api(`/api/accounts/${id}`, {
            method: 'PATCH', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({serial}),
        });
        const current = ACC.items.find(a => a.id === id);
        if (current) Object.assign(current, accPublicItem(item));
        renderAccounts();
        toast(serial ? t('accounts.privyazano') : t('accounts.otvyazano'), 'ok');
    } catch (e) {
        ACC.errors.set(id, e.message);
        toast(e.message, 'bad');
    } finally {
        ACC.binding.delete(id);
        ACC.revision++;
        renderAccounts();
        if (ACC.active === id) accEditorFeedback();
        if (restoreFocus && S.view === 'accounts' && ACC.active === id
            && document.activeElement === document.body && !$('modal').classList.contains('on')) {
            document.querySelector('#accDetail .acc-binding-button')?.focus();
        }
    }
}

/* Галочка выбора меняет только свою строку и панель — без перерисовки
   500 строк на каждый щелчок. */
function accToggleSel(box) {
    const id = box.dataset.sel;
    if (box.checked) ACC.sel.add(id); else ACC.sel.delete(id);
    box.closest('.acc-item').classList.toggle('sel', box.checked);
    if (ACC.status === 'selected') {
        const adjacent = box.closest('.acc-item').nextElementSibling || box.closest('.acc-item').previousElementSibling;
        renderAccounts();
        const target = adjacent?.isConnected ? adjacent.querySelector('[data-sel]') : $('accStatusFilter');
        target?.focus({preventScroll:true});
        return;
    }
    const base = accBaseRows(), rows = accShownRows(base);
    const list = $('accList');
    const before = box.getBoundingClientRect().top;
    renderAccFilters(base, rows);
    renderAccSelBar(rows);
    // Keep the toggled checkbox in place when the batch toolbar enters the layout.
    const viewport = list.getBoundingClientRect();
    const rect = box.getBoundingClientRect();
    const pinned = Math.min(viewport.bottom - rect.height, Math.max(before, viewport.top));
    if (Math.abs(rect.top - pinned) > 1) list.scrollTop += rect.top - pinned;
}

document.addEventListener('change', ev => {
    const box = ev.target.closest('#accList [data-sel]');
    if (box) return accToggleSel(box);
});

async function accDelete(id, btn) {
    if (ACC.saving.has(id) || ACC.binding.has(id) || ACC.bulkBusy) return;
    btn.title = t('accounts.nazhmite_eshche_title');
    if (!armConfirm(btn, '')) {
        toast(t('accounts.nazhmite_eshche'));
        return;
    }
    const acc = ACC.items.find(a => a.id === id);
    ACC.revision++;
    btn.disabled = true;
    try {
        await api(`/api/accounts/${id}`, {method: 'DELETE'});
        ACC.items = ACC.items.filter(a => a.id !== id);
        if (ACC.active === id) ACC.opened = false;
        ACC.sel.delete(id);
        ACC.drafts.delete(id);
        ACC.errors.delete(id);
        ACC.revision++;
        renderAccounts();
        toast(t('accounts.udalen', {login: acc ? acc.login : ''}));
    } catch (e) {
        btn.disabled = false;
        toast(e.message, 'bad');
    }
}

/* ------------------------------------------------------------ импорт */

/* Тот же разбор, что parse_lines в backend/farm/accounts.py: первый
   встретившийся разделитель по старшинству, остаток после пароля — прокси.
   Предпросмотр должен обещать ровно то, что сделает сервер. */
const ACC_SEPARATORS = ['\t', ';', ':', ','];

function accParseLine(line) {
    const sep = ACC_SEPARATORS.find(s => line.includes(s));
    const parts = sep ? line.split(sep).map((p, i) => i === 1 ? p : p.trim()) : [line.trim()];
    return {
        login: parts[0],
        password: parts.length > 1 ? parts[1] : '',
        proxy: parts.length > 2 ? parts.slice(2).join(sep) : '',
    };
}

/* Строки вставки с итогом: ok / dup (тот же логин этой платформы уже есть
   или повторился выше) / bad (нет логина или пароля) — как в import_report. */
function accImportPlan(text, platform, platform_name = '') {
    const key = accPlatformKey({platform, platform_name});
    const known = new Set(ACC.items.filter(a => accPlatformKey(a) === key)
        .map(a => (a.login || '').toLowerCase()));
    const rows = [];
    (text || '').split(/\r?\n/).forEach((raw, i) => {
        const line = raw.trim();
        if (!line || line.startsWith('#')) return;
        const row = accParseLine(raw);
        row.n = i + 1;
        const key = row.login.toLowerCase();
        if (!row.login.trim() || !row.password) row.kind = 'bad';
        else if (known.has(key)) row.kind = 'dup';
        else {
            row.kind = 'ok';
            known.add(key);
        }
        rows.push(row);
    });
    return rows;
}

const ACC_IMPORT_SHOW = 100;

/* Номер относится к исходному списку, даже если просмотр отсортирован по ошибкам. */
function accImportLocate(n) {
    const input = $('accImpText');
    const lines = input.value.split('\n');
    if (n < 1 || n > lines.length) return;
    const start = lines.slice(0, n - 1).reduce((total, line) => total + line.length + 1, 0);
    input.focus();
    input.setSelectionRange(start, start + lines[n - 1].length);
    // setSelectionRange не прокручивает textarea к выделению в Chromium.
    // Высота префикса учитывает переносы длинных строк на узком экране.
    if (input.scrollHeight > input.clientHeight) {
        const measure = input.cloneNode(false);
        measure.removeAttribute('id');
        measure.removeAttribute('oninput');
        measure.tabIndex = -1;
        measure.style.cssText = 'visibility:hidden;position:absolute;min-height:0;height:0;padding:0;border:0;overflow:hidden';
        const css = getComputedStyle(input);
        measure.style.font = css.font;
        measure.style.lineHeight = css.lineHeight;
        measure.style.width = (input.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight)) + 'px';
        measure.value = input.value.slice(0, start) + 'x';
        input.after(measure);
        input.scrollTop = Math.max(0, measure.scrollHeight - input.clientHeight / 2);
        measure.remove();
    }
}

function accImportPayload() {
    const platform = $('accImpPlatform').value;
    return {text: $('accImpText').value, platform,
        ...(platform === 'other' ? {platform_name:$('accImpPlatformName').value.trim()} : {})};
}
function accImportPreview() {
    ACC.importDraft = accImportPayload();
    const {text, platform, platform_name} = ACC.importDraft;
    const rows = accImportPlan(text, platform, platform_name);
    const count = k => rows.filter(r => r.kind === k).length;
    const ok = count('ok');
    const word = {ok: t('accounts.imp_ok'), dup: t('accounts.imp_dup'), bad: t('accounts.imp_bad')};
    /* Сначала то, что не войдёт: ради этих строк предпросмотр и нужен. */
    const order = {bad: 0, dup: 1, ok: 2};
    const shown = rows.slice().sort((a, b) => order[a.kind] - order[b.kind] || a.n - b.n)
        .slice(0, ACC_IMPORT_SHOW);
    setHTML($('accImpPreview'), rows.length ? `<div class="acc-imp-sum">
        <span class="acc-imp--ok">${t('accounts.imp_dobavitsya', {n: ok})}</span>
        ${count('dup') ? `<span class="acc-imp--dup">${t('accounts.imp_uzhe_est_n', {n: count('dup')})}</span>` : ''}
        ${count('bad') ? `<span class="acc-imp--bad">${t('accounts.imp_bez_parolya_n', {n: count('bad')})}</span>` : ''}</div>
      <div class="acc-imp-wrap"><table class="acc-imp">
        <thead><tr><th>${t('accounts.imp_stroka')}</th><th>${t('accounts.login')}</th>
          <th>${t('accounts.proksi')}</th><th>${t('accounts.table_result')}</th></tr></thead>
        <tbody>${shown.map(r => `<tr><td class="dim"><button type="button" class="acc-line-number" onclick="accImportLocate(${r.n})"
              aria-label="${esc(t('accounts.imp_fix_row', {n:r.n}))}">${r.n}</button></td><td>${esc(r.login) || '—'}</td>
          <td class="acc-imp-proxy">${esc(accProxyHost(r.proxy)) || '—'}</td>
          <td class="acc-imp--${r.kind}">${word[r.kind]}</td></tr>`).join('')}</tbody></table>
        ${rows.length > shown.length ? `<p class="dim">${t('accounts.imp_eshche', {n: rows.length - shown.length})}</p>` : ''}</div>` : '');
    const btn = $('accImpGo');
    if (btn.dataset.busy) return;
    const request = ACC.importRequests.get(JSON.stringify(ACC.importDraft));
    if (request) {
        btn.disabled = true;
        btn.textContent = request === 'pending' ? t('accounts.saving') : t('accounts.dobavlen');
        return;
    }
    btn.textContent = ok ? t('accounts.dobavit_n', {n: ok}) : t('accounts.dobavit');
    const missing = platform === 'other' && !platform_name;
    disableWithReason(btn, !ok || missing, missing ? t('accounts.custom_missing') : rows.length ? t('accounts.imp_net_novyh') : t('accounts.imp_vstavte'));
}

function accPlatformField(id) {
    return `<label class="bulk-row acc-platform-field">${t('accounts.platforma')}
      <span class="acc-platform-choice"><span id="accPlatformMark" aria-hidden="true"></span>
      <select id="${id}" onchange="accPaintPlatform(this)${id === 'accImpPlatform' ? ';accImportPreview()' : ''}">${accPlatformOptions()}</select></span></label>
      <label id="${id}Custom" class="bulk-row" hidden>${t('accounts.custom_name')}
        <input id="${id}Name" type="text" maxlength="64" autocomplete="off" required
          oninput="this.removeAttribute('aria-invalid');${id === 'accImpPlatform' ? 'accImportPreview()' : "$('accNewError').hidden=true"}"></label>`;
}
function accPaintPlatform(select) {
    const custom = $(select.id + 'Custom');
    if (custom) custom.hidden = select.value !== 'other';
    const mark = $('accPlatformMark');
    if (mark) mark.innerHTML = accSocialIcon(select.value);
    accPlatformPicker(select);
}

function accImport() {
    $('mTitle').textContent = t('accounts.imp_title');
    $('mBody').innerHTML = `
    ${accPlatformField('accImpPlatform')}
    <label class="bulk-row" for="accImpText">${t('accounts.imp_po_stroke')}</label>
    <div class="acc-import-format" aria-label="${t('accounts.format')}">
      <div class="fmt-ex">
        <span class="fmt"><b>${t('accounts.fmt_login')}</b><i>:</i><b>${t('accounts.fmt_parol')}</b></span>
        <span>${t('accounts.fmt_ili')}</span>
        <span class="fmt"><b>${t('accounts.fmt_login')}</b><i>:</i><b>${t('accounts.fmt_parol')}</b><i>:</i><b class="opt">${t('accounts.fmt_proksi')}</b></span>
      </div></div>
    <textarea id="accImpText" rows="4" spellcheck="false" autocomplete="off" oninput="accImportPreview()"
        placeholder="${t('accounts.imp_vstavte')}"></textarea>
    <p id="accImpResult" class="acc-edit-error" role="status" hidden></p>
    <div id="accImpPreview" aria-live="polite"></div>`;
    $('mActs').innerHTML = `<button onclick="closeModal()">${t('accounts.otmena')}</button>
      <button class="primary" id="accImpGo" onclick="accImportGo(this)">${t('accounts.dobavit')}</button>`;
    const initial = ACC.importDraft || accFilterPlatform();
    $('accImpPlatform').value = initial.platform || 'vk';
    $('accImpPlatformName').value = initial.platform_name || '';
    accPaintPlatform($('accImpPlatform'));
    $('accImpText').value = ACC.importDraft?.text || '';
    openModal();
    accImportPreview();
}

async function accImportGo(btn) {
    /* Двойной клик раньше отправлял список дважды. */
    if (btn.dataset.busy) return;
    const input = $('accImpText'), platform = $('accImpPlatform'), result = $('accImpResult');
    const text = input.value;
    const submittedDraft = ACC.importDraft;
    const payload = accImportPayload(), custom = $('accImpPlatformName');
    if (payload.platform === 'other' && !payload.platform_name) return custom.focus();
    const key = JSON.stringify(payload);
    if (ACC.importRequests.has(key)) return;
    ACC.importRequests.set(key, 'pending');
    btn.disabled = true;
    btn.dataset.busy = '1';
    input.disabled = platform.disabled = custom.disabled = true;
    accPlatformPicker(platform);
    try {
        const res = await post('/api/accounts/import', payload);
        ACC.revision++;
        ACC.importRequests.set(key, 'done');
        const bad = res.bad_lines || [];
        const parts = [t('accounts.imp_dobavleno', {n: res.count})];
        if (res.duplicates) parts.push(t('accounts.imp_propushcheny', {n: res.duplicates}));
        if (bad.length) parts.push(t('accounts.imp_bez_parolya_stroki', {list: bad.slice(0, 5).join(', ') + (bad.length > 5 ? '…' : '')}));
        toast(parts.join(', '), bad.length ? 'bad' : 'ok');
        const failed = new Set(bad);
        const remaining = bad.length ? {...payload,text: text.split(/\r?\n/).filter((_, i) => failed.has(i + 1)).join('\n')} : null;
        if (ACC.importDraft === submittedDraft || JSON.stringify(ACC.importDraft) === key) ACC.importDraft = remaining;
        const currentInput = $('accImpText'), currentPlatform = $('accImpPlatform');
        if (currentInput && currentPlatform && JSON.stringify(accImportPayload()) === key) {
            const currentResult = $('accImpResult');
            if (bad.length) {
                currentInput.value = remaining.text;
                currentResult.textContent = parts.join(', ') + '. ' + t('accounts.imp_fix_remaining');
                currentResult.hidden = false;
            } else {
                currentInput.value = '';
                currentResult.textContent = parts.join(', ');
                currentResult.hidden = false;
                if (currentInput === input && $('modal').classList.contains('on')) closeModal();
            }
        }
        await loadAccounts();
    } catch (e) {
        ACC.importRequests.delete(key);
        toast(e.message, 'bad');
        result.textContent = e.message;
        result.hidden = false;
        if ($('accImpText') && $('accImpPlatform') && JSON.stringify(accImportPayload()) === key) {
            $('accImpResult').textContent = e.message;
            $('accImpResult').hidden = false;
        }
    } finally {
        delete btn.dataset.busy;
        input.disabled = platform.disabled = custom.disabled = false;
        accPlatformPicker(platform);
        if ($('accImpText') === input) {
            accImportPreview();
            if ($('modal').classList.contains('on')) input.focus();
        } else if ($('accImpText')) {
            accImportPreview();
        }
    }
}

/* Сначала форма, потом запись на сервер: раньше «Добавить» сразу
   создавал аккаунт «новый», и отказ оставлял мусор. */
function accAdd() {
    $('mTitle').textContent = ACC.newDraft ? t('accounts.continue_new') : t('accounts.profile_title');
    $('mBody').innerHTML = `<form id="accNewForm" novalidate onsubmit="event.preventDefault();accAddGo($('accNewGo'))" oninput="accRememberNew()" onchange="accRememberNew()">
      <div class="acc-profile-intro">${accPhotoPicker({avatar:ACC.newDraft?.accNewAvatar}, 'accNew')}
        <input type="hidden" id="accNewAvatar"><small>${esc(t('accounts.profile_local'))}</small></div>
      ${accPlatformField('accNewPlatform')}
      <label class="bulk-row">${t('accounts.login')} <input id="accNewLogin" name="login" placeholder="${esc(t('accounts.login_placeholder'))}" autocomplete="off" spellcheck="false" required aria-describedby="accNewError" oninput="this.removeAttribute('aria-invalid');$('accNewError').hidden=true"></label>
      <p id="accNewError" class="acc-edit-error" role="alert" hidden></p>
      <label class="bulk-row">${t('accounts.password_optional')} <input id="accNewPassword" type="password" autocomplete="new-password"></label>
      <details class="acc-new-extra" ${ACC.newDraft?.accNewProxy ? 'open' : ''}>
        <summary>${t('accounts.proxy_optional')}</summary>
        <input id="accNewProxy" type="password" aria-label="${t('accounts.proksi')}" autocomplete="off" spellcheck="false" placeholder="${t('accounts.proksi_neob')}" aria-describedby="accNewProxyHint">
        <p id="accNewProxyHint">${t('accounts.proxy_usage_hint')}</p>
      </details>
      <p id="accNewState" role="status" hidden></p></form>`;
    $('mActs').innerHTML = `<button onclick="closeModal()">${t('accounts.otmena')}</button>
      <button class="primary" id="accNewGo" type="submit" form="accNewForm">${t('accounts.dobavit')}</button>`;
    const target = accFilterPlatform();
    $('accNewPlatform').value = target.platform || 'vk';
    $('accNewPlatformName').value = target.platform_name || '';
    if (ACC.newDraft) for (const [key, value] of Object.entries(ACC.newDraft)) $(key).value = value;
    accPaintPlatform($('accNewPlatform'));
    accNewFeedback();
    openModal();
    $('accNewLogin').focus();
}

function accRememberNew() {
    ACC.newDraft = Object.fromEntries(['accNewPlatform', 'accNewPlatformName', 'accNewAvatar', 'accNewLogin', 'accNewPassword', 'accNewProxy'].map(key => [key, $(key).value]));
    if (!ACC.newDraft.accNewAvatar && !ACC.newDraft.accNewPlatformName && !ACC.newDraft.accNewLogin && !ACC.newDraft.accNewPassword && !ACC.newDraft.accNewProxy) ACC.newDraft = null;
    accNewFeedback();
}

function accNewPayload(draft) {
    const value = key => draft ? draft[key] : $(key).value;
    const platform = value('accNewPlatform'), avatar = value('accNewAvatar');
    return {platform, ...(platform === 'other' ? {platform_name: value('accNewPlatformName').trim()} : {}),
        ...(avatar ? {avatar} : {}), login: value('accNewLogin').trim(),
        password: value('accNewPassword'), proxy: value('accNewProxy')};
}

function accNewFeedback() {
    if (!$('accNewForm')) return;
    const request = ACC.newRequests.get(JSON.stringify(accNewPayload()));
    if ($('accNewFile')?.disabled && !request) {
        $('accNewGo').disabled = true;
        $('accNewState').textContent = t('accounts.photo_processing');
        $('accNewState').hidden = false;
        return;
    }
    $('accNewGo').disabled = !!request;
    $('accNewState').textContent = request === 'pending' ? t('accounts.saving') : request ? t('accounts.dobavlen') : '';
    $('accNewState').hidden = !request;
}

async function accAddGo(btn) {
    if (btn.disabled) return;
    const payload = accNewPayload(), key = JSON.stringify(payload);
    if (ACC.newRequests.has(key)) return;
    if (payload.platform === 'other' && !payload.platform_name) {
        setText($('accNewError'),t('accounts.custom_missing'));
        $('accNewError').hidden = false;
        $('accNewPlatformName').setAttribute('aria-invalid', 'true');
        $('accNewPlatformName').focus();
        return;
    }
    const login = $('accNewLogin').value.trim();
    if (!login) {
        setText($('accNewError'), t('accounts.vpishite_login'));
        $('accNewError').hidden = false;
        $('accNewLogin').setAttribute('aria-invalid', 'true');
        $('accNewLogin').focus();
        return;
    }
    btn.disabled = true;
    const form = $('accNewForm'), error = $('accNewError');
    const fields = [...form.querySelectorAll('input, select, button')];
    accRememberNew();
    const submittedDraft = ACC.newDraft;
    ACC.newRequests.set(key, 'pending');
    accNewFeedback();
    fields.forEach(field => {field.disabled = true;});
    try {
        const created = accPublicItem(await post('/api/accounts', payload));
        ACC.revision++;
        if (created?.id) {
            const current = ACC.items.find(a => a.id === created.id);
            if (current) Object.assign(current, created);
            else ACC.items.push(created);
            ACC.loaded = true;
        }
        ACC.newRequests.set(key, 'done');
        if (ACC.newDraft === submittedDraft || (ACC.newDraft && JSON.stringify(accNewPayload(ACC.newDraft)) === key)) ACC.newDraft = null;
        if ($('accNewForm') === form && $('modal').classList.contains('on')) closeModal();
        toast(t('accounts.dobavlen'), 'ok');
        if (created?.id && $('accNewForm') === form) {
            ACC.query = ACC.status = ACC.platform = '';
            $('accSearch').value = '';
            ACC.active = created.id;
            ACC.opened = true;
        }
        renderAccounts();
        await loadAccounts();
    } catch (e) {
        ACC.newRequests.delete(key);
        setText(error, e.message);
        error.hidden = false;
        if ($('accNewForm') && JSON.stringify(accNewPayload()) === key) {
            setText($('accNewError'), e.message);
            $('accNewError').hidden = false;
        }
    } finally {
        btn.disabled = false;
        fields.forEach(field => {field.disabled = false;});
        accNewFeedback();
    }
}

/* Раздать: каждому телефону без аккаунта этой платформы — свободный. */
async function accAutobind() {
    if (ACC.bulkBusy || ACC.saving.size || ACC.binding.size) return;
    const target = accFilterPlatform();
    const platform = target.platform;
    if (!platform) return toast(t('accounts.snachala_platforma'), 'bad');
    /* Только видимые телефоны в сети: офлайн и скрытые — не в работе. */
    const serials = S.devices.filter(d => d.online && !d.lab_only && !d.lab_state_error && !S.hidden.has(d.serial)).map(d => d.serial);
    if (!serials.length) return toast(t('accounts.net_telefonov'), 'bad');
    const btn = $('btnAccAutobind');
    btn.disabled = true;
    ACC.bulkBusy = true;
    ACC.bulkResult = null;
    ACC.revision++;
    if (ACC.active) accEditorFeedback();
    try {
        const res = await post('/api/accounts/autobind', {...target, serials});
        ACC.revision++;
        ACC.bulkResult = {message: res.count ? t('accounts.razdano', {p: accPlatformLabel(target), n: res.count}) : t('accounts.nekomu', {p: accPlatformLabel(target)})};
        toast(res.count ? t('accounts.razdano', {p: accPlatformLabel(target), n: res.count})
            : t('accounts.nekomu', {p: accPlatformLabel(target)}),
            res.count ? 'ok' : undefined);
        await loadAccounts();
    } catch (e) {
        ACC.bulkResult = {error: true, message: t('accounts.razdat_telefonam') + ': ' + e.message};
        toast(e.message, 'bad');
    } finally {
        ACC.bulkBusy = false;
        renderAccSelBar();
        disableWithReason(btn, !ACC.platform, t('accounts.snachala_platforma'));
        if (ACC.active) accEditorFeedback();
    }
}

/* Имена телефонов приходят опросом фермы (devices.js) — и позже, чем список
   аккаунтов, если страницу открыли сразу на «Аккаунтах». Перерисовываем,
   когда они сменились; фильтры и выбор живут в ACC и не сбрасываются.
   Пока человек правит поле в таблице — не трогаем её. */
let accDevSig = '';
setInterval(() => {
    if (S.view !== 'accounts' || !ACC.items.length) return;
    const item = ACC.items.find(a => a.id === ACC.active);
    if (item) accUpdateLink(item);
    const sig = JSON.stringify([S.devicesLoaded,S.devicesError,S.devices.map(d => [d.serial,d.name,d.group,d.tags])]);
    if (sig === accDevSig) return;
    if (document.activeElement && document.activeElement.closest
        && document.activeElement.closest('#view-accounts input, #view-accounts select, #view-accounts textarea')) return;
    accDevSig = sig;
    renderAccounts();
}, 2000);

window.loadAccounts = loadAccounts;
