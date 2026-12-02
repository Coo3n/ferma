/* Explicit local measurement; never capture values, labels, selectors or URLs. */
(() => {
    const q = new URLSearchParams(location.search), variant = q.get('measure'), task = q.get('case');
    if (!['baseline', 'candidate'].includes(variant) || !['screen-result', 'repeat-run', 'recover-run'].includes(task)) return;
    let id = null, stopped = false, captureStopped = false;
    const send = (path, body) => api('/api/journey' + path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body), keepalive:true});
    const label = document.createElement('span');
    label.textContent = 'Замер сценария · запуск';
    label.style.cssText = 'position:fixed;bottom:8px;right:8px;z-index:9999;background:#222;color:white;padding:6px;border-radius:4px;font-size:12px;pointer-events:none';
    document.body.append(label);
    // Server start lies between request and acknowledgement. performance.now
    // supplies elapsed time only; client wall-clock values never leave the tab.
    const anchor = performance.now();
    let anchorRtt = 0;
    let chain = send('', {variant, case:task}).then(r => {
        anchorRtt = performance.now() - anchor;
        id=r.id;label.textContent='Замер сценария · локально';
    })
        .catch(() => {stopped=true;label.textContent='Замер недоступен';});
    function record(kind, job_id) {
        if (captureStopped) return;
        // Capture before entering the serial network queue, including before ack.
        const elapsed = kind === 'click' || kind === 'change' ? performance.now() - anchor : null;
        chain = chain.then(async () => {
            if (stopped || !id) return;
            const event = {event_id:crypto.randomUUID(), kind};
            if (elapsed !== null) {
                event.elapsed_ms = elapsed;
                event.anchor_rtt_ms = anchorRtt;
            }
            if (job_id) event.job_id=job_id;
            await send('/'+id+'/events', event);
        }).catch(() => {stopped=true;label.textContent='Замер прерван · данные неполные';});
    }
    function completeCapture() {
        if (captureStopped || stopped || !id) return;
        captureStopped = true;
        // All actions captured before server proof remain in the serial queue.
        // Only its acknowledgement makes the action count final.
        chain = chain.then(async () => {
            if (stopped) return;
            await send('/'+id+'/complete', {});
            label.textContent='Замер завершён · действия доставлены';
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
        if (typeof path !== 'string' || !/^\/api\/(run(?:\/commands\/[^/]+)?|ai\/run|show-once\/[^/]+\/run|jobs\/(?:[^/]+\/resume|resume-batch))$/.test(path)) return;
        const ids = new Set([body?.job_id,
            ...(Array.isArray(body?.jobs) ? body.jobs.map(j=>j.id) : []),
            ...(path === '/api/jobs/resume-batch' && Array.isArray(body?.items)
                ? body.items.map(item => item.attempt_id) : [])]);
        for (const value of ids) if(typeof value==='string')record('submitted',value);
    };
    window.addEventListener('pagehide', () => {
        if(id && !stopped && !captureStopped)send('/'+id+'/events',{event_id:crypto.randomUUID(),kind:'abandoned'}).catch(()=>{});
    });
    const timer=setInterval(()=>{
        if(stopped || captureStopped){clearInterval(timer);return;}
        if(id)api('/api/journey/'+id).then(row=>{
            if(row?.first_confirmed_seconds != null)completeCapture();
        }).catch(()=>{});
    },3000);
})();
