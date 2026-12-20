'use strict';

/* One dialog owns its target set. Never infer a different phone on tab switches. */
function phoneCenterOpen(section='prepare', serials=null, issuesOnly=false) {
    const devices = S.devices.filter(d=>!S.hidden.has(d.serial));
    const selected = serials ?? (S.selected.size ? [...S.selected] : devices.length===1 ? [devices[0].serial] : []);
    const state = {
        serials:[...new Set(selected.filter(Boolean))], pkg:null, label:'', profile:'run',
        focused:null, showFleet:false, mount, show
    };
    const tabs = {prepare:t('center.prepare'), inspect:t('prep.device_health'), lab:t('zone.lab')};
    const name = serial=>S.devices.find(d=>d.serial===serial)?.name || serial;
    const title = ()=>state.serials.length===1 ? name(state.serials[0])
        : state.serials.length ? t('center.count',{n:state.serials.length}) : t('center.fleet');
    function mount(active, before, available=()=>true) {
        const nav = document.createElement('nav');
        nav.className='phone-sections';
        nav.setAttribute('aria-label',t('center.title'));
        nav.innerHTML=Object.entries(tabs).map(([id,label])=>
            `<button type="button" class="ghost" data-section="${id}" aria-pressed="${id===active}">${esc(label)}</button>`).join('');
        const description = active==='inspect' && state.showFleet ? t('center.fleet') : title();
        $('mTitle').textContent=[description, active!=='prepare' && !state.showFleet && state.label].filter(Boolean).join(' · ');
        const owner=$('mBody').closest('.sheet');
        if(owner)owner.classList.add('phone-center-sheet');
        nav.onclick=event=>{
            const target=event.target.closest('button[data-section]')?.dataset.section;
            if(!target || target===active || !nav.isConnected) return;
            if(!available()) return toast(t('center.wait'));
            if(active==='inspect' && !state.showFleet && DD_VIEW?.scoped) {
                const report=DD_VIEW.report;
                if(Array.isArray(report?.checks) && report.checks.length){
                    state.report={serial:DD_VIEW.serial,total:report.checks.length,
                        measured:report.checks.filter(row=>['observed','attention'].includes(row.status)).length,
                        attention:report.checks.filter(row=>row.status==='attention').length,
                        time:devCapabilityTime(report.checked_at)};
                }
            }
            state.showFleet=false;
            show(target);
        };
        if(before.matches('.zone-tabs')) before.replaceWith(nav);
        else before.before(nav);
        $('mBody').scrollTop=0;
        queueMicrotask(()=>{
            if(nav.isConnected) nav.querySelector('[aria-pressed=true]').focus({preventScroll:true});
        });
    }
    function choose() {
        modalSheet('prep-sheet');
        $('mBody').innerHTML=`<section class="center-choose"><h3>${esc(t('center.pick'))}</h3>
            <input id="centerSearch" type="search" aria-label="${esc(t('device.picker_search'))}" placeholder="${esc(t('device.picker_search'))}">
            <div id="centerPhones"></div></section>`;
        $('mActs').innerHTML='';
        const input=$('centerSearch'), rows=$('centerPhones');
        function render(limit=5) {
            const all=S.devices.filter(d=>!S.hidden.has(d.serial));
            const terms=input.value.toLowerCase().trim().split(/\s+/);
            const hits=all.filter(d=>{
                const text=[d.name,d.serial,d.group,d.model,...(d.tags||[])].join(' ').toLowerCase();
                return terms.every(q=>text.includes(q));
            }).sort((a,b)=>Number(!!prepBlocked(a))-Number(!!prepBlocked(b)));
            rows.innerHTML=hits.slice(0,limit).map(d=>`<button class="ghost" type="button" data-phone="${esc(d.serial)}">
                ${recIcon('phone')}<span>${esc(d.name || d.serial)}<small>${esc([d.serial,prepBlocked(d)].filter(Boolean).join(' · '))}</small></span>${recIcon('right')}</button>`).join('')
                || `<p role="status">${esc(all.length?t('accounts.phone_not_found'):t('ops.no_devices'))}</p>`;
            if(hits.length>limit)rows.insertAdjacentHTML('beforeend',`<button type="button" class="ghost" data-more>${esc(t('center.more'))}</button>`);
            if(!all.length) $('mActs').innerHTML=`<button type="button" class="primary" onclick="deviceConnectOpen()">${esc(t('connect.title'))}</button>`;
            rows.onclick=event=>{
                const btn=event.target.closest('button');
                if(!btn)return;
                if(btn.hasAttribute('data-more')){render(limit+10);rows.children[limit]?.focus();return;}
                state.serials=[btn.dataset.phone];show('prepare');
            };
        }
        input.oninput=()=>render();render();
        mount('prepare',input.parentElement);
        openModal();
    }
    function diagnostics() {
        const fleet=state.showFleet || !state.serials.length;
        const serial=state.focused || state.serials[0];
        if(fleet) fleetDiagnosticsOpen();
        else deviceDiagnosticsOpen(serial);
        const root=$(fleet?'fdRoot':'ddRoot');
        const available=()=>fleet?!FD_VIEW.busy:!DD_VIEW.busy && !DD_VIEW.outcomeBusy;
        mount('inspect',root,available);
        if(!state.serials.length)return;
        const scope=document.createElement('div');
        scope.className='center-diag-scope';
        scope.innerHTML=`<select aria-label="${esc(t('center.scope'))}">
            ${state.serials.map(id=>`<option value="${esc(id)}" ${!fleet && id===serial?'selected':''}>${esc(name(id))}</option>`).join('')}
            <option value="" ${fleet?'selected':''}>${esc(t('center.fleet'))}</option></select>`;
        if(!fleet){
            const mode=document.createElement('select');
            mode.setAttribute('aria-label',t('center.mode'));
            for(const [id,[label]] of Object.entries(DD_TABS))mode.add(new Option(label,id));
            mode.onchange=()=>{
                if(!available()){mode.value=DD_VIEW.tab;return toast(t('center.wait'));}
                ddViewTab(mode.value);
            };
            scope.append(mode);
        }
        root.before(scope);
        scope.firstElementChild.onchange=e=>{
            if(!available()){e.target.value=fleet?'':serial;return toast(t('center.wait'));}
            state.showFleet=!e.target.value;
            if(!state.showFleet)state.focused=e.target.value;
            diagnostics();
        };
    }
    function show(tab, focus=null) {
        if(focus && state.serials.includes(focus))state.focused=focus;
        if(tab==='inspect')return diagnostics();
        if(tab==='lab'){
            const back=()=>show('prepare');
            back.serials=state.serials.slice();
            back.access=state.access;
            back.mount=(slot,available)=>mount('lab',slot,available);
            return shiftWorkspace('lab',focus || (state.serials.length===1 ? state.serials[0] : null),issuesOnly,back);
        }
        if(!state.serials.length)return choose();
        state.access=null;
        prepareSession(state.serials,{handoff:true,pickedApp:state.pkg,center:state});
    }
    show(section);
}
