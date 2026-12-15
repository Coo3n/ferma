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
