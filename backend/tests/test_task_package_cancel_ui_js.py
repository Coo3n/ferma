"""Stopping a package requires a scoped, one-shot decision; recovery keeps its ID."""
from pathlib import Path
import subprocess
import pytest
from _node import require_node

HARNESS = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let document;
class Node {
 constructor(tag,attrs={},parent=null){this.tagName=tag.toUpperCase();this.attrs=attrs;this.parentElement=parent;this.children=[];this.scrollTop=0;this.scrollLeft=0;this.open='open' in attrs;}
 get id(){return this.attrs.id || ''} get className(){return this.attrs.class || ''}
 get disabled(){return 'disabled' in this.attrs} get isConnected(){return document.body.contains(this)}
 get classList(){return {contains:name=>this.className.split(' ').includes(name)}}
 getAttribute(name){return this.attrs[name] ?? null}
 matches(selector){return selector.split(',').some(s=>{s=s.trim();return s[0]==='.'?this.className.split(' ').includes(s.slice(1)):s[0]==='['?this.getAttribute(s.slice(1,-1))!==null:this.tagName.toLowerCase()===s;})}
 contains(node){for(;node;node=node.parentElement)if(node===this)return true;return false}
 closest(selector){for(let node=this;node;node=node.parentElement)if(node.matches(selector))return node;return null}
 querySelectorAll(selector){return this.children.flatMap(n=>[...(n.matches(selector)?[n]:[]),...n.querySelectorAll(selector)])}
 querySelector(selector){return this.querySelectorAll(selector)[0] || null}
 focus(){if(this.isConnected && !this.disabled)document.activeElement=this}
 set innerHTML(html){
  if(this.contains(document.activeElement))document.activeElement=document.body;
  for(const node of this.children)node.parentElement=null;
  this.children=[];this.html=html;const stack=[this];
  for(const token of html.matchAll(/<\/?([a-z][\w-]*)([^>]*)>/gi)){
   const tag=token[1].toLowerCase();
   if(token[0][1]==='/'){while(stack.length>1){if(stack.pop().tagName.toLowerCase()===tag)break;}continue;}
   const attrs={};for(const a of token[2].matchAll(/([\w:-]+)(?:="([^"]*)"|'([^']*)'|=([^\s>]+))?/g))attrs[a[1]]=a[2] ?? a[3] ?? a[4] ?? '';
   const parent=stack.at(-1),node=new Node(tag,attrs,parent);parent.children.push(node);
   if(!['input','img','br','hr','use'].includes(tag))stack.push(node);
  }
 }
 get innerHTML(){return this.html || ''}
}
const body=new Node('body');document={body,activeElement:body,hidden:false,addEventListener(){},removeEventListener(){}};
body.innerHTML='<div id="modal" class="on"><div id="mTitle"></div><div id="mBody"></div><div id="mActs"></div></div><button id="outside"></button>';
const $=id=>body.querySelectorAll('[id]').find(n=>n.id===id);

const requests=[],storage=new Map();let sequence=0,response='ok',serverPackage;
const c={window:{addEventListener(){},removeEventListener(){}},document,$,esc:String,console,
 S:{view:'work',scenarios:[{key:'demo',name:'Синтетический пакет',params:{}}],devices:[]},
 modalSheet(){},openModal(){ $('modal').attrs.class='on'; },setTimeout:()=>1,clearTimeout(){},
 crypto:{randomUUID:()=>String(++sequence)},
 sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 api:async url=>url==='/api/task-assets'?[]:structuredClone(serverPackage),
 post:async(url,data)=>{requests.push({url,data:JSON.parse(JSON.stringify(data))});
  if(response==='uncertain')throw Error('Соединение прервано');
  if(response==='rejected')throw Object.assign(Error('Ревизия изменилась'),{status:409});
  return {package_id:serverPackage.package_id};}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
function pkg(id='a',revision='rev-1'){return {package_id:id.repeat(32),manifest_revision:revision,scenario:'demo',rollout_mode:'waves',wave_size:5,
 snapshot_state:'available',snapshot_available:true,can_start:true,can_retry:true,trial_status:'clean',cancelled:false,
 next_wave_index:1,next_wave_count:1,next_wave_row_ids:['2'],trial_row_id:'1',rows:[
 {row_id:'1',line:2,serial:'TEST-01',status:'running',attempts:[{job_id:'synthetic-job',clean_trial:false}]},
 {row_id:'2',line:3,serial:'TEST-02',status:'pending',attempts:[]}]};}
function show(data=pkg()){c.tpOpen('demo');const state=c.window.TP;c.tpHydratePackage(state,data);serverPackage=structuredClone(data);c.tpRender();return state;}
function click(id){const node=$(id);assert.ok(node,'missing '+id);assert.ok(!node.disabled,'disabled '+id);return node.onclick?node.onclick():vm.runInContext(node.getAttribute('onclick'),c);}
const stop=()=>$('mActs').querySelectorAll('button').find(n=>n.getAttribute('onclick')==="tpCommand('cancel')");
const flush=async()=>{for(let i=0;i<8;i++)await Promise.resolve()};
'''

CASES = {
'first_click_dismiss_and_close_never_dispatch': r'''

 const state=show(),root=state.root,body=$('mBody').innerHTML;
 await c.tpCommand('cancel');
 assert.equal(requests.length,0,'first click dispatched cancel');assert.equal(storage.size,0,'first click persisted a command');assert.equal(sequence,0,'first click minted an ID');
 assert.equal(c.window.TP,state);assert.equal(state.root,root);assert.equal($('mBody').innerHTML,body);
 assert.equal(document.activeElement,$('tpCancelKeep'),'initial focus must be safe');
 assert.ok($('tpCancelPrompt'));assert.equal($('tpCancelPrompt').getAttribute('aria-labelledby'),'tpCancelTitle');
 assert.equal($('tpCancelConfirm').getAttribute('aria-describedby'),'tpCancelHelp');
 assert.equal($('tpCancelConfirm').getAttribute('type'),'button');
 assert.ok(!$('mActs').innerHTML.includes('tpPrepareCommand'),'launch remains during cancellation decision');
 await c.tpPrepareCommand('start');await c.tpCommand('start');await c.tpPrepareCommand('retry-failed');await c.tpCommand('retry-failed');
 assert.equal(requests.length,0,'launch bypassed decision');
 const stale=$('tpCancelConfirm').onclick;
 await click('tpCancelKeep');assert.equal($('tpCancelPrompt'),undefined);assert.equal(document.activeElement,stop());
 await stale();assert.equal(requests.length,0,'dismissed callback sent command');
 await c.tpCommand('cancel');const closed=$('tpCancelConfirm').onclick;$('modal').attrs.class='';await closed();
 assert.equal(requests.length,0,'closed modal sent command');assert.equal(storage.size,0);
''',
'polling_preserves_intent_and_focus_but_revision_and_owner_invalidate': r'''

 const state=show();await c.tpCommand('cancel');const original=$('tpCancelConfirm').onclick;
 const update=pkg();update.rows[0].status='passed';serverPackage=update;
 await c.tpAutoRefresh(state);
 assert.ok($('tpCancelPrompt'),'same revision removed decision');assert.equal(document.activeElement,$('tpCancelKeep'),'polling lost safe focus');
 $('tpCancelConfirm').focus();c.tpAutoRender(state);assert.equal(document.activeElement,$('tpCancelConfirm'),'polling lost explicit confirm focus');
 c.tpHydratePackage(state,pkg('a','rev-2'));c.tpAutoRender(state);await original();assert.equal(requests.length,0,'old revision dispatched');assert.equal($('tpCancelPrompt'),undefined);
 await c.tpCommand('cancel');const oldOwner=$('tpCancelConfirm').onclick;
 const replacement=show(pkg('b'));await oldOwner();assert.equal(requests.length,0,'old owner dispatched against replacement');assert.equal(c.window.TP,replacement);
 await c.tpCommand('cancel');const oldRoot=$('tpCancelConfirm').onclick;
 $('mBody').innerHTML='<div id="tpRoot" class="tp"></div>';replacement.root=$('tpRoot');await oldRoot();assert.equal(requests.length,0,'detached root dispatched');
''',
'confirm_once_and_uncertain_recovery_reuses_original_id': r'''

 let state=show();response='uncertain';await c.tpCommand('cancel');const confirm=$('tpCancelConfirm').onclick;
 const sent=confirm();assert.equal(document.activeElement,$('tpRecoveryHeading'));await confirm();await sent;
 assert.equal(document.activeElement,$('tpRecoveryHeading'),'uncertain command lost recovery focus');
 assert.equal(requests.length,1,'duplicate confirmation dispatched twice');assert.equal(sequence,1);
 assert.equal(requests[0].url,'/api/task-packages/'+'a'.repeat(32)+'/cancel');assert.equal(requests[0].data.manifest_revision,'rev-1');
 assert.ok(state.pending);assert.equal(state.pending.action,'cancel');assert.equal($('tpCancelPrompt'),undefined);
 await c.tpCommand('cancel');assert.equal(requests.length,1,'cancel bypassed recovery button');
 c.tpOpen('demo');state=c.window.TP;assert.equal(state.pending.action,'cancel');
 response='ok';serverPackage.cancelled=true;await c.tpResume();
 assert.equal(requests.length,2);assert.deepEqual(requests[0],requests[1]);assert.equal(sequence,1);assert.equal(storage.size,0);assert.equal(state.pending,null);
 assert.ok(!stop(),'already cancelled package offers another stop');assert.ok(!$('mActs').innerHTML.includes('tpPrepareCommand'));
 assert.ok($('tpCancelStatus'));assert.match(state.root.innerHTML,/Остановка запрошена/);
''',
'definitive_rejection_requires_new_confirmation': r'''

 const state=show();response='rejected';await c.tpCommand('cancel');const first=$('tpCancelConfirm').onclick;await first();
 assert.equal(requests.length,1);assert.equal(state.pending,null);assert.equal(storage.size,0);
 assert.match(state.root.innerHTML,/Ревизия изменилась/);await first();assert.equal(requests.length,1,'old confirmation reused after rejection');
 await c.tpCommand('cancel');assert.equal(requests.length,1,'new first click dispatched after rejection');
 await click('tpCancelConfirm');assert.equal(requests.length,2);assert.notEqual(requests[0].data.command_id,requests[1].data.command_id);
''',
'cancelled_or_completed_work_invalidates_confirmation': r'''

 const state=show();await c.tpCommand('cancel');const confirm=$('tpCancelConfirm').onclick;
 state.package.cancelled=true;await confirm();assert.equal(requests.length,0);
 for(const mode of ['all','waves'])for(const status of ['running','held','cancelling','cancelled']){
  const data=pkg();data.rollout_mode=mode;data.cancelled=true;data.rows.forEach(r=>r.status=status);c.tpHydratePackage(state,data);c.tpRender();
  assert.ok(!stop(),'cancelled '+status+' shows stop');assert.ok(!$('mActs').innerHTML.includes('tpPrepareCommand'));
  assert.match(state.root.innerHTML,status==='cancelled'?/Запуск остановлен/:/Остановка запрошена/);
 }
 c.tpHydratePackage(state,pkg());await c.tpCommand('cancel');const completed=$('tpCancelConfirm').onclick;
 state.package.rows.forEach(r=>r.status='passed');await completed();assert.equal(requests.length,0,'finished work dispatched cancel');
 c.tpRender();assert.equal($('tpCancelPrompt'),undefined);
''',
'busy_or_pending_never_consumes_or_dispatches_confirmation': r'''

 const state=show();await c.tpCommand('cancel');const confirm=$('tpCancelConfirm').onclick;
 state.busy=true;await confirm();assert.equal(requests.length,0);assert.equal(sequence,0);state.busy=false;
 state.pending={action:'start',package_id:'a'.repeat(32),payload:{command_id:'existing',manifest_revision:'rev-1'}};
 await confirm();assert.equal(requests.length,0,'confirmation resumed unrelated command');assert.equal(sequence,0);
''',
}

@pytest.mark.parametrize('case', CASES, ids=CASES)
def test_cancel_decision(case):
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = HARNESS + '(async()=>{\n' + CASES[case] + "\nconsole.log('DONE');})().catch(e=>{console.error(e);process.exitCode=1});"
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
