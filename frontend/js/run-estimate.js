'use strict';

// Advisory preview only. A projection must never gate the existing launch.
const runEstimateOwners = new WeakMap();

function runEstimateScope(){
    const select=$('rdScen');
    if(!select || !$('modal')?.classList.contains('on') || !RD.check || RD.submitting ||
       (RD.flow && RD.flowStep!==2) || RD.mode==='accounts' || RD.mode==='groups' || RD.dataMode ||
       select._rdAccepted || select._rdRecoveryOnly || rdUnconfirmedCommand())return null;
    const sc=rdScenario(),serials=rdRunnable(),repeat=Number($('rdRepeat')?.value);
    if(!sc||!serials.length||serials.length>200||!Number.isInteger(repeat)||repeat<1||repeat>200)return null;
    const trial=serials.length>1&&$('rdTrial')?.checked
        ? rdTrialPlan(serials,S.devices,RD.trialFirst,RD.check.devices)?.first : null;
    return {payload:{scenario:sc.key,serials,params:rdParams()},repeat,trial};
}

function runEstimateHtml(data,scope){
    const labels=new Map(S.devices.map(d=>[d.serial,d.name||d.serial]));
    const valid=n=>n===null||Number.isFinite(n)&&n>=0;
    if(!Array.isArray(data?.devices)||!Number.isInteger(data.minimum_samples)||data.minimum_samples<3
        || data.devices.length!==scope.payload.serials.length)throw Error();
    const byId=new Map(data.devices.map(d=>[d.serial,d]));
    const rows=scope.payload.serials.map(serial=>{
        const row=byId.get(serial);
        if(!row||!valid(row.waiting_seconds)||!valid(row.seconds)
            ||!Number.isInteger(row.sample_count)||row.sample_count<0
            ||row.seconds!==null&&row.sample_count<data.minimum_samples)throw Error();
        return row;
    });
    const time=n=>{
        const sec=Math.max(1,Math.round(n)),mins=Math.floor(sec/60);
        if(!mins)return sec+' с';
        if(mins>=60)return Math.floor(mins/60)+' ч '+mins%60+' мин';
        return mins+' мин'+(sec%60?' '+sec%60+' с':'');
    };
    const wait=row=>row.reason || (row.waiting_seconds===null?'Ожидание неизвестно':
        row.waiting_seconds===0?'Без очереди':'Очередь ≈ '+time(row.waiting_seconds));
    const duration=row=>data.incomplete?'Сверьте версию и параметры':
        row.seconds===null?'Мало истории · '+row.sample_count+' из '+data.minimum_samples:
        'Сценарий ≈ '+time(row.seconds);
    const description=row=>esc(wait(row))+' · '+esc(duration(row));
    const tip='Оценка на один запуск по медиане успешных прогонов с теми же версией, настройками, телефоном и привязками. '+
        (scope.repeat>1?'Повторов на телефон — '+scope.repeat+'. ':'')+
        (scope.trial?'Остальные телефоны ждут пробу. Её время в очередь не входит.':'Время подготовки не учитывается.');
    if(rows.length===1)return '<span>'+description(rows[0])+'</span><small>'+
        (rows[0].seconds===null?'':('Прогонов для оценки — '+rows[0].sample_count+'. '))+
        (scope.repeat>1?'Повторов на телефон — '+scope.repeat+'. Время указано для одного прогона.':'Время подготовки не учитывается.')+'</small>';
    const known=rows.filter(r=>r.seconds!==null);
    const top=scope.trial?rows.find(r=>r.serial===scope.trial):null;
    const count=rows.filter(r=>r.waiting_seconds===0).length;
    const heading=top?'Проба · '+esc(labels.get(top.serial)||top.serial)+' · '+description(top):
        'Без очереди · '+count+' из '+rows.length+' · '+(data.incomplete?'Сверьте параметры':'Оценка длительности · '+known.length+' из '+rows.length);
    return '<details><summary>'+heading+'</summary><small>'+esc(tip)+'</small><ul>'+
      rows.map(row=>'<li><b>'+esc(labels.get(row.serial)||row.serial)+'</b><span>'+description(row)+'</span></li>').join('')+
      '</ul></details>';
}

function runEstimateRefresh(){
    const box=$('rdEstimate');
    if(!box)return;
    const previous=runEstimateOwners.get(box);
    let scope;
    try{scope=runEstimateScope();}catch{scope=null;}
    if(!scope){
        clearTimeout(previous?.timer);
        runEstimateOwners.delete(box);
        box.hidden=true;
        return;
    }
    const key=JSON.stringify(scope);
    if(previous?.key===key&&previous.check===RD.check&&Date.now()-previous.at<30000)return;
    clearTimeout(previous?.timer);
    const owner={key,check:RD.check,at:Date.now()};
    runEstimateOwners.set(box,owner);
    box.hidden=false;
    box.textContent='Оцениваем очередь и длительность…';
    function current(){
        return box.isConnected&&$('rdEstimate')===box&&runEstimateOwners.get(box)===owner
            &&RD.check===owner.check&&JSON.stringify(runEstimateScope())===key;
    }
    owner.timer=setTimeout(async()=>{
        try{
            if(!current())return;
            const data=await post('/api/queue-forecast/preview',scope.payload);
            if(!current())return;
            box.innerHTML=runEstimateHtml(data,scope);
        }catch{
            if(box.isConnected&&runEstimateOwners.get(box)===owner)box.textContent='Оценка времени недоступна';
        }
    },300);
}
