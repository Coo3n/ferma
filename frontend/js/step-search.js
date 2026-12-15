'use strict';

// Navigate in the original sequence. Filtering the list would hide block boundaries.
const stepFinderState = {id:null, owner:null};
function stepMatchesFor(query) {
    const normalize = text => String(text).toLowerCase().replaceAll('ё','е');
    const words = normalize(query.trim()).split(/\s+/);
    const number = query.trim().match(/^(?:№|#|шаг\s*)?\s*(\d+)$/i);
    if (number) {
        const step = REC.steps[Number(number[1])-1];
        return step ? [step] : [];
    }
    const groups = stageUnits(), stages = new Map();
    for (const group of groups) {
        const name = stageDisplayName(group,groups.length > 1);
        for (const step of group.steps) stages.set(step,name);
    }
    return REC.steps.filter(step => {
        const label = normalize(recLabel(step) + ' ' + stages.get(step));
        return words.every(word => label.includes(word));
    });
}
function stepSearchReset() {
    stepFinderState.id = null;
    stepFinderState.owner = REC.edit;
    if ($('stepQuery')) $('stepQuery').value = '';
}
function stepSearchVisibility() {
    const bar = $('stepFinder');
    if (bar) bar.hidden = REC.steps.length < 8 || REC.view === 'scheme' || !!REC.runOpen || !!REC.on;
}
function stepSearchSync() {
    const bar = $('stepFinder');
    if (!bar) return;
    stepSearchVisibility();
    if (REC.steps.length < 8 || stepFinderState.owner !== REC.edit) stepSearchReset();
    stepSearch(0,true);
}
function stepSearch(delta=0,refresh=false) {
    const list = $('recSteps'), query = $('stepQuery').value.trim();
    const matches = query && !$('stepFinder').hidden ? stepMatchesFor(query) : [];
    let pos = matches.findIndex(s=>s.id === stepFinderState.id);
    if (!delta && !refresh) pos = 0;
    else if (pos < 0) pos = delta < 0 ? matches.length-1 : 0;
    else if (delta) pos = (pos+delta+matches.length) % matches.length;
    const step = matches[pos];
    stepFinderState.id = step?.id ?? null;
    $('stepMatches').textContent = query ? (step ? `${pos+1} / ${matches.length}` : 'Не найдено') : '';
    $('stepArrows').hidden = matches.length < 2;
    list.querySelector('.rs.find-current')?.classList.remove('find-current');
    if (!step) return;
    stepReveal(step,!refresh);
}
function stepReveal(step,move=true,focus=false) {
    const list = $('recSteps');
    if (!step || !list) return;
    const rowFor = () => list.querySelector(`.rs[data-id="${step.id}"]`);
    let row = rowFor();
    if (move && (!row || row.classList.contains('rs-folded'))) {
        for (const id of blockChain(step)) REC.fold?.delete(id);
        const first = stageUnits().find(group=>group.steps.includes(step))?.steps[0];
        if (first) STAGES.closed.delete(first.uid || first.id);
        recRender();
        row = rowFor();
    }
    if (!row) return;
    if (!focus) row.classList.add('find-current');
    if (!move) return;
    if (focus) row.querySelector('.rs-text')?.focus({preventScroll:true});
    const bounds = list.getBoundingClientRect();
    const head = row.querySelector('.rs-head').getBoundingClientRect();
    const pinned = list.querySelector('.selbar')?.offsetHeight || 0;
    list.scrollTop += head.top - bounds.top - pinned - Math.max(0,(bounds.height-pinned-head.height)/3);
}
function stepSearchKey(event) {
    if (event.isComposing) return;
    if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        stepSearchReset();
        stepSearch();
    } else if (['Enter','ArrowDown','ArrowUp'].includes(event.key)) {
        event.preventDefault();
        stepSearch(event.key === 'ArrowUp' || event.shiftKey ? -1 : 1);
    }
}
