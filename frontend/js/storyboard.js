'use strict';
// A shooting brief stays local. Only explicitly copied lines enter the AI outline.
function boardTakes(row) {
    if (!Array.isArray(row?.takes) || !row.takes.length) return {};
    const takes=row.takes.slice(0,30).map(note=>typeof note==='string'?note.slice(0,180):'');
    const best=Number.isInteger(row.best) && row.best>0 && row.best<=takes.length ? row.best : 0;
    return {takes,best};
}
function boardRead(b) {
    if (!b || typeof b.topic !== 'string' || !Array.isArray(b.rows)) return null;
    return {topic:b.topic.slice(0,200),rows:b.rows.slice(0,30).map(r=>({
        ...boardTakes(r),
        shot:String(r?.shot||'').slice(0,700), line:String(r?.line||'').slice(0,700),
        seconds:Math.min(90,Math.max(1,parseInt(r?.seconds,10)||4))
    }))};
}
function boardGenerate(kind,topic) {
    const video=kind==='video', album=kind==='album';
    return [
        [video?'Крупный план результата. Начните с самого неожиданного кадра.':album?'Обложка с результатом':'Заголовок',topic,3],
        [video?'Общий план. Покажите исходную ситуацию.':album?'Снимок до изменений':'Предыстория','С чего всё началось и почему мне это важно?',5],
        [video?'Снимите процесс сверху. Покажите один ключевой шаг.':album?'Деталь процесса с пояснением':'Что я сделал','Первый шаг, который я советую повторить.',7],
        [video?'Сравните два кадра с одной точки.':album?'Сравнение до и после':'Вывод','Что изменилось и что я сделал бы иначе?',5],
        [video?'Посмотрите в камеру, оставьте паузу после вопроса.':album?'Финальная карточка':'Вопрос читателю','А как бы вы поступили на моём месте?',4]
    ].map(([shot,line,seconds])=>({shot,line,seconds}));
}
function boardHtml(d) {
    const b=d.board;
    return `<details class="story-plan board" ${d.boardOpen?'open':''} ontoggle="if(this.isConnected) STAGES.draft.boardOpen=this.open">
      <summary>${recIcon('layers')}${d.kind==='post'?'Структура поста':'Раскадровка'}<span id="boardTotal"></span></summary>
      <div class="plan-body"><label>Тема<input id="boardTopic" maxlength="200" value="${esc(b?.topic||'')}" placeholder="Как я снял первый ролик" oninput="boardTopicEdit(this.value)"></label>
      <div class="plan-actions"><button class="sm" type="button" onclick="boardMake()">${recIcon("layers")}По шаблону</button><button type="button" class="sm" onclick="boardAi(this)">${recIcon("sparkle")}Составить с ИИ</button><button type="button" class="sm" onclick="boardChange(-1,'add')">${recIcon('plus')}Вручную</button></div>
      <div id="boardShoot" hidden></div>
      ${typeof cutPreviewEntry==='function'?cutPreviewEntry(d):''}<div id="boardRows"></div></div></details>`;
}
function boardCurrent(){
    return STAGES.draft.board ||= {topic:'',rows:[]};
}
function boardTopicEdit(v){boardCurrent().topic=v;storySave(STAGES.draft);}
function boardMake(){
    const b=boardCurrent(), topic=b.topic.trim();
    if(!topic){$('boardTopic').focus();return toast('Введите тему сюжета.');}
    if(b.rows.length && !confirm(boardReplacePrompt(b)))return;
    b.rows=boardGenerate(STAGES.draft.kind,topic);
    storySave(STAGES.draft);boardRender();
}
function boardEdit(i,k,v){
    boardCurrent().rows[i][k]=k==='seconds'?Math.min(90,Math.max(1,parseInt(v,10)||1)):v;
    storySave(STAGES.draft);boardTotal();
}
function boardChange(i,action){
    const rows=boardCurrent().rows;
    if(action==='add'){
        if(rows.length>=30)return toast('В плане уже 30 частей.');
        rows.push({line:'',shot:'',seconds:4});i=rows.length-1;
    }else if(action==='remove'){
        if((rows[i].line||rows[i].shot||rows[i].takes?.length)&&!confirm(rows[i].takes?.length?'Удалить кадр со всеми отметками дублей?':'Удалить эту часть?'))return;
        rows.splice(i,1);
    }else{
        const j=i+action;
        if(!rows[j])return;
        [rows[i],rows[j]]=[rows[j],rows[i]];i=j;
    }
    storySave(STAGES.draft);boardRender();
    $('boardRows').children[i]?.querySelector('textarea')?.focus();
}
function boardTotal(){
    const rows=STAGES.draft.board?.rows||[];
    $('boardTotal').textContent=rows.length?(STAGES.draft.kind==='video'?rows.reduce((s,r)=>s+r.seconds,0)+' с':String(rows.length)):'';
}
function boardRender(){
    if(!$('boardRows'))return;
    const d=STAGES.draft, rows=d.board?.rows||[], video=d.kind==='video';
    boardTotal();
    $('boardRows').innerHTML=rows.map((r,i)=>`<section>
        <div><strong>${recIcon(video?'video':d.kind==='album'?'image':'text-input')}${video?'Кадр':d.kind==='album'?'Слайд':'Часть'} ${i+1}</strong>
        ${video?`<input aria-label="Длительность в секундах" type="number" min="1" max="90" value="${r.seconds}" onchange="boardEdit(${i},'seconds',this.value);this.value=boardCurrent().rows[${i}].seconds"> с`:''}
        <button type="button" class="sm ghost" aria-label="Выше" ${i?'':'disabled'} onclick="boardChange(${i},-1)">${recIcon('up')}</button>
        <button type="button" class="sm ghost" aria-label="Ниже" ${i===rows.length-1?'disabled':''} onclick="boardChange(${i},1)">${recIcon('down')}</button>
        <button type="button" class="sm ghost" aria-label="Удалить часть" onclick="boardChange(${i},'remove')">${recIcon('trash')}</button></div>
        ${['shot','line'].map((k,j)=>`<label>${j?'Текст':video?'Что снять':d.kind==='album'?'Что показать':'Смысл'}<textarea rows="3" maxlength="700" aria-label="${j?'Текст':'Описание'} ${i+1}" placeholder="${j?'Текст':'Описание'}" oninput="boardEdit(${i},'${k}',this.value)">${esc(r[k])}</textarea></label>`).join('')}</section>`).join('')+
        (rows.length?'<button type="button" class="sm" onclick="boardUse()">Перенести в план для подписи</button>':'');
    boardShootRender(d);
    if(typeof cutPreviewRefresh==='function') cutPreviewRefresh(d);
}
function boardUse(){
    const b=boardCurrent(), video=STAGES.draft.kind==='video';
    const value=[b.topic,...b.rows.map((r,i)=>`${i+1}. ${video?r.seconds+' с · ':''}${r.shot} — ${r.line}`)].join('\n');
    if(STAGES.draft.outline?.trim()&&!confirm('Заменить текст плана раскадровкой?'))return;
    const input=$('storyOutline');
    input.closest('details').open=true;input.value=value;
    STAGES.draft.planIndex=null; storyField('outline',value);input.focus();
}

async function boardAi(btn){
    const d=STAGES.draft, b=boardCurrent(), text=b.topic.trim(), initial=JSON.stringify(b);
    if(!text){$('boardTopic').focus();return toast('Введите тему сюжета.');}
    const current=()=>btn.isConnected && $('modal').classList.contains('on') && STAGES.draft===d && !STAGES.pending && initial===JSON.stringify(d.board);
    btn.disabled=true;btn.textContent='Подключение…';
    try{
        const {url,model}=await api('/api/vlm');
        if(!current())return;
        if(!url||!model)return toast('Подключите модель в настройках ИИ или выберите «По шаблону».');
        if(!confirm('Передать тему и формат модели '+model+' ('+new URL(url).host+')? Файлы останутся на компьютере.'))return;
        btn.textContent='Пишу сюжет…';
        const {rows}=await post('/api/ai/story-text',{kind:d.kind,mode:'board',text,url,model});
        if(!current())return btn.isConnected && toast('План изменился. Повторите запрос.');
        if(!Array.isArray(rows)||!rows.length)throw new Error();
        if(b.rows.length&&!confirm(boardReplacePrompt(b)+'\n\n'+rows.map(r=>r.line).join('\n')))return;
        b.rows=boardRead({topic:text,rows}).rows;
        storySave(d);boardRender();
    }catch(e){
        if(current())toast([400,409,502].includes(e.status)?e.message:'ИИ недоступен. Попробуйте «По шаблону».','bad');
    }finally{btn.disabled=false;btn.innerHTML=recIcon('sparkle')+'Составить с ИИ';}
}

// Take numbers and notes travel with each shot. They never enter boardUse or the AI request.
function boardReplacePrompt(b) {
    return b.rows.some(r=>r.takes?.length)
        ? 'Заменить план? Отметки дублей и заметки к ним будут потеряны.'
        : 'Заменить текущую раскадровку новым планом?';
}
function boardNextShot(rows, after=-1) {
    for(let n=1;n<=rows.length;n++){
        const i=(after+n)%rows.length;
        if(!rows[i].best)return i;
    }
    return -1;
}
function boardShootRender(d, i=-1) {
    const host=$('boardShoot');
    if(!host)return;
    const rows=d.board?.rows||[], row=rows[i];
    host.hidden=d.kind!=='video'||!rows.length;
    $('boardRows').hidden=!host.hidden && !!row;
    if(host.hidden)return;
    const done=rows.filter(r=>r.best).length;
    const count='В монтаж · '+done+' из '+rows.length;
    const next=boardNextShot(rows,i);
    if(!row){
        host.innerHTML='<button class="sm shoot-entry" type="button" onclick="boardShootOpen()">'+recIcon('camera')+
            '<b>Режим съёмки</b><span>'+count+'</span>'+recIcon('right')+'</button>';
        return;
    }
    const takes=row.takes||[];
    host.innerHTML=`<div class="shoot-head">
        <button type="button" class="sm ghost" onclick="boardShootOpen(-1)">${recIcon('back')}К плану</button>
        <strong role="status">${count}</strong></div>
        <div class="shoot-strip" aria-label="Выбрать кадр">${rows.map((r,j)=>
            `<button type="button" class="sm" aria-pressed="${i===j}" aria-label="Кадр ${j+1}${r.best?', в монтаж':''}" onclick="boardShootOpen(${j})">${r.best?recIcon('check'):''}${j+1}</button>`).join('')}</div>
        <div class="shoot-card"><strong tabindex="-1" id="shootTitle">Кадр ${i+1} · ${row.seconds} с</strong>
        <span>${esc(row.shot || 'Добавьте описание кадра в плане')}</span>
        ${row.line?`<p>${esc(row.line)}</p>`:''}</div>
        <small>Снимайте на камеру, здесь отмечайте дубли. В список для монтажа попадёт один дубль на кадр.</small>
        <div class="shoot-buttons">
        <button type="button" class="sm primary" onclick="boardTake(${i})" ${takes.length>=30?'disabled':''}>${recIcon('plus')}Отметить дубль</button>
        ${next>=0 && next!==i?`<button type="button" class="sm" onclick="boardShootOpen(${next})">К кадру ${next+1}${recIcon('right')}</button>`:''}
        </div>
        ${takes.map((note,j)=>`<div class="shoot-take" data-best="${row.best===j+1}">
            <label for="takeNote${j}">Дубль ${j+1}</label>
            <input id="takeNote${j}" type="text" maxlength="180" placeholder="Имя файла или заметка" value="${esc(note)}" oninput="boardTakeNote(${i},${j},this.value)">
            <button type="button" class="sm" aria-pressed="${row.best===j+1}" onclick="boardBest(${i},${j})">${row.best===j+1?recIcon('check')+'Выбран':'В монтаж'}</button>
        </div>`).reverse().join('')}
        ${takes.length?`<button type="button" class="sm ghost" onclick="boardUndoTake(${i})">Отменить отметку дубля ${takes.length}</button>`:''}
        ${done?'<button type="button" class="sm" onclick="boardExportTakes()">'+recIcon('download')+'Список для монтажа · TXT</button>':''}`;
}
function boardShootOpen(i) {
    const d=STAGES.draft;
    if(i===undefined)i=Math.max(0,boardNextShot(d.board.rows));
    boardShootRender(d,i);
    const host=$('boardShoot');
    host.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest',inline:'center'});
    host.scrollIntoView({block:'start'});
    (i===-1?host.querySelector('button'):$('shootTitle'))?.focus({preventScroll:true});
}
function boardTake(i){
    const row=boardCurrent().rows[i];
    if(!row || STAGES.pending || row.takes?.length>=30)return;
    (row.takes ||= []).push('');
    storySave(STAGES.draft);
    boardShootRender(STAGES.draft,i);
    $('boardShoot').querySelector('.shoot-strip [aria-pressed=true]')?.scrollIntoView({block:'nearest',inline:'center'});
    $('takeNote'+(row.takes.length-1))?.focus();
}
function boardUndoTake(i){
    const row=boardCurrent().rows[i];
    if(!row?.takes?.length || STAGES.pending)return;
    if((row.best===row.takes.length||row.takes.at(-1)) && !confirm('Убрать последний дубль вместе с его заметкой?'))return;
    if(row.best===row.takes.length)row.best=0;
    row.takes.pop();
    storySave(STAGES.draft);
    boardShootOpen(i);
}
function boardTakeNote(i,j,value){
    const row=boardCurrent().rows[i];
    if(row?.takes?.[j]===undefined || STAGES.pending)return;
    row.takes[j]=value.slice(0,180);
    storySave(STAGES.draft);
}
function boardBest(i,j){
    const rows=boardCurrent().rows, row=rows[i];
    if(row?.takes?.[j]===undefined || STAGES.pending)return;
    row.best=row.best===j+1?0:j+1;
    storySave(STAGES.draft);
    const next=boardNextShot(rows,i);
    boardShootOpen(row.best && next>=0 ? next : i);
}
function boardCutList(board){
    return [board.topic,...board.rows.map((r,i)=>{
        const note=r.best?r.takes[r.best-1]:'';
        return [`Кадр ${i+1} · ${r.seconds} с · ${r.best?'Дубль '+r.best:'Дубль не выбран'}`,note,r.shot,r.line].filter(Boolean).join('\n');
    })].join('\n\n');
}
function boardExportTakes(){
    const a=document.createElement('a');
    const url=URL.createObjectURL(new Blob([boardCutList(boardCurrent())],{type:'text/plain;charset=utf-8'}));
    a.download='shot-list.txt';
    a.href=url;
    a.click();
    setTimeout(()=>URL.revokeObjectURL(url),30000);
}
