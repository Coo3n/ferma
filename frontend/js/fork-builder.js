'use strict';
const FORK_ACTIONS = {
    screenshot:['Сделать снимок',()=>({kind:'screenshot',args:{}})],
    pause:['Подождать 2 секунды',()=>({kind:'sleep',args:{seconds:2}})],
    back:['Нажать «Назад»',()=>({kind:'key',args:{name:'back'}})],
    stop:['Завершить с ошибкой',()=>({kind:'finish',args:{result:'fail',reason:'Условие сценария'}})],
    done:['Завершить успешно',()=>({kind:'finish',args:{result:'ok'}})]
};
// Развилка создаётся сразу в списке. Цель и обе ветки используют
// обычный редактор и весь каталог действий, включая запись с телефона.
function forkOpen() {
    if (REC.teach || REC.situationSession || REC.situationRuleEdit || REC.sel?.size) return;
    if (recInsertDepth() >= BLOCK_DEPTH_MAX) return toast(t('rec.slishkom_gluboko', {n: BLOCK_DEPTH_MAX}), 'bad');
    const prev = REC.insertAfter && recFind(REC.insertAfter);
    const parent = prev ? (blockIsHead(prev) ? prev.id : prev.parent ?? null) : null;
    const pair = forkBuild();
    for (const step of pair) {
        step.parent = parent;
        if (prev?.stage) step.stage = {...prev.stage};
    }
    const before = REC.open;
    REC.steps.splice(prev ? REC.steps.indexOf(prev) + 1 : REC.steps.length, 0, ...pair);
    REC.open = pair[0].id;
    if (prev) REC.insertAfter = pair[0].id;
    recRender();
    recSave();
    recRevealBlock(before);
    toast(t('rec.fork_added'));
}
function forkBuild(field,target,lanes){
    const blank = arguments.length === 0;
    if (blank) lanes = [[], []];
    else if (!['text','textContains','resourceId'].includes(field)||!target.trim()||lanes.length!==2) return [];
    const pair_id=recStepUid(), steps=[];
    for(const [index,lane] of lanes.entries()){
        if((!blank && !lane.length)||lane.slice(0,-1).some(key=>['done','stop'].includes(key)))return [];
        const head={kind:'if_seen',args:{negate:!!index,timeout:3,pair_id,...(index?{otherwise:true}:{})},any:blank ? [] : [field+'='+JSON.stringify(target.trim())]};
        const make=data=>({uid:recStepUid(),id:REC.nextId++,parent:null,param:null,note:'',warn:'',...data});
        const node=make(head);
        steps.push(node,...lane.map(key=>make({...FORK_ACTIONS[key][1](),parent:node.id})));
    }
    return steps;
}
