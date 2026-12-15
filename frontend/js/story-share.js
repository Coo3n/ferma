'use strict';

// Only a normalized, server-validated recipe is previewed, saved or downloaded.
// Files never become executable source or local storage on the client.
const STORY_MAX_BYTES = 256 * 1024;
function storyFilePick() {
    $('storyJson').click();
}

function storyWait(incoming) {
    $('mTitle').textContent = incoming ? t('share.preview') : t('share.export');
    $('mBody').innerHTML = `<section class="share-review"><p role="status">${esc(t('share.loading'))}</p></section>`;
    $('mActs').replaceChildren();
    modalSheet('story-transfer');
    openModal();
    const box = $('mBody').firstElementChild;
    return {box, incoming, current: () => box.isConnected && $('modal').classList.contains('on')};
}

function storyFailure(view, error) {
    if (!view.current()) return;
    const edit = !view.incoming && view.key && error.status === 400;
    const retry = view.incoming ? t('share.retry') : edit ? t('share.inspect') : t('common.retry');
    view.box.innerHTML = `<div class="share-heading"><span aria-hidden="true">${recIcon('scroll')}</span>
        <h3>${esc(view.incoming ? t('share.not_added') : t('share.not_exported'))}</h3></div>
        <p role="alert">${esc(error.message || t('share.invalid'))}</p>`;
    $('mActs').innerHTML = `<button type="button">${esc(retry)}</button>`;
    const action = $('mActs').firstElementChild;
    action.onclick = () => {
        if (view.incoming) return storyFilePick();
        if (edit) { closeModal(); pickScenario(view.key); scSetDetailTab('content'); return; }
        storyExportKey(view.key);
    };
    action.focus();
}

async function storyExport(button) {
    const key = button.dataset.key;
    button.closest('details').open = false;
    return storyExportKey(key);
}

async function storyExportKey(key) {
    const view = storyWait(false);
    view.key = key;
    try {
        storyShareReview(view, await api('/api/scenarios/' + encodeURIComponent(key) + '/share', {cache:'no-store'}));
    } catch (error) { storyFailure(view, error); }
}

async function storyReadFile(file) {
    if (!file) return;
    const view = storyWait(true);
    try {
        if (!/\.json$/i.test(file.name)) throw Error(t('share.invalid'));
        if (file.size > STORY_MAX_BYTES) throw Error(t('share.limit'));
        const raw = await file.text().catch(() => { throw Error(t('share.read_error')); });
        if (!view.current()) return;
        // Submit the original JSON for strict validation; do not strip unknown keys.
        let parsed;
        try { parsed = JSON.parse(raw); } catch { throw Error(t('share.invalid')); }
        if (parsed?.format !== 'android-farm-story' || !Array.isArray(parsed.steps)) throw Error(t('share.invalid'));
        storyShareReview(view, await api('/api/scenarios/share/preview', {
            method:'POST', headers:{'Content-Type':'application/json'}, body:raw,
        }));
    } catch (error) { storyFailure(view, error); }
}

function storyDownload(story) {
    const json = JSON.stringify(story);
    const url = URL.createObjectURL(new Blob([json], {type:'application/json'}));
    const a = document.createElement('a');
    a.href = url;
    a.download = (story.name.replace(/[^\p{L}\p{N} _()-]/gu, '_').slice(0, 76).trim() || 'scenario') + '.farm.json';
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
}

function storyShareReview(view, data) {
    if (!view.current()) return;
    const {box, incoming} = view;
    const {story, steps_text:lines, warnings = []} = data;
    if (story?.format !== 'android-farm-story' || !lines?.length) throw Error(t('share.invalid'));
    if (new Blob([JSON.stringify(story)]).size > STORY_MAX_BYTES) throw Error(t('share.limit'));
    box.innerHTML = `<div class="share-heading"><span aria-hidden="true">${recIcon('scroll')}</span>
        <h3>${esc(story.name)}</h3><small>JSON</small></div>
        <p>${esc(incoming ? t('share.receive') : t('share.check'))}</p>
        ${warnings.map(w => `<p class="share-warning">${esc(w)}</p>`).join('')}
        <ol>${lines.map(line => `<li>${esc(line)}</li>`).join('')}</ol>
        <details><summary>${esc(t('share.details'))}</summary><pre></pre></details>
        ${incoming ? '' : `<p>${esc(t('share.review'))}</p>`}`;
    box.querySelector('pre').textContent = JSON.stringify(story, null, 2);
    $('mActs').innerHTML = `<button type="button" class="primary">${recIcon(incoming ? 'plus' : 'download')}
        ${esc(incoming ? t('share.import') : t('share.download'))}</button>`;
    const button = $('mActs').firstElementChild;
    button.onclick = () => incoming ? storyAccept(view, story, button) : storyDownload(story);
    // Keep focus at the top so an Enter used by the file picker cannot import.
    box.tabIndex = -1;
    $('mBody').scrollTop = 0;
    box.focus({preventScroll:true});
}

async function storyAccept(view, story, button) {
    if (!view.current() || button.disabled) return;
    button.disabled = true;
    button.textContent = t('share.busy');
    let copy;
    try {
        copy = await post('/api/scenarios/share/import', {story});
    } catch (error) { storyFailure(view, error); return; }
    await loadScenarios(true);
    if (!view.current()) return;
    closeModal();
    if (!copy?.key || !S.scenarios.some(s => s.key === copy.key)) return toast(t('share.saved'));
    if (S.view === 'scen') pickScenario(copy.key);
    toast(t('share.success') + ' · ' + copy.name, 'ok');
}

// A dropped file follows the same preview-and-confirm path as the file picker.
function storyDropInit(zone) {
    if (!zone) return;
    const files = ev => Array.from(ev.dataTransfer?.types || []).includes('Files');
    zone.addEventListener('dragover', ev => {
        if (!files(ev) || zone.classList.contains('ai-on')) return;
        ev.preventDefault();
        zone.dataset.dropStory = t('share.drop');
    });
    zone.addEventListener('dragleave', ev => {
        if (!zone.contains(ev.relatedTarget)) delete zone.dataset.dropStory;
    });
    zone.addEventListener('drop', ev => {
        delete zone.dataset.dropStory;
        if (!files(ev) || zone.classList.contains('ai-on')) return;
        ev.preventDefault();
        if (ev.dataTransfer.files.length !== 1) return toast(t('share.invalid'), 'bad');
        storyReadFile(ev.dataTransfer.files[0]);
    });
}
storyDropInit($('view-scen'));
