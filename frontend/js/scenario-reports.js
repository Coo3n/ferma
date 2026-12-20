'use strict';

// Scope this UI to a single owner and deduplicate only concurrent/rapid reads.
let scenarioArchiveRequest;
function scArchiveRead() {
    if (scenarioArchiveRequest?.expires > Date.now()) return scenarioArchiveRequest.promise;
    const request={expires:Date.now()+10000};
    request.promise=api('/api/jobs/reports',{cache:'no-store'}).then(reports=>{
        if(!Array.isArray(reports))throw Error();
        return reports;
    }).catch(error=>{request.expires=0;throw error;});
    scenarioArchiveRequest=request;
    return request.promise;
}

function scArchiveFor(sc, reports) {
    // Name is only a way to find an older file. It never certifies the current recipe.
    const exact=reports.filter(r=>r.scenario_key && r.scenario_key===sc.key);
    if(exact.length) return {rows:exact, byName:false};
    const name=String(sc.name || '').trim();
    return {rows:reports.filter(r=>!r.scenario_key && r.scenario===name),byName:true};
}

async function scArchiveMount(sc) {
    const owner=$('scArchive');
    if(!owner)return;
    const current=()=>owner===$('scArchive') && owner.isConnected && S.scenario===sc.key;
    try{
        const {rows,byName}=scArchiveFor(sc,await scArchiveRead());
        if(!current())return;
        if(!rows.length){
            owner.textContent=sc.passed || sc.failed ? '' : t('scenario.no_history');
            return;
        }
        const label=byName?t('scenario.archive_name',{n:rows.length}):t('scenario.archive',{n:rows.length});
        owner.innerHTML=`<button type="button" class="ghost sm" aria-haspopup="dialog">
            <svg class="ic" aria-hidden="true"><use href="#i-sheet"/></svg>${esc(label)}</button>`;
        owner.firstElementChild.onclick=()=>{
            if(!current())return;
            $('mTitle').textContent=sc.name || sc.key;
            $('mBody').innerHTML=(byName?`<p class="archive-note">${esc(t('scenario.archive_hint'))}</p>`:'')+savedJobReportsHTML(rows,true);
            $('mActs').innerHTML='';
            modalSheet('wide');
            openModal();
        };
    }catch{
        if(current())owner.textContent=t('scenario.archive_failed');
    }
}
