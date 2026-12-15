'use strict';
const FORK_ACTIONS = {
    screenshot:['Сделать снимок',()=>({kind:'screenshot',args:{}})],
    pause:['Подождать 2 секунды',()=>({kind:'sleep',args:{seconds:2}})],
    back:['Нажать «Назад»',()=>({kind:'key',args:{name:'back'}})],
    stop:['Завершить с ошибкой',()=>({kind:'finish',args:{result:'fail',reason:'Условие сценария'}})],
    done:['Завершить успешно',()=>({kind:'finish',args:{result:'ok'}})]
};
function forkOpen(){
    if(REC.teach || REC.on) return toast('Сначала остановите запись.');
    modalSheet('story-sheet','fork-sheet');
    $('mTitle').textContent='Условие с двумя ветками';
    $('mBody').innerHTML=`<div class="fork">
      <div class="fork-test"><strong>${recIcon('eye')}Что искать на экране?</strong>
      <select id="forkTest" aria-label="Способ поиска"><option value="text">Точный текст</option><option value="textContains">Часть текста</option><option value="resourceId">ID элемента</option></select>
      <input id="forkTarget" aria-label="Что искать" maxlength="160" placeholder="Например, Готово" oninput="$('forkSave').disabled=!this.value.trim()"></div>
      <div class="fork-lanes">${['Есть на экране','Нет на экране'].map((name,i)=>`<section><strong>${recIcon(i?'eye-off':'check-circle')}${name}</strong><div id="lane${i}"></div>
        <button class="sm ghost" onclick="forkAdd(${i})">${recIcon("plus")}Добавить действие</button></section>`).join('')}</div>
      <p>Проверка займёт до 3 секунд. Телефон выполнит одну из двух веток в конце сценария.</p></div>`;
    $('mActs').innerHTML='<button onclick="closeModal()">Отмена</button><button id="forkSave" class="primary" disabled onclick="forkSave()">Добавить условие</button>';
    forkAdd(0,'screenshot');forkAdd(1,'pause');openModal();
}
function forkAdd(i,initial='pause'){
    const lane=$('lane'+i);
    if(lane.children.length>=10)return toast('Остальные шаги можно добавить в редакторе.');
    lane.insertAdjacentHTML('beforeend',`<div><select aria-label="Действие ${i?'если нет':'если есть'}">${Object.entries(FORK_ACTIONS).map(([id,[label]])=>`<option value="${id}" ${initial===id?'selected':''}>${label}</option>`).join('')}</select>
    <button class="sm ghost" aria-label="Удалить действие" onclick="if(this.parentNode.parentNode.children.length>1)this.parentNode.remove();else toast('Оставьте хотя бы одно действие.')">${recIcon('trash')}</button></div>`);
}
function forkBuild(field,target,lanes){
    if(!['text','textContains','resourceId'].includes(field)||!target.trim()||lanes.length!==2)return [];
    const pair_id=recStepUid(), steps=[];
    for(const [index,lane] of lanes.entries()){
        if(!lane.length||lane.slice(0,-1).some(key=>['done','stop'].includes(key)))return [];
        const head={kind:'if_seen',args:{negate:!!index,timeout:3,pair_id,...(index?{otherwise:true}:{})},any:[field+'='+JSON.stringify(target.trim())]};
        const make=data=>({uid:recStepUid(),id:REC.nextId++,parent:null,param:null,note:'',warn:'',...data});
        const node=make(head);
        steps.push(node,...lane.map(key=>make({...FORK_ACTIONS[key][1](),parent:node.id})));
    }
    return steps;
}
function forkSave(){
    if(REC.teach || REC.on)return toast('Сначала остановите запись.');
    const steps=forkBuild($('forkTest').value,$('forkTarget').value,[0,1].map(i=>Array.from($('lane'+i).querySelectorAll('select'),s=>s.value)));
    if(!steps.length)return toast('Завершение должно быть последним действием в ветке.');
    REC.steps.push(...steps);REC.open=steps[0].id;REC.insertAfter=null;
    closeModal();recRender();recSave();
    $('recSteps').scrollTop=$('recSteps').scrollHeight;
}
