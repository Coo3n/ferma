'use strict';

function shiftTabs(active){
    const labels={profiles:t('zone.profiles'),lab:t('zone.lab')};
    return `<nav class="zone-tabs" aria-label="${esc(t('shift.open'))}">${Object.entries(labels).map(([id,label])=>
        `<button type="button" class="sm ghost" aria-pressed="${active===id}" ${active===id?'':`onclick="${id==='profiles'?"accountShiftOpen()":"shiftWorkspace('lab')"}"`}>${esc(label)}</button>`).join('')}</nav>`;
}

function shiftFirst(panel,profiles){
    const rows=$('shiftRows');
    panel.classList.add('is-empty');
    rows.innerHTML=`<div class="shift-first" role="status">${recIcon(profiles?'plus':'phone')}
        <strong>${esc(profiles?t('ops.add_profile'):t('ops.no_devices'))}</strong>
        <span>${esc(profiles?t('ops.add_profile_info'):t('ops.add_device_info'))}</span></div>`;
    $('mActs').innerHTML=`<button class="sm ghost" id="shiftRefresh">${recIcon('refresh')}${esc(t('zone.refresh'))}</button>
        <button class="primary" id="shiftFirst">${esc(profiles?t('accounts.novyy'):t('connect.title'))}</button>`;
    $('shiftRefresh').onclick=()=>profiles?accountShiftOpen():shiftWorkspace('lab');
    $('shiftFirst').onclick=()=>profiles?accAdd():deviceConnectOpen();
}

function labTargets(devices){
    return [...new Set(devices.filter(d=>d.online && d.enabled!==false && !d.busy_action && !d.busy_job &&
        !d.lab_state_error && !d.rest && !d.power_observation_error && (d.lab_only || d.available!==false)).map(d=>d.serial))];
}

function shiftWorkspace(view='lab',focusSerial=null,issuesOnly=false){
    const h=esc;
    modalSheet('wide','shift-sheet');
    $('mTitle').textContent=t('shift.open');
    $('mBody').innerHTML=`<section class="shift" id="zonePanel">${shiftTabs(view)}
        <div class="zone-fields">
          <select id="zoneFilter" aria-label="${h(t('zone.filter'))}"></select>
          <input id="zoneFind" type="search" aria-label="${h(t('zone.find'))}" placeholder="${h(t('zone.phones'))}">
        </div>
        <div id="zoneExtras"></div><div role="status" id="shiftInfo"></div><div id="shiftRows"></div>
        <small id="shiftNote">${h(t('zone.labnote'))}</small></section>`;
    const panel=$('zonePanel'), body=$('shiftRows'), info=$('shiftInfo'), filter=$('zoneFilter'), find=$('zoneFind'), footer=$('mActs');
    let monitoring=null,rows=[],targets=[],stamp='',selected=null,loading=false,position=0,probed=false;
    const current=()=>panel.isConnected&&$('modal').classList.contains('on');
    const categories={all:t('zone.allphones'),lab:t('zone.isolated'),alerts:t('zone.events'),flag:t('shift.lab'),unknown:t('zone.unread')};
    const output=()=>t('zone.diagnose');
    function actions(){
        footer.innerHTML=`<button class="sm ghost" id="shiftRefresh">${recIcon('refresh')}${h(t('zone.refresh'))}</button>
            <button type="button" class="primary" id="zoneMain">${h(output())}</button>`;
        $('shiftRefresh').onclick=()=>load(false);
        $('zoneMain').onclick=()=>load(true);
        $('zoneMain').disabled=!targets.length||targets.length>200;
        if(targets.length)$('zoneMain').textContent+=' · '+targets.length;
    }
    function render(){
        if(!current()||loading||selected)return;
        const terms=find.value.trim().toLowerCase().split(/\s+/);
        const matches=rows.filter(r=>terms.every(term=>r.search.includes(term)));
        const mode=filter.value||(issuesOnly?'alerts':'all');
        issuesOnly=false;
        filter.innerHTML=Object.entries(categories).map(([id,label])=>`<option value="${id}" ${mode===id?'selected':''}>${h(label)} · ${id==='all'?matches.length:matches.filter(r=>r.tags.includes(id)).length}</option>`).join('');
        const shown=matches.filter(r=>mode==='all'||r.tags.includes(mode));
        info.textContent=stamp;
        body.innerHTML=shown.map(r=>`<button type="button" class="ghost shift-record" data-zone="${r.i}">
            ${r.icon}<span><b>${h(r.name)}</b><small>${h(r.sub)}</small></span><span class="shift-work">${h(r.work)}</span>
            <span class="shift-why" data-attention="${r.warn}">${h(r.status)}</span>${recIcon('right')}</button>`).join('')||
            `<p class="zone-empty">${h(!rows.length?t('ops.no_devices'):t('shift.noresults'))}</p>`;
        body.scrollTop=0;
    }
    function showList(){
        $('zoneExtras').hidden=false;
        const previous=selected;
        selected=null;
        panel.querySelector('.zone-fields').hidden=false;
        body.classList.remove('zone-detail');
        actions();render();
        if(previous){
            body.scrollTop=position;
            body.querySelector(`[data-zone="${previous.i}"]`)?.focus({preventScroll:true});
        }
    }
    function detail(row){
        $('zoneExtras').hidden=true;
        position=body.scrollTop;selected=row;
        panel.querySelector('.zone-fields').hidden=true;
        info.textContent=row.sub;
        body.classList.add('zone-detail');
        const base=`<header>${row.icon}<strong>${h(row.name)}</strong></header>`;
        footer.innerHTML=`<button class="sm ghost" id="shiftRefresh">${h(t('zone.back'))}</button>`;
        $('shiftRefresh').onclick=showList;
        labDetail(row,base);
        body.scrollTop=0;
        $('shiftRefresh').focus({preventScroll:true});
    }
    function labDetail(row,base){
        const d=row.device,lock=!d.lab_only;
        const label=lock?t('zone.lock'):t('zone.unlock');
        body.innerHTML=base+`<p id="zoneStatus">${h(row.work)} · ${h(row.status)}</p><p>${h(t('zone.bound',{n:row.bound}))}</p>
          <div id="labImpact"></div>
          ${lock?'':`<div class="zone-sample"><small id="zoneSample"></small><button type="button" class="sm" id="zoneMeasure">${h(t('zone.measure'))}</button></div>
          <div id="labSnapshots"></div><div id="labBaseline"></div><div id="labHistory"></div>`}
          <div id="labCatalog"></div>
          <p>${h(lock?t('zone.lockinfo'):t('zone.unlockinfo'))}</p>
          <label class="zone-confirm"><input id="zoneConfirm" type="checkbox">${h(lock?t('zone.agree'):t('zone.agreeback'))}</label>`;
        labImpactMount($('labImpact'),d);
        labCatalogMount($('labCatalog'),d);
        if(!lock){
            const sample=$('zoneSample'),button=$('zoneMeasure');
            labSnapshots.mount($('labSnapshots'),d,row.bound);
            $('labSnapshots').addEventListener('avdrestored',()=>{
                row.reading={status:'restored'};row.adb=t('zone.no_sample');row.tags=row.tags.filter(tag=>tag!=='flag');
                row.baseWarn=false;updateFlags(row);paint();labCatalogMount($('labCatalog'),d);
            });
            const paint=()=>{
                const reading=row.reading;
                const historical=labWatch.observation(row.device,monitoring,reading);
                sample.textContent=reading?.report?t('zone.observed')+' · '+row.adb:
                    historical.stamp?historical.stamp+' · '+row.adb:t('zone.no_sample');
                labBaseline.mount($('labBaseline'),row.device,reading,()=>updateFlags(row));
                labWatch.history($('labHistory'),d,monitoring);
            };
            paint();
            button.disabled=!targets.includes(d.serial);
            button.onclick=async()=>{
                if(button.disabled||selected!==row)return;
                button.disabled=true;sample.textContent=t('zone.loading');
                try{
                    const [devices,accounts]=await Promise.all([api('/api/devices'),api('/api/accounts')]);
                    if(!current()||selected!==row)return;
                    const fresh=devices.find(p=>p.serial===d.serial);
                    if(!fresh?.lab_only||!labTargets(devices).includes(d.serial))throw Error(t('zone.blocked'));
                    const readings=(await post('/api/devices/readiness',{serials:[d.serial],force:true})).devices;
                    if(!current()||selected!==row)return;
                    const next=labRows([fresh],accounts,readings)[0];
                    Object.assign(row,next);
                    paint();
                    labCatalogMount($('labCatalog'),fresh);
                    $('zoneStatus').textContent=row.work+' · '+row.status;
                    const details=$('labBaseline').querySelector('details');
                    if(details)details.open=true;
                }catch(e){if(current()&&selected===row)sample.textContent=e.message;}
                finally{button.disabled=false;}
            };
        }
        const blocked=d.busy_job||d.busy_action||d.lab_state_error||typeof d.lab_only!=='boolean';
        if(blocked){
            $('zoneConfirm').parentElement.textContent=t('zone.blocked');
            return;
        }
        const button=document.createElement('button');
        button.className=lock?'primary':'sm';button.disabled=true;button.textContent=label;
        footer.append(button);
        const confirm=$('zoneConfirm');
        confirm.onchange=()=>button.disabled=!confirm.checked;
        button.onclick=async()=>{
            if(!current()||selected!==row||button.disabled||!confirm.checked)return;
            confirm.disabled=button.disabled=$('shiftRefresh').disabled=true;
            try{
                const result=await post('/api/devices/'+encodeURIComponent(d.serial)+'/lab',{enabled:lock});
                if(!current()||selected!==row)return;
                if(result.lab_only!==lock)throw Error(t('zone.failure'));
                selected=null;filter.value='all';focusSerial=lock?d.serial:null;await load(false);
            }catch(err){
                if(!current()||selected!==row)return;
                info.textContent=err.message;
                $('shiftRefresh').disabled=false;
            }
        };
    }
    function updateFlags(row){
        const {device:d,reading}=row;
        const sample=labWatch.observation(d,monitoring,reading);
        const changes=labBaseline.compare(d,reading).changes;
        const latest=monitoring?.history[0];
        const event=reading?.status==='restored'?null:sample.recorded;
        const description=labWatch.describe(event);
        row.tags=row.tags.filter(tag=>tag!=='alerts');
        const attention=labWatch.attention(event);
        if(changes.length||attention)row.tags.push('alerts');
        const recent=event&&description?new Date(latest.at*1000).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})+' · '+description:'';
        row.status=changes[0]||recent||(sample.stamp?sample.stamp+' · ':'')+row.adb;
        row.warn=row.baseWarn||attention||!!changes.length;
        row.search=[row.sub,row.status,row.name,row.work,row.adb,...changes].join(' ').toLowerCase();
        if(selected===row&&$('zoneStatus'))$('zoneStatus').textContent=row.work+' · '+row.status;
        return row;
    }
    function labRows(devices,accounts,readings){
        const result=devices.map(d=>{
            const reading=readings?.[d.serial],sample=labWatch.observation(d,monitoring,reading),r=sample.report;
            const tags=d.lab_only?['lab']:[];
            const flag=r?.adb_shell_root===true||r?.su_present===true;
            const unknown=typeof r?.adb_shell_root!=='boolean'||typeof r?.su_present!=='boolean';
            if(flag)tags.push('flag');
            if(unknown)tags.push('unknown');
            const work=d.lab_state_error?t('zone.failure'):d.lab_only?t('zone.isolated'):typeof d.lab_only==='boolean'?t('zone.general'):t('zone.nogate');
            const status=d.busy_action||d.busy_job?t('zone.busy'):!d.online?t('zone.offline'):!targets.includes(d.serial)?t('zone.skip'):
                r?.adb_shell_root===true?t('zone.root'):r?.su_present===true?t('zone.su'):unknown?(reading?t('zone.unknownadb'):t('zone.unread')):t('zone.basic');
            const name=d.name||d.serial,sub=[d.model,d.serial===name?'':d.serial].filter(Boolean).join(' · ');
            return updateFlags({sub,device:d,work,reading,adb:status,tags,name,icon:recIcon('phone'),
                baseWarn:flag||d.lab_state_error||(!!reading&&unknown),rank:d.lab_state_error?0:d.lab_only?1:flag?2:3,
                bound:accounts.filter(a=>a.serial===d.serial).length});
        });
        return result.sort((a,b)=>Number(b.tags.includes('alerts'))-Number(a.tags.includes('alerts'))||a.rank-b.rank);
    }
    async function load(probe){
        if(!current()||loading)return;
        loading=true;
        filter.disabled=find.disabled=true;
        body.inert=true;footer.replaceChildren();info.textContent=t('zone.loading');
        try{
            const [devices,accounts,history]=await Promise.all([api('/api/devices'),api('/api/accounts'),api('/api/lab-watch').catch(()=>null)]);
            if(!current())return;
            $('zoneExtras').replaceChildren();
            monitoring=history;
            if(!current())return;
            targets=labTargets(devices);
            probed=probe&&targets.length>0&&targets.length<=200;
            const readings=probed?(await post('/api/devices/readiness',{serials:targets,force:true})).devices:null;
            if(!current())return;
            rows=labRows(devices,accounts,readings);
            if(!current())return;
            labWatch.mount($('zoneExtras'),monitoring,()=>load(false));
            if(!rows.length){
                shiftFirst(panel,false);
                $('zoneExtras').hidden=!monitoring?.settings.minutes;
                return;
            }
            rows.forEach((r,i)=>r.i=i);
            stamp=(targets.length>200?t('zone.limit'):probed?t('zone.checked',{n:targets.length,f:rows.filter(r=>r.tags.includes('flag')).length,u:rows.filter(r=>r.tags.includes('unknown')&&targets.includes(r.device.serial)).length}):t('zone.summary',{n:devices.length,f:rows.filter(r=>r.device.lab_only).length}));
            loading=false; showList();
            if(focusSerial){const row=rows.find(r=>r.device?.serial===focusSerial);focusSerial=null;if(row)detail(row);}
        }catch(e){
            if(!current())return;
            $('zoneExtras').replaceChildren();
            targets=[];rows=[];stamp=e.message||t('zone.problem');loading=false;showList();
            info.textContent=stamp;body.textContent=t('zone.problem');
        }finally{
            if(current()){filter.disabled=find.disabled=loading=body.inert=false;}
        }
    }
    body.onclick=e=>{
        const el=e.target.closest('[data-zone]');
        if(el&&!selected&&!loading)detail(rows[Number(el.dataset.zone)]);
    };
    find.oninput=filter.onchange=render;

    openModal();
    panel.querySelector('.zone-tabs [aria-pressed=true]')?.focus({preventScroll:true});
    load(false);
}

toolsRegister({id:'lab',icon:'sliders',title:t('zone.lab'),sub:t('ops.lab_sub'),
    open:()=>shiftWorkspace('lab')});
