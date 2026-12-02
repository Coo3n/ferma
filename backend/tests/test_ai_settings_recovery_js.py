"""Saved, verified settings resume only their own failed draft, on a user click."""
import subprocess
from pathlib import Path

from _node import require_node

ROOT = Path(__file__).resolve().parents[2] / "frontend/js"
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let opened=false,requests=[],route=()=>undefined,failDraft=true;
let cfg={url:'https://model.test/v1',model:'test-model',enabled:true,key:'********',locked:[],max_per_job:3,max_per_day:80};
const clone=x=>JSON.parse(JSON.stringify(x));
const nodes={mTitle:{},mActs:{},modal:{classList:{contains:()=>opened}}};
nodes.mBody={set innerHTML(value){if(nodes.aiSet)nodes.aiSet.isConnected=false;
 nodes.aiSet={isConnected:true,innerHTML:value,querySelectorAll:()=>[]}}};
nodes.apActions={outerHTML:'',querySelectorAll:()=>[]};
const later=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject}};
const flush=async()=>{for(let i=0;i<8;i++)await Promise.resolve()};
const failure=()=>Object.assign(Error('нейросеть не ответила: нейросеть ответила ошибкой 401'),{status:502});
function net(method,path,body){
 requests.push({method,path,body:clone(body||{})});const custom=route(method,path,body);if(custom!==undefined)return custom;
 if(path==='/api/ai/draft')return failDraft?Promise.reject(failure()):Promise.resolve({status:'steps',steps:[{kind:'key',args:{name:'home'}}]});
 if(path==='/api/vlm'&&method==='PUT'){cfg={...cfg,...body};return Promise.resolve(clone(cfg))}
 if(path==='/api/vlm')return Promise.resolve(clone(cfg));
 if(path==='/api/ai/probe')return Promise.resolve({reachable:true,text_ok:true,vision:'no'});
 if(path==='/api/vlm/test')return Promise.resolve({ok:true,reply:'ok'});
 if(path==='/api/ai/local/connect') {cfg={...cfg,url:'http://127.0.0.1:11434/v1',model:body.model};
  return Promise.resolve({url:cfg.url,model:cfg.model,probe:{reachable:true,text_ok:true,vision:'no'}})}
 if(path.startsWith('/api/ai/local/'))return Promise.resolve({});
 throw Error('unexpected '+method+' '+path);
}
const ctx={console,esc:String,t:k=>k,$:id=>nodes[id]||null,clearTimeout(){},setTimeout:()=>1,
 document:{hidden:false,querySelector:()=>null},openModal:()=>{opened=true},
 closeModal:()=>{ctx.apDialogReset();opened=false},api:(path,opt={})=>net(opt.method||'GET',path,opt.body?JSON.parse(opt.body):{})};
ctx.window=ctx;vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
vm.runInContext(fs.readFileSync(process.argv[2],'utf8'),ctx);
vm.runInContext(`aiRender=()=>{};aiLive=()=>{};aiRefreshHead=()=>{};
 aiSetPaint=()=>{};apUsageLoad=()=>{};apModelsPaint=()=>{};
 aiCall=(method,path,body)=>net(method,'/api/ai'+path,body);
 this.f={W,AP,aiDraft,aiInput,aiChange,aiSelectPhone,aiSettings,aiSettingsClose,aiStage0,
 apConnect,apTest,apClick,apActions,apEdited,apPick,aiSetClick};`,Object.assign(ctx,{net}));
const f=ctx.f,W=f.W,AP=f.AP;
const hasContinue=()=>f.apActions(W.set).includes('data-pact="draft-continue"');
const drafts=()=>requests.filter(r=>r.path==='/api/ai/draft');
async function setup(withAnswers=false){
 route=()=>undefined;requests=[];opened=false;failDraft=true;ctx.apDialogReset();
 cfg={url:'https://model.test/v1',model:'test-model',enabled:true,key:'********',locked:[],max_per_job:3,max_per_day:80};
 Object.assign(W,{open:true,stage:0,session:0,editSeq:0,phoneSeq:0,req:{},busy:{},name:'',steps:[],
  connectionState:'ready',connectionRead:W.connectionRead+1,connectionPromise:null,
  draftOperation:null,task:'Моя точная задача',serial:'phone-A',useBlocks:true,blocks:[{key:'one',eligible:true,bundle_revision:'r1'}],blockKeys:['one'],
  questions:withAnswers?['Что ввести?']:null,answers:withAnswers?['Мой ответ']:[],draftMsg:'',draftFailure:null,settingsRecovery:null});
 AP.list=[];await f.aiDraft(withAnswers);assert(W.draftMsg);await f.aiSettings();
 return W.draftMsg;
}
async function main(){
 for(const answers of [false,true]){
  await setup(answers);const original=clone(drafts()[0].body);await f.apConnect(true);
  assert.equal(W.draftMsg,'','verified saved connection must clear its old error');
  assert(hasContinue(),'verified recovery must replace settings actions');
  assert(f.apActions(W.set).includes(answers?'Продолжить с ответами':'Составить шаги'));
  assert.equal(drafts().length,1,'settings must never auto-generate a draft');
  failDraft=false;await f.apClick({currentTarget:{dataset:{pact:'draft-continue'}}});
  assert(!opened);assert.equal(drafts().length,2);
  const resumed=clone(drafts()[1].body);assert.notEqual(resumed.command_id,original.command_id);
  delete resumed.command_id;delete original.command_id;assert.deepEqual(resumed,original);
 }
 await setup();await f.apConnect(true);f.aiSettingsClose();assert.equal(W.draftMsg,'');assert.equal(drafts().length,1);
 for(const kind of ['unsaved-test','save-only','probe-fail','mismatch']){
  const error=await setup();
  if(kind==='probe-fail')route=(m,p)=>p==='/api/ai/probe'?Promise.resolve({reachable:true,text_ok:false}):undefined;
  if(kind==='mismatch')route=(m,p)=>p==='/api/ai/probe'?(cfg={...cfg,model:'other'},Promise.resolve({reachable:true,text_ok:true})):undefined;
  if(kind==='unsaved-test')await f.apTest();else await f.apConnect(kind!=='save-only');
  assert.equal(W.draftMsg,error,kind);assert(!hasContinue(),kind);assert.equal(drafts().length,1);
 }
 for(const change of ['task','answer','phone','blocks','session','editSeq','new-error','close','provider','form']){
  const error=await setup(true),probe=later();route=(m,p)=>p==='/api/ai/probe'?probe.promise:undefined;
  const saving=f.apConnect(true);await flush();assert(requests.some(r=>r.path==='/api/ai/probe'));
  if(change==='task')f.aiInput({target:{dataset:{in:'task'},value:'Другая задача'}});
  if(change==='answer')f.aiInput({target:{dataset:{in:'ans0',i:'0'},value:'Другой ответ'}});
  if(change==='phone')f.aiSelectPhone('phone-B');
  if(change==='blocks')W.blockKeys=[];
  if(change==='session')W.session++;
  if(change==='editSeq')W.editSeq++;
  if(change==='new-error')W.draftMsg='Новая ошибка';
  if(change==='close')f.aiSettingsClose();
  if(change==='provider')f.apClick({currentTarget:{dataset:{pact:'change'}}});
  if(change==='form')f.apEdited();
  probe.resolve({reachable:true,text_ok:true});await saving;
  assert.equal(W.draftMsg,change==='new-error'?'Новая ошибка':error,change);
  assert(!hasContinue(),change);assert.equal(drafts().length,1);
 }
 for(const change of ['task-back','form','provider','closed']){
  await setup();await f.apConnect(true);assert(hasContinue());
  if(change==='task-back'){const old=W.task;f.aiInput({target:{dataset:{in:'task'},value:'other'}});f.aiInput({target:{dataset:{in:'task'},value:old}})}
  if(change==='form')f.apEdited();
  if(change==='provider')f.apClick({currentTarget:{dataset:{pact:'change'}}});
  if(change==='closed')f.aiSettingsClose();
  assert(!hasContinue(),change);await f.apClick({currentTarget:{dataset:{pact:'draft-continue'}}});assert.equal(drafts().length,1);
 }
 await setup();await f.apConnect(true);nodes.apActions.outerHTML=f.apActions(W.set);f.apEdited();
 assert(!nodes.apActions.outerHTML.includes('draft-continue'),'editing must remove the visible stale Continue action');
 for(const closeFirst of [false,true]){
  const error=await setup(),probe=later();route=(m,p)=>p==='/api/ai/probe'?probe.promise:undefined;
  const saving=f.apConnect(true);await flush();assert(requests.some(r=>r.path==='/api/ai/probe'));
  if(closeFirst){f.aiSettingsClose();await f.aiSettings()}
  probe.reject(Error('late failure'));await saving;
  assert.equal(W.draftMsg,error);assert(!hasContinue());assert.equal(drafts().length,1);
 }
 await setup();W.stage=1;await f.apConnect(true);assert(!hasContinue());
 // Real local connect wrapper already saves, probes, then rereads the matching config.
 await setup();AP.sel='local';await f.aiSetClick({currentTarget:{dataset:{sact:'connect',m:'local-model'}}});
 assert(hasContinue(),'verified local connection should recover without another probe');assert.equal(W.draftMsg,'');
 assert.equal(requests.filter(r=>r.path==='/api/ai/probe').length,0);
 for(const kind of ['failed','close','form','mismatch']){
  const error=await setup(),local=later();AP.sel='local';
  route=(m,p)=>p==='/api/ai/local/connect'?local.promise:undefined;
  const saving=f.aiSetClick({currentTarget:{dataset:{sact:'connect',m:'local-model'}}});
  cfg={...cfg,url:'http://127.0.0.1:11434/v1',model:kind==='mismatch'?'other':'local-model'};
  if(kind==='close')f.aiSettingsClose();if(kind==='form')f.apEdited();
  local.resolve({url:'http://127.0.0.1:11434/v1',model:'local-model',probe:{reachable:true,text_ok:kind!=='failed'}});
  await saving;assert.equal(W.draftMsg,error,kind);assert(!hasContinue(),kind);assert.equal(drafts().length,1);
 }
 for(const message of ['сначала укажите адрес нейросети в настройках','нейросеть не ответила: нейросеть ответила ошибкой 403',
  'нейросеть не ответила: нейросеть ответила ошибкой 404','нейросеть не ответила: нейросеть недоступна: соединение отклонено']){
  await setup();route=(m,p)=>p==='/api/ai/draft'?Promise.reject(Object.assign(Error(message),{status:502})):undefined;
  await f.aiDraft(false,true);assert(f.aiStage0()[0].includes('Настроить подключение'),message);
 }
 for(const message of ['шаг 1 в ответе модели недопустим','неизвестный сценарий','Функция не найдена',
  'Сюжет изменился.','описание содержит пароль','в ответе модели нет подходящих шагов']){
  await setup();route=(m,p)=>p==='/api/ai/draft'?Promise.reject(Object.assign(Error(message),{status:404})):undefined;
  await f.aiDraft(false,true);assert(!f.aiStage0()[0].includes('Настроить подключение'),message);
 }
}
main().catch(e=>{console.error(e);process.exit(1)});
"""


def test_settings_recovery_is_verified_owned_and_user_triggered():
    result = subprocess.run([require_node(), "-e", SCRIPT, str(ROOT / "ai-wizard.js"),
                             str(ROOT / "ai-providers.js")], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
