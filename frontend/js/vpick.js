'use strict';

/* Выбор на снимке экрана телефона — общий для «Указать на экране» (шаг) и
   «Научить новое окно» (правило окна).

   Человек не должен видеть «resourceId» и «textMatches»: он видит вырезку
   кнопки, которую выбрал, и способы её узнать простыми словами — «по
   надписи «Подписаться»». Наведение на способ подсвечивает на снимке всё,
   что ферма этим способом найдёт: одно место — хорошо, три — может нажать
   не то. Лучший способ выбран сразу, так что чаще всего достаточно одного
   клика по кнопке и «Добавить». */

const VP = {};

/* ------------------------------------------------ чистая логика (тесты) */

/* Ключ=значение из строки способа: text="Войти", instance=1. */
function vpParse(args) {
    const out = {};
    String(args || '').replace(/(\w+)\s*=\s*(?:"((?:[^"\\]|\\.)*)"|(-?\d+))/g, (m, k, q, n) => {
        out[k] = q != null ? q.replace(/\\(.)/g, '$1') : Number(n);
        return m;
    });
    return out;
}

/* Какие узлы снимка подходят под способ — чтобы показать «найдёт N мест». */
function vpMatches(nodes, args) {
    const sel = vpParse(args);
    if (!Object.keys(sel).length) return [];
    const test = (n) => Object.entries(sel).every(([k, v]) => {
        if (k === 'instance' || k === 'index') return true;
        const val = k.startsWith('text') ? n.text : k.startsWith('description') ? n.description
            : k.startsWith('resourceId') ? n.resourceId : k === 'className' ? n.class : null;
        if (val == null) return false;
        if (k.endsWith('Contains')) return String(val).includes(v);
        if (k.endsWith('Matches')) {
            try { return new RegExp('^(?:' + String(v).replace(/^\(\?i\)/, '') + ')$', /^\(\?i\)/.test(v) ? 'i' : '').test(val); }
            catch (e) { return false; }
        }
        return String(val) === String(v);
    });
    const hits = (nodes || []).filter(test);
    const nth = sel.instance != null ? sel.instance : sel.index;
    return nth == null ? hits : hits[nth] ? [hits[nth]] : [];
}

function vpShaky(s) {
    return !!(s.fragile || s.dynamic || s.obfuscated || /(?:^|,\s*)(?:index|instance)=/.test(s.args));
}

/* Способ словами: заголовок, значение и значок. Ключи строк — литералами. */
function vpFriendly(args) {
    const sel = vpParse(args);
    const nth = sel.instance != null ? sel.instance : sel.index;
    const tail = nth != null ? ' · ' + t('vp.po_schetu', {n: nth + 1}) : '';
    const v = x => String(x).replace(/\(\?i\)/g, '').replace(/\.\*/g, '').replace(/[\^$\\()]/g, '')
        .replace(/\|/g, ' / ').replace(/\s+/g, ' ').trim();
    if (sel.text != null) return {icon: 'text-input', title: t('vp.po_nadpisi'), value: v(sel.text) + tail};
    if (sel.textContains != null) return {icon: 'text-input', title: t('vp.po_chasti_nadpisi'), value: v(sel.textContains) + tail};
    if (sel.textMatches != null) return {icon: 'text-input', title: t('vp.po_nadpisi'), value: v(sel.textMatches) + tail};
    if (sel.description != null || sel.descriptionContains != null) {
        return {icon: 'eye', title: t('vp.po_skrytoy'), value: v(sel.description ?? sel.descriptionContains) + tail};
    }
    const id = sel.resourceId ?? sel.resourceIdMatches;
    if (id != null) return {icon: 'tag', title: t('vp.po_imeni'), value: v(String(id).split('/').pop()).replace(/_/g, ' ') + tail};
    if (sel.className != null) return {icon: 'layers', title: t('vp.po_tipu'), value: String(sel.className).split('.').pop() + tail};
    return {icon: 'pointer', title: t('vp.sposob'), value: String(args)};
}

/* Способы для выбранного узла, лучший первым: один на экране и не «по
   счёту»; из равных — надпись (её видно глазами) раньше внутреннего имени. */
function vpOptions(node, nodes) {
    const rank = s => (vpShaky(s) ? 10 : 0) + (s.n === 1 ? 0 : s.n ? 20 : 40)
        + (/^text/.test(s.args) ? 0 : /^description/.test(s.args) ? 1 : 2);
    return (node && node.selectors || [])
        .filter(s => s.call === 'click' && !s.oversized)
        .map(s => Object.assign({}, s, {n: vpMatches(nodes, s.args).length || s.matches || 0}))
        .sort((a, b) => rank(a) - rank(b));
}

/* ------------------------------------------------------------------ DOM */

/* opts: {title, intro, serial, mode: 'element'|'point', side(VP) → html,
          acts(VP) → html, ready(VP)} */
// Read-only lookup on a fresh frame. No gestures and no coordinate fallback.
function vpPreviewTarget(step, nodes) {
    const args = step.selector?.args;
    const sel = args && recParseArgs(args);
    if (!sel || !Object.keys(sel).length) return null;
    const anchor = step.near || step.within;
    if (anchor) {
        const scope = recParseArgs(anchor);
        if (!scope || recSelFind(nodes, scope)?.length !== 1 || recScopeCount(nodes, args, step) !== 1) return null;
        return recScopePick(nodes, args, step);
    }
    const matches = recSelFind(nodes, sel);
    return matches?.length === 1 ? matches[0] : null;
}

function vpPreviewHtml(step, node) {
    const anchor = step.near || step.within;
    const positional = recParseArgs(step.selector?.args || '')?.instance != null;
    const message = node ? (positional ? t('trial.position') : t('trial.matched'))
        : anchor ? t('trial.no_scope') : t('trial.no_match');
    return `<div class="vp-empty" role="status">${recIcon('crosshair')}
        <b>${esc(node ? vpLabel(node, VP.dump) : recFeatText(step.selector?.args || ''))}</b>
        ${anchor ? `<span>${esc(t('trial.scope',{name:recScopeName(anchor)}))}</span>` : ''}
        <p>${esc(message)}</p></div>`;
}

async function vpOpen(opts) {
    const serial = opts.serial || S.active;
    if (!serial) return toast(t('how.net_telefona'), 'bad');
    Object.assign(VP, {opts, serial, scope:null, previewing:false, node: null, point: null, at: null, choice: null, options: [], crop: '', dump: null, token: (VP.token || 0) + 1});
    const token = VP.token;
    $('mTitle').textContent = opts.title;
    $('mBody').innerHTML = '<div class="rp-skel" aria-busy="true"><div class="rp-skel-line"></div><div class="rp-skel-shot"></div></div>';
    const pending = $('mBody').firstElementChild;
    $('mActs').innerHTML = `<span class="sp"></span><button class="sm" onclick="closeModal()">${esc(t('rec.otmena'))}</button>`;
    modalSheet('wide');
    if (!$('modal').classList.contains('on')) openModal();
    let dump;
    try {
        dump = opts.snapshot || await api(`/api/devices/${encodeURIComponent(serial)}/inspect`);
    } catch (e) {
        if (token !== VP.token || !$('modal').classList.contains('on') || $('mBody').firstElementChild !== pending) return;
        $('mBody').innerHTML = `<p class="vp-err">${esc(t('how.ekran_ne_prishel', {error: e.message}))}</p>`;
        $('mActs').innerHTML = `<span class="sp"></span><button class="sm" onclick="vpOpen(VP.opts)">${esc(t('pop.snyat_zanovo'))}</button>`;
        return;
    }
    if (token !== VP.token || !$('modal').classList.contains('on') || $('mBody').firstElementChild !== pending) return;
    VP.dump = dump;
    VP.list = opts.context === 'scope' ? (dump.nodes || []).filter(node => !node.password && recAnchorArgs(dump.nodes, node))
        : opts.rawNodes ? (dump.nodes || []).filter(node => node.resourceId && node.text)
        : repairNodes(dump).filter(node => node.selectors?.some(s => s.call === 'click' && !s.oversized));
    if (opts.context === 'popup-rule') {
        VP.popupNodes = popWindowNodes(dump.nodes || []);
        VP.list = VP.list.filter(node => VP.popupNodes.includes(node) && !node.password && !node.keyboard);
        VP.popupAnchor = null;
        VP.popupAnchors = [];
    }
    $('mBody').innerHTML = `<div class="vp${opts.context === 'popup-rule' ? ' vp-popup-rule' : ''}">
        <div class="vp-shot">
          ${opts.pickStep ? `<div class="vp-source"><span>${opts.snapshot ? 'В момент записи' : 'Снимок телефона'}</span>
            <button type="button" class="sm ghost" onclick="vpOpen({...VP.opts, snapshot:null, serial:VP.serial})">${recIcon('refresh')}${opts.snapshot ? 'Текущий экран' : 'Обновить'}</button></div>` : ''}
          <div class="rp-stage" id="vpStage">
            <img class="rp-shot" id="vpImg" alt="" draggable="false" src="${esc(dump.screenshot)}">
            <div class="rp-layer" id="vpLayer"><i class="how-dot" id="vpDot" hidden></i></div>
          </div>
          ${!opts.pickStep && (opts.context !== 'popup-rule' || VP.list.length) ? `<button type="button" class="sm vp-again" onclick="vpOpen({...VP.opts, serial: VP.serial})">${recIcon('refresh')}${esc(t('pop.snyat_zanovo'))}</button>` : ''}
          ${opts.context !== 'popup-rule' && opts.mode === 'element' && VP.list.length ? `
            <div class="vp-list">
              ${VP.list.length > 8 ? '<input id="vpSearch" type="search" placeholder="Поиск по названию или ID" aria-label="Найти элемент" oninput="vpFilter(this.value)" onkeydown="vpSearchKey(event)">' : ''}
              <select id="vpNode" aria-label="${esc(t('vp.element'))}" onchange="vpPick(VP.list[this.value] || null)"></select>
            </div>` : ''}
        </div>
        <div class="vp-side" id="vpSide"></div>
      </div>`;
    if ($('vpNode')) vpFilter('');
    const stage = $('vpStage');
    stage.addEventListener('click', ev => vpPointer(ev, false));
    stage.addEventListener('mousemove', ev => vpPointer(ev, true));
    stage.addEventListener('mouseleave', () => vpMark('hov', []));
    if (opts.previewStep) {
        VP.node = vpPreviewTarget(opts.previewStep, dump.nodes || []);
        VP.previewing = true;
        vpRender();
        return;
    }
    if (opts.snapshot && opts.mode === 'point' && opts.initialPoint?.every(Number.isFinite)) {
        VP.point = opts.initialPoint;
        const dot = $('vpDot');
        dot.hidden = false;
        dot.style.left = VP.point[0] * 100 + '%';
        dot.style.top = VP.point[1] * 100 + '%';
    }
    if (opts.snapshot && opts.pickStep && opts.mode === 'element' && opts.initialPoint) {
        const [x,y] = opts.initialPoint;
        const hit = recHit(x, y, dump);
        const node = hit && dump.nodes[hit.target];
        if (node?.selectors?.some(alt => alt.args === opts.initialSelector)) {
            vpPick(node, opts.initialPoint, opts.initialSelector);
            return;
        }
    }
    vpRender();
}

function vpLabel(node, dump) {
    const label = dump?.nodes?.[node.selectorNode];
    return recNodeLabel(label && !label.password ? label : node);
}

function vpFilter(query) {
    const select = $('vpNode');
    const term = query.trim().toLowerCase();
    const rows = VP.list.map((node, i) => ({node, i, name:vpLabel(node, VP.dump) || t('how.element')}))
        .filter(({node, name}) => [name, node.description, node.resourceId].some(value =>
            String(value || '').toLowerCase().includes(term)));
    const counts = new Map();
    for (const {name} of rows) counts.set(name, (counts.get(name) || 0) + 1);
    const seen = new Map();
    select.innerHTML = `<option value="">${rows.length ? 'Выбрать из списка · ' + rows.length : 'Ничего не найдено'}</option>`
        + rows.map(({name,i}) => {
            seen.set(name, (seen.get(name) || 0) + 1);
            const suffix = counts.get(name) > 1 ? ` · ${seen.get(name)} из ${counts.get(name)}` : '';
            return `<option value="${i}">${esc(name + suffix)}</option>`;
        }).join('');
    select.value = String(VP.list.indexOf(VP.node));
    if (select.selectedIndex < 0) {
        select.value = '';
        if (VP.node && term) vpPick(null);
    }
}

function vpSearchKey(event) {
    if (event.isComposing || event.key !== 'Enter') return;
    event.preventDefault();
    const select = $('vpNode');
    if (select.options.length === 2) vpPick(VP.list[select.options[1].value]);
    else select.focus();
}

function vpRender() {
    const side = $('vpSide');
    if (!side) return;
    side.innerHTML = VP.opts.side(VP);
    if (typeof accPlatformPicker === 'function') {
        const platform=side.querySelector('select[data-platform-picker]');
        if(platform)accPlatformPicker(platform);
    }
    $('mActs').innerHTML = VP.opts.acts(VP);
    const dot = $('vpDot');
    if (dot && VP.opts.pickStep && VP.opts.mode === 'element') {
        dot.hidden = !VP.at;
        if (VP.at) {
            dot.style.left = VP.at[0] * 100 + '%';
            dot.style.top = VP.at[1] * 100 + '%';
        }
    }
    vpMark('pick', VP.choice && !VP.opts.rawNodes ? vpChoiceMatches(VP.choice) : VP.node ? [VP.node] : []);
}

function vpChoiceMatches(args) {
    if (VP.opts?.context === 'popup-rule') return VP.options.find(o => o.args === args)?.hits || [];
    return VP.scope?.selector?.args === args && VP.node ? [VP.node] : vpMatches(VP.dump.nodes, args);
}

/* Рамки поверх снимка: kind 'hov' (под мышью / наведён способ) и 'pick'. */
function vpMark(kind, nodes) {
    const layer = $('vpLayer');
    if (!layer) return;
    layer.querySelectorAll(`.vp-box.${kind}`).forEach(b => b.remove());
    nodes.forEach(n => {
        const [x1, y1, x2, y2] = n.bounds;
        const b = document.createElement('div');
        b.className = `vp-box ${kind}`;
        b.style.cssText = `left:${x1 * 100}%;top:${y1 * 100}%;width:${(x2 - x1) * 100}%;height:${(y2 - y1) * 100}%`;
        layer.appendChild(b);
    });
}

function vpPointer(ev, hover) {
    const rect = $('vpImg').getBoundingClientRect();
    if (!rect.width) return;
    const x = (ev.clientX - rect.left) / rect.width, y = (ev.clientY - rect.top) / rect.height;
    if (x < 0 || x > 1 || y < 0 || y > 1) return;
    if (VP.opts.mode === 'point') {
        if (hover) return;
        VP.point = [Math.round(x * 1000) / 1000, Math.round(y * 1000) / 1000];
        const dot = $('vpDot');
        dot.hidden = false;
        dot.style.left = x * 100 + '%';
        dot.style.top = y * 100 + '%';
        vpRender();
        return;
    }
    const popup = VP.opts.context === 'popup-rule';
    const hit = recHit(x, y, popup ? {nodes: VP.popupNodes} : VP.dump);
    const node = hit ? (VP.opts.rawNodes ? hit : VP.dump.nodes[hit.target]) : null;
    if (popup && node && !VP.list.includes(node)) return vpMark('hov', []);
    if (hover) return vpMark('hov', node ? [node] : []);
    vpPick(node, [x, y]);
}

function vpPick(node, at = null, preferred = null) {
    const popup = VP.opts?.context === 'popup-rule';
    if (popup && (POP.saving?.token === VP.token || (node && !VP.list.includes(node)))) return;
    if (at && $('vpSearch')?.value) {
        $('vpSearch').value = '';
        vpFilter('');
    }
    VP.at = node ? at : null;
    VP.scope = null;
    VP.previewing = false;
    VP.node = node;
    VP.crop = '';
    const select = $('vpNode');
    if (select) {
        const index = VP.list.indexOf(node);
        select.value = index < 0 ? '' : String(index);
    }
    const opts = popup ? popTargetOptions(VP, node) : vpOptions(node, VP.dump.nodes);
    if (popup) {
        VP.popupAnchor = null;
        VP.popupAnchors = node ? popAnchorOptions(VP, node) : [];
        const modal = node?.modalRoot != null && VP.dump.nodes[node.modalRoot];
        if (modal && typeof recModalTitle === 'function') {
            const title = recModalTitle(VP.dump.nodes, modal, node);
            if (title) VP.popupAnchor = VP.popupAnchors.find(a => a.text === title) || null;
        }
    }
    VP.options = opts;
    const available = opts.filter(o => o.n && !VP.opts?.have?.includes(o.args));
    if (available.length && VP.opts?.pickStep && VP.opts.mode === 'element' && !VP.opts.have?.length
            && !VP.opts.rawNodes && typeof recBuildClickStep === 'function') {
        const suggested = recBuildClickStep(node, VP.dump, at);
        if (suggested?.near || suggested?.within) {
            VP.scope = suggested;
            const index = opts.findIndex(o => o.args === suggested.selector.args);
            if (index > 0) opts.unshift(...opts.splice(index, 1));
            preferred ||= suggested.selector.args;
        }
    }
    VP.choice = (available.find(o => o.args === preferred) || available[0])?.args ?? null;
    const token = VP.token, side = $('vpSide');
    if (!VP.opts?.noCrop) vpCrop(node).then(src => {
        if (token !== VP.token || node !== VP.node || !side?.isConnected || $('vpSide') !== side) return;
        VP.crop = src;
        // Decoding a thumbnail must not reset focus or a choice made meanwhile.
        const preview = side.querySelector?.('.vp-noimg');
        if (preview && src) {
            const image = document.createElement('img');
            image.src = src;
            image.alt = '';
            preview.replaceWith(image);
        }
    });
    vpRender();
}

/* Вырезка выбранного места со снимка (с полями) — «вот эта кнопка». */
function vpCrop(node, pad) {
    return new Promise(resolve => {
        if (!node || !VP.dump) return resolve('');
        const img = new Image();
        img.onload = () => {
            const [x1, y1, x2, y2] = node.bounds;
            const p = pad == null ? 0.25 : pad;
            const w = x2 - x1, h = y2 - y1;
            const sx = Math.max(0, x1 - w * p), sy = Math.max(0, y1 - h * p);
            const ex = Math.min(1, x2 + w * p), ey = Math.min(1, y2 + h * p);
            const c = document.createElement('canvas');
            const scale = Math.min(1, 240 / ((ex - sx) * img.width));
            c.width = Math.max(1, Math.round((ex - sx) * img.width * scale));
            c.height = Math.max(1, Math.round((ey - sy) * img.height * scale));
            c.getContext('2d').drawImage(img, sx * img.width, sy * img.height, (ex - sx) * img.width,
                (ey - sy) * img.height, 0, 0, c.width, c.height);
            resolve(c.toDataURL('image/jpeg', 0.8));
        };
        img.onerror = () => resolve('');
        img.src = VP.dump.screenshot;
    });
}

/* Карточка «вот что выбрано» + способы узнать (радио). label — заголовок. */
function vpChoose(input) {
    if (VP.opts?.context === 'popup-rule' && POP.saving?.token === VP.token) return;
    const args = input.closest('label').dataset.args;
    if (VP.opts.have?.includes(args)) return;
    VP.choice = args;
    vpRender();
    $('vpSide').querySelector('input[name="vpOpt"]:checked')?.focus({preventScroll:true});
}

function vpChoiceHtml(label) {
    if (!VP.node) return `<div class="vp-empty" role="status">${recIcon('pointer')}<p>${esc(VP.list?.length ? t('vp.tknite') : t('vp.no_elements'))}</p></div>`;
    const opts = VP.options || [];
    const picked = `<div class="vp-picked">
        ${VP.crop ? `<img src="${esc(VP.crop)}" alt="">` : '<span class="vp-noimg"></span>'}
        <div><small>${esc(t('vp.vybrano'))}</small><b>${esc(vpLabel(VP.node, VP.dump) || t('how.element'))}</b></div>
      </div>`;
    if (!opts.length) return picked + `<p class="vp-warn">${esc(t('vp.nechem_uznat'))}</p>`;
    const have = new Set(VP.opts.have || []);
    const first = opts.find(o => o.n && !have.has(o.args));
    const simplify = (VP.opts.pickStep || VP.opts.context === 'popup-rule') && !have.size && opts.length > 1 && VP.choice === first?.args
        && !vpShaky(first) && (first.n === 1 || VP.scope?.selector?.args === first.args);
    return picked + `<p class="vp-h">${first ? esc(label) : opts.some(o => o.n) ? 'Все способы уже добавлены. Выберите другую кнопку.' : 'Нет совпадений. Обновите снимок.'}</p>
      <div class="vp-opts" role="radiogroup" aria-label="${esc(label)}">${opts.map((o, index) => {
        const f = vpFriendly(o.args);
        const known = have.has(o.args) || !o.n;
        const anchor = VP.scope?.selector?.args === o.args && (VP.scope.near || VP.scope.within);
        const many = !anchor && o.n > 1, shaky = vpShaky(o) || !o.n;
        const note = anchor ? t('trial.scope', {name:recScopeName(anchor)}) : !o.n ? 'Нет совпадений' : known ? t('how.uzhe_est') : o.dynamic ? 'Может измениться' : shaky ? t('vp.mozhet_sdvinutsya')
            : many ? t('vp.naydet_n', {n: o.n}) : 'Одно совпадение';
        const more = simplify && index === 1 ? `<details class="vp-more"><summary>${esc(t('trial.other_targets', {n:opts.length-1}))}</summary>` : '';
        return `${more}<label class="vp-opt ${o.args === VP.choice ? 'on' : ''} ${known ? 'off' : ''}"
            onmouseenter="vpMark('hov', vpChoiceMatches(this.dataset.args))" onmouseleave="vpMark('hov', [])"
            data-args="${esc(o.args)}">
          <input type="radio" name="vpOpt" ${o.args === VP.choice ? 'checked' : ''} ${known ? 'disabled' : ''}
            onchange="vpChoose(this)">
          ${recIcon(f.icon)}
          <span class="vp-opt-tx"><span>${esc(f.title)}</span><b>«${esc(f.value)}»</b></span>
          <span class="vp-opt-n ${shaky || many ? 'warn' : 'ok'}">${esc(note)}</span>
          ${o === first && !shaky && !many && !known && opts.some(a => vpShaky(a) || a.n !== 1) ? `<span class="vp-best">${esc(t('vp.luchshe'))}</span>` : ''}
        </label>`;
      }).join('')}${simplify ? '</details>' : ''}</div>`;
}
