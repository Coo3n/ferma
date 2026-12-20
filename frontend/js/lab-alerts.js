'use strict';

// One inbox group for the latest scheduled sample. No phone commands here.
window.labAlerts = (() => {
    let events = [], until = 0, refreshAt = 0, request = 0, busy = false;
    function rows() {
        if (Date.now() >= until) return [];
        const current = new Map(S.devices.filter(d=>d.lab_only && !d.lab_state_error).map(d=>[d.serial,d]));
        return events.filter(e=>current.has(e.serial)).map(e=>({...e,name:current.get(e.serial).name || e.serial}));
    }
    async function refresh(force=false) {
        if (!S.devices?.some(d=>d.lab_only && !d.lab_state_error)) {
            request++; busy=false; events=[]; refreshAt=0;
            return;
        }
        if (!force && (busy || Date.now()<refreshAt)) return;
        const id=++request;
        busy=true;
        refreshAt=Date.now()+30000;
        try {
            const data=await api('/api/lab-watch/summary');
            if (id!==request) return;
            until=Date.now()+Math.max(0,data.valid_for || 0)*1000;
            events=Object.entries(data.devices).filter(([,row])=>labWatch.attention(row))
                .map(([serial,row])=>({serial,description:labWatch.describe(row)}));
            syncAlertBadge();
            if (typeof INBOX!=='undefined' && INBOX.open && $('inboxRows')) inboxRender();
        } catch {
            // A cache read failure cannot confirm recovery. Prior evidence expires as usual.
        } finally {
            if (id===request) busy=false;
        }
    }
    function html(words) {
        const list=rows().filter(e=>words.every(w=>[t('watch.section'),e.name,e.serial,e.description].join(' ').toLowerCase().includes(w)));
        if (!list.length) return '';
        const first=list[0];
        const title=list.length===1 ? first.name : t('watch.devices',{n:list.length});
        const text=list.length===1?first.description:list.slice(0,2).map(e=>e.name+' · '+e.description.split(' · ')[0]).join(' / ');
        return `<h3 class="inbox-h">${esc(t('watch.section'))}</h3>
            <button type="button" class="inbox-stop" data-serial="${esc(list.length===1?first.serial:'')}" onclick="labAlerts.open(this.dataset.serial)">
            <span><b>${esc(title)}</b><small>${esc(text)}</small></span>
            <span>${esc(t('alerts.open'))}<svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></span>
            </button>`;
    }
    function open(serial) {
        closeModal();
        phoneCenterOpen('lab',serial?[serial]:[],!serial);
    }
    return {refresh,html,open,count:()=>rows().length};
})();
