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


def test_phone_picker_prioritizes_ready_devices_searches_all_and_rechecks_conflicts():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes=new Proxy({}, {get:(o,k)=>o[k] ||= {innerHTML:'',textContent:''}});
const phones=Array.from({length:120},(_,i)=>({serial:'adb-'+i,online:true,name:'Тест',model:'Pixel'}));
phones[0].busy_job='x';phones[1].lab_only=true;phones[2].online=false;phones[3].enabled=false;
phones[4].lab_state_error=true;phones[119].tags=['утро'];phones[119].group='центр';
const profile={id:'a',login:'alice',platform:'vk',serial:''};
let buttons=[],focus=-1,armed=false;
const writes=[];
const ctx={window:{addEventListener(){}},document:{addEventListener(){},querySelectorAll(){return buttons}},
 setInterval(){},setTimeout(){},t:(k,p)=>p?.n ?? k,esc:s=>String(s??''),PLATFORM_NAMES:{vk:'VK'},
 $:id=>nodes[id],openModal(){},closeModal(){},armConfirm:()=>armed,
 S:{devices:phones,hidden:new Set(['adb-5'])}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+'\nthis.A=ACC;',ctx);
ctx.accBind=(id,s)=>writes.push([id,s]);
ctx.A.items=[profile,{id:'b',platform:'vk',serial:'adb-6'},{id:'c',platform:'wb',serial:'adb-7'}];
ctx.accPickPhone('a');
const html=nodes.mBody.innerHTML;
assert.ok(html.includes('id="accPhoneMore" data-limit="5"'));
nodes.accPhoneMore.dataset={limit:5};
buttons=[...html.matchAll(/<button[^>]*data-phone-search="([^"]*)" data-serial="([^"]+)"[^>]*>/g)]
 .map(([tag,phoneSearch,serial],i)=>({dataset:{phoneSearch,serial},hidden:tag.includes('hidden'),focus(){focus=i}}));
assert.equal(buttons.length,119);
assert.equal(buttons.filter(b=>!b.hidden).length,5);
assert.equal(buttons[0].dataset.serial,'adb-7');
assert.ok(html.includes('· adb-7</span>'),'same model needs visible serial');
assert.equal(ctx.accPhoneInfo({serial:'adb-1'},phones[1]).label,'zone.isolated');
assert.equal(ctx.accPhoneInfo({serial:'adb-3'},phones[3]).label,'accounts.phone_blocked');
ctx.accFilterPhones('цЕНтр утро pixEL');
assert.deepEqual(buttons.filter(b=>!b.hidden).map(b=>b.dataset.serial),['adb-119']);
assert.equal(nodes.accPhoneMore.hidden,true);
ctx.accFilterPhones('missing');assert.equal(nodes.accPhoneEmpty.hidden,false);
ctx.accFilterPhones('');assert.equal(nodes.accPhoneMore.hidden,false);
ctx.accFilterPhones('',true);assert.equal(buttons.filter(b=>!b.hidden).length,119);
assert.equal(focus,5);assert.equal(nodes.accPhoneMore.hidden,true);
ctx.A.items.push({id:'d',platform:'vk',serial:'adb-7'});
const btn={querySelector(){return nodes.hint}};
ctx.accPickGo(btn,'a','adb-7');
assert.deepEqual(writes,[],'newly taken device requires explicit confirmation');
armed=true;ctx.accPickGo(btn,'a','adb-7');assert.deepEqual(writes,[['a','adb-7']]);
profile.serial='adb-1';
assert.equal(ctx.accPhoneChoices(profile)[0].d.serial,'adb-1');
ctx.accPickGo(btn,'a','adb-1');assert.equal(writes.length,1,'no redundant assignment');
"""
    result = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
