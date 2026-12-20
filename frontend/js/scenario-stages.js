'use strict';

/* Этап — непрерывная группа целых блоков. Режим отображения не входит в историю. */
const STAGES = {flat: false, closed: new Set()};

function stageUnits() {
    const groups = [];
    for (let at = 0; at < REC.steps.length;) {
        const first = REC.steps[at];
        const steps = first.args?.pair_id ? blockPairGroup(first) : blockOf(first);
        const prev = groups.at(-1);
        if (!prev || prev.meta?.id !== first.stage?.id) {
            groups.push({meta: first.stage, start: at, steps: []});
        }
        groups.at(-1).steps.push(...steps);
        at += steps.length;
    }
    return groups;
}

function stageDisplayName(group, multiple) {
    if (group.meta?.title) return group.meta.title;
    if (!multiple) return 'Действия на телефоне';
    if (group.steps.every(s=>s.kind==='type')) return 'Ввод текста';
    if (group.steps.every(s=>s.kind==='sleep')) return 'Паузы';
    return 'Другие действия';
}

function stageRows() {
    const raw = () => REC.steps.map(recRow).join('');
    if (REC.teach || REC.situationSession || REC.situationRuleEdit) return raw();
    const groups = stageUnits();
    const multiple = groups.length > 1;
    if (!groups.length) return raw();
    const flat = multiple && STAGES.flat;
    const toolbar = `<div class="stage-bar stage-structure">
        <small>${esc(t('editor.stage_count',{n:groups.length}))} · ${esc(recStepsCount(REC.steps.length))}</small>
        ${flat ? `<button class="sm ghost" onclick="stageToggle(false)">${recIcon('layers')} ${esc(t('editor.grouped'))}</button>` :
            `<button class="sm ghost" onclick="stageArrange()" aria-haspopup="dialog">${recIcon('layers')}
                ${esc(multiple || groups[0].meta || REC.steps.length===1 ? t('stage.edit') : t('stage.divide'))}</button>`}
    </div>`;
    if (flat) return toolbar + raw();
    return toolbar + groups.map(({steps, start}, i) => {
        const id = steps[0].id;
        const closed = STAGES.closed.has(steps[0].uid || id) && !steps.some(s => s.id === REC.open || REC.sel.has(s.id));
        const title = stageDisplayName(groups[i],multiple);
        return `<div class="stage-heading">
            <button class="sm ghost stage-fold" aria-expanded="${!closed}" onclick="stageFold(${i})">
            ${recIcon(closed ? 'right' : 'down')}<b>${i+1}. ${esc(title)}</b><span>${steps.length === 1 ? 'шаг ' + (start + 1) : 'шаги ' + (start + 1) + '–' + (start + steps.length)}</span></button>
            <button class="sm ghost" onclick="stageActions(${i})" aria-label="${esc(t('capture.stage_menu',{n:i+1}))}" aria-haspopup="dialog">${recIcon('more')}</button>
        </div>` + (closed ? '' : steps.map((step,k) => recRow(step,start+k)).join(''));
    }).join('');
}
function stageActions(index) {
    const groups=stageUnits(), group=groups[index];
    if(!group)return;
    const canCompare=S.active && group.steps.some(s=>s.window_key);
    $('mTitle').textContent=stageDisplayName(group,groups.length>1);
    $('mBody').innerHTML=`<div class="capture-stage-menu">
        ${canCompare?`<button class="ghost" data-op="compare">${recIcon('phone')} ${esc(t('capture.compare'))}</button><p role="status"></p>`:''}
        <button class="ghost" data-op="arrange">${recIcon('layers')} ${esc(t('stage.edit'))}</button>
        <button class="ghost" data-op="rename">${recIcon('pencil')} ${esc(t('capture.rename'))}</button>
        ${groups.length>1?`<button class="ghost" data-op="flat">${recIcon('list-checks')} ${esc(t('editor.flat'))}</button>`:''}
        <button class="ghost" data-op="copy">${recIcon('copy')} ${esc(t('capture.duplicate'))}</button>
        ${index>0?`<button class="ghost" data-op="up">↑ ${esc(t('capture.up'))}</button>`:''}
        ${index<groups.length-1?`<button class="ghost" data-op="down">↓ ${esc(t('capture.down'))}</button>`:''}
    </div>`;
    $('mActs').replaceChildren();
    const menu=$('mBody').firstElementChild;
    menu.onclick=e=>{
        const op=e.target.closest('button')?.dataset.op;
        if(!op)return;
        if(stageUnits()[index]?.steps[0]!==group.steps[0])return closeModal();
        if(op==='compare')return videoCompare(index,menu.querySelector('p'));
        if(op==='arrange')return stageArrange(group.start);
        if(op==='flat'){closeModal();return stageToggle(true);}
        if(op==='rename')return stageGroup(index);
        closeModal();
        if(op==='copy')stageCopy(index);
        else stageMove(index,op==='up'?-1:1);
    };
    openModal();
}
function stageToggle(flat) {
    STAGES.flat = flat;
    STAGES.closed.clear();
    recRender();
}
function stageFold(index) {
    const steps = stageUnits()[index].steps;
    const key = steps[0].uid || steps[0].id;
    if (STAGES.closed.has(key)) STAGES.closed.delete(key);
    else {
        if (steps.some(s => REC.sel.has(s.id))) return toast('Снимите выделение внутри этапа');
        if (steps.some(s => s.id === REC.open)) REC.open = null;
        STAGES.closed.add(key);
    }
    recRender();
}
// Перемещение внутри списка наследует этап внешнего блока назначения.
// Применяем только после проверки вложенности и пар «Если / иначе».
function stageAdopt(steps, target) {
    const root = blockChain(target).at(-1);
    const meta = (root == null ? target : recFind(root))?.stage;
    for (const step of steps) {
        if (meta) step.stage = {...meta};
        else delete step.stage;
    }
}

function stageSelection(ids) {
    const selected = new Set(ids);
    for (const step of REC.steps) {
        if (selected.has(step.id) && blockIsHead(step))
            recWhole(step).forEach(item => selected.add(item.id));
    }
    const steps = REC.steps.filter(item => selected.has(item.id));
    if (steps.some(item => item.parent != null && !selected.has(item.parent))) return [];
    return steps;
}

// В отличие от броска под заголовком блока, перенос в конец этапа всегда
// сохраняет верхний уровень, даже когда его последний шаг внутри цикла.
function stageTransfer(steps, group, first) {
    const moved = new Set(steps);
    const stay = group.steps.filter(item => !moved.has(item));
    if (!stay.length) return false;
    const rest = REC.steps.filter(item => !moved.has(item));
    const at = first ? rest.indexOf(stay[0]) : rest.indexOf(stay.at(-1)) + 1;
    rest.splice(at,0,...steps);
    stageAdopt(steps,stay[0]);
    REC.steps = rest;
    return true;
}

function stageGroup(index, stepId) {
    const groups = stageUnits(), group = groups[index];
    const ids = stepId == null ? REC.sel : [stepId];
    const steps = group?.steps || stageSelection(ids);
    if (!steps.length) return toast(t('stage.selections'),'bad');
    const at = REC.steps.indexOf(steps[0]);
    const moved = new Set(steps);
    const adjacent = steps.every((s,k) => REC.steps[at+k] === s);
    const choices = group || groups.length < 2 ? [] : groups.flatMap((part,i) =>
        part.steps.some(s => moved.has(s)) ? [] :
        [`<option value="${i}">${i+1}. ${esc(stageDisplayName(part,true))}</option>`]);
    if (!adjacent && !choices.length) return toast(t('stage.selections'),'bad');
    const serial = S.active;
    const before = REC.steps.slice();
    const signature = () => JSON.stringify(REC.steps.map(s => [s.parent,s.args?.pair_id,s.stage]));
    const revision = signature();
    const range = !adjacent ? recStepsCount(steps.length) : steps.length===1 ? t('stage.pick',{n:at+1})
        : t('stage.count',{a:at+1,b:at+steps.length});
    $('mTitle').textContent = group ? t('capture.rename') : t('stage.group') + ' · ' + range;
    $('mBody').innerHTML = `<div class="stage-transfer">
        ${choices.length ? `<label>Куда перенести<select id="stageTarget">
            ${choices.join('')}${adjacent ? '<option value="new">Новый этап</option>' : ''}</select></label>
            <label id="stagePlace">Позиция<select id="stagePosition">
                <option value="end">В конец этапа</option><option value="start">В начало этапа</option>
            </select></label>` : ''}
        <label id="stageTitleBox">${group ? esc(range) : 'Название нового этапа'}
            <input id="stageTitle" maxlength="100" placeholder="${esc(t('stage.example'))}" value="${esc(group?.meta?.title || '')}"></label>
        ${!group && steps.some(blockIsHead) ? `<small>${esc(t('stage.block'))}</small>` : ''}
        </div>`;
    $('mActs').innerHTML = `<button onclick="closeModal()">${esc(t('stage.cancel'))}</button><button class="primary" id="stageApply"></button>`;
    const select = choices.length ? $('stageTarget') : null, apply = $('stageApply');
    const input = $('stageTitle');
    const isMove = () => !!select && select.value !== 'new';
    function update() {
        $('stageTitleBox').hidden = isMove();
        if (select) $('stagePlace').hidden = !isMove();
        apply.textContent = isMove() ? 'Перенести' : t('stage.apply');
    }
    if (select) select.onchange=()=>{update();if (!isMove()) input.focus();};
    update();
    input.onkeydown=ev=>{if(ev.key==='Enter'&&!ev.isComposing){ev.preventDefault();apply.click();}};
    apply.onclick = () => {
        if (apply !== $('stageApply') || apply.disabled) return;
        if (serial !== S.active || REC.steps.length !== before.length
            || before.some((s,i) => REC.steps[i] !== s) || signature() !== revision)
            return toast(t('stage.changed'), 'bad');
        if (isMove()) {
            const dest = groups[Number(select.value)];
            if (!dest || !stageTransfer(steps,dest,$('stagePosition').value === 'start')) return;
        } else {
            const title = input.value.trim();
            if (!title) {
                input.focus();
                return toast(t('stage.empty'),'bad');
            }
            const id = group?.meta?.id || recStepUid();
            steps.forEach(s => s.stage = {id, title});
            const used = new Set();
            for (const part of stageUnits()) {
                if (!part.meta) continue;
                const key = used.has(part.meta.id) ? recStepUid() : part.meta.id;
                used.add(key);
                part.steps.forEach(s => s.stage = {id:key, title:part.meta.title});
            }
        }
        apply.disabled = true;
        stageFinish();
        if (typeof stepReveal === 'function') stepReveal(steps[0],true,true);
    };
    openModal();
    if (select) select.focus();
    else input.select();
}
function stageMove(index, delta) {
    const groups = stageUnits(), other = index + delta;
    if (!groups[other]) return;
    [groups[index], groups[other]] = [groups[other], groups[index]];
    REC.steps = groups.flatMap(g => g.steps);
    recRender(); recSave();
}
function stageCopy(index) {
    const {meta,steps,start} = stageUnits()[index];
    if (steps.some(s => (REC.situations || []).some(r => r.step_uid && r.step_uid === s.uid)))
        return toast('Этап связан с правилами. Сначала проверьте привязки в «Знакомых ситуациях».', 'bad');
    const id = recStepUid(), title = (meta?.title || 'Действия').slice(0,91) + ' · копия';
    const map = new Map(), params = new Map();
    const copies = steps.map(s => {
        const copy = stCopyOf(s);
        copy.stage = {id,title};
        map.set(s.id,copy.id);
        if (s.param && Object.hasOwn(REC.params,s.param)) {
            if (!params.has(s.param)) {
                let key, n = 1;
                do key = s.param.slice(0,22) + '_copy_' + n++; while (key in REC.params);
                REC.params[key] = {...REC.params[s.param]};
                params.set(s.param,key);
            }
            copy.param = params.get(s.param);
        }
        return copy;
    });
    copies.forEach((s,i) => s.parent = map.get(steps[i].parent) ?? null);
    REC.steps.splice(start + steps.length,0,...copies);
    recRender(); recSave();
}

// A row is one top-level action including its branches. Editing the plan
// only touches the draft until the user applies all boundaries together.
function stagePlan() {
    const rows = [];
    const ids = new Set();
    const groups = stageUnits();
    for (const [i, group] of groups.entries()) {
        const first = group.steps[0];
        let id = group.meta?.id;
        if (!id || ids.has(id)) id = recStepUid();
        ids.add(id);
        const title = group.meta?.title || (i ? t('stage.new',{n:i+1}) : t('stage.first'));
        for (let at=group.start; at<group.start+group.steps.length;) {
            const step = REC.steps[at];
            const steps = step.args?.pair_id ? blockPairGroup(step) : blockOf(step);
            rows.push({at, steps, start:step===first, id:step===first?id:recStepUid(),
                title:step===first?title:''});
            at += steps.length;
        }
    }
    return rows;
}

function stageCommit(rows) {
    // Refuse to reassign steps if recording changed the list or block topology.
    const now = stagePlan();
    if (!rows.length || !rows[0].start || now.length!==rows.length || rows.some((row,i)=>
        now[i].at!==row.at || row.steps.length!==now[i].steps.length
        || row.steps.some((step,k)=>step!==now[i].steps[k])
        || (row.start && !row.title.trim()))) return false;
    let active;
    for (const row of rows) {
        if (row.start) active = {id:row.id,title:row.title.trim()};
        for (const step of row.steps) step.stage = {...active};
    }
    return true;
}

function stageFinish() {
    const before = stHist.last;
    closeModal(); REC.sel.clear(); stageToggle(false); recSave();
    const saved = stHist.last;
    if (before===saved) return;
    toast(t('stage.done'),'ok',{label:t('stage.undo'),onClick:()=>{
        if (stHist.last!==saved || S.view!=='device' || !REC.builder || document.querySelector('#modal.on'))
            return toast(t('stage.undo_unavailable'));
        recUndo();
    }});
    $('toast')?.lastElementChild?.classList.add('stage-undo-notice');
}

function stageArrange(focusAt) {
    if (REC.teach || REC.situationSession || REC.situationRuleEdit) return;
    const rows = stagePlan();
    if (!rows.length) return;
    const hint = rows.length===1 ? t('stage.only') : t('stage.hint');
    const hasBlocks = rows.some(row=>row.steps.length>1);
    $('mTitle').textContent=t('stage.edit');
    $('mBody').innerHTML=`<div class="stage-arrange">
        <p>${esc(hint)} ${hasBlocks ? esc(t('stage.block')) : ''}</p>
        <div class="stage-plan"></div>
        <p class="stage-error" hidden role="alert"></p>
        </div>`;
    $('mActs').innerHTML=`<span class="stage-count" role="status"></span>
        <button type="button" class="ghost" onclick="closeModal()">${esc(t('stage.cancel'))}</button>
        <button type="button" class="primary" id="stageApply">${esc(t('stage.apply'))}</button>`;
    const list=$('mBody').querySelector('.stage-plan');
    const error=$('mBody').querySelector('.stage-error');
    const count=$('mActs').querySelector('.stage-count');
    const apply=$('stageApply');
    const field=i=>list.querySelector(`[data-name="${i}"]`);
    function draw() {
        let n=0;
        list.innerHTML=rows.map(({at, steps, start, title},i)=>{
            const number=steps.length===1?t('stage.pick',{n:at+1}):t('stage.count',{a:at+1,b:at+steps.length});
            const action=start?t('stage.merge'):t('stage.split',{n:at+1});
            const toggle=i?`<button class="sm ghost" type="button" data-boundary="${i}" aria-label="${esc(action)}">
                ${recIcon(start?'undo':'plus')}${esc(start?t('stage.previous'):t('stage.row'))}</button>`:'';
            return `${start ? `<div class="stage-name"><b aria-hidden="true">${++n}</b>
                <input maxlength="100" data-name="${i}" aria-label="${esc(t('stage.name',{n}))}" value="${esc(title)}"
                    placeholder="${esc(t('stage.example'))}">${toggle}</div>`:''}
                <div class="stage-line"><small>${esc(number)}</small>
                <span>${esc(recLabel(steps[0]))}</span>${start?'':toggle}</div>`;
        }).join('');
        count.textContent=t('editor.stage_count',{n});
    }
    list.oninput=ev=>{
        const row=rows[ev.target.dataset.name];
        if (!row) return;
        row.title=ev.target.value;
        ev.target.removeAttribute('aria-invalid');
        error.hidden=true;
    };
    list.onclick=ev=>{
        const button=ev.target.closest('button[data-boundary]');
        if (!button) return;
        const i=Number(button.dataset.boundary), row=rows[i];
        row.start=!row.start;
        if (row.start && !row.title) {
            let n=rows.slice(0,i).filter(r=>r.start).length+1;
            const used=new Set(rows.filter(r=>r.start).map(r=>r.title));
            for (let i=0; i<=used.size; i++) {
                row.title=t('stage.new',{n:n++});
                if (!used.has(row.title)) break;
            }
        }
        error.hidden=true;
        const scroll=$('mBody').scrollTop;
        draw();
        $('mBody').scrollTop=scroll;
        const focus=field(i) || list.querySelector(`[data-boundary="${i}"]`);
        focus.focus({preventScroll:true});
        focus.scrollIntoView({block:'nearest'});
        if (row.start) focus.select();
    };
    list.onkeydown=ev=>{
        if (ev.target.tagName==='INPUT' && ev.key==='Enter' && !ev.isComposing) {
            ev.preventDefault(); apply.click();
        }
    };
    apply.onclick=()=>{
        if (!list.isConnected || apply.disabled) return;
        const missing=rows.findIndex(row=>row.start&&!row.title.trim());
        if (missing>=0) {
            error.textContent=t('stage.empty');error.hidden=false;
            field(missing).setAttribute('aria-invalid','true');
            field(missing).focus();return;
        }
        if (!stageCommit(rows)) return toast(t('stage.changed'),'bad');
        apply.disabled=true;
        stageFinish();
    };
    draw(); modalSheet('stage-sheet'); openModal();
    const first=field(rows.findIndex(row=>row.at===focusAt)) || field(0);
    first.focus(); first.select();
}
