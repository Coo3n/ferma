"""Proxy reveal is explicit; omission, replacement, clearing and CSV stay distinct."""
from pathlib import Path
import subprocess

from _node import require_node


def test_proxy_editor_secrets_and_explicit_export():
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes=new Proxy({}, {get:(o,k)=>o[k]||=( {textContent:'',value:'',type:'password',dataset:{},hidden:false,disabled:false,isConnected:true,
 setAttribute(){},removeAttribute(){},focus(){},querySelector(){return null;}} )});
const blobs=[],toasts=[];
const c={t:k=>k,esc:s=>String(s??''),PLATFORM_NAMES:{vk:'VK'},S:{devices:[],view:''},window:{},setInterval(){},setTimeout(){},
 document:{addEventListener(){},querySelectorAll(){return [];},createElement(){return {click(){},remove(){}};},body:{appendChild(){}}},
 $:id=>nodes[id],setText:(e,s)=>e.textContent=s,toast:(s,tone)=>toasts.push([s,tone]),
 Blob:class {constructor(parts){blobs.push(parts.join(''));}},URL:{createObjectURL(){return 'blob:fixture';},revokeObjectURL(){}}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+';this.A=ACC;this.renderDetail=renderAccDetail;renderAccounts=()=>{};renderAccDetail=()=>{};',c);
(async()=>{
 const secret='http://proxy-user:PROXY_SECRET@host:80';
 const a=c.accPublicItem({id:'a',login:'alice',platform:'vk',status:'active',password:'ACCOUNT_SECRET',proxy:secret});
 assert(!JSON.stringify(a).includes('SECRET'));
 c.A.items=[a,{id:'b',login:'bob',platform:'vk',has_proxy:true}];c.A.active='a';
 c.renderDetail();assert(!nodes.accDetail.innerHTML.includes('SECRET'));assert(!nodes.accDetail.dataset.signature.includes('SECRET'));
 let payload;c.api=async(path,options)=>{payload=JSON.parse(options.body);return a;};
 c.accDraftSet('note','changed');await c.accSaveDetail();assert(!('proxy' in payload),'editing note must preserve stored proxy');
 c.accDraftSet('proxy','replacement');c.accDraftSet('proxy','');assert(!c.A.drafts.has('a'),'blank input keeps existing secret');
 c.accDraftSet('proxy','replacement');await c.accSaveDetail();assert.equal(payload.proxy,'replacement');
 c.accClearProxy();assert.equal(c.A.drafts.get('a').proxy,'');await c.accSaveDetail();assert.equal(payload.proxy,'','clear has an explicit empty PATCH');
 let requests=0;c.api=async path=>{requests++;assert.equal(path,'/api/accounts/a/proxy');return {proxy:secret};};
 const btn={isConnected:true,disabled:false,setAttribute(){}};nodes['accEdit-proxy'].type='password';nodes['accEdit-proxy'].value='';
 await c.accShowProxy(btn);assert.equal(requests,1);assert.equal(nodes['accEdit-proxy'].value,secret);assert(!c.A.drafts.has('a'),'reveal cannot become an edit');
 assert(!JSON.stringify(c.A.items).includes('SECRET'));assert(!nodes.accDetail.dataset.signature.includes('SECRET'));
 await c.accShowProxy(btn);assert.equal(nodes['accEdit-proxy'].value,'','hide discards the fetched secret');
 let release;c.api=()=>new Promise(resolve=>{release=resolve;});const pending=c.accShowProxy(btn);
 c.accDraftSet('proxy','typed');c.accDraftSet('proxy','');release({proxy:secret});await pending;
 assert.equal(nodes['accEdit-proxy'].value,'','late reveal cannot override even a reverted edit');
 const switched=c.accShowProxy(btn);c.A.active='b';release({proxy:secret});await switched;
 assert.equal(nodes['accEdit-proxy'].value,'','late reveal cannot fill another account');
 c.A.active='a';let reject;c.api=()=>new Promise((resolve,r)=>{reject=r;});const rejected=c.accShowProxy(btn);
 c.accDraftSet('proxy','new-valid-proxy');reject(Error('old reveal failed'));await rejected;
 assert(!c.A.errors.has('a'),'late reveal error cannot overwrite a newer draft');
 c.accDraftSet('proxy','');const switchedError=c.accShowProxy(btn);c.A.active='b';reject(Error('old account reveal failed'));await switchedError;
 assert(!c.A.errors.has('a'),'late reveal error cannot follow the user to another account');
 c.A.active='a';c.A.query='alice';let ids;
 c.post=async(path,p)=>{assert.equal(path,'/api/accounts/export');ids=p.ids;return {proxies:{a:secret}};};
 await c.accCsv();assert.deepEqual([...ids],['a'],'export only requests filtered account IDs');
 assert(blobs[0].includes(secret));assert(!blobs[0].includes('ACCOUNT_SECRET'));assert(!JSON.stringify(c.A.items).includes(secret));
 c.post=async()=>{throw Error('offline');};await c.accCsv();assert.equal(blobs.length,1,'failed export cannot silently download empty proxies');
 c.post=async()=>({proxies:{}});await c.accCsv();assert.equal(blobs.length,1,'partial export cannot silently drop proxy data');
 assert.equal(c.A.exporting,false);assert.equal(nodes.btnAccExport.disabled,false);
})().catch(e=>{console.error(e);process.exit(1)});
'''
    source = Path(__file__).resolve().parents[2] / 'frontend/js/accounts.js'
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
