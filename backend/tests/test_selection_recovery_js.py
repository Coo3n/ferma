"""Late scenario responses and initial fleet load recovery, without farm IO."""
from test_mode_regressions_js import ROOT, run_js


def test_late_recipe_keeps_new_editor_and_its_edits():
    run_js(["recorder.js"], r"""
const pending=[],restored=[];
api=()=>new Promise((resolve,reject)=>pending.push({resolve,reject}));
recOpen=()=>{REC.builder=true};recBanner=()=>{};recSync=()=>{};recBlocksFromSpan=()=>{};
recEditRestore=key=>restored.push(key);
const old=editScenario('A'),current=editScenario('B');
pending[1].resolve({steps:[{kind:'type',args:{value:'B'}}]});await current;
REC.steps[0].args.value='B edited';
pending[0].resolve({steps:[{kind:'type',args:{value:'A'}}]});await old;
assert.equal(REC.edit.key,'B','late recipe must not retarget the editor');
assert.equal(REC.steps[0].args.value,'B edited');assert.deepEqual(restored,['B']);
""")


def test_late_popup_toggle_does_not_retarget_selected_scenario():
    run_js(["popups.js"], r"""
const reads=[],writes=[];
api=path=>new Promise(resolve=>reads.push({path,resolve}));
post=path=>new Promise(resolve=>writes.push({path,resolve}));
setHTML=(el,html)=>el.innerHTML=html;popRuleRow=r=>r.name;
S.scenario='A';POP.scenKey='A';S.view='scen';
const toggle=popScenarioToggle('A',true);
S.scenario='B';const loadB=popScenarioLoad('B');
reads[0].resolve({rules:[{name:'B rule'}],off:false});await loadB;
writes[0].resolve({});await toggle;
assert.equal(POP.scenKey,'B','late toggle must not reload A below B');
assert.equal(reads.length,1);assert(node('scPopups').innerHTML.includes("popScenarioToggle('B'"));
const old=popScenarioLoad('B'),newer=popScenarioLoad('B');
reads[2].resolve({rules:[{name:'new rule'}],off:true});await newer;
reads[1].resolve({rules:[{name:'old rule'}],off:false});await old;
assert(node('scPopups').innerHTML.includes('aria-checked="false"'),'older same-scenario read must not revert the switch');
const currentToggle=popScenarioToggle('B',false);writes[1].resolve({});await Promise.resolve();
assert.equal(reads[3].path,'/api/detours/scenario/B');
reads[3].resolve({rules:[{name:'B rule'}],off:false});await currentToggle;
assert(node('scPopups').innerHTML.includes('aria-checked="true"'),'current toggle still refreshes its own rules');
""")


def test_initial_fleet_error_has_retry_then_recovers_to_confirmed_empty():
    source = (ROOT / "frontend/js/fleet.js").read_text()
    start = source.index("function renderFleetEmpty(")
    render_empty = source[start:source.index("\n}", start) + 2]
    run_js(["devices.js"], render_empty + r"""
const pending=[];api=()=>new Promise((resolve,reject)=>pending.push({resolve,reject}));
S.devices=[];S.devicesLoaded=false;const empty=node('fleetEmpty');
emptyBig=o=>JSON.stringify(o);emptyNoDevices=()=> 'confirmed empty';emptyFiltered=()=> 'filtered';
renderFleet=()=>renderFleetEmpty({},0);deviceSignature=()=> 'empty';
syncDeviceNav=()=>{};autoSelectFirst=()=>{};deviceHeld=()=>false;
const failed=pollDevices();pending[0].reject(Error('503'));await failed;
assert(empty.innerHTML.includes('pollDevices(true)'),'initial load failure must offer retry');
assert(!empty.innerHTML.includes('confirmed empty'),'failure is not proof of an empty farm');
const retry=pollDevices();pending[1].resolve([]);await retry;
assert.equal(empty.innerHTML,'confirmed empty','successful empty response clears the load error');
""")
