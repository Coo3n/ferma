'use strict';

/* «Окна-помехи»: что ферма делает сама, когда шагу мешает окно.

   Правило — «окно → что делаем»: нажать кнопку на нём, «Назад» или
   запустить свою команду. Правила лежат на сервере по приложениям
   (guards/<пакет>.json) или для всех (global.json); в каждом сценарии
   приложения они срабатывают, когда шаг не нашёл свою кнопку. Для
   отдельного сценария их можно выключить (guards/scenarios_off.json).

   Где видно: подвал конструктора (popSideHtml), страница сценария
   (popScenarioLoad), карточка «ждёт решения» («Это мешающее окно»). */

const POP = {edit: null, scenRequest: 0, scenEpoch: 0, rulesOpen: new Set()};

/* ------------------------------------------------ слова для человека */

function popSelArgs(dict) {
    return Object.entries(dict || {}).map(([k, v]) => `${k}=${typeof v === 'number' ? v : JSON.stringify(String(v))}`).join(', ');
}

/* Системные кнопки известны по id: «permission allow button» человеку
   ничего не говорит, а «Разрешить» — то, что он видит на экране. */
function popKnownId(dict) {
    const id = String((dict && dict.resourceId) || '').split('/').pop();
    return {
        permission_allow_button: t('pop.id_razreshit'),
        permission_deny_button: t('pop.id_zapretit'),
        permission_allow_foreground_only_button: t('pop.id_pri_ispolzovanii'),
        permission_allow_one_time_button: t('pop.id_odin_raz'),
    }[id] || '';
}

function popWhat(dict) {
    return `«${popKnownId(dict) || vpFriendly(popSelArgs(dict)).value}»`;
}

function popWhenText(rule) {
    const first = ((rule.when && rule.when.any) || [])[0];
    return first ? popWhat(first) : rule.name;
}

function popActionText(action, rule) {
    if (!action) return '';
    const first = rule && ((rule.when && rule.when.any) || [])[0];
    if (action.click && first && popWhat(first) === popWhat(action.click)) return t('pop.nazhat_eyo_kratko');
    if (action.click) return t('pop.nazhat', {what: popWhat(action.click)});
    if (action.key) return action.key === 'back' ? t('pop.nazad') : action.key === 'home' ? t('pop.domoy')
        : t('pop.klavisha', {k: action.key});
    if (action.run) return t('pop.zapustit', {name: recScenName(action.run)});
    return '';
}

function popWhere(rule) {
    if (!rule.source) return 'Область не указана';
    return rule.source === 'global' ? t('pop.vse_prilozheniya') : recApp(rule.source).replace(/[«»]/g, '');
}

function popActKind(action) {
    return !action ? 'click' : action.key ? 'back' : action.run ? 'run' : 'click';
}

/* Команды и сценарии, которые можно запустить на окне: команды первыми. */
function popRunnable() {
    return (S.scenarios || []).filter(s => s.command || (s.editable && !s.template))
        .sort((a, b) => (b.command ? 1 : 0) - (a.command ? 1 : 0));
}

/* ------------------------------------------------------ строка правила */

function popRulesToggle(details) {
    if (!details.isConnected) return;
    const key = details.dataset.popRules;
    if (details.open) POP.rulesOpen.add(key);
    else POP.rulesOpen.delete(key);
}

function popRulesHtml(rules, key, visible = false) {
    if (!rules.length) return '';
    if (visible) return `<section class="pop-rules-visible" aria-label="${esc(t('pop.rules_count', {n: rules.length}))}">
      <ol class="pop-rules">${rules.map(popRuleRow).join('')}</ol>
    </section>`;
    const scopes = [...new Set(rules.map(popWhere))];
    return `<details class="pop-rules-disclosure" data-pop-rules="${esc(key)}"${POP.rulesOpen.has(key) ? ' open' : ''}
      ontoggle="popRulesToggle(this)">
      <summary>${esc(t('pop.rules_count', {n: rules.length}))}<small>${scopes.map(esc).join(' · ')}</small></summary>
      <ol class="pop-rules">${rules.map(popRuleRow).join('')}</ol>
    </details>`;
}

function popRuleRow(r) {
    const id = `${r.source}\u0000${r.name}`;
    const editing = POP.edit === id;
    /* Нет снимка (правило из коробки или старое) — макет кнопки с её
       надписью: узнаётся глазом так же, как вырезка, а не одинаковый значок. */
    const word = popWhenText(r).replace(/[«»]/g, '');
    const thumb = r.img ? `<img class="pop-thumb" src="${esc(r.img)}" alt="">`
        : `<span class="pop-thumb mock" aria-hidden="true">${recIcon('hand')}<span>${esc(word)}</span></span>`;
    return `<li class="pop-rule ${editing ? 'editing' : ''}">
      <div class="pop-line">
        ${thumb}
        <span class="pop-tx">
          <span class="pop-when">${esc(popWhenText(r))}</span>
          ${r.anchor ? `<span class="pop-anchor-caption">В окне «${esc(r.anchor.text || r.anchor.description)}»</span>` : ''}
          <span class="pop-act">${recIcon('right')}${esc(popActionText(r.action, r))}</span>
        </span>
        <span class="pop-where">${esc(popWhere(r))}</span>
        <button type="button" class="pop-ic" title="${esc(t('pop.izmenit'))}" aria-label="${esc(t('pop.izmenit'))}"
          onclick="popEditToggle(${esc(JSON.stringify(id))})">${recIcon('pencil')}</button>
        <button type="button" class="pop-ic danger" title="${esc(t('pop.udalit'))}" aria-label="${esc(t('pop.udalit'))}"
          onclick="popDelete(this, ${esc(JSON.stringify(r.name))}, '${esc(r.source === 'global' ? '' : r.source)}')">${recIcon('x')}</button>
      </div>
      ${editing ? popEditHtml(r) : ''}
    </li>`;
}

/* Правка на месте: что делать и где — те же переключатели, что при
   обучении, без второго окна. */
function popEditHtml(r) {
    const kind = POP.editAct || popActKind(r.action);
    const run = POP.editRun || (r.action && r.action.run) || '';
    const scope = POP.editScope || (r.source === 'global' ? 'all' : 'app');
    const pkg = r.source === 'global' ? (POP.lastPkg || '') : r.source;
    const pkgArg = r.source === 'global' ? '' : r.source;
    return `<div class="pop-edit">
      ${r.when?.any?.length === 1 && r.action?.click ? `<button type="button" class="sm" onclick="popReplace(${esc(JSON.stringify(r.name))}, ${esc(JSON.stringify(r.source))})">${recIcon('crosshair')}Выбрать другую кнопку</button>` : ''}
      ${popActSeg(kind, run, 'POP.editAct', 'POP.editRun', 'popRerender()')}
      ${popScopeSeg(scope, pkg, 'POP.editScope', 'popRerender()')}
      <div class="pop-edit-acts"><button class="sm" onclick="popEditToggle(null)">${esc(t('rec.otmena'))}</button>
        <button class="sm primary" onclick="popEditSave(${esc(JSON.stringify(r.name))}, '${esc(pkgArg)}')">${esc(t('pop.sohranit_izm'))}</button></div>
    </div>`;
}

/* Переключатели «что делать» и «где» — одна разметка для обучения и правки. */
function popActSeg(kind, run, kindVar, runVar, after) {
    const cmds = popRunnable();
    const btn = (k, label) => `<button type="button" role="radio" aria-checked="${kind === k}"
        onclick="${kindVar}='${k}';${after}">${esc(label)}</button>`;
    return `<div class="pop-field"><span class="pop-lbl">${esc(t('pop.chto_delat'))}</span>
      <div class="pop-seg" role="radiogroup">${btn('click', t('pop.nazhat_eyo'))}${btn('back', t('pop.nazad_kratko'))}${cmds.length ? btn('run', t('pop.komanda')) : ''}</div>
      ${kind === 'run' && cmds.length ? `<select class="pop-run" onchange="${runVar}=this.value">${cmds.map(c =>
        `<option value="${esc(c.key)}" ${c.key === run ? 'selected' : ''}>${esc(c.name)}${c.command ? '' : ' · ' + esc(t('pop.stsenariy'))}</option>`).join('')}</select>` : ''}
    </div>`;
}

function popScopeSeg(scope, pkg, scopeVar, after) {
    const btn = (k, label) => `<button type="button" role="radio" aria-checked="${scope === k}"
        onclick="${scopeVar}='${k}';${after}">${esc(label)}</button>`;
    return `<div class="pop-field"><span class="pop-lbl">${esc(t('pop.gde'))}</span>
      <div class="pop-seg" role="radiogroup">${pkg ? btn('app', t('pop.tolko_v', {app: recApp(pkg).replace(/[«»]/g, '')})) : ''}${btn('all', t('pop.vse_prilozheniya'))}</div>
    </div>`;
}

function popEditToggle(id) {
    POP.edit = POP.edit === id ? null : id;
    POP.editAct = POP.editRun = POP.editScope = null;
    popRerender();
}

function popRerender() {
    if ($('vpSide') && $('modal').classList.contains('on')) vpRender();
    if (window.recSchemeSideLoad && $('recSide') && $('recSide').open) recSchemeSideLoad();
    if (POP.scenKey && $('scPopups') && S.view === 'scen') popScenarioLoad(POP.scenKey);
}

async function popEditSave(name, package_) {
    const rule = (POP.rules || []).find(r => r.name === name && (r.source === 'global' ? '' : r.source) === package_);
    if (!rule) return;
    const kind = POP.editAct || popActKind(rule.action);
    const first = ((rule.when && rule.when.any) || [])[0];
    const run = POP.editRun || (rule.action && rule.action.run) || (popRunnable()[0] || {}).key;
    const action = kind === 'back' ? {key: 'back'} : kind === 'run' ? {run}
        : (rule.action && rule.action.click ? rule.action : {click: first});
    const scope = POP.editScope || (rule.source === 'global' ? 'all' : 'app');
    const to = scope === 'all' ? '' : (package_ || POP.lastPkg || '');
    try {
        await api('/api/detours/rules', {method: 'PUT', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({name, package: package_, action, to_package: to})});
        POP.edit = null;
        toast(t('pop.izmeneno'), 'ok');
        popRerender();
    } catch (e) {
        toast(e.message, 'bad');
    }
}

async function popDelete(btn, name, package_) {
    if (!armConfirm(btn, t('pop.udalit_tochno'))) return;
    try {
        await api(`/api/detours/rules?name=${encodeURIComponent(name)}&package=${encodeURIComponent(package_)}`, {method: 'DELETE'});
        toast(t('pop.udaleno'), 'ok');
        popRerender();
    } catch (e) {
        toast(e.message, 'bad');
    }
}

/* ---------------------------------------- подсказка по встреченному окну */

/* Встреченное окно с кнопкой «Не сейчас / Позже / Закрыть…» — правило
   подсказка для выбора, а не повод записать правило по одному слову. */
const POP_CLOSE_WORDS = /^(не сейчас|позже|закрыть|пропустить|отмена|нет,? спасибо|понятно|ок|ok|close|skip|not now|later|cancel|no,? thanks|got it|dismiss)$/i;

function popSuggest(o) {
    const word = (o.texts || []).find(x => POP_CLOSE_WORDS.test(String(x).trim()));
    return word ? String(word).trim() : '';
}

/* ------------------------------------------------------- подвал конструктора */

function popSideHtml(карта, package_) {
    POP.rules = карта.rules || [];
    POP.lastPkg = package_ || '';
    const gaps = карта.obstacles || [];
    POP.gaps = gaps;
    POP.gapIcon = `<span class="pop-thumb ic-only warn">${recIcon('alert')}</span>`;
    const gapRow = o => {
        const {title} = schObstacleLabel(o);
        const word = popSuggest(o);
        return `<li class="pop-rule pop-gap"><div class="pop-line">
          ${o.job ? `<img class="pop-thumb shot" alt="" loading="lazy" src="/api/jobs/${esc(o.job)}/artifacts/${encodeURIComponent(popGapShot(o))}"
              onerror="this.outerHTML=POP.gapIcon">` : POP.gapIcon}
          <span class="pop-tx"><span class="pop-when">${esc(title)}</span>
            <span class="pop-act dim">${esc(word ? t('pop.pohozhe', {word}) : t('pop.vstrech', {n: o.hits}))}</span></span>
          <button type="button" class="sm" onclick="${o.job ? `popTeachGap(${gaps.indexOf(o)})`
              : `popNew(${esc(JSON.stringify(o.package || package_ || ''))})`}">${esc(t('pop.nauchit'))}</button>
        </div></li>`;
    };
    return `<div class="pop">
      <div class="pop-head ${POP.rules.length ? '' : 'pop-empty-guide'}">
        ${POP.rules.length ? '' : '<img src="assets/illustrations/farm-ready.png" width="64" height="64" alt="">'}
        <div><strong>${POP.rules.length ? esc(t('pop.rules_count', {n: POP.rules.length})) : 'Правил пока нет'}</strong><p>${POP.rules.length ? 'Ферма обработает эти окна во время сценария.' : 'Покажите, какую кнопку нажимать в знакомом окне.'}</p></div>
        <button type="button" class="sm primary" onclick="popNew('${esc(package_ || '')}')">${recIcon('plus')}Добавить правило</button>
      </div>
      ${POP.rules.length ? popRulesHtml(POP.rules, `editor:${typeof REC !== 'undefined' ? REC.edit?.key || '' : ''}:${package_ || ''}`, true)
        : ''}
      ${gaps.length ? `<h5 class="pop-sub">${esc(t('pop.vstrechalis'))}</h5><ul class="pop-rules">${gaps.map(gapRow).join('')}</ul>` : ''}
    </div>`;
}

/* ------------------------------------------------------- страница сценария */

async function popScenarioLoad(key) {
    if (window.situationRulesLoad && $('scSituations')) {
        $('scSituations').hidden = false;
        situationRulesLoad(key, '', 'scSituations');
    }
    const box = $('scPopups');
    if (!box || S.scenario !== key) return;
    if (POP.scenKey !== key) POP.scenEpoch++;
    POP.scenKey = key;
    const request = ++POP.scenRequest;
    const current = () => request === POP.scenRequest && POP.scenKey === key
        && S.scenario === key && $('scPopups') === box;
    let info;
    try {
        info = await api('/api/detours/scenario/' + encodeURIComponent(key));
    } catch (e) {
        if (current()) box.hidden = true;
        return;
    }
    if (!current()) return;
    POP.rules = info.rules || [];
    POP.lastPkg = (info.packages || [])[0] || '';
    if (window.situationRulesLoad && $('scSituations')) situationRulesLoad(key, POP.lastPkg, 'scSituations');
    box.hidden = !POP.rules.length;
    if (box.hidden) {
        setHTML(box, '');
        return;
    }
    setHTML(box, `<div class="pop pop-scen">
      <div class="pop-head">
        <div><b>${esc(t('pop.zagolovok'))}</b>
          <p>${esc(t('pop.ob_etom'))}</p>
          <p>${esc(info.off ? t('pop.vyklyucheny') : t('pop.v_etom', {n: POP.rules.length}))}</p></div>
        <button type="button" class="live-switch sm ${info.off ? '' : 'on'}" role="switch" aria-checked="${!info.off}"
          onclick="popScenarioToggle('${esc(key)}', ${!info.off})"><span class="sw" aria-hidden="true"></span>${esc(t('pop.zakryvat_sami'))}</button>
      </div>
      ${popRulesHtml(POP.rules, `scenario:${key}`)}
    </div>`);
}

async function popScenarioToggle(key, off) {
    const box = $('scPopups'), epoch = POP.scenEpoch;
    const current = () => POP.scenEpoch === epoch && POP.scenKey === key
        && S.scenario === key && $('scPopups') === box;
    if (!box || !current()) return;
    try {
        await post('/api/detours/scenario/' + encodeURIComponent(key), {off});
        if (!current()) return;
        toast(off ? t('pop.vyklyucheny_toast') : t('pop.vklyucheny_toast'), 'ok');
        await popScenarioLoad(key);
    } catch (e) {
        if (current()) toast(e.message, 'bad');
    }
}

/* --------------------------------------------- «Научить новое окно» */

/* Сохраняем исходные индексы target и selectorNode в полном снимке.
   Выбирать кнопку и отличительный текст можно только в верхнем окне. */
function popWindowNodes(nodes) {
    const top = nodes.find(n => n.modalRoot != null)?.modalRoot;
    return top == null ? nodes : nodes.filter(n => n.modalRoot === top);
}

const POP_COMMON = /^(?:о[кk]|o[kк]|да|нет|закрыть|х|x|×|yes|no|close|cancel|отмена|назад|back|далее|next|готово|done)$/i;

function popTargetOptions(v, node) {
    if (!node) return [];
    const all = v.dump.nodes;
    const source = all[node.selectorNode] || node;
    const options = [];
    for (const opt of vpOptions(node, all)) {
        const sel = repairParseSel(opt.args);
        // Номер совпадения и частичный текст меняются при появлении новой строки.
        if (!sel || !Object.keys(sel).every(key => ['text','description','resourceId','className','packageName'].includes(key)
            && typeof sel[key] === 'string' && sel[key].length <= 300)) continue;
        const hits = v.popupNodes.filter(n => Object.entries(sel).every(([key, value]) =>
            (key === 'className' ? n.class : key === 'packageName' ? n.package : n[key]) === value));
        if (!hits.includes(source)) continue;
        const unstable = !!(vpShaky(opt) || (sel.resourceId && source.idObfuscated)
            || (sel.text && source.textDynamic) || (sel.description && source.descriptionDynamic)
            || !(sel.text || sel.description || sel.resourceId));
        const rank = (hits.length !== 1 ? 10 : 0) + (unstable ? 4 : 0) + (sel.text ? 0 : sel.description ? 1 : 2);
        options.push({...opt, n:hits.length, hits, unstable, rank});
    }
    return options.sort((a,b) => a.rank - b.rank);
}

function popAnchorOptions(v, node) {
    const all = v.dump.nodes, pkg = node.package || v.dump.package || POP.pkg;
    const rows = v.popupNodes.filter(n => (n.package || v.dump.package || POP.pkg) === pkg);
    const counts = {text:new Map(), description:new Map()};
    for (const n of rows) for (const key of Object.keys(counts)) {
        if (n[key]) counts[key].set(n[key], (counts[key].get(n[key]) || 0) + 1);
    }
    const labels = new Set([node.text, node.description]);
    const choices = [];
    for (const n of [...rows].sort((a,b) => Number(!!a.clickable) - Number(!!b.clickable))) {
        if (n === node || n === all[node.selectorNode] || all[n.target] === node
            || n.keyboard || n.password || n.inputField || n.publicationStamp) continue;
        for (const key of ['text','description']) {
            const value = n[key];
            if (!value?.trim() || value.length > 300 || n[key+'Dynamic'] || labels.has(value)
                || POP_COMMON.test(value.trim()) || !/\p{L}/u.test(value) || counts[key].get(value) !== 1) continue;
            choices.push({[key]:value});
            labels.add(value);
            break;
        }
    }
    return choices;
}

function popCheck(v) {
    const option = v.options?.find(o => o.args === v.choice);
    const pkg = v.node?.package || v.dump?.package || POP.pkg;
    const source = v.dump?.nodes?.[v.node?.selectorNode] || v.node;
    const required = !!option?.unstable || !!v.opts?.original?.anchor ||
        (v.node?.modalRoot != null && v.popupAnchors?.length > 0 && /^(применить|apply|продолжить|continue|подтвердить|confirm)$/i.test(source?.text || source?.description || '')) || [source?.text, source?.description].some(x => POP_COMMON.test((x || '').trim()));
    const anchor = v.popupAnchors?.includes(v.popupAnchor) ? v.popupAnchor : null;
    let reason = '';
    if (!option || option.n !== 1) reason = 'Выберите способ, который находит только одну кнопку.';
    else if (!pkg && POP.scope !== 'all') reason = 'Приложение не определено. Обновите снимок или явно выберите все приложения.';
    else if (required && !anchor) reason = v.popupAnchors?.length
        ? 'Выберите ещё одну надпись, чтобы не нажать такую же кнопку в другом окне.'
        : 'Не нашли отличительную надпись. Обновите снимок или выберите другую кнопку.';
    return {reason, anchor, required, pkg};
}

function popAnchorChange(index) {
    if (POP.saving?.token === VP.token) return;
    VP.popupAnchor = VP.popupAnchors[Number(index)] || null;
    const note = $('popRuleHint');
    if (note) note.textContent = popCheck(VP).reason;
    $('mActs').innerHTML = VP.opts.acts(VP);
}

function popChooseAgain() {
    if (POP.saving?.token === VP.token) return;
    const selected = VP.list.indexOf(VP.node);
    vpPick(null);
    const side = $('vpSide');
    const card = side?.querySelectorAll('.pop-pick-button')[selected];
    (card || side?.querySelector('input,button'))?.focus();
}

function popReplace(name, source) {
    const rule = POP.rules.find(r => r.source === source && r.name === name);
    if (!rule) return;
    popNew(source === 'global' ? POP.lastPkg : source, null, rule);
}

function popNew(package_, serial, original = null) {
    if (!serial && !S.active) return pickPhone(t('situations.choose_phone'), chosen => popNew(package_, chosen, original));
    Object.assign(POP, {pkg: package_ || '', act: original ? popActKind(original.action) : 'click',
        run: original?.action.run || '', scope: original?.source === 'global' ? 'all' : 'app'});
    vpOpen({
        title: original ? 'Заменить кнопку правила' : t('pop.novoe'),
        context: 'popup-rule', original, fromSide: !!document.querySelector('#recSide'),
        serial,
        mode: 'element',
        side: v => popChoiceHtml(v) + (v.choice ? `<div class="pop-form">
            ${popActSeg(POP.act, POP.run, 'POP.act', 'POP.run', 'vpRender()')}
            ${popScopeSeg(POP.scope, popCheck(v).pkg, 'POP.scope', 'vpRender()')}</div>` : ''),
        acts: v => `<span class="sp"></span><button class="sm" onclick="closeModal()">${esc(t('rec.otmena'))}</button>
            ${v.choice ? `<button class="primary" onclick="popSave()" aria-describedby="popRuleHint" ${POP.saving?.token === v.token || popCheck(v).reason ? 'disabled' : ''}>${esc(POP.saving?.token === v.token ? t('pult.sohranyayu') : original ? t('pop.sohranit_izm') : t('pop.sohranit'))}</button>` : ''}`,
    });
}

function popChoiceHtml(v) {
    if (v.node && v.choice) {
        const {reason, required} = popCheck(v);
        const choices = v.popupAnchors || [];
        return `<div class="pop-target-head"><strong>Как узнать окно</strong>
          <button type="button" class="sm ghost" onclick="popChooseAgain()">Выбрать другую кнопку</button></div>
          ${vpChoiceHtml(t('pop.uznavat_po'))}
          ${POP.act === 'click' && v.node.clickable !== true ? '<label class="kb"><input id="popTargetCheck" type="checkbox"> Я проверил на экране, что этот элемент можно нажать</label>' : ''}
          ${choices.length ? `<label class="pop-anchor">Как отличить это окно
            <select id="popAnchor" onchange="popAnchorChange(this.value)" aria-describedby="popRuleHint" ${required ? 'required' : ''}>
              <option value="-1">${required ? 'Выберите надпись в окне' : 'Только кнопка'}</option>
              ${choices.map((a,i)=>`<option value="${i}" ${v.popupAnchor === a ? 'selected' : ''}>${esc(a.text || a.description)}</option>`).join('')}
            </select></label>` : ''}
          <p id="popRuleHint" role="status">${esc(reason)}</p>`;
    }
    const art = '<img class="pop-guide-art" src="assets/illustrations/popup-guide.png" width="104" height="104" alt="">';
    if (v.list?.length) return `<div class="pop-pick-guide"><div class="pop-guide-intro">${art}<div>
      <h3>${v.node ? 'Выберите другую кнопку' : 'Выберите кнопку на снимке'}</h3>
      <p>${v.node ? 'Этот элемент не подходит для правила. Нажмите другую кнопку или выберите её ниже.' : 'В списке есть и обычные надписи. Проверьте место нажатия.'}</p>
      </div></div>${v.list.length > 6 ? '<input class="pop-pick-search" type="search" placeholder="Найти кнопку" aria-label="Найти кнопку" oninput="popPickFilter(this.value)">' : ''}
      <div class="pop-pick-buttons" role="group" aria-label="Элементы на экране">${v.list.map((node, i) =>
        `<button type="button" class="pop-pick-button" onclick="vpPick(VP.list[${i}])">${recIcon('hand')}<span>${esc((node.selectorNode != null ? vpLabel(node, v.dump) : recNodeLabel(node)) || t('how.element'))}${node.clickable === true ? ' · кнопка' : ' · сверить'}</span>${recIcon('right')}</button>`).join('')}</div>
      <p class="pop-pick-none" hidden>Кнопка не найдена. Попробуйте другое название.</p></div>`;
    return `<div class="pop-pick-guide" role="status"><div class="pop-guide-intro">${art}<div><h3>Кнопки пока не найдены</h3>
      <p>Откройте нужное окно на телефоне и обновите снимок.</p></div></div>
      <button class="primary" onclick="vpOpen({...VP.opts, serial: VP.serial})">${recIcon('refresh')}Обновить снимок</button></div>`;
}

function popPickFilter(query) {
    const buttons = [...document.querySelectorAll('.pop-pick-button')];
    const value = query.trim().toLocaleLowerCase();
    buttons.forEach(button => { button.hidden = !button.textContent.toLocaleLowerCase().includes(value); });
    const empty = document.querySelector('.pop-pick-none');
    if (empty) empty.hidden = buttons.some(button => !button.hidden);
}

async function popSave() {
    const token = VP.token, side = $('vpSide');
    const current = () => VP.token === token && side?.isConnected
        && $('vpSide') === side && $('modal').classList.contains('on');
    if (!current() || POP.saving?.token === token) return;
    if (POP.act === 'click' && $('popTargetCheck')?.checked === false) {
        $('popTargetCheck').focus();
        return toast('Проверьте место нажатия и подтвердите выбор.', 'bad');
    }
    const check = popCheck(VP);
    if (check.reason) return toast(check.reason, 'bad');
    const when = repairParseSel(VP.choice);
    if (!when) return;
    // Фиксируем выбранное правило до вырезки: за время await picker может смениться.
    const node = VP.node;
    const name = (vpLabel(node, VP.dump) || t('pop.okno')).replace(/^«(.*)»$/, '$1');
    const run = POP.run || (popRunnable()[0] || {}).key;
    const action = POP.act === 'back' ? {key: 'back'} : POP.act === 'run' ? {run} : {click: when};
    const pkg = POP.scope === 'all' ? '' : check.pkg;
    const {original, fromSide} = VP.opts;
    const context = {serial: VP.serial, scenario: REC.edit?.key || '', package: pkg};
    const saving = {token};
    POP.saving = saving;
    const picker = side.closest?.('.vp-popup-rule');
    if (picker) picker.inert = true;
    vpRender();
    try {
        const img = node ? await vpCrop(node, 1.2) : '';
        if (!current()) return;
        const body = {when:[when], action, img};
        const r = original
            ? await api('/api/detours/rules', {method:'PUT', headers:{'Content-Type':'application/json'},
                body:JSON.stringify({...body, name:original.name, package:original.source === 'global' ? '' : original.source,
                    to_package:pkg, anchor:check.anchor, expected_when:original.when.any,
                    expected_action:original.action, expected_anchor:original.anchor || null})})
            : await post('/api/detours/rules', {...body, package:pkg, name, ...(check.anchor ? {anchor:check.anchor} : {})});
        if (!current()) return;
        POP.context = context;
        POP.edit = null;
        closeModal();
        toast(original ? t('pop.izmeneno') : t('pop.sohraneno', {name: r.name}), 'ok');
        if (fromSide && S.view === 'device' && S.active === context.serial) recSideOpen();
        else popRerender();
    } catch (e) {
        if (current()) toast(e.message, 'bad');
    } finally {
        // Старый ответ не разблокирует и не перерисовывает новое сохранение.
        if (POP.saving === saving) {
            POP.saving = null;
            if (picker) picker.inert = false;
            if (current()) vpRender();
        }
    }
}

/* ------------------------------------- «Научить» по встреченному окну */

/* Снимок того экрана из запуска, где он встретился: obstacle.json — кадр
   падения, obstacle_escaped_NN.json — кадр обхода вслепую с тем же номером. */
function popGapShot(o) {
    return /^obstacle_escaped_\d+\.json$/.test(o.file || '') ? o.file.replace('.json', '.jpg') : '99_failure.jpg';
}

async function popTeachGap(i) {
    const o = (POP.gaps || [])[i];
    if (!o || !o.job) return;
    const request = POP.teachRequest = (POP.teachRequest || 0) + 1;
    $('mTitle').textContent = t('pop.okno_meshalo');
    $('mBody').innerHTML = `<p role="status">${esc(t('common.loading'))}</p>`;
    $('mActs').innerHTML = '';
    const pending = $('mBody').firstElementChild;
    const current = () => request === POP.teachRequest && $('modal').classList.contains('on')
        && $('mBody').firstElementChild === pending;
    modalSheet('wide');
    openModal();
    let job = null;
    try {
        job = await api('/api/jobs/' + encodeURIComponent(o.job));
    } catch (e) { /* запуск могли удалить — снимка не будет, учить всё равно можно */ }
    if (!current()) return;
    const shot = popGapShot(o);   // файл берём прямо по имени: запуска в журнале может уже не быть
    const {title} = schObstacleLabel(o);
    const texts = (o.texts || []).slice(0, 8);
    POP.noShot = `${recIcon('image')}<p>${esc(t('pop.snimka_net'))}</p>`;
    $('mTitle').textContent = t('pop.okno_meshalo');
    $('mBody').innerHTML = `<div class="vp">
        <div class="vp-shot"><img class="pop-gap-shot" src="/api/jobs/${esc(o.job)}/artifacts/${encodeURIComponent(shot)}" alt=""
              onerror="this.replaceWith(Object.assign(document.createElement('div'), {className: 'vp-empty', innerHTML: POP.noShot}))"></div>
        <div class="vp-side">
          <div><b class="pop-gap-title">${esc(title)}</b>
            <p class="how-note">${esc(t('pop.vstrech', {n: o.hits}))}${job ? ' · ' + esc(job.device_name || '') : ''}</p></div>
          ${texts.length ? `<p class="vp-h">${esc(t('pop.na_ekrane_bylo'))}</p>
            <div class="pop-words">${texts.map(x => `<span>${esc(x)}</span>`).join('')}</div>` : ''}
          <p class="vp-h">${esc(t('pop.kak_nauchit'))}</p>
          <button type="button" class="pop-way" onclick="closeModal();popNew('${esc(o.package || '')}', ${job ? `'${esc(job.serial)}'` : 'undefined'})">
            ${recIcon('crosshair')}<span><b>${esc(t('pop.way_knopka_t'))}</b><small>${esc(t('pop.way_knopka'))}</small></span></button>
          <button type="button" class="pop-way" onclick="closeModal();${job?.status === 'held' && Number.isFinite(job.held_at) && window.situationTeach
              ? `situationTeach('${esc(o.job)}',${job.held_at})` : `teachDetour('${esc(o.job)}', '${esc(o.file || '')}')`}">
            ${recIcon('record')}<span><b>${esc(job?.status === 'held' && window.situationTeach ? t('situations.show_actions') : t('pop.way_kliki_t'))}</b><small>${esc(t('pop.way_kliki'))}</small></span></button>
          <button type="button" class="pop-way quiet" onclick="popIgnoreGap(${esc(JSON.stringify({job: o.job, file: o.file || ''}))})">
            ${recIcon('check')}<span><b>${esc(t('pop.way_ne_pomeha_t'))}</b><small>${esc(t('pop.way_ne_pomeha'))}</small></span></button>
        </div>
      </div>`;
}

async function popIgnoreGap(o) {
    if (!o || !o.job) return;
    const body = $('mBody').firstElementChild, request = POP.teachRequest;
    const current = () => request === POP.teachRequest && $('modal').classList.contains('on')
        && $('mBody').firstElementChild === body;
    if (!current()) return;
    try {
        await post('/api/detours/obstacles/ignore', {job: o.job, file: o.file});
        if (!current()) return;
        closeModal();
        toast(t('pop.ubrano'), 'ok');
        popRerender();
    } catch (e) {
        if (current()) toast(e.message, 'bad');
    }
}
