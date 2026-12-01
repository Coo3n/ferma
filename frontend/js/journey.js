/* Explicit local measurement; never capture values, labels, selectors or URLs. */
(() => {
    const q = new URLSearchParams(location.search), variant = q.get('measure'), task = q.get('case');
    if (!['baseline', 'candidate'].includes(variant) || !['screen-result', 'repeat-run', 'recover-run'].includes(task)) return;
    let id = null, stopped = false;
    const send = (path, body) => api('/api/journey' + path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body), keepalive:true});
    const label = document.createElement('span');
    label.textContent = 'Замер сценария · запуск';
    label.style.cssText = 'position:fixed;bottom:8px;right:8px;z-index:9999;background:#222;color:white;padding:6px;border-radius:4px;font-size:12px;pointer-events:none';
    document.body.append(label);
    let chain = send('', {variant, case:task}).then(r => {id=r.id;label.textContent='Замер сценария · локально';})
        .catch(() => {stopped=true;label.textContent='Замер недоступен';});
    function record(kind, job_id) {
        chain = chain.then(async () => {
            if (stopped || !id) return;
            const event = {event_id:crypto.randomUUID(), kind};
            if (job_id) event.job_id=job_id;
            await send('/'+id+'/events', event);
        }).catch(() => {stopped=true;label.textContent='Замер прерван · данные неполные';});
    }
    document.addEventListener('click', e => {
        if (!e.isTrusted) return;
        const control = e.target?.closest?.('input,select,label');
        if (control?.matches('input[type=checkbox],input[type=radio],select') ||
            control?.control?.matches('input[type=checkbox],input[type=radio]')) return;
        record('click');
    }, true);
    document.addEventListener('change', e => {if(e.isTrusted)record('change');}, true);
    window.journeyObserveResponse = (path, body) => {
        if (typeof path !== 'string' || !/^\/api\/(run(?:\/commands\/[^/]+)?|ai\/run|show-once\/[^/]+\/run|jobs\/[^/]+\/resume)$/.test(path)) return;
        const ids = new Set([body?.job_id, ...(Array.isArray(body?.jobs) ? body.jobs.map(j=>j.id) : [])]);
        for (const value of ids) if(typeof value==='string')record('submitted',value);
    };
    window.addEventListener('pagehide', () => {
        if(id && !stopped)send('/'+id+'/events',{event_id:crypto.randomUUID(),kind:'abandoned'}).catch(()=>{});
    });
    const timer=setInterval(()=>{
        if(stopped){clearInterval(timer);return;}
        if(id)api('/api/journey/'+id).catch(()=>{});
    },3000);
})();
