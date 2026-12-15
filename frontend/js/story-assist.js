'use strict';

/* Keep prompts and replies out of storySave and the scenario sent to the phone. */
const storyAssists = new WeakMap();

function storyAssistHtml(d) {
    const s = storyAssists.get(d) || {topic:''};
    storyAssists.set(d,s);
    return `<div id="storyAssist" class="story-assist">
        <div class="assist-row">
          <button type="button" class="sm ghost" id="assistToggle" aria-expanded="${!!s.open}" aria-controls="assistPanel" onclick="storyAssistToggle()">${recIcon('sparkle')}${esc(t('story.assist'))}${recIcon(s.open?'up':'down')}</button>
          <button type="button" class="sm ghost" id="assistUndo" ${s.undo?.after===d.text?'':'hidden'} onclick="storyAssistUndo()">${recIcon('undo')}${esc(t('story.assist_undo'))}</button>
        </div>
        <div id="assistPanel" ${s.open?'':'hidden'}>${s.open?storyAssistPanel(d,s):''}</div>
    </div>`;
}

function storyAssistPanel(d,s) {
    const cancel = `<button type="button" class="sm ghost" onclick="storyAssistToggle()">${esc(s.busy?t('story.assist_stop'):t('story.assist_cancel'))}</button>`;
    if (s.busy || s.loading) return `<div class="assist-row"><span role="status">${esc(s.busy?t('story.assist_wait'):t('story.assist_loading'))}</span>${cancel}</div>`;
    if (s.result) return `<strong id="assistResult" tabindex="-1">${esc(t('story.assist_result'))}</strong>
        <div class="assist-preview" tabindex="0" aria-labelledby="assistResult">${esc(s.result)}</div>
        <div class="assist-row"><button type="button" class="sm primary" onclick="storyAssistApply()">${recIcon('check')}${esc(t('story.assist_apply'))}</button>
        <button type="button" class="sm" onclick="storyAssistMode('${s.mode}')">${esc(t('story.assist_new'))}</button>${cancel}</div>`;
    if (!s.target) return `<span role="status">${esc(s.error||t('story.assist_setup'))}</span>
        <div class="assist-row"><button type="button" class="sm" onclick="storyAssistConnect()">${recIcon('refresh')}${esc(t('story.assist_retry'))}</button>${cancel}</div>`;
    const modes = {draft:t('story.assist_draft'), improve:t('story.assist_improve'), shorten:t('story.assist_shorten')};
    return `<div class="assist-row assist-modes">${Object.entries(modes).map(([key,title]) =>
        `<button type="button" class="sm" id="assist-${key}" aria-pressed="${s.mode===key}" onclick="storyAssistMode('${key}')">${esc(title)}</button>`).join('')}</div>
        ${s.mode==='draft'?`<div><div class="assist-row"><label for="assistTopic">${esc(t('story.assist_topic'))}</label>
            <button type="button" id="assistPlan" class="sm ghost" onclick="storyAssistPlan()" ${d.outline?.trim()?'':'hidden'}>${recIcon('list-checks')}${esc(t('story.assist_plan'))}</button></div>
            <textarea id="assistTopic" rows="2" placeholder="${esc(t('story.assist_placeholder'))}" oninput="storyAssists.get(STAGES.draft).topic=this.value">${esc(s.topic)}</textarea></div>`:
            `<small>${esc(t('story.assist_source'))}</small><div class="assist-preview" id="assistSource" tabindex="0">${esc(d.text||t('story.assist_source_needed'))}</div>`}
        <small>${esc(t('story.assist_privacy',{model:s.target.model, host:s.target.host}))}</small>
        <span id="assistError" role="alert" ${s.error?'':'hidden'}>${esc(s.error||'')}</span>
        <div class="assist-row"><button type="button" class="sm accent" onclick="storyAssistSend()">${recIcon('upload')}${esc(t('story.assist_send'))}</button>${cancel}</div>`;
}

function storyAssistRefresh(focusId) {
    const d = STAGES.draft;
    if (!$('storyAssist') || !d) return;
    $('storyAssist').outerHTML = storyAssistHtml(d);
    const topic = $('assistTopic');
    if (topic) topic.value = storyAssists.get(d).topic;
    if (focusId) $(focusId)?.focus();
}
function storyAssistTextState() {
    const d = STAGES.draft, s = storyAssists.get(d);
    if (!s) return;
    if ($('assistSource')) $('assistSource').textContent = d.text||t('story.assist_source_needed');
    if (s.undo && s.undo.after !== d.text) {
        delete s.undo;
        if ($('assistUndo')) $('assistUndo').hidden = true;
    }
}
function storyAssistPlanState() {
    if ($('assistPlan')) $('assistPlan').hidden = !STAGES.draft.outline?.trim();
}
function storyAssistPlan() {
    const topic = $('assistTopic'), d = STAGES.draft, s = storyAssists.get(d);
    if (!topic || !d.outline?.trim() || STAGES.pending) return;
    if (!topic.value.includes(d.outline.trim())) {
        topic.value = [topic.value.trim(),d.outline.trim()].filter(Boolean).join('\n');
        s.topic = topic.value;
    }
    topic.focus();
}
function storyAssistToggle() {
    const d = STAGES.draft, s = storyAssists.get(d);
    if (!s || STAGES.pending) return;
    if (!s.open) {
        s.mode = d.text.trim()?'improve':'draft';
        return storyAssistConnect();
    }
    // A reply arriving after dismissal must not replace a later request.
    storyAssists.set(d,{topic:s.topic, undo:s.undo});
    storyAssistRefresh('assistToggle');
}
function storyAssistCurrent(d,s) {
    return d===STAGES.draft && storyAssists.get(d)===s && $('storyAssist') && $('modal')?.classList.contains('on');
}
async function storyAssistConnect() {
    const d = STAGES.draft, s = storyAssists.get(d);
    if (!s || s.busy || s.loading || STAGES.pending) return;
    Object.assign(s,{open:true,loading:true,target:null,error:''});
    storyAssistRefresh();
    try {
        const {url,model} = await api('/api/vlm');
        if (url && model) s.target = {url,model,host:new URL(url).host};
    } catch { s.error = t('story.assist_unavailable'); }
    s.loading = false;
    if (storyAssistCurrent(d,s)) storyAssistRefresh(s.target && s.mode==='draft'?'assistTopic':'assistToggle');
}
function storyAssistMode(mode) {
    const s = storyAssists.get(STAGES.draft);
    if (!s || s.busy || STAGES.pending) return;
    Object.assign(s,{mode,result:'',error:''});
    storyAssistRefresh(mode==='draft'?'assistTopic':'assist-'+mode);
}
async function storyAssistSend() {
    const d = STAGES.draft, s = storyAssists.get(d);
    if (!s?.open || !s.target || s.busy || s.result || STAGES.pending) return;
    const {url,model} = s.target, mode = s.mode;
    const text = (mode==='draft'?s.topic:d.text).trim();
    if (!text || [...text].length>4000) {
        s.error = text?t('story.assist_limit'):mode==='draft'?t('story.assist_topic_needed'):t('story.assist_source_needed');
        storyAssistRefresh(mode==='draft'?'assistTopic':'storyText');
        return;
    }
    Object.assign(s,{before:d.text,busy:true,error:''});
    storyAssistRefresh();
    try {
        const reply = await post('/api/ai/story-text',{kind:d.kind,mode,text,url,model});
        if (!reply?.text?.trim()) throw new Error();
        s.result = reply.text;
    } catch (e) {
        if (e.status===409) s.target = null;
        s.error = [400,409,502].includes(e.status) ? e.message : t('story.assist_fail');
    }
    s.busy = false;
    if (storyAssistCurrent(d,s)) storyAssistRefresh('assistResult');
}
function storyAssistApply() {
    const d = STAGES.draft, s = storyAssists.get(d);
    if (!s?.result || STAGES.pending || !$('storyText')) return;
    if (s.before!==d.text) {
        Object.assign(s,{error:t('story.assist_changed'),result:''});
        return storyAssistRefresh();
    }
    s.undo = {before:d.text,after:s.result};
    $('storyText').value = s.result;
    storyField('text',s.result);
    storyAssistToggle();
    $('storyText').focus();
}
function storyAssistUndo() {
    const d = STAGES.draft, s = storyAssists.get(d);
    if (!s?.undo || s.undo.after!==d.text || STAGES.pending || !$('storyText')) return;
    const text = s.undo.before;
    delete s.undo;
    $('storyText').value = text;
    storyField('text',text);
    storyAssistRefresh('storyText');
}
