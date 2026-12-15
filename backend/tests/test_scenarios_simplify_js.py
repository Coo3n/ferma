"""Progressive disclosure keeps the main scenario/gallery/APK paths usable."""
from test_scenarios_deep_ux_js import run_js


def test_scenario_list_selects_only_and_secondary_actions_remain_in_detail():
    run_js("scenarios.js", r"""
ctx.S.scenario='one';const sc={key:'one',name:'One',recorded:true,editable:true,template:true,description:'Repeated description',params:{n:{label:'Count',default:3}}};
ctx.sc=sc;ctx.S.scenarios=[sc];ctx.store={get:()=>false};nodes.scParams={innerHTML:''};ctx.renderScenarioSteps=()=>{};
const card=vm.runInContext('scenarioCard(sc)',ctx);
assert(!card.includes('<button'),'list is for choosing, not duplicate management');
vm.runInContext('renderParams()',ctx);const html=nodes.scParams.innerHTML;
assert(html.includes('editScenario('),'selected recipe remains directly editable');
assert(html.includes('deleteScenario('),'deletion still available');
    assert(html.includes('>Удалить</button>'),'the third scenario action is visible and named');
    assert(!html.includes('aria-label="Другие действия со сценарием"'),'no unlabeled chevron hides deletion');
assert(!html.includes('Repeated description'),'template does not repeat the list description');
assert(!html.includes('scToSchedule('),'schedule action belongs in schedule tab');
assert.equal(vm.runInContext('scTemplateInfo({params:{}})',ctx),'','no empty settings panel');
""")


def test_scenario_run_count_does_not_claim_confirmed_outcome():
    run_js("scenarios.js", r"""
const sc={passed:3,failed:1,uncovered:0,needs_accounts:[]};
ctx.sc=sc;
const card=vm.runInContext('scenarioHealth(sc)',ctx);
const detail=vm.runInContext('scMeta(sc)',ctx);
assert(card.includes('Без сбоя: 3 из 4 запусков'));
assert(detail.includes('Без сбоя: 3 из 4 запусков'));
assert(!card.includes('✓')&&!card.includes('hp ok'),'passing steps must not resemble confirmed screen proof');
assert(!detail.includes('class="ok"')&&!detail.includes('3 ок'),'detail must not imply final-result success');
sc.failed=0;
const allPassed=vm.runInContext('scenarioHealth(sc)',ctx);
assert(!allPassed.includes('hp ok'),'even all passed runs have no screen-proof aggregate');
""")


def test_apk_loaded_library_uses_one_upload_entry_and_disclosed_maintenance():
    run_js("apklib.js", r"""
nodes.apkList={innerHTML:'',classList:{toggle:()=>{}}};
vm.runInContext("APK_LIB.list=[{package:'app',name:'App',size:1024}];apkRender()",ctx);
let html=nodes.apkList.innerHTML;
assert(!html.includes('apkPick()'),'header upload is the only picker when apps exist');
assert(html.includes('<details'),'maintenance is secondary');
assert(html.indexOf('<summary') < html.indexOf('class="apk-main"') && html.indexOf('apk-meta') < html.indexOf('</summary>'));
let focused=false;
const menu={open:true,querySelector:()=>({focus:()=>{focused=true}})};
ctx.apkMenuKey({key:'Escape',preventDefault(){},stopPropagation(){}},menu);
assert(!menu.open && focused);
assert(html.includes('apkRename(')&&html.includes('apkRemove('),'maintenance actions preserved');
assert(html.includes('apkHelpOpen()'),'loaded library exposes separate help');
vm.runInContext('APK_LIB.list=[];apkRender()',ctx);html=nodes.apkList.innerHTML;
assert(html.includes('apkPick()'),'empty library has a direct upload');
assert.equal((html.match(/apkPick\(\)/g)||[]).length,1,'empty library has one direct upload action');
assert(!html.includes('apkHelpOpen()'),'empty state focuses on upload; detailed help stays with the library');
nodes.mTitle={};nodes.mBody={innerHTML:''};nodes.mActs={innerHTML:'old'};
let opened=false;ctx.modalSheet=()=>{};ctx.openModal=()=>{opened=true;};
vm.runInContext('apkHelpOpen()',ctx);
assert(opened,'help opens a separate dialog');
assert.equal((nodes.mBody.innerHTML.match(/<li>/g)||[]).length,3,'all three instructions remain accessible');
assert.equal(nodes.mActs.innerHTML,'','help avoids a duplicate close action');
""")
