"""Recipient disclosure must never broaden the preflight or discard a form."""
import subprocess
from pathlib import Path

from _node import require_node

ROOT = Path(__file__).resolve().parents[2]


PRELUDE = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={},requests=[],tables=[];let focused=null;
const node=id=>nodes[id]||=( {id,value:'',innerHTML:'',textContent:'',hidden:false,disabled:false,
 contains(el){return !!el && el.id.startsWith('rd')},getAttribute(){return null},
 querySelector(){return null},querySelectorAll(){return []},focus(){focused=this;c.document.activeElement=this},
 setAttribute(){},removeAttribute(){}} );
for(const id of ['mTitle','mBody','mActs','rdScen','rdPresets','rdParams','rdWho','rdGo','rdCheck',
 'rdRepeat','rdTrial','rdTrialRow','rdTrialHint','rdTableConfirm','rdTableLink','rdTableContinue','rdRecipientsToggle'])node(id);
nodes.modal={classList:{contains:()=>true}};
const devices=[
 {serial:'a',name:'Alpha',online:true,group:'North',tags:['red']},
 {serial:'b',name:'Beta',online:true,group:'North',tags:['blue']},
 {serial:'c',name:'Gamma',online:true,group:'South',tags:['red']},
 {serial:'hidden',name:'Hidden',online:true,group:'North',tags:['red']},
 {serial:'offline',name:'Offline',online:false,group:'North',tags:['red']},
];
let formValues={text:'Filled text'};
const c={window:{},S:{scenarios:[{key:'demo',name:'Demo',params:{text:{default:''}}}],devices,
 hidden:new Set(['hidden']),selected:new Set(['a']),active:'b'},FLEET:{},$:id=>nodes[id],
 document:{activeElement:null},t:k=>k,esc:String,store:{get:(k,d)=>d,set(){}},toast(){},
 openModal(){},modalSheet(){},paramsFormHtml:()=>'<input value="Filled text">',paramsRead:()=>formValues,
 setHTML:(el,html)=>el.innerHTML=html,disableWithReason:(el,off)=>{if(el)el.disabled=off},
 setTimeout:()=>1,clearTimeout(){},tpOpen:(key,options)=>tables.push({key,options}),
 post:async(url,data)=>{requests.push({url,data:JSON.parse(JSON.stringify(data))});
   return {counts:{ready:data.serials.length},devices:Object.fromEntries(data.serials.map(s=>[s,{status:'ready'}]))}},
};
vm.createContext(c);vm.runInContext(fs.readFileSync(require('path').join(require('path').dirname(process.argv[1]),'task-package-draft.js'),'utf8'),c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
async function check(want){await c.rdPreflight();assert.deepEqual(requests.at(-1),{url:'/api/run/preflight',data:{scenario:'demo',serials:want}})}
"""


def run_js(body):
    script = PRELUDE + "\n(async()=>{" + body + "\nconsole.log('DONE');})().catch(error=>{console.error(error);process.exitCode=1});"
    result = subprocess.run(
        [require_node(), "-e", script, str(ROOT / "frontend/js/rundialog.js")],
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "DONE" in result.stdout, "async recipient checks did not finish"


def test_run_recipient_disclosure_keeps_explicit_scope():
    run_js(r"""
 c.openRunDialog({scenario:'demo',serials:['a','hidden','offline','missing']});
 assert.ok(!nodes.rdWho.innerHTML.includes('id="rdPickQ"'),'valid caller selection must start as a summary');
 assert.ok(nodes.rdWho.innerHTML.includes('Alpha'),'summary must identify the selected phone');
 await check(['a']);
 c.document.activeElement=nodes.rdRecipientsToggle;c.rdToggleRecipients();
 assert.ok(nodes.rdWho.innerHTML.includes('id="rdPickQ"'),'change phones must expose the picker');
 assert.equal(focused.id,'rdRecipientsToggle','disclosure must preserve keyboard focus');
 await check(['a']);
 c.rdToggleRecipients();await check(['a']);
 c.rdToggleRecipients();c.rdSetWho('group');await check(['a','b']);
 c.rdToggleRecipients();await check(['a','b']);
 c.rdToggleRecipients();c.rdSetWho('tag');await check(['b']);
 c.rdSetWho('all');await check(['a','b','c']);
 c.rdToggleRecipients();c.rdSetWho('phones');await check(['a','b','c']);
 c.rdPickShown(false);assert.ok(nodes.rdWho.innerHTML.includes('id="rdPickQ"'),'empty selection must remain editable');
 const count=requests.length;await c.rdPreflight();assert.equal(requests.length,count,'empty selection must not become all phones');
 c.openRunDialog({scenario:'demo',serials:[]});
 assert.deepEqual(Array.from(c.rdTargets()),[],'an explicit empty selection must not fall back to active phone');
 assert.ok(nodes.rdWho.innerHTML.includes('id="rdPickQ"'));
 c.S.selected.clear();c.openRunDialog({scenario:'demo'});await check(['b']);
 c.S.active='';c.openRunDialog({scenario:'demo'});assert.deepEqual(Array.from(c.rdTargets()),[]);
 c.S.devices=[{serial:'a',name:'Alpha',online:true}];c.openRunDialog({scenario:'demo',serials:['a']});
 c.rdToggleRecipients();
 assert.ok(!nodes.rdWho.innerHTML.includes("rdSetWho('group')") && !nodes.rdWho.innerHTML.includes("rdSetWho('tag')"),'unavailable modes must not add dead controls');
 c.rdSetWho('group');await check(['a']);
 c.rdSetWho('tag');await check(['a']);
 const params=nodes.rdParams.innerHTML;
 node('rd_text').value='true';nodes.rdRepeat.value='2';
 c.rdOpenTable();assert.equal(tables.length,1,'table handoff should preserve the form in one transition');
 assert.equal(tables[0].key,'demo');assert.deepEqual(Array.from(tables[0].options.handoff.serials),['a']);
 assert.equal(tables[0].options.handoff.values.text,'true');assert.equal(tables[0].options.handoff.repeat,2);
 assert.equal(nodes.rdParams.innerHTML,params);
 assert.ok(requests.every(r=>r.url==='/api/run/preflight'),'test must never dispatch devices');
""")


def test_suggested_phones_need_explicit_confirmation_and_ignore_stale_result():
    run_js(r"""
 c.S.selected.clear();c.S.active='';c.openRunDialog({scenario:'demo'});
 node('rdSuggestCount').value='2';
 let finish;
 c.post=(url,data)=>{requests.push({url,data:JSON.parse(JSON.stringify(data))});
   if(url==='/api/run/recommend')return new Promise(resolve=>finish=resolve);
   return Promise.resolve({counts:{},devices:{}})};
 const first=c.rdSuggest();
 assert.deepEqual(requests.at(-1),{url:'/api/run/recommend',data:{scenario:'demo',serials:['a','b','c'],count:2}});
 assert.deepEqual(Array.from(c.rdTargets()),[],'recommendation must not submit or select until response');
 finish({serials:['b','a'],devices:[{serial:'b',status:'ready',queue_seconds:null},{serial:'a',status:'ready',queue_seconds:null}],new_run_eta:null});
 await first;
 assert.deepEqual(Array.from(c.rdTargets()),['b','a']);
 assert(nodes.rdWho.innerHTML.includes('Предложены телефоны'));
 assert(nodes.rdWho.innerHTML.includes('Длительность нового запуска пока неизвестна'));
 assert(requests.every(r=>r.url!='/api/run'),'suggestion must never dispatch a job');
 c.rdToggleRecipients();c.rdPick('c');
 assert.equal(c.window.RD.suggestion,null,'manual change must remove suggestion authority');

 c.rdPickShown(false);node('rdSuggestCount').value='1';
 const stale=c.rdSuggest();c.rdPick('a');
 finish({serials:['b'],devices:[{serial:'b',status:'ready'}],new_run_eta:null});await stale;
 assert.deepEqual(Array.from(c.rdTargets()),['a'],'late suggestion must not replace manual selection');
 c.openRunDialog({scenario:'demo',dataMode:true,serials:[]});
 assert(!nodes.rdWho.innerHTML.includes('Подобрать телефоны'),'CSV preparation must not show an inert suggestion');
 c.openRunDialog({scenario:'demo',serials:[]});c.window.RD.query='North';node('rdSuggestCount').value='2';
 const filtered=c.rdSuggest();
 assert.deepEqual(requests.at(-1).data.serials,['a','b'],'picker search must scope the recommendation');
 finish({serials:['a','b'],devices:[{serial:'a',status:'ready'},{serial:'b',status:'ready'}]});await filtered;
 """)


def test_trial_handoff_keeps_screen_proof_distinct_from_steps_only():
    run_js(r"""
 node('rdFlowSummary');
 c.openRunDialog({scenario:'demo',serials:['a'],expected_revision:'a'.repeat(64),outcome_verified:false});
 assert(nodes.mBody.innerHTML.includes('Итоговый результат не проверен'));
 c.rdFlowSummary();assert(nodes.rdFlowSummary.innerHTML.includes('Итоговый результат не проверен'));
 c.openRunDialog({scenario:'demo',serials:['a'],expected_revision:'a'.repeat(64),outcome_verified:true});
 assert(nodes.mBody.innerHTML.includes('Итоговый экран подтверждён'));
 c.rdFlowSummary();assert(nodes.rdFlowSummary.innerHTML.includes('Итоговый экран подтверждён'));
 assert(requests.length===0,'opening a recipient dialog must not dispatch devices');
""")


def test_suggested_phones_get_fresh_preflight_before_dispatch():
    run_js(r"""
 c.S.selected.clear();c.S.active='';c.openRunDialog({scenario:'demo',serials:['a']});
 node('rdFormError');
 c.window.RD.suggestion={serials:['a'],statuses:{a:'ready'},key:c.rdSelectionKey()};
 const readiness={loading:false};c.rdReadinessFor=()=>readiness;
 c.post=async(url,data)=>{requests.push({url,data});return {devices:{a:{status:'ready'}},counts:{ready:1}}};
 assert.equal(await c.rdSuggestionFresh(['a'],nodes.rdScen),true);
 assert.equal(requests.at(-1).url,'/api/run/preflight');
 c.post=async(url,data)=>{requests.push({url,data});return {devices:{a:{status:'busy'}},counts:{busy:1}}};
 assert.equal(await c.rdSuggestionFresh(['a'],nodes.rdScen),false);
 assert.equal(c.window.RD.suggestion,null);
 assert(nodes.rdFormError.textContent.includes('Изменилась готовность'));
 c.window.RD.suggestion={serials:['a'],statuses:{a:'ready'},key:c.rdSelectionKey()};
 let finish;c.post=(url,data)=>{requests.push({url,data});return new Promise(resolve=>finish=resolve)};
 const warningChanged=c.rdSuggestionFresh(['a'],nodes.rdScen);
 readiness.hasErrors=true;readiness.acknowledged=false;
 finish({devices:{a:{status:'ready'}},counts:{ready:1}});
 assert.equal(await warningChanged,false,'new unacknowledged warnings must block dispatch');
 assert(nodes.rdFormError.textContent.includes('Проверка телефонов изменилась'));
 assert(requests.every(row=>row.url!='/api/run'));
 """)


def test_pinned_trial_without_parameters_opens_phone_choice_directly():
    run_js(r"""
 for(const id of ['rdFlowBack','rdFlowNext','rdFlowProgress',
   'rdFlowPanel0','rdFlowPanel1','rdFlowPanel2','rdFlowMark0','rdFlowMark1','rdFlowMark2',
   'rdFlowTitle0','rdFlowTitle1','rdFlowTitle2','rdFlowSummary','rdFlowChoiceError','rdPickQ'])node(id);
 c.S.scenarios[0].params={};
 c.openRunDialog({scenario:'demo',serials:[],expected_revision:'a'.repeat(64),outcome_verified:true});
 assert(!nodes.mActs.innerHTML.includes('Отмена'),'modal header already has a close button');
 assert.equal(c.window.RD.flowStep,1,'pinned parameter-free trial should start at phone choice');
 assert(nodes.rdFlowPanel0.hidden && !nodes.rdFlowPanel1.hidden);
 assert(nodes.rdFlowBack.hidden,'back must not lead to a disabled scenario selector');
 assert(nodes.mBody.innerHTML.includes('id="rdFlowMark0" hidden'));
 assert.equal(nodes.rdScen._rdTested.revision,'a'.repeat(64),'skipping a screen must keep the tested revision');
 c.rdFlowShow(0);assert.equal(c.window.RD.flowStep,1);
 c.rdFlowNext();assert.equal(c.window.RD.flowStep,1,'empty recipients must not advance to review');
 assert.equal(nodes.rdFlowChoiceError.hidden,false);
 assert(nodes.rdFlowChoiceError.textContent.includes('Выберите телефон'));
 assert.equal(focused.id,'rdPickQ','show the actual phone picker after the blocked transition');
 c.rdPick('a');c.rdFlowNext();assert.equal(c.window.RD.flowStep,2);
 assert.equal(requests.length,0,'navigation must not start a farm run');
 c.S.scenarios[0].params={text:{default:''}};
 c.openRunDialog({scenario:'demo',serials:[],expected_revision:'a'.repeat(64)});
 assert.equal(c.window.RD.flowStep,0,'parameters still require their own editing step');
 """)


def test_only_online_phone_is_suggested_once_without_dispatch():
    run_js(r"""
 c.S.selected.clear();c.S.active='';c.S.devices=[{serial:'a',name:'Alpha',online:true}];
 const before=requests.length;c.openRunDialog({scenario:'demo'});
 assert.deepEqual(Array.from(c.rdTargets()),['a'],'only available phone should not need a selection click');
 assert.ok(nodes.rdWho.innerHTML.includes('Alpha') && nodes.rdWho.innerHTML.includes('Единственный телефон в сети'));
 assert.ok(!nodes.rdWho.innerHTML.includes('id="rdPickQ"'),'suggestion opens a summary, not bulk controls');
 assert.ok(nodes.rdWho.innerHTML.includes('Изменить телефоны'));
 assert.equal(nodes.rdGo.disabled,true,'suggestion is not readiness');
 assert.equal(requests.length,before,'opening must not submit or dispatch');
 await check(['a']);
 c.S.devices.push({serial:'b',name:'Beta',online:true});
 c.rdRenderWho();assert.deepEqual(Array.from(c.rdTargets()),['a'],'a new device must not broaden the suggestion');
 assert.ok(!nodes.rdWho.innerHTML.includes('Единственный телефон в сети'),'the sole-phone label must stay truthful');
 c.rdToggleRecipients();c.rdPickShown(false);c.rdRenderWho();
 assert.deepEqual(Array.from(c.rdTargets()),[],'clearing selection must not restore the suggestion');
 assert.ok(nodes.rdWho.innerHTML.includes('id="rdPickQ"'));
 c.S.devices[0].online=false;c.rdRenderWho();
 assert.deepEqual(Array.from(c.rdTargets()),[],'render must not pick a different sole online phone');
 assert.ok(requests.every(r=>r.url==='/api/run/preflight'));
""")


def test_singleton_fallback_never_replaces_explicit_or_stale_recipients():
    run_js(r"""
 c.S.devices=[{serial:'a',name:'Alpha',online:true},{serial:'hidden',online:true},{serial:'offline',online:false}];
 c.S.selected.clear();c.S.active='';
 for(const serials of [[],['offline'],['hidden'],['missing'],null,undefined]){
  c.openRunDialog({scenario:'demo',serials});
  assert.deepEqual(Array.from(c.rdTargets()),[],'caller-provided empty/unavailable scope must stay empty');
 }
 for(const unavailable of ['offline','hidden','missing']){
  c.S.selected=new Set([unavailable]);c.openRunDialog({scenario:'demo'});
  assert.deepEqual(Array.from(c.rdTargets()),[],'stale selection must not become the sole available phone');
  c.S.selected.clear();c.S.active=unavailable;c.openRunDialog({scenario:'demo'});
  assert.deepEqual(Array.from(c.rdTargets()),[],'unavailable active phone must not be replaced');c.S.active='';
 }
 c.S.devices.push({serial:'b',name:'Beta',online:true});
 c.S.selected=new Set(['b']);c.S.active='a';c.S.query='no matches';c.FLEET.group='different';c.FLEET.tag='different';
 c.openRunDialog({scenario:'demo'});assert.deepEqual(Array.from(c.rdTargets()),['b'],'explicit selection beats active and filters');
 c.openRunDialog({scenario:'demo',serials:['a']});assert.deepEqual(Array.from(c.rdTargets()),['a'],'caller beats prior selection');
 c.S.selected.clear();c.S.active='';c.openRunDialog({scenario:'demo'});assert.deepEqual(Array.from(c.rdTargets()),[],'two candidates require explicit choice');
 c.S.devices=[];c.openRunDialog({scenario:'demo'});assert.deepEqual(Array.from(c.rdTargets()),[]);
 assert.equal(requests.length,0);
""")


def test_all_online_freezes_twelve_recipients_and_keeps_manual_picker():
    run_js(r"""
 c.S.selected.clear();c.S.active='';
 c.S.devices=Array.from({length:12},(_,i)=>({serial:'d'+i,name:'Phone '+i,online:true}));
 c.S.devices.push({serial:'hidden',online:true},{serial:'offline',online:false});
 c.openRunDialog({scenario:'demo'});
 assert.deepEqual(Array.from(c.rdTargets()),[],'twelve phones must never be assumed');
 c.rdPick('d0');c.rdPick('d1');
 assert.ok(nodes.rdWho.innerHTML.includes('id="rdPickQ"'),'choosing one must not collapse the multi-phone picker');
 c.rdSetWho('all');
 const expected=Array.from({length:12},(_,i)=>'d'+i),params=nodes.rdParams.innerHTML;
 assert.deepEqual(Array.from(c.rdTargets()),expected);
 assert.ok(!nodes.rdWho.innerHTML.includes('id="rdPickQ"'),'explicit all must finish selection and show a summary');
 await check(expected);
 c.S.devices.push({serial:'new',name:'New phone',online:true});
 c.rdRenderWho();await check(expected);
 assert.ok(nodes.rdWho.innerHTML.includes('Выбрано телефонов · 12') && nodes.rdWho.innerHTML.includes('и ещё 9'));
 assert.equal(focused?.id,'rdRecipientsToggle','collapsed selection must not drop keyboard focus');
 c.rdToggleRecipients();c.rdSetWho('phones');await check(expected);
 assert.equal(nodes.rdParams.innerHTML,params,'changing disclosure must retain parameters');
 c.S.devices[0].online=false;
 assert.deepEqual(Array.from(c.rdRunnable()),[],'membership loss must invalidate earlier readiness');
 c.rdRenderWho();assert.ok(nodes.rdWho.innerHTML.includes('Недоступны: 1'));
 await check(expected.slice(1));
 c.rdPickShown(false);assert.deepEqual(Array.from(c.rdTargets()),[],'clear must not select the newly connected phone');
 assert.ok(nodes.rdWho.innerHTML.includes('id="rdPickQ"'));
 assert.ok(requests.every(r=>r.url==='/api/run/preflight'),'selection and preflight must never dispatch devices');
""")


def test_suggestion_response_belongs_to_current_inputs_and_dialog():
    run_js(r"""
 c.S.scenarios.push({key:'other',name:'Other',params:{}});
 let finish,fail;
 c.post=(url,data)=>new Promise((resolve,reject)=>{finish=resolve;fail=reject});
 const proposal={serials:['b','c'],devices:[{serial:'b',status:'ready'},{serial:'c',status:'ready'}]};
 for(const change of ['count','query','scenario','closed','reopened']){
   nodes.modal.classList.contains=()=>true;
   c.openRunDialog({scenario:'demo',serials:['a']});c.rdToggleRecipients();
   node('rdSuggestCount').value='2';
   const pending=c.rdSuggest();
   if(change==='count')nodes.rdSuggestCount.value='1';
   if(change==='query')c.rdPickQuery('a'); // Alpha, Beta and Gamma still match.
   if(change==='scenario'){nodes.rdScen.value='other';c.rdScenarioChanged();}
   if(change==='closed')nodes.modal.classList.contains=()=>false;
   if(change==='reopened')c.openRunDialog({scenario:'demo',serials:['a']});
   finish(proposal);await pending;
   assert.deepEqual(Array.from(c.rdTargets()),['a'],change+': late suggestion must preserve the chosen phone');
   assert.equal(c.window.RD.suggestion,null);
 }
 nodes.modal.classList.contains=()=>true;
 c.openRunDialog({scenario:'demo',serials:[]});node('rdSuggestCount').value='2';
 node('rdFlowChoiceError').hidden=true;
 const failed=c.rdSuggest();nodes.modal.classList.contains=()=>false;
 fail(new Error('old recommendation failed'));await failed;
 assert.equal(nodes.rdFlowChoiceError.hidden,true,'closed dialog must not receive a late error');
 """)


def test_editing_suggestion_inputs_allows_new_request_without_waiting_for_old_one():
    run_js(r"""
 c.openRunDialog({scenario:'demo',serials:[]});node('rdSuggestCount').value='2';
 const pending=[];
 c.post=(url,data)=>new Promise((resolve,reject)=>pending.push({url,data,resolve,reject}));
 const old=c.rdSuggest();c.rdPickQuery('North');
 const current=c.rdSuggest();
 assert.equal(pending.length,2,'changing the search must allow another request immediately');
 assert.deepEqual(Array.from(pending[1].data.serials),['a','b']);
 pending[0].reject(new Error('obsolete error'));await old;
 assert.equal(c.window.RD.suggestBusy,c.window.RD.suggestSeq,'old completion must not unlock a newer request');
 pending[1].resolve({serials:['b'],devices:[{serial:'b',status:'ready'}]});await current;
 assert.deepEqual(Array.from(c.rdTargets()),['b']);
 assert(!nodes.rdFlowChoiceError?.textContent.includes('obsolete error'));
 c.rdToggleRecipients();
 const inputTag=nodes.rdWho.innerHTML.match(/<input\b[^>]*id="rdSuggestCount"[^>]*>/)[0];
 const handler=inputTag.match(/oninput="([^"]+)"/);
 assert.ok(handler,'count editing must invalidate pending requests even if the value is restored');
 node('rdSuggestCount').value='2';const countOld=c.rdSuggest();
 nodes.rdSuggestCount.value='1';vm.runInContext(handler[1],c);
 nodes.rdSuggestCount.value='2';vm.runInContext(handler[1],c);
 const countNew=c.rdSuggest();assert.equal(pending.length,4);
 pending[2].resolve({serials:['a'],devices:[{serial:'a',status:'ready'}]});await countOld;
 assert.deepEqual(Array.from(c.rdTargets()),['b'],'restoring count must not revive the old request');
 pending[3].resolve({serials:['a','b'],devices:[{serial:'a',status:'ready'},{serial:'b',status:'ready'}]});await countNew;
 assert.deepEqual(Array.from(c.rdTargets()),['a','b']);
 """)


def test_old_suggestion_recheck_cannot_unlock_a_new_dialog_recheck():
    run_js(r"""
 node('rdFormError');
 const readiness={loading:false};c.rdReadinessFor=()=>readiness;
 const pending=[];c.post=()=>new Promise(resolve=>pending.push(resolve));
 const prepare=()=>{
   c.openRunDialog({scenario:'demo',serials:['a']});
   c.window.RD.suggestion={serials:['a'],statuses:{a:'ready'},key:c.rdSelectionKey()};
 };
 prepare();const old=c.rdSuggestionFresh(['a'],nodes.rdScen);
 prepare();const current=c.rdSuggestionFresh(['a'],nodes.rdScen);
 assert.equal(pending.length,2);
 pending[0]({devices:{a:{status:'ready'}},counts:{ready:1}});
 assert.equal(await old,false);
 const duplicate=c.rdSuggestionFresh(['a'],nodes.rdScen);
 assert.equal(pending.length,2,'a late completion must not permit a duplicate confirmation request');
 assert.equal(await duplicate,false,'new recheck must stay locked while the old dialog finishes');
 pending[1]({devices:{a:{status:'ready'}},counts:{ready:1}});
 assert.equal(await current,true);
 assert.equal(c.window.RD.suggestChecking,false);
 """)


def test_trial_review_uses_only_selected_phones_and_explicit_choice():
    run_js(r"""
 node('rdFlowSummary'); node('rdTrialChoice'); node('rdTrialFirst');
 devices[0].busy_action=true;
 c.openRunDialog({scenario:'demo',serials:['a','b','c']});
 nodes.rdTrial.checked=true;
 c.post=async()=>({devices:{a:{status:'busy'},b:{status:'ready'},c:{status:'disabled'}},counts:{busy:1,ready:1,disabled:1}});
 await c.rdPreflight();
 assert.equal(nodes.rdGo.textContent,'runflow.start_trial');
 assert.equal(nodes.rdTrialFirst.value,'b');
 assert(nodes.rdFlowSummary.innerHTML.includes('К запуску · 2 из 3'));
 assert(nodes.rdFlowSummary.innerHTML.includes('Пропуск'));
 assert(nodes.rdFlowSummary.innerHTML.includes('После пробы · в очередь'));
 c.window.RD.trialFirst='a';c.rdRenderCheck();
 assert.equal(nodes.rdTrialFirst.value,'a');
 assert(nodes.rdTrialHint.textContent.includes('встанет в очередь'));
 nodes.rdTrial.checked=false;c.rdRenderCheck();
 assert.equal(nodes.rdGo.textContent,'Запустить на 2');
 assert.equal(nodes.rdTrialChoice.hidden,true);
 c.post=async()=>({devices:{a:{status:'disabled'},b:{status:'ready'},c:{status:'disabled'}},counts:{ready:1,disabled:2}});
 await c.rdPreflight();
 assert(nodes.rdFlowSummary.innerHTML.includes('Запустится только «Beta»'));
 c.post=async()=>({devices:{a:{status:'ready'},b:{status:'ready'},hidden:{status:'ready'}}});
 await c.rdPreflight();
 assert.equal(nodes.rdGo.disabled,true);
 assert(nodes.rdCheck.innerHTML.includes('не совпал'));
 assert.deepEqual(Array.from(c.rdRunnable()),[]);
 assert.equal(requests.length,0);
""")


def test_free_devices_appear_first_without_reordering_the_submitted_scope():
    run_js(r"""
 devices[0].busy_job='existing';
 c.openRunDialog({scenario:'demo',serials:[]});
 const picker=nodes.rdWho.innerHTML;
 assert(picker.indexOf('data-serial="b"')<picker.indexOf('data-serial="a"'));
 c.rdPickShown(true);await check(['a','b','c']);
""")
