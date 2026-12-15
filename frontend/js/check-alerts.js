'use strict';

/* Only server verdicts. The badge counts one fresh rejection per device,
   source and check. Missing or expired evidence is never a rejection. */
const CHECK_ALERTS = {items:[],filter:'all',busy:false,failed:false,at:0,truncated:false};
const CHECK_PHONES = new Map();
const CHECK_SOURCES = {
    device_lab: () => t('checks.device_lab'),
    service_qa: () => t('checks.service_qa'),
    qa: () => t('checks.qa'),
};
const CHECK_NAMES = {
    device_session: () => t('checks.device_session'),
    service_decision: () => t('checks.service_decision'),
    login: () => t('checks.login'),
    upload: () => t('checks.upload'),
    publish: () => t('checks.publish'),
    sync: () => t('checks.sync'),
    web_challenge: () => t('checks.web_challenge'),
    app_token: () => t('checks.app_token'),
    request_signature: () => t('checks.request_signature'),
    purchase_signature: () => t('checks.purchase_signature'),
    app_integrity: () => t('checks.app_integrity'),
    device_policy: () => t('checks.device_policy'),
    photo_signature: () => t('checks.photo_signature'),
};
const CHECK_STATES = {
    rejected: () => t('checks.rejected'),
    unavailable: () => t('checks.unavailable'),
    expired: () => t('checks.expired'),
    passed: () => t('checks.passed'),
};

function checkAlertRows(items,now=Date.now()/1000) {
    const latest=new Map();
    for (const raw of items) {
        if (!raw || typeof raw.serial!=='string' || !raw.serial || typeof raw.check!=='string'
            || typeof raw.source!=='string' || !Object.hasOwn(CHECK_NAMES,raw.check)
            || !Object.hasOwn(CHECK_SOURCES,raw.source)) continue;
        const {source,check,serial,checked_at,expires_at}=raw;
        const valid=Number.isFinite(checked_at) && checked_at>0 && checked_at<=now+120
            && Number.isFinite(expires_at) && expires_at>=checked_at;
        const status=!valid || typeof raw.status!=='string' || !Object.hasOwn(CHECK_STATES,raw.status) ? 'unavailable'
            : expires_at<=now ? 'expired' : raw.status;
        const key=JSON.stringify([source,check,serial]);
        const time=valid?checked_at:0;
        if (latest.has(key) && latest.get(key).time>=time) continue;
        latest.set(key,{source,check,serial,status,time});
    }
    return [...latest.values()].sort((a,b)=>b.time-a.time);
}

function checkAlertCount() {
    return checkAlertRows(CHECK_ALERTS.items).filter(x=>x.status==='rejected').length;
}

async function checkAlertsRefresh(force=false) {
    const state=CHECK_ALERTS;
    if (state.busy || (!force && Date.now()-state.at<20000)) return;
    state.busy=true;
    try {
        const data=await api('/api/diagnostics/check-alerts');
        if (!Array.isArray(data?.items)) throw Error();
        // Keep only the fields needed to identify a check, never event payloads.
        state.items=data.items.filter(Boolean).map(({source,check,serial,status,checked_at,expires_at})=>
            ({source,check,serial,status,checked_at,expires_at}));
        state.truncated=!!data.truncated;
        state.failed=false;
    } catch {
        state.failed=true;
    } finally {
        state.busy=false;
        state.at=Date.now();
        if (typeof syncAlertBadge==='function') syncAlertBadge();
        if (typeof INBOX!=='undefined' && INBOX.open && $('inboxRows') && $('modal').classList.contains('on')) inboxRender();
    }
}

function checkAlertSelect(key) {
    CHECK_ALERTS.filter=Object.hasOwn(CHECK_STATES,key)||key==='runs'?key:'all';
    INBOX.limit=20;
    $('mBody').scrollTop=0;
    inboxRender();
}

function checkAlertFilter(rows) {
    const count=status=>rows.filter(r=>r.status===status).length;
    const entries=[['all', t('checks.all')],['runs',t('checks.runs')],
        ...Object.entries(CHECK_STATES).map(([key,label])=>[key,label()+' · '+count(key)])];
    const filter=$('inboxCheckFilter');
    if (!filter) return;
    filter.hidden=!rows.length && CHECK_ALERTS.filter==='all';
    const html=entries.map(([key,label])=>`<option value="${key}">${esc(label)}</option>`).join('');
    if (filter._choices!==html) {
        filter.innerHTML=html;
        filter._choices=html;
    }
    filter.value=CHECK_ALERTS.filter;
}

function checkAlertHint({status,check}) {
    if (status==='expired') return t('checks.next_expired');
    if (status==='unavailable') return t('checks.next_missing');
    if (status!=='rejected') return '';
    const next=check==='web_challenge'?t('checks.next_web')
        :check==='device_session'?t('checks.next_device')
        :check==='publish'?t('checks.next_publish')
        :['login','upload','sync'].includes(check)?t('checks.next_app')
        :t('checks.next_report');
    return t('checks.no_reason')+' '+next;
}

function checkAlertView(words) {
    const {filter,failed,truncated}=CHECK_ALERTS;
    const all=filter==='all';
    if (filter==='runs') return '';
    const items=checkAlertRows(CHECK_ALERTS.items);
    const groups=new Map();
    let count=0;
    const devices=new Map((S.devices||[]).map(d=>[d.serial,d]));
    for (const row of items) {
        if (row.status!==(all?'rejected':filter)) continue;
        const name=CHECK_NAMES[row.check](), source=CHECK_SOURCES[row.source](), status=CHECK_STATES[row.status]();
        const device=devices.get(row.serial);
        if (device && !CHECK_PHONES.has(row.serial)) CHECK_PHONES.set(row.serial,CHECK_PHONES.size+1);
        const number=device && CHECK_PHONES.get(row.serial);
        const label=typeof device?.name==='string'?device.name.trim():'';
        const phone=!device?t('checks.disconnected'):label && !label.toLowerCase().includes(row.serial.toLowerCase())
            ?label:t('checks.phone',{n:number});
        const text=[name,source,status,phone].join(' ').toLowerCase();
        if (!words.every(word=>text.includes(word))) continue;
        const key=row.source+'-'+row.check;
        if (!groups.has(key)) groups.set(key,{name,source,status,rows:[]});
        groups.get(key).rows.push({...row,phone,number});
        count++;
    }
    const note=failed?t('checks.offline'):truncated?t('checks.truncated'):'';
    const warning=note?`<small class="check-note" role="status">${esc(note)}</small>`:'';
    if (!count) {
        if (all) return warning;
        return warning+`<p class="check-note" role="status">${esc(words.length?t('alerts.not_found'):t('checks.empty'))}</p>`;
    }
    const timeLabel=time=>time?new Date(time*1000).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}):'';
    const groupsHtml=[...groups].map(([key,g])=>{
        const hint=checkAlertHint(g.rows[0]);
        const details=g.rows.map(row=>{
            const content=`<span>${esc(row.phone)}</span><small>${esc(timeLabel(row.time))}</small>`;
            return row.number?`<button type="button" class="ghost" data-phone="${row.number}" onclick="checkAlertPhone(this)">${content}<svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></button>`
                :`<div>${content}</div>`;
        }).join('');
        return `<details class="check-alert ${g.rows[0].status}" data-id="checks-${key}">
          <summary><span><b>${esc(g.name)}</b><small>${esc(g.source)} · ${esc(g.status)}</small></span><strong>${g.rows.length}</strong></summary>
          ${hint?`<small class="check-hint">${esc(hint)}</small>`:''}
          <div class="check-phones">${details}</div></details>`;
    }).join('');
    return `<h3 class="inbox-h">${esc(t('checks.title',{n:count}))}</h3>${warning}${groupsHtml}`;
}

function checkAlertPhone(button) {
    const number=Number(button.dataset.phone);
    const serial=S.devices?.find(d=>CHECK_PHONES.get(d.serial)===number)?.serial;
    if (!serial || !S.devices?.some(d=>d.serial===serial)) return toast(t('checks.disconnected'),'bad');
    inboxOpenPhone(serial);
}
