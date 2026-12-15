'use strict';

/* Runtime-only observations. Nothing here changes a device or schedules a retry. */
function createFleetLinkMonitor() {
    const tracks = new Map();
    const confirmMs = 1500, maxGap = 12000, commonMs = 6000, historyMs = 300000, recoveryMs = 30000;
    let last = null;

    function reset() { tracks.clear(); last = null; }
    function observe(devices, hidden, now) {
        if (last !== null && (now < last || now - last > maxGap)) reset();
        last = now;
        const seen = new Set();
        for (const device of devices) {
            const id = device.serial;
            // "unauthorized" and unknown transport state are not cable failures.
            if (!id || seen.has(id) || hidden?.has(id) || device.enabled === false ||
                !((device.state === 'device' && device.online === true) ||
                  (device.state === 'offline' && device.online === false))) continue;
            seen.add(id);
            const online = device.online;
            let row = tracks.get(id);
            if (!row) {
                row = {serial:id, candidate:online, since:now, stable:null, losses:[], common:false};
                tracks.set(id,row);
            }
            row.name = device.name || id;
            row.transport = device.transport || (device.network ? 'tcp' : 'usb');
            row.losses = row.losses.filter(time => now - time <= historyMs);
            if (online !== row.candidate) {
                row.candidate = online;
                row.since = now;
            } else if (online !== row.stable && now - row.since >= confirmMs) {
                if (row.stable === true) {
                    row.lost = row.since;
                    row.losses.push(row.since);
                    row.common = false;
                    row.repeat = row.losses.length > 1;
                } else if (row.stable === false) {
                    row.returned = now;
                }
                row.stable = online;
            }
        }
        for (const id of tracks.keys()) if (!seen.has(id)) tracks.delete(id);

        const recent = [...tracks.values()].filter(r=>r.lost != null && now - r.lost <= commonMs + maxGap);
        // A new event can join a cluster, but it does not extend an existing
        // device's 6 s pairing window. Count distinct serials only.
        recent.sort((a,b)=>a.lost-b.lost);
        for (let i=1;i<recent.length;i++) {
            if (recent[i].lost-recent[i-1].lost<=commonMs) {
                recent[i].common = recent[i-1].common = true;
            }
        }
    }

    function snapshot(hidden) {
        for (const id of hidden || []) tracks.delete(id);
        const rows=[];
        for (const r of tracks.values()) {
            if (!(r.common || r.repeat) || (r.stable && last - r.returned > recoveryMs)) continue;
            rows.push({serial:r.serial,name:r.name,transport:r.transport,lost:r.lost,online:r.stable,
                common:r.common,count:r.losses.length});
        }
        if (!rows.length) return null;
        rows.sort((a,b)=>Number(a.online)-Number(b.online) || b.lost-a.lost || a.serial.localeCompare(b.serial));
        const unresolved=rows.filter(row=>!row.online);
        const common=unresolved.some(row=>row.common);
        const transports=new Set(unresolved.map(row=>row.transport));
        return {rows, offline:unresolved.length, common,
            transport:transports.size===1 ? unresolved[0].transport : 'mixed'};
    }
    return {observe,snapshot,reset};
}

const fleetLinks = (() => {
    const monitor=createFleetLinkMonitor();
    let signature='';
    function render() {
        const host=$('fleetLinks');
        if(!host)return;
        const state=monitor.snapshot(S.hidden);
        const key=JSON.stringify(state);
        if (key===signature) return;
        signature=key;
        if(!state){
            host.hidden=true;
            host.replaceChildren();
            return;
        }
        const {rows,offline,common,transport}=state;
        const n=rows.length;
        const title=!offline?(n===1?t('links.ended'):t('links.recovered',{n})):
            offline!==n?t('links.partial',{lost:offline,total:n}):
            common?(n===1?t('links.off'):t('links.outage',{n})):t('links.repeated',{n});
        const advice=!offline?t('links.returned'):transport==='tcp'?t('links.network'):
            transport==='usb'?(common?t('links.hub'):t('links.cable')):t('links.mixed');
        const icon=!offline?'check-circle':'activity';
        if(host.hidden || !host.firstElementChild){
            host.innerHTML='<details><summary><svg class="ic" aria-hidden="true"><use/></svg>'+
                '<span><strong aria-live="polite"></strong><small></small></span>'+
                '</summary>'+
                '<div><ul></ul><p></p></div></details>';
        }
        host.dataset.state=offline?'warning':'back';
        host.querySelector('summary use').setAttribute('href','#i-'+icon);
        setText(host.querySelector('strong'),title);
        setText(host.querySelector('small'),advice);
        const list=host.querySelector('ul');
        const scroll=list.scrollTop;
        const format=new Intl.DateTimeFormat('ru-RU',{hour:'2-digit',minute:'2-digit',second:'2-digit'});
        list.innerHTML=rows.map(r=>{
            const time=format.format(r.lost);
            const transport=r.transport==='tcp'?'TCP':'USB';
            const tags=[t('links.time',{time}),r.count>1?t('links.count',{n:r.count}):''];
            return '<li><span><b>'+esc(r.name)+'</b> · '+transport+
                '<small>'+esc(tags.filter(Boolean).join(' · '))+'</small></span><em data-online="'+r.online+'">'+
                esc(r.online?t('links.on'):t('links.off'))+'</em></li>';
        }).join('');
        list.scrollTop=scroll;
        setText(host.querySelector('p'),(common?t('links.group')+'. ':'')+t('links.since'));
        host.hidden=false;
    }
    function update(list, now=Date.now()){
        if(!Array.isArray(list))monitor.reset();
        else monitor.observe(list,S.hidden,now);
        render();
    }
    return {update,render};
})();
