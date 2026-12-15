"""Unified AI settings: real entry points, form semantics and async ownership."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js"
HARNESS = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const scenario=process.argv[1],root=process.argv[2],nodes={},requests=[];
let opened=false;
function node(id){return {id,isConnected:true,value:'',checked:false,disabled:false,dataset:{},textContent:'',events:{},
 addEventListener(k,fn){this.events[k]=fn},querySelectorAll(){return []},focus(){},
 get innerHTML(){return this.html||''},set innerHTML(html){
  this.html=html;
  if(id==='mBody'){
   if(nodes.aiSet)nodes.aiSet.isConnected=false;
   delete nodes.aiSet;
   if(html.includes('id="aiSet"'))nodes.aiSet=node('aiSet');
  }
  if(id==='aiSet'||id==='apModelsHost'){
   for(const k of Object.keys(nodes))if(id==='aiSet'?k.startsWith('ap'):['apModel','apModelTxt'].includes(k))delete nodes[k];
   for(const match of html.matchAll(/<(input|select|details|div)\b([^>]*\bid="([^"]+)"[^>]*)>/g)){
    const el=nodes[match[3]]=node(match[3]),attrs=match[2];
    el.value=(attrs.match(/\bvalue="([^"]*)"/)||[])[1]||'';
    el.checked=/\bchecked\b/.test(attrs);el.disabled=/\bdisabled\b/.test(attrs);
   }
  }
 }};}
for(const id of ['mBody','mActs','mTitle','vlmChip','vlmChipText'])nodes[id]=node(id);
nodes.modal={classList:{contains:()=>opened}};
const transport=(url,options={})=>url==='/api/vlm/usage' ? Promise.resolve({actual:{complete:true,today:{calls:0},recent:[]}}) : new Promise((resolve,reject)=>requests.push({url,options,resolve,reject}));
const ctx={console,$:id=>nodes[id]||null,esc:s=>String(s??'').replace(/"/g,'&quot;'),
 t:(k,v)=>k+(v?JSON.stringify(v):''),api:transport,clearTimeout(){},setTimeout(){},
 modalSheet(){},openModal(){opened=true},closeModal(){opened=false},
 setText:(el,text)=>{if(el)el.textContent=text},toast(){}};
ctx.window=ctx;vm.createContext(ctx);
for(const file of ['vlm','ai-wizard','ai-providers'])vm.runInContext(fs.readFileSync(root+'/'+file+'.js','utf8'),ctx);
ctx.aiLocalLoad=async()=>{};
ctx.aiCall=(method,path,body)=>transport('/api/ai'+path,{method,body:JSON.stringify(body)});
vm.runInContext("AP.list=[{id:'openai',base_url:'https://a.test/v1'},{id:'claude',base_url:'https://b.test/v1'}]",ctx);
const read=expr=>vm.runInContext(expr,ctx),json=expr=>JSON.parse(read('JSON.stringify('+expr+')'));
const data={enabled:false,configured:true,url:'http://custom.test/v1',model:'vision',key:'********',max_per_job:3,max_per_day:80,used_today:7,locked:[]};
const flush=async()=>{for(let i=0;i<8;i++)await Promise.resolve()};
async function open(d=data){const p=ctx.vlmOpen();assert.equal(requests.at(-1).url,'/api/vlm');requests.at(-1).resolve({...d});await p;}
const snapshot=()=>JSON.stringify([nodes.aiSet?.innerHTML,nodes.mTitle.textContent,json('[W.set,AP.sel,AP.status,AP.key]')]);
const input=(id,value)=>{nodes[id].value=value;nodes[id].events.input?.()};
(async()=>{
 if(scenario==='entry'){
  await open();assert(nodes.aiSet,'legacy entry must open the unified dialog');
  assert(!nodes.mBody.innerHTML.includes('vlm-form'));
  assert.equal(requests.filter(r=>r.options.method==='PUT').length,0);
  assert(nodes.aiSet.innerHTML.includes('data-pact="edit"'),'saved provider must be editable');
  assert(!nodes.aiSet.innerHTML.includes('ap-tiles'),'saved provider must be compact');
  input('apDay','42');
  const change=()=>ctx.apClick({currentTarget:{dataset:{pact:'change'}}});
  change();
  assert(nodes.aiSet.innerHTML.includes('ap-tiles'));
  for(const content of ['ap-helper','ap-limits','ap-actions','id="apUsage"'])assert(!nodes.aiSet.innerHTML.includes(content),'selection only: '+content);
  change();assert.equal(nodes.apDay.value,'42','back preserves unsaved limits');
  assert(nodes.aiSet.innerHTML.includes('id="apUsage"'));
  change();
  ctx.apPick('custom');assert(!nodes.aiSet.innerHTML.includes('ap-tiles'));
  assert.equal(nodes.apDay.value,'42','selection preserves unsaved limits');
  assert(nodes.aiSet.innerHTML.includes('id="apPreset"'),'custom retains AutoGLM presets');
  assert(nodes.aiSet.innerHTML.includes('autoglm-phone-9b'));
  for(const d of [{...data,configured:false,url:''},{...data},{...data,enabled:true}]){
   vm.runInContext('VLM.data='+JSON.stringify(d),ctx);ctx.vlmChipPaint();
   assert.equal(nodes.vlmChipText.textContent,!d.url?'vlm.chip_unconfigured':d.enabled?'vlm.chip_vkl':'vlm.chip_vykl');
  }
  const failed=ctx.vlmOpen();requests.at(-1).reject(Error('read offline'));await failed;
  assert(nodes.aiSet.innerHTML.includes('read offline'));assert(nodes.aiSet.innerHTML.includes('data-sact="reload"'));
  const retry=ctx.aiSetLoad();requests.at(-1).resolve(data);await retry;assert(nodes.aiSet.innerHTML.includes('data-pact="edit"'));
 }else if(scenario==='first-setup'){
  await open({...data,url:'',model:'',key:'',configured:false});
  assert(nodes.aiSet.innerHTML.includes('ap-paths'));
  assert(!nodes.aiSet.innerHTML.includes('data-pact="save"'));
  read("W.local={ollama:{installed:false,running:false}}");
  ctx.apPick('local');
  assert(nodes.aiSet.innerHTML.includes('Проверить снова'));
  assert(!nodes.aiSet.innerHTML.includes('data-pact="save"'));
  ctx.apPick('openai');
  assert(nodes.aiSet.innerHTML.includes('ap-wait'));
  assert(!nodes.aiSet.innerHTML.includes('data-pact="test"'));
  assert(!nodes.aiSet.innerHTML.includes('data-pact="connect"'));
  assert.equal(requests.length,1,'provider choice must not save or call the model');
  await open();
  assert(!ctx.apActions(data).includes('data-pact="save"'));
  input('apDay','41');
  assert(ctx.apActions(data).includes('data-pact="save"'));
  input('apDay','80');
  assert(!ctx.apActions(data).includes('data-pact="save"'));
 }else if(scenario==='settings'){
  await open();ctx.apPick('custom');
  assert.equal(nodes.apKey.value,'','saved mask must never be an input value');
  assert(!('key' in ctx.apBody().body),'unchanged key must be omitted');
  assert.equal(ctx.apSavedKey?.(data,data.url+'/')??read('apSavedKey(W.set,W.set.url+"/")'),false,'key preservation follows exact server URL rule');
  assert(!nodes.apEnabled.checked);assert(nodes.aiSet.innerHTML.includes('vlm.limits_hint'));
  assert(nodes.aiSet.innerHTML.includes('&quot;n&quot;:7'),'usage remains visible');
  nodes.apEnabled.checked=true;nodes.apEnabled.events.change();input('apJob','0');input('apDay','25');input('apKey','example-key');
  const oldChip=ctx.vlmChipRefresh(),oldChipReq=requests.at(-1);
  const save=ctx.apConnect(false),req=requests.at(-1);ctx.apConnect(false);
  assert.equal(requests.at(-1),req,'duplicate save must be blocked');
  const body=JSON.parse(req.options.body);
  assert.equal(body.enabled,true);assert.equal(body.max_per_job,0);assert.equal(body.max_per_day,25);assert.equal(body.key,'example-key');
  const server={...data,enabled:false,max_per_job:1,max_per_day:40,locked:['enabled']};req.resolve(server);await save;
  assert.deepEqual(json('W.set'),server);assert.deepEqual(json('VLM.data'),server);
  assert.equal(read('AP.key'),'');assert.equal(nodes.apKey?.value||'','');
  assert.equal(nodes.vlmChipText.textContent,'vlm.chip_vykl','header follows server response');
  oldChipReq.resolve({...data,enabled:true});await oldChip;
  assert.deepEqual(json('VLM.data'),server,'old background read must not overwrite saved state');
  input('apDay','41');assert.equal(read('AP.status'),null,'editing must clear the previous saved message');
  await open({...data,locked:['enabled','url','model','key','max_per_job','max_per_day']});ctx.apPick('custom');
  for(const id of ['apEnabled','apUrl','apModel','apKey','apJob','apDay'])assert(nodes[id].disabled,id+' must be disabled');
  assert(nodes.aiSet.innerHTML.includes('vlm.locked_field'));
  const locked=ctx.apConnect(false),lockedReq=requests.at(-1);
  assert.deepEqual(JSON.parse(lockedReq.options.body),{},'server-owned fields must not be written');
  lockedReq.resolve({...data});await locked;
  await open();ctx.apPick('custom');input('apUrl','http://other.test/v1');
  const empty=ctx.apConnect(false),emptyReq=requests.at(-1);
  assert(!('key' in JSON.parse(emptyReq.options.body)),'empty key delegates same-URL preservation to server');
  emptyReq.resolve({...data,url:'http://other.test/v1',key:''});await empty;
 }else if(scenario==='models'){
  await open();ctx.apPick('custom');
  assert(nodes.apModel,'model selection must be the default');
  assert(!nodes.apModelTxt,'manual entry must require an explicit choice');
  const savedRequest=requests.at(-1);
  assert.equal(savedRequest.url,'/api/ai/models');
  assert(!('key' in JSON.parse(savedRequest.options.body)),'saved key stays on the server');
  input('apKey','new-example-key');
  const keyField=nodes.apKey;
  const fresh=ctx.apFetchModels(),newRequest=requests.at(-1);
  assert.equal(JSON.parse(newRequest.options.body).key,'new-example-key');
  savedRequest.resolve({models:[{id:'old-key-model'}]});await flush();
  assert(!json('AP.models||[]').includes('old-key-model'));
  newRequest.resolve({models:[{id:'available-1'},{id:'available-2'}]});await fresh;
  assert.equal(nodes.apKey,keyField,'model response must preserve key input/focus');
  assert(nodes.apModelsHost.innerHTML.includes('available-2'));
  assert(!nodes.apModelTxt);
  ctx.apClick({currentTarget:{dataset:{pact:'model-manual'}}});
  assert(nodes.apModelTxt,'manual fallback remains available explicitly');
  input('apUrl','https://another.test/v1');
  assert.equal(read('AP.key'),'','changing endpoint must discard the previous input key');
  assert.equal(nodes.apKey.value,'');
  const empty=ctx.apFetchModels(),emptyRequest=requests.at(-1);
  assert(!('key' in JSON.parse(emptyRequest.options.body)));
  emptyRequest.resolve({models:[],error:'404'});await empty;
  assert(!nodes.apModelTxt,'endpoint change resets explicit manual mode');
  assert(nodes.apModelsHost.innerHTML.includes('data-pact="models"'),'failed listing is retryable');
  assert(nodes.apModelsHost.innerHTML.includes('data-pact="model-manual"'),'failed listing offers explicit manual fallback');
  ctx.apPick('custom');input('apKey','key-for-first-server');
  const old=ctx.apFetchModels(),oldRequest=requests.at(-1);
  input('apUrl','https://third.test/v1');
  oldRequest.resolve({models:[{id:'wrong-server-model'}]});await old;
  assert(!json('AP.models||[]').includes('wrong-server-model'));
  assert.equal(read('AP.mBusy'),false,'endpoint edit releases abandoned listing state');
  await open();ctx.apPick('custom');const beforeClear=requests.at(-1);
  ctx.apClick({currentTarget:{dataset:{pact:'key-clear'}}});
  const n=requests.length;await ctx.apFetchModels();
  assert.equal(requests.length,n,'pending deletion must not use the saved key to list models');
  beforeClear.resolve({models:[{id:'removed-key-model'}]});await flush();
  assert(!json('AP.models||[]').includes('removed-key-model'));
  assert.equal(requests.filter(r=>r.options.method==='PUT').length,0,'discovery must never save or enable');
 }else if(scenario==='models-save-failure'){
  for(const listingFails of [false,true]){
   await open();ctx.apPick('custom');const listing=requests.at(-1);
   assert.equal(listing.url,'/api/ai/models');assert.equal(read('AP.mBusy'),true);
   const save=ctx.apConnect(false);requests.at(-1).reject(Error('save offline'));await save;
   assert.equal(read('AP.model'),'vision','failed save must retain the selected model');
   assert(!/data-pact="models"[^>]* disabled/.test(nodes.aiSet.innerHTML),'failed save must allow retrying model discovery');
   if(listingFails)listing.reject(Error('old listing offline'));else listing.resolve({models:[{id:'obsolete-model'}]});
   await flush();assert(!json('AP.models||[]').includes('obsolete-model'));
   const retry=ctx.apFetchModels();requests.at(-1).resolve({models:[{id:'vision'},{id:'available-model'}]});await retry;
   assert(nodes.apModelsHost.innerHTML.includes('available-model'),'retried discovery must populate the choices');
   assert.equal(read('AP.mBusy'),false);
  }
 }else if(scenario==='key-clear'){
  await open();ctx.apPick('custom');
  assert(!('key' in ctx.apBody().body),'untouched blank preserves saved key');
  const clear={currentTarget:{dataset:{pact:'key-clear'},disabled:false}};
  ctx.apClick(clear);
  assert.equal(ctx.apBody().body.key,'','explicit removal sends empty key');
  assert.equal(nodes.apKey.value,'');assert(nodes.apKey.disabled,'clear intent must be unambiguous');
  assert(nodes.aiSet.innerHTML.includes('vlm.key_will_delete'));
  ctx.apClick(clear);assert(!('key' in ctx.apBody().body),'undo preserves saved key');assert(!nodes.apKey.disabled);
  ctx.apClick(clear);const pending=ctx.apConnect(false),req=requests.at(-1);
  assert.equal(JSON.parse(req.options.body).key,'');req.resolve({...data,key:''});await pending;
  assert.equal(read('AP.clearKey'),false);assert.equal(read('W.set.key'),'');
  await open({...data,locked:['key']});ctx.apPick('custom');
  assert(/data-pact="key-clear"[^>]* disabled/.test(nodes.aiSet.innerHTML),'server-locked key cannot be removed');
  ctx.apClick(clear);assert.equal(read('AP.clearKey'),false);assert(!('key' in ctx.apBody().body));
 }else if(scenario==='save-probe'){
  await open();ctx.apPick('custom');input('apKey','example-key');
  const pending=ctx.apConnect(),save=requests.at(-1);save.resolve({...data,key:'********'});await flush();
  assert.equal(requests.at(-1).url,'/api/ai/probe');
  assert.equal(read('AP.key'),'','successful save clears key before probe');
  requests.at(-1).reject(Error('probe offline'));await pending;
  assert(read('AP.status.text').includes('vlm.saved_check_failed'),'saved settings must not be reported as failed save');
  assert.deepEqual(json('W.set'),data);
  const retry=ctx.apConnect(false),retryReq=requests.at(-1);retryReq.reject(Error('save offline'));await retry;
  assert.equal(read('AP.busy'),false);assert(!read('AP.status.text').includes('vlm.saved_check_failed'));
  const again=ctx.apConnect(false);requests.at(-1).resolve(data);await again;
  ctx.apPick('custom');const checked=ctx.apConnect();requests.at(-1).resolve(data);await flush();
  requests.at(-1).resolve({reachable:true,text_ok:true,vision:'yes'});await flush();
  assert.equal(requests.at(-1).url,'/api/vlm');requests.at(-1).resolve({...data,vision:'yes'});await checked;
  assert.equal(read('AP.status.kind'),'ok');assert.equal(read('VLM.data.vision'),'yes');
  ctx.apPick('custom');const failedRefresh=ctx.apConnect();requests.at(-1).resolve(data);await flush();
  requests.at(-1).resolve({reachable:true,text_ok:true,vision:'yes'});await flush();
  requests.at(-1).reject(Error('refresh offline'));await failedRefresh;
  assert.deepEqual(json('W.set'),data,'read failure after save must retain authoritative saved state');
  assert(nodes.aiSet.innerHTML.includes('vlm.saved_check_failed'));
 }else if(scenario==='test'){
  await open();ctx.apPick('custom');input('apKey','unsaved-example-key');
  const check=ctx.apTest(),req=requests.at(-1);ctx.apTest();
  assert.equal(requests.at(-1),req);assert.equal(req.url,'/api/vlm/test');
  assert.equal(JSON.parse(req.options.body).key,'unsaved-example-key');
  req.resolve({ok:true,reply:'works'});await check;
  assert.equal(read('AP.status.kind'),'ok');assert.deepEqual(json('W.set'),data,'test must not save');
  const retry=ctx.apTest();requests.at(-1).reject(Error('offline'));await retry;assert.equal(read('AP.busy'),false);
  for(const fail of [false,true]){
   const old=ctx.apTest(),oldReq=requests.at(-1);await open({...data,model:'new-dialog'});const before=snapshot();
   if(fail)oldReq.reject(Error('obsolete'));else oldReq.resolve({ok:true,reply:'old'});
   await old;assert.equal(snapshot(),before);
  }
 }else if(scenario==='local'){
  await open();ctx.apPick('local');nodes.apEnabled.checked=false;nodes.apEnabled.events.change();input('apDay','17');
  const event={currentTarget:{dataset:{sact:'connect',m:'local-vision'}}};
  const connect=ctx.aiSetClick(event),req=requests.at(-1);ctx.aiSetClick(event);
  assert.equal(requests.at(-1),req,'local double click must not create two connects');
  assert.equal(req.url,'/api/ai/local/connect');
  const local={...data,url:'http://localhost:11434/v1',model:'local-vision'};
  // Real DOM clears Event.currentTarget after dispatch, before async completion.
  event.currentTarget=null;
  req.resolve({url:local.url,model:local.model,probe:{reachable:true,text_ok:true,vision:'yes'}});await flush();
  requests.at(-1).resolve(local);await flush();
  assert.equal(requests.at(-1).options.method,'PUT');
  assert.equal(JSON.parse(requests.at(-1).options.body).enabled,false);
  assert.equal(JSON.parse(requests.at(-1).options.body).max_per_day,17);
  requests.at(-1).resolve({...local,max_per_day:17});await connect;
  assert.equal(read('AP.sel'),null);assert.equal(read('VLM.data.enabled'),false);assert.equal(read('AP.status.kind'),'ok');
  const lockedLocal={...local,url:'http://127.0.0.1:11434/v1',locked:['url','key']};
  await open(lockedLocal);ctx.apPick('local');event.currentTarget={dataset:{sact:'connect',m:'another-local'}};
  const sameServer=ctx.aiSetClick(event),sameReq=requests.at(-1);
  assert.equal(sameReq.url,'/api/ai/local/connect','locking local URL must not prevent changing an unlocked model');
  sameReq.resolve({url:lockedLocal.url,model:'another-local',probe:null});await flush();
  requests.at(-1).resolve({...lockedLocal,model:'another-local'});await flush();
  requests.at(-1).resolve({...lockedLocal,model:'another-local'});await sameServer;
  assert.equal(read('AP.status.kind'),'warn','null probe must never be reported as checked');
  for(const fail of [false,true]){
   await open();ctx.apPick('local');event.currentTarget={dataset:{sact:'connect',m:'local-vision'}};
   const late=ctx.aiSetClick(event),old=requests.at(-1);ctx.apPick('claude');const before=snapshot();
   if(fail)old.reject(Error('obsolete'));else old.resolve({url:local.url,model:local.model,probe:null});
   await late;assert.equal(snapshot(),before);
  }
 }else if(scenario==='ownership'){
  for(const phase of ['save','probe'])for(const leave of ['selection','reopen','close'])for(const fail of [false,true]){
   await open();ctx.apPick('custom');const pending=ctx.apConnect();let req=requests.at(-1);
   if(phase==='probe'){req.resolve(data);await flush();req=requests.at(-1);}
   if(leave==='selection')ctx.apPick('claude');
   if(leave==='reopen')await open({...data,model:'new-dialog'});
   if(leave==='close')ctx.aiSettingsClose();
   const before=snapshot(),count=requests.length;
   if(fail)req.reject(Error('obsolete'));else req.resolve(phase==='save'?{...data,model:'obsolete'}:{reachable:true,text_ok:true,vision:'yes'});
   await pending;assert.equal(snapshot(),before,'old '+phase+' affected '+leave);
   assert.equal(requests.length,count,'abandoned save must not start a probe');
  }
 }else if(scenario==='load-ownership'){
  for(const fail of [false,true]){
   const old=ctx.vlmOpen(),req=requests.at(-1);await open({...data,model:'latest'});const before=snapshot();
   if(fail)req.reject(Error('obsolete'));else req.resolve({...data,model:'obsolete'});
   await old;assert.equal(snapshot(),before);
   const closed=ctx.vlmOpen(),closedReq=requests.at(-1);ctx.aiSettingsClose();const beforeClose=snapshot();
   if(fail)closedReq.reject(Error('obsolete'));else closedReq.resolve(data);
   await closed;assert.equal(snapshot(),beforeClose);
  }
 }
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
"""


@pytest.mark.parametrize("scenario", ["entry", "first-setup", "settings", "models", "models-save-failure", "key-clear", "save-probe", "test", "local", "ownership", "load-ownership"])
def test_unified_ai_settings(scenario):
    result = subprocess.run([require_node(), "-e", HARNESS, scenario, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "DONE" in result.stdout, "Unresolved request: test did not finish"
