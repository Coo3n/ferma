"""Progressive disclosure keeps the main scenario/gallery/APK paths usable."""
from test_scenarios_deep_ux_js import run_js


def test_gallery_opening_another_story_closes_previous_action_context():
    run_js("gallery.js", r"""
const cards={};for(const key of ['one','two']){const button={setAttribute:(k,v)=>button[k]=v};
 const steps={hidden:true};cards[key]={dataset:{key},querySelector:s=>s.includes('steps')?steps:button};}
ctx.document.querySelector=selector=>cards[selector.includes('"one"')?'one':'two'];
ctx.document.querySelectorAll=()=>Object.values(cards);
vm.runInContext("galleryToggle('one');galleryToggle('two')",ctx);
assert.equal(cards.one.querySelector('steps').hidden,true,'only the inspected story exposes its action');
assert.equal(cards.two.querySelector('steps').hidden,false);
assert.equal(vm.runInContext('GALLERY.open.size',ctx),1);
""")


def test_scenario_list_selects_only_and_secondary_actions_remain_in_detail():
    run_js("scenarios.js", r"""
ctx.S.scenario='one';const sc={key:'one',name:'One',recorded:true,editable:true,template:true,description:'Repeated description',params:{n:{label:'Count',default:3}}};
ctx.sc=sc;ctx.S.scenarios=[sc];ctx.store={get:()=>false};nodes.scParams={innerHTML:''};ctx.renderScenarioSteps=()=>{};
const card=vm.runInContext('scenarioCard(sc)',ctx);
assert(!card.includes('<button'),'list is for choosing, not duplicate management');
vm.runInContext('renderParams()',ctx);const html=nodes.scParams.innerHTML;
assert(html.includes('editScenario('),'selected recipe remains directly editable');
assert(html.includes('deleteScenario('),'deletion still available');
assert(html.includes('<details'),'rare settings are disclosed');
assert(!html.includes('Repeated description'),'template does not repeat the list description');
assert(html.includes('scToSchedule('),'schedule remains available');
""")


def test_apk_loaded_library_uses_one_upload_entry_and_disclosed_maintenance():
    run_js("apklib.js", r"""
nodes.apkList={innerHTML:''};
vm.runInContext("APK_LIB.list=[{package:'app',name:'App',size:1024}];apkRender()",ctx);
let html=nodes.apkList.innerHTML;
assert(!html.includes('apkPick()'),'header upload is the only picker when apps exist');
assert(html.includes('<details'),'maintenance is secondary');
assert(html.includes('apkRename(')&&html.includes('apkRemove('),'maintenance actions preserved');
vm.runInContext('APK_LIB.list=[];apkRender()',ctx);html=nodes.apkList.innerHTML;
assert(html.includes('apkPick()'),'empty library has a direct upload');
assert(html.includes('<details'),'long instructions disclosed, not three permanent cards');
""")
