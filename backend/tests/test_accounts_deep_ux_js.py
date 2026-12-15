"""Account recovery: rejected import lines and modal drafts must remain editable."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js/accounts.js'


def test_account_import_recovery_and_new_draft():
    script = r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const nodes=new Proxy({}, {get:(o,k)=>o[k] ||= {value:'',dataset:{},hidden:false,
 disabled:false,innerHTML:'',textContent:'',focus(){this.focused=true},
 setAttribute(){},removeAttribute(){},classList:{contains(){return true}},
 querySelectorAll(){return []}}});
let closed=0, loads=0;
const ctx={window:{addEventListener(){}},document:{addEventListener(){}},setInterval(){},
 t:k=>k,esc:s=>String(s??''),PLATFORM_NAMES:{vk:'VK',tg:'Telegram'},
 $:id=>nodes[id],setText:(el,s)=>el.textContent=s,setHTML:(el,s)=>el.innerHTML=s,
 disableWithReason:(el,disabled)=>el.disabled=disabled,toast(){},openModal(){},
 closeModal(){closed++},S:{devices:[]}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+
 '\nthis.A=ACC; this.renderOriginal=renderAccDetail; loadAccounts=async()=>{ };renderAccounts=()=>{};',ctx);
(async()=>{
 nodes.accImpText.value='good:password\nbroken\n# ignored';nodes.accImpPlatform.value='vk';
 ctx.accImportPreview();
 nodes.accImpText.setSelectionRange=function(start,end){this.selected=this.value.slice(start,end)};
 ctx.accImportLocate(2);
 assert.equal(nodes.accImpText.selected,'broken','preview uses original line numbers even when errors are sorted first');
 assert.equal(nodes.accImpText.focused,true);
 assert(!nodes.accImpPreview.innerHTML.includes('password'),'preview must not repeat a password');
 assert.equal(ctx.A.importDraft.text,nodes.accImpText.value);
 ctx.post=async()=>({count:1,duplicates:0,bad_lines:[2]});
 await ctx.accImportGo(nodes.accImpGo);
 assert.equal(closed,0,'partial import must remain open');
 assert.equal(nodes.accImpText.value,'broken','only rejected original lines remain');
 assert.equal(ctx.A.importDraft.text,'broken');
 assert.equal(nodes.accImpText.disabled,false);
 assert.equal(nodes.accImpGo.disabled,true,'invalid lines must not be resubmitted');
 assert.equal(nodes.accImpResult.hidden,false,'result must persist beyond a toast');
 nodes.accImpText.value='fixed:password';ctx.accImportPreview();
 ctx.post=async()=>{throw Error('offline')};await ctx.accImportGo(nodes.accImpGo);
 assert.equal(nodes.accImpText.value,'fixed:password');
 assert.equal(nodes.accImpResult.textContent,'offline');
 assert.equal(nodes.accImpGo.disabled,false,'failure allows retry');
 ctx.post=async()=>({count:1,bad_lines:[]});await ctx.accImportGo(nodes.accImpGo);
 assert.equal(closed,1);assert.equal(ctx.A.importDraft.text,'');
 nodes.accNewPlatform.value='tg';nodes.accNewLogin.value='alice';nodes.accNewPassword.value='secret';
 ctx.accRememberNew(); nodes.accNewLogin.value='';ctx.accAdd();
 assert.equal(nodes.accNewLogin.value,'alice','reopening restores unsaved new account');
 assert.equal(nodes.accNewPassword.value,'secret');assert.equal(nodes.accNewPlatform.value,'tg');
 assert.ok(nodes.mBody.innerHTML.includes('onsubmit='),'Enter submits the add form');
 ctx.post=async()=>{throw Error('duplicate')}; await ctx.accAddGo(nodes.accNewGo);
 assert.equal(nodes.accNewError.textContent,'duplicate');assert.equal(ctx.A.newDraft.accNewLogin,'alice');
 assert.equal(nodes.accNewGo.disabled,false);
 ctx.A.items=[{id:'a',login:'alice',platform:'vk'}];ctx.A.active='a';ctx.A.drafts.set('a',{note:'draft'});
 ctx.accEditorFeedback();assert.equal(nodes.accSaveState.textContent,'accounts.unsaved');
 let armed=false;ctx.armConfirm=()=>armed;
 ctx.accResetDetail({});assert.ok(ctx.A.drafts.has('a'),'first discard click retains data');
 vm.runInContext('renderAccDetail=()=>{};accRefreshDraftMarks=()=>{}',ctx);
 armed=true;ctx.accResetDetail({});assert.ok(!ctx.A.drafts.has('a'));
 const phones=Array.from({length:120},(_,i)=>({dataset:{phoneSearch:'телефон '+(i+1)+' утро'},hidden:false}));
 ctx.document.querySelectorAll=()=>phones;
 ctx.accFilterPhones('ТЕЛЕФОН 120');assert.equal(phones.filter(p=>!p.hidden).length,1);
 assert.equal(nodes.accPhoneEmpty.hidden,true);
 ctx.accFilterPhones('missing');assert.equal(nodes.accPhoneEmpty.hidden,false);
 ctx.accFilterPhones('');assert.equal(phones.filter(p=>!p.hidden).length,120);
 // A closed/reopened form owns a newer draft, even if it is closed again
 // before the first POST completes. The old response must not erase it.
 nodes.accNewLogin.value='old';let releaseAdd;
 ctx.post=()=>new Promise(resolve=>releaseAdd=resolve);
 const closesBefore=closed;const adding=ctx.accAddGo(nodes.accNewGo);
 nodes.accNewForm={querySelectorAll(){return []}};
 nodes.accNewLogin.value='new draft';ctx.accRememberNew();
 releaseAdd({id:'created-old'});await adding;
 assert.equal(closed,closesBefore,'old add closed a new modal');
 assert.equal(ctx.A.newDraft.accNewLogin,'new draft');
 assert.notEqual(ctx.A.active,'created-old','old add must not change newer account context');
 nodes.accImpText.value='old:password\nbroken';ctx.accImportPreview();let releaseImport;
 ctx.post=()=>new Promise(resolve=>releaseImport=resolve);
 const importing=ctx.accImportGo(nodes.accImpGo);
 nodes.accImpText={...nodes.accImpText,value:'new:password',disabled:false};
 ctx.accImportPreview();releaseImport({count:1,bad_lines:[2]});await importing;
 assert.equal(ctx.A.importDraft.text,'new:password','old partial import clobbered newer draft');
 assert.equal(nodes.accImpText.value,'new:password');
 assert.equal(closed,closesBefore,'old import closed a new modal');
 // Durable bulk feedback preserves the selection and permits the same action
 // to retry. A successful retry replaces the error, including after deletion.
 vm.runInContext('renderAccounts=()=>renderAccSelBar()',ctx);
 ctx.A.items=[{id:'a',login:'alice',platform:'vk',serial:'phone-1'},
              {id:'b',login:'bob',platform:'vk',serial:'phone-2'}];
 ctx.A.sel=new Set(['a','b']);ctx.A.active='';
 ctx.post=async()=>{throw Error('offline')};
 await ctx.accUnbindSel(nodes.btnAccUnbindSel);
 assert.deepEqual([...ctx.A.sel],['a','b']);
 assert.ok(nodes.accSelBar.innerHTML.includes('offline'));
 assert.ok(nodes.accSelBar.innerHTML.includes('role="alert"'));
 assert.equal(nodes.btnAccUnbindSel.disabled,false);
 ctx.post=async()=>({unbound:2});await ctx.accUnbindSel(nodes.btnAccUnbindSel);
 assert.ok(!ctx.A.bulkResult.error);assert.ok(!nodes.accSelBar.innerHTML.includes('offline'));
 ctx.post=async()=>{throw Error('delete failed')};
 await ctx.accDeleteSel(nodes.btnAccDelSel);
 assert.deepEqual([...ctx.A.sel],['a','b']);assert.ok(ctx.A.bulkResult.message.includes('delete failed'));
 ctx.post=async()=>({deleted:2});await ctx.accDeleteSel(nodes.btnAccDelSel);
 assert.equal(ctx.A.sel.size,0);assert.equal(nodes.accSelBar.hidden,false);
 assert.ok(nodes.accSelBar.innerHTML.includes('role="status"'),'successful deletion keeps a visible result');
 ctx.A.platform='vk';ctx.S.hidden=new Set();ctx.S.devices=[{serial:'phone-1',online:true}];
 ctx.post=async()=>{throw Error('autobind failed')};await ctx.accAutobind();
 assert.equal(nodes.accSelBar.hidden,false,'autobind errors are visible with no selected accounts');
 assert.ok(ctx.A.bulkResult.message.includes('autobind failed'));
 assert.equal(nodes.btnAccAutobind.disabled,false);
 ctx.post=async()=>({count:1});await ctx.accAutobind();assert.ok(!ctx.A.bulkResult.error);
 // Save's disabled/replaced action must remain a keyboard recovery location,
 // but a late response must not steal focus from a search or another view.
 vm.runInContext('renderAccounts=()=>{};renderAccDetail=()=>{}',ctx);
 ctx.A.items=[{id:'a',login:'alice',platform:'vk',serial:''}];
 ctx.S.view='accounts';ctx.A.active='a';ctx.A.drafts.set('a',{login:'edited'});
 assert.equal(ctx.accDraftLabel('a'),'accounts.unsaved_short');
 const body={tagName:'BODY'}, search={id:'accSearch'};
 nodes.accSave.focus=()=>{ctx.document.activeElement=nodes.accSave};
 nodes['accEdit-login'].focus=()=>{ctx.document.activeElement=nodes['accEdit-login']};
 ctx.document.activeElement=nodes.accSave;
 ctx.api=async()=>{ctx.document.activeElement=body;throw Error('save failed')};
 await ctx.accSaveDetail();assert.equal(ctx.document.activeElement,nodes.accSave);
 assert.equal(ctx.A.drafts.get('a').login,'edited');
 ctx.document.activeElement=nodes.accSave;
 ctx.api=async()=>{ctx.document.activeElement=body;return {...ctx.A.items[0],login:'edited'}};
 await ctx.accSaveDetail();assert.equal(ctx.document.activeElement,nodes['accEdit-login']);
 ctx.A.drafts.set('a',{note:'next'});ctx.document.activeElement=nodes.accSave;
 let releaseSave;ctx.api=()=>new Promise(resolve=>releaseSave=resolve);
 const saving=ctx.accSaveDetail();ctx.document.activeElement=search;
 releaseSave({...ctx.A.items[0],note:'next'});await saving;
 assert.equal(ctx.document.activeElement,search,'save stole intentional focus from search');
 // Pending/committed payload ownership spans replacement buttons, while an
 // actually different new draft remains editable and can be submitted.
 nodes.accNewLogin.value='dedupe-old';nodes.accNewPassword.value=' secret ';
 ctx.accRememberNew();const requests=[];
 ctx.post=(url,payload)=>new Promise((resolve,reject)=>requests.push({url,payload,resolve,reject}));
 const addOnce=ctx.accAddGo(nodes.accNewGo);
 nodes.accNewForm={querySelectorAll(){return []}};
 nodes.accNewGo={disabled:false};ctx.accNewFeedback();
 assert.equal(nodes.accNewGo.disabled,true,'reopened pending draft must show busy');
 await ctx.accAddGo(nodes.accNewGo);assert.equal(requests.length,1);
 requests[0].resolve({id:'dedupe-created'});await addOnce;
 assert.equal(nodes.accNewGo.disabled,true,'reopened committed draft must not offer another POST');
 assert.equal(ctx.A.newDraft,null);
 nodes.accNewGo.disabled=false;await ctx.accAddGo(nodes.accNewGo);
 assert.equal(requests.length,1,'handler must guard committed payload even without disabled DOM');
 nodes.accNewLogin.value='different-draft';ctx.accRememberNew();
 assert.equal(nodes.accNewGo.disabled,false);
 const different=ctx.accAddGo(nodes.accNewGo);assert.equal(requests.length,2);
 requests[1].reject(Error('try again'));await different;
 assert.equal(nodes.accNewGo.disabled,false,'failed submission permits retry');
 const retry=ctx.accAddGo(nodes.accNewGo);assert.equal(requests.length,3);
 requests[2].resolve({id:'different-created'});await retry;
 nodes.accImpText.value='dedupe-import:secret\nbroken';nodes.accImpPlatform.value='vk';
 ctx.accImportPreview();const importOnce=ctx.accImportGo(nodes.accImpGo);
 nodes.accImpText={...nodes.accImpText,disabled:false};
 nodes.accImpGo={dataset:{},disabled:false};ctx.accImportPreview();
 assert.equal(nodes.accImpGo.disabled,true);
 await ctx.accImportGo(nodes.accImpGo);assert.equal(requests.length,4);
 requests[3].resolve({count:1,bad_lines:[2]});await importOnce;
 assert.equal(nodes.accImpText.value,'broken','partial response updates unchanged reopened import');
 nodes.accImpText.value='dedupe-import:secret\nbroken';ctx.accImportPreview();
 await ctx.accImportGo(nodes.accImpGo);assert.equal(requests.length,4,'committed import payload sent again');
 nodes.accImpText.value='different-import:secret';ctx.accImportPreview();
 assert.equal(nodes.accImpGo.disabled,false);
 // Optional fields remain available and keep disclosure state per account.
 ctx.document.activeElement=null;ctx.A.active='a';ctx.A.drafts.clear();
 ctx.S.devices=[];nodes.accDetail.dataset={};
 ctx.renderOriginal(true);
 assert.ok(nodes.accDetail.innerHTML.includes('<details class="acc-extra" '));
 assert.ok(!nodes.accDetail.innerHTML.includes('class="acc-extra" open'));
 ctx.accExtraToggle('a',true);ctx.renderOriginal(true);
 assert.ok(nodes.accDetail.innerHTML.includes('class="acc-extra" open'));
 ctx.accExtraToggle('a',false);ctx.A.drafts.set('a',{note:'keep visible'});ctx.renderOriginal(true);
 assert.ok(nodes.accDetail.innerHTML.includes('class="acc-extra" open'),'dirty optional fields must remain discoverable');
 assert.ok(nodes.accDetail.innerHTML.includes('keep visible'));
})().catch(e=>{console.error(e);process.exit(1)});
"""
    subprocess.run([require_node(), '-e', script, str(JS)], check=True,
                   capture_output=True, text=True)
