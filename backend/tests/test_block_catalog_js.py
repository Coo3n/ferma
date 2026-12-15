"""Actual recorder call picker inserts/edits existing call steps; late reads lose ownership."""
from test_mode_regressions_js import run_js


def test_catalog_inserts_parameterized_call_and_ignores_old_dialog():
    output = run_js(["scenarios.js", "recorder.js", "blocks.js", "addstep.js"], r"""
const requests=[];let opened=false;
api=path=>new Promise((resolve,reject)=>requests.push({path,resolve,reject}));
modalSheet=()=>{};openModal=()=>{opened=true};closeModal=()=>{opened=false};
node('modal').classList.contains=()=>opened;
node('recBlockCatalog').isConnected=true;
recRender=()=>{};recSave=()=>{};
REC.steps=[];REC.nextId=1;REC.edit={key:'parent'};REC.insertAfter=null;
const block={key:'child',name:'Reusable child',description:'Any saved scenario',command:false,
 params:{greeting:{label:'Greeting',default:'Hello'}},needs_accounts:['vk'],accounts_complete:true,
 dependencies:[],bundle_revision:'current',verification:{state:'unverified'},error:''};
S.scenarios=[block];REC.lib=[];REC.sel=new Set();recIcon=()=>'';
await recLibOpen();
const mine=node('mBody').innerHTML.match(/<section[^>]*id="addPane-mine"[\s\S]*?<\/section>/)[0];
const card=mine.match(/<button[^>]*onclick="([^"]+)"[^>]*>[\s\S]*?Reusable child/)[1];
const load=eval(card);assert.equal(requests[0]?.path,'/api/scenarios/blocks','actual picker click must open catalog');
requests[0].resolve({blocks:[block,{...block,key:'parent'}]});await load;
assert(node('recBlockCatalog').innerHTML.includes('rbp_greeting'),'picker click selects requested block and its parameters');
recBlockList();
assert(node('recBlockList').innerHTML.includes('Reusable child'));
assert(!node('recBlockList').innerHTML.includes("recLogicCall('parent')"),'must not insert a self-call');
assert(node('recBlockList').innerHTML.includes('Не проверен'));
recLogicCall('child');node('rbp_greeting').value='Changed';recBlockApply();
assert.equal(REC.steps.length,1);assert.equal(REC.steps[0].kind,'call');
assert.deepEqual(JSON.parse(JSON.stringify(REC.steps[0].args)),{scenario:'child',params:{greeting:'Changed'}});
const edit=recBlockOpen(REC.steps[0].id);requests.at(-1).resolve({blocks:[block]});await edit;
assert(node('recBlockCatalog').innerHTML.includes('Changed'),'editing restores parameter values');
node('rbp_greeting').value='Edited again';recBlockApply();
assert.equal(REC.steps.length,1);assert.equal(REC.steps[0].args.params.greeting,'Edited again');
assert.equal(recPayload({name:'Parent'}).steps[0].args.params.greeting,'Edited again','saved recipe retains call parameters');
assert.equal(recAdopt(recPayload({name:'Parent'}).steps[0],{}).args.params.greeting,'Edited again','reopen recipe retains parameters');
const replaced=recBlockOpen();const replacedReq=requests.at(-1);
REC.steps=[];const replacementHtml=node('recBlockCatalog').innerHTML;
replacedReq.resolve({blocks:[block]});await replaced;
assert.equal(node('recBlockCatalog').innerHTML,replacementHtml,'another draft invalidates pending catalog');
const old=recBlockOpen();const req=requests.at(-1);closeModal();
const before=node('recBlockCatalog').innerHTML;req.resolve({blocks:[]});await old;
assert.equal(node('recBlockCatalog').innerHTML,before,'closed picker ignores late results');
console.log('DONE');
""")
    assert "DONE" in output


def test_catalog_rejects_numeric_bounds_before_adding_block():
    output = run_js(["scenarios.js", "recorder.js", "blocks.js"], r"""
let opened=false;
const block={key:'child',name:'Child',params:{scrolls:{label:'Прокрутки',type:'number',default:8,min:1,max:100}},verification:{state:'unverified'}};
api=async()=>({blocks:[block]});
modalSheet=()=>{};openModal=()=>{opened=true};closeModal=()=>{opened=false};
node('modal').classList.contains=()=>opened;
node('recBlockCatalog').isConnected=true;
recRender=()=>{};recSave=()=>{};
REC.steps=[];REC.nextId=1;REC.edit={key:'parent'};REC.insertAfter=null;
await recBlockOpen(null,'child');
node('rbp_scrolls').value='-5';recBlockApply();
assert.equal(REC.steps.length,0,'below minimum must not add a call');
assert(opened);assert(!node('recBlockError').hidden);
assert(node('recBlockError').textContent.includes('не меньше 1'));
assert.equal(node('rbp_scrolls').value,'-5','invalid input remains editable without silent clamp');
node('rbp_scrolls').value='101';recBlockApply();
assert.equal(REC.steps.length,0,'above maximum must not add a call');
assert(node('recBlockError').textContent.includes('не больше 100'));
node('rbp_scrolls').value='25';recBlockApply();
assert.equal(REC.steps.length,1);assert.equal(REC.steps[0].args.params.scrolls,25);
assert(!opened);
console.log('DONE');
""")
    assert "DONE" in output


def test_catalog_summary_uses_real_steps_and_keeps_verification_honest():
    run_js(["scenarios.js", "recorder.js", "blocks.js"], r"""
let opened=false;
const block={key:'child',name:'Child',description:'Записано конструктором фермы 06.12.2026.',params:{},verification:{state:'unverified'}};
S.scenarios=[{key:'child',steps_text:[{text:'Open app'},{text:'Find target'},{text:'Click'},{text:'Wait'},{text:'Check result'}]}];
api=async()=>({blocks:[block]});
modalSheet=()=>{};openModal=()=>{opened=true};closeModal=()=>{opened=false};
node('modal').classList.contains=()=>opened;node('recBlockCatalog').isConnected=true;
REC.steps=[];REC.nextId=1;REC.edit={key:'parent'};
await recBlockOpen(null,'child');
const html=node('recBlockCatalog').innerHTML;
assert(!html.includes(block.description),'autogenerated metadata is not useful description');
assert(!html.includes('rb-params'),'no parameter form when there are no inputs');
assert(html.includes('Не проверен'),'step preview is not evidence of a successful run');
assert(html.includes('Open app'));assert(html.includes('<ol start="5">'));
assert(html.includes('Check result'),'remaining steps stay accessible');
assert(html.includes('rb-dependencies'));assert(!html.includes('class="rb-dependencies" open'));
assert(node('mActs').innerHTML.includes('recBlockApply()'));
assert.equal(recBlockDescription({...block,description:'Open app and check account'}),'Open app and check account');
assert.equal(recBlockStepsPreview({...block,key:'unknown'}),'','missing steps must not be invented');
""")
