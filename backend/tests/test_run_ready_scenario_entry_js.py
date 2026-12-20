"""A selected parameterless scenario starts at phones without losing edit/review."""
from test_run_command_recovery_js import run_js


def test_ready_scenario_skips_only_initial_empty_stage_and_preserves_navigation():
    run_js(r'''
const a=make(),{c,nodes}=a;
nodes.rdWho.querySelector=()=>null;
for(const id of ['rdParameters','rdFlowBack','rdFlowNext','rdFlowSummary','rdFlowProgress','rdFlowChoiceError',
    ...[0,1,2].flatMap(i=>['rdFlowPanel'+i,'rdFlowTitle'+i,'rdFlowMark'+i])]) {
 nodes[id]={...nodes.rdGo,id,dataset:{},hidden:false};
}
c.S.scenarios.push({key:'with-input',name:'With input',params:{text:{type:'str',default:'hello'}}});
let callback=()=>true;
c.openRunDialog({scenario:'demo',serials:['a'],onAccepted:callback});
const owner=nodes.rdScen;
assert(nodes.mBody.innerHTML.includes('id="rdRepeat"'));
assert(!nodes.mBody.innerHTML.includes('id="rdFlowRepeatsSummary"'),'repeat count must be directly editable');
assert.equal(c.window.RD.flowStep,1,'selected scenario without parameters should open at phones');
assert.equal(nodes.rdFlowPanel1.hidden,false);
assert.equal(nodes.rdGo.hidden,true,'entry must never expose an immediate execution button');
assert.equal(nodes.rdFlowBack.hidden,false,'ordinary scenario must remain changeable');
c.rdFlowShow(c.window.RD.flowStep-1);
assert.equal(nodes.rdFlowPanel0.hidden,false);
assert.equal(nodes.rdParameters.hidden,true,'empty parameters must not create a blank section on Back');
assert.equal(nodes.rdScen.disabled,false);
nodes.rdScen.value='with-input';c.rdScenarioChanged();
assert.equal(c.rdScenario().key,'with-input');
assert.equal(nodes.rdParameters.hidden,false,'a scenario with inputs must expose its parameters');
c.rdFlowNext();assert.equal(c.window.RD.flowStep,1);
c.rdFlowNext();assert.equal(c.window.RD.flowStep,2);
assert.equal(nodes.rdGo.hidden,false);
assert.strictEqual(nodes.rdScen,owner,'navigation replaced the accepted-command owner');
assert.strictEqual(nodes.rdScen._rdOnAccepted,callback);
c.rdFlowShow(0);assert.equal(c.window.RD.flowStep,0,'review must still allow changing scenario');
assert.equal(requests.length,0,'entry/back/review must not dispatch execution');

c.openRunDialog({scenario:'with-input',params:{text:'preserved'},serials:['a']});
assert.equal(c.window.RD.flowStep,0,'parameter input must not be skipped');
assert.equal(c.window.RD.preset.params.text,'preserved');
c.openRunDialog({scenario:'demo'});
c.openRunDialog({});assert.equal(c.window.RD.flowStep,0,'remembered scenario is not an explicit choice');
c.openRunDialog({scenario:'demo',serials:[]});
c.rdFlowNext();assert.equal(c.window.RD.flowStep,1,'empty phone selection must block review');
assert.equal(nodes.rdFlowChoiceError.hidden,false);
c.openRunDialog({scenario:'demo',serials:['a'],expected_revision:'a'.repeat(64)});
assert.equal(c.window.RD.flowStep,1);assert.equal(nodes.rdFlowBack.hidden,true);
assert.equal(nodes.rdScen.disabled,true,'verified revision must remain pinned');
c.rdFlowShow(0);assert.equal(c.window.RD.flowStep,1);
c.rdFlowNext();assert.equal(c.window.RD.flowStep,2);
c.openRunDialog({scenario:'demo',serials:['a'],expected_revision:'a'.repeat(64),params:{}});
assert.equal(c.window.RD.flowStep,0,'verified handoff with explicit params retains its original flow');
assert.equal(requests.length,0);
console.log('DONE');
''')


def test_scenario_identity_survives_phone_editing_and_search():
    run_js(r'''
const {c,nodes}=make(),rd=c.window.RD;
nodes.rdWho.querySelector=()=>null;
for(const id of ['rdPhoneScenario','rdFlowBack','rdFlowNext','rdFlowSummary','rdFlowProgress','rdQuery','rdScenarioResults',
    ...[0,1,2].flatMap(i=>['rdFlowPanel'+i,'rdFlowTitle'+i,'rdFlowMark'+i])]) {
 nodes[id]={...nodes.rdGo,id,dataset:{},hidden:false};
}
c.recStepsCount=n=>n+' шагов';
const stories=[
 {key:'wb_termos_i_galereya_hitt',name:'WB · Термос и галерея HITT',steps:11},
 {key:'wb_ryukzak_po_reytingu_i_dvoynaya_prokrutka',name:'WB · Рюкзак по рейтингу и двойная прокрутка',steps:10},
 {key:'wb_krossovki_i_proverka_ceny',name:'WB · Кроссовки и проверка цены',steps:8}
];
c.S.scenarios.push(...stories,...Array.from({length:5},(_,i)=>({key:'s'+i,name:'story '+i})));
for(const sc of stories){
 c.openRunDialog({scenario:sc.key});
 assert.equal(rd.flowStep,1);
 assert.equal(rd.recipientEditor,false);
 for(const open of [false,true,false]){
   if(open!==rd.recipientEditor)c.rdToggleRecipients();
   assert.equal(rd.recipientEditor,open);
   assert(nodes.rdPhoneScenario.innerHTML.includes(sc.name));
   assert(nodes.rdPhoneScenario.innerHTML.includes(c.recStepsCount(sc.steps)));
   assert(nodes.rdWho.innerHTML.includes('a'));
 }
 c.rdFlowNext();assert.equal(rd.flowStep,2);
 assert(nodes.rdFlowSummary.innerHTML.includes(sc.name));
 assert(nodes.rdFlowSummary.innerHTML.includes(c.recStepsCount(sc.steps)));
 c.rdFlowBack();assert.equal(rd.flowStep,1);
}
c.S.scenarios[0].params={text:{type:'str'}};
c.S.scenario='demo';storage.clear();
c.openRunDialog({});
assert(nodes.mBody.innerHTML.includes('id="rdQuery"'));
const {rdScen:owner,rdQuery:q,rdScenarioResults:results}=nodes;
owner.options=c.S.scenarios.map(sc=>({value:sc.key}));
results.contains=b=>b===hit;
const hit={dataset:{key:'demo'}};
nodes.rdParams.innerHTML='unsaved';rd.parameterSet='draft';
const check=rd.check;
for(const term of ['WB','WB   ТЕрмос','no-match','']){
 q.value=term;c.rdFilterScenarios(q);
 assert.equal(owner.value,'demo');
 assert.equal(nodes.rdParams.innerHTML,'unsaved');
 assert.equal(rd.parameterSet,'draft');assert.strictEqual(rd.check,check);
 assert.equal(nodes.rdFlowNext.disabled,!!term);
 assert.equal(c.store.get('farm.run.last'),'demo');
 if(term){c.rdFlowNext();assert.equal(rd.flowStep,0);}
 if(term==='WB   ТЕрмос'){assert(results.innerHTML.includes(stories[0].name));assert(!results.innerHTML.includes(stories[1].name));}
 if(term==='no-match')assert(results.innerHTML.includes('center.none'));
}
q.value='WB';c.rdFilterScenarios(q);
let stopped=0;
const escape={key:'Escape',preventDefault(){},stopPropagation(){stopped++}};
c.rdScenarioSearchKey(escape);c.rdScenarioSearchKey(escape);
assert.equal(stopped,1);assert.equal(q.value,'');assert(!nodes.rdFlowNext.disabled);
assert.equal(nodes.rdParams.innerHTML,'unsaved');assert.strictEqual(rd.check,check);
q.value='demo';c.rdFilterScenarios(q);c.rdChooseScenario(hit);
assert.equal(nodes.rdParams.innerHTML,'unsaved');assert.strictEqual(rd.check,check);
q.value='цены';c.rdFilterScenarios(q);hit.dataset.key=stories[2].key;c.rdChooseScenario(hit);
assert.equal(owner.value,stories[2].key);assert.equal(q.value,'');assert(!nodes.rdFlowNext.disabled);
assert.strictEqual(owner,nodes.rdScen);assert.deepEqual([...rd.picked],['a']);
assert.equal(requests.length,0);console.log('DONE');
''')
