"""Confirmed account changes survive a failed follow-up list refresh."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend/js/accounts.js"


def test_confirmed_changes_and_list_refresh_recovery():
    script = r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const nodes=new Proxy({}, {get:(o,k)=>o[k] ||= {value:'',dataset:{},hidden:true,
 disabled:false,innerHTML:'',textContent:'',focus(){},setAttribute(){},removeAttribute(){},
 classList:{contains(){return true}},querySelectorAll(){return []}}});
const ctx={window:{addEventListener(){}},document:{addEventListener(){},querySelectorAll(){return []}},
 setInterval(){},t:k=>k,esc:s=>String(s??'').replaceAll('<','&lt;'),PLATFORM_NAMES:{vk:'VK'},
 $:id=>nodes[id],setText:(el,s)=>el.textContent=s,setHTML:(el,s)=>el.innerHTML=s,
 toast(){},closeModal(){},armConfirm:()=>true,S:{devices:[]}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+
 '\nthis.A=ACC;renderAccounts=()=>{};renderAccDetail=()=>{};',ctx);
(async()=>{
 ctx.A.loaded=true;ctx.A.active='';
 ctx.A.items=[{id:'a',login:'alice',platform:'vk',serial:'phone-1'},
              {id:'b',login:'bob',platform:'vk',serial:'phone-2'}];
 ctx.A.sel=new Set(['a']);ctx.A.drafts.set('a',{note:'keep draft'});
 ctx.api=async()=>{throw Error('refresh offline')};
 ctx.post=async()=>({unbound:1});
 await ctx.accUnbindSel(nodes.btnAccUnbindSel);
 assert.equal(ctx.A.items[0].serial,'','confirmed unbind must survive a failed GET');
 assert.equal(ctx.A.items[1].serial,'phone-2','unselected binding must remain');
 assert.equal(ctx.A.drafts.get('a').note,'keep draft');
 assert.equal(nodes.accLoadError.hidden,false,'failed refresh requires persistent recovery');
 assert.ok(nodes.accLoadError.innerHTML.includes('loadAccounts()'),'retry reads state without repeating mutation');
 assert.ok(nodes.accLoadError.innerHTML.includes('refresh offline'));
 ctx.A.errors.set('a','old save error');
 ctx.post=async()=>({deleted:1});
 await ctx.accDeleteSel(nodes.btnAccDelSel);
 assert.deepEqual(ctx.A.items.map(a=>a.id),['b'],'confirmed deletion must survive a failed GET');
 assert.ok(!ctx.A.drafts.has('a'));assert.ok(!ctx.A.errors.has('a'));
 // Creating an account returns its saved record: keep it available for binding
 // even if the subsequent full collection read fails.
 nodes.accNewPlatform.value='vk';nodes.accNewLogin.value='carol';
 nodes.accNewGo.disabled=false;
 ctx.post=async()=>({id:'c',platform:'vk',login:'carol',serial:'',status:'new'});
 await ctx.accAddGo(nodes.accNewGo);
 assert.ok(ctx.A.items.some(a=>a.id==='c'),'confirmed new account disappeared after refresh failure');
 assert.equal(ctx.A.active,'c');
 // A successful explicit retry clears the warning and preserves editor drafts.
 ctx.A.drafts.set('b',{note:'unsaved'});
 ctx.api=async()=>ctx.A.items;
 await ctx.loadAccounts();
 assert.equal(nodes.accLoadError.hidden,true);
 assert.equal(ctx.A.drafts.get('b').note,'unsaved');
 // A delayed failed request must not overwrite a newer successful refresh.
 let rejectOld;
 ctx.api=()=>new Promise((resolve,reject)=>{rejectOld=reject});
 const old=ctx.loadAccounts();
 ctx.api=async()=>ctx.A.items;await ctx.loadAccounts();
 rejectOld(Error('obsolete failure'));await old;
 assert.equal(nodes.accLoadError.hidden,true,'obsolete failed read revived the warning');
})().catch(e=>{console.error(e);process.exit(1)});
"""
    subprocess.run([require_node(), "-e", script, str(JS)], check=True,
                   capture_output=True, text=True)


def test_phone_picker_with_no_visible_devices_has_recovery():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes=new Proxy({}, {get:(o,k)=>o[k] ||= {innerHTML:'',textContent:''}});
const ctx={window:{addEventListener(){}},document:{addEventListener(){}},setInterval(){},
 t:k=>k,esc:s=>String(s??''),PLATFORM_NAMES:{vk:'VK'},$:id=>nodes[id],openModal(){},
 S:{devices:[],hidden:new Set()}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+'\nthis.A=ACC;',ctx);
ctx.A.items=[{id:'a',login:'alice',platform:'vk',serial:'missing-phone'}];
ctx.accPickPhone('a');
assert.ok(!/id="accPhoneEmpty"[^>]*hidden/.test(nodes.mBody.innerHTML),'initial empty picker must explain missing phones');
assert.ok(nodes.mActs.innerHTML.includes("showView('fleet')"),'empty picker must offer a path to phones');
assert.ok(nodes.mBody.innerHTML.includes("accBind('a', '')"),'missing phone must still be unbindable beside its current assignment');
assert.ok(!nodes.mActs.innerHTML.includes('accounts.otmena'),'header close control must not have a duplicate');
ctx.S.devices=[{serial:'hidden',name:'Hidden'}];ctx.S.hidden.add('hidden');
ctx.accPickPhone('a');
assert.ok(!/id="accPhoneEmpty"[^>]*hidden/.test(nodes.mBody.innerHTML),'all-hidden devices remain an empty picker');
ctx.S.hidden.clear();ctx.accPickPhone('a');
assert.ok(/id="accPhoneEmpty"[^>]*hidden/.test(nodes.mBody.innerHTML),'available phones do not show empty state');
assert.ok(nodes.mBody.innerHTML.includes('data-phone-search='));
"""
    subprocess.run([require_node(), "-e", script, str(JS)], check=True,
                   capture_output=True, text=True)
