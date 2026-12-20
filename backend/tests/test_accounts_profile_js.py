"""Contract checks for the local profile picker and custom networks."""
import json
from pathlib import Path
import subprocess

from farm.accounts import PLATFORMS
from _node import require_node


def test_profile_ui_platform_identity_and_picture():
    script = r"""
const assert = require('node:assert'), fs = require('node:fs'), vm = require('node:vm');
const strings = JSON.parse(fs.readFileSync(process.argv[1]+'/../strings/ru.json','utf8'));
const nodes = new Proxy({}, {get:(o,k)=>o[k] ||= {
    value:'', dataset:{}, classList:{contains:()=>true}, setAttribute(){},
    querySelector(){return {focus(){}}}, querySelectorAll(){return []},
}});
const ctx = {window:{addEventListener(){}}, document:{
    addEventListener(){}, getElementById:id=>nodes[id],
}, setInterval(){}, t:key=>strings[key] || key, toast(){}};
vm.createContext(ctx);
for(const module of ['core','accounts','account-shift'])
    vm.runInContext(fs.readFileSync(process.argv[1]+'/'+module+'.js','utf8'),ctx);
const A = ctx.window.ACC;
assert.deepEqual(Object.keys(ctx.window.PLATFORM_NAMES).sort(),JSON.parse(process.argv[2]).sort());
const options = Object.entries(ctx.window.PLATFORM_NAMES).map(([value,label])=>({value,label}));
const first = query=>ctx.accNetMatches(options,query)[0].value;
assert.equal(first('телега'),'tg');
assert.equal(first('ВКОНТАКТЕ'),'vk');
assert.equal(first('тик Ток'),'tiktok');
assert.equal(first('вб'),'wb');
assert.equal(first('x'),'x');
assert.equal(first('Ютуб'),'youtube');
assert.equal(ctx.accNetMatches(options,'Unlisted app').length,0);
assert.equal(ctx.accNetMatches([...options,{value:'other',label:'Другая платформа'}],'Unlisted app')[0].value,'other');
assert.equal(ctx.accNetMatches([{value:'tg:login',label:'Telegram'}],'ТГ')[0].value,'tg:login');
assert.equal(ctx.accNetMatches([{value:'wb',label:'Wildberries',disabled:true}],'вб').length,0);
assert.equal(ctx.accNetMatches([{value:'other:qq',label:'QQ'}],'ВБ').length,0);
const saved='/api/accounts/0123456789/avatar?v=1234567890abcdef';
A.items=['Example','Other <test>'].map((platform_name,i)=>({
    id:'x'+i, login:'same', status:'active', serial:'d', platform:'other', platform_name, avatar:saved,
}));
A.items.push({id:'wb', login:'operator', status:'new', platform:'wb'});
ctx.accFilterPlatforms();
assert(nodes.accPlatform.innerHTML.includes('Other &lt;test&gt;'));
assert(!nodes.accPlatform.innerHTML.includes('<test>'));
assert.equal((nodes.accPlatform.innerHTML.match(/<option/g)||[]).length,4);
assert(ctx.accRowHtml(A.items[0],0).includes(saved));
assert(!ctx.accRowHtml(A.items[2],2).includes('acc-social--vk'));
assert(!ctx.accPhoto({platform:'tg',avatar:'https://example.org/avatar'}).includes('https:'));
assert.equal(ctx.shiftSnapshot(A.items,[{serial:'d',online:true}],new Set()).rows
    .filter(row=>row.serial && row.notes.length).length,0);
A.platform='other:example';
assert.equal(ctx.accBaseRows().length,1);
assert.deepEqual(ctx.accFilterPlatform(),{platform:'other',platform_name:'Example'});
assert.equal(ctx.accImportPlan('same:pass','other','EXAMPLE')[0].kind,'dup');
assert.equal(ctx.accImportPlan('same:pass','other','different')[0].kind,'ok');
nodes.accNewPlatform.value='other';nodes.accNewLogin.value='sample';
nodes.accNewPlatformName.value='  My app  ';nodes.accNewAvatar.value='data:image/jpeg;base64,QQ==';
ctx.accRememberNew();
assert.equal(ctx.accNewPayload(A.newDraft).platform_name,'My app');
assert.equal(ctx.accNewPayload(A.newDraft).avatar,nodes.accNewAvatar.value);
nodes.accNewPlatform.value='wb';
assert(!('platform_name' in ctx.accNewPayload()));
A.active='x0';
ctx.accSetPhoto('accEdit','');
assert.deepEqual(A.drafts.get('x0'),{avatar:''});
assert.equal(A.items[0].avatar,saved);
assert(!A.drafts.has('x1'));
(async()=>{
    await assert.rejects(ctx.accPhotoData({type:'image/svg+xml',size:10}));
    let release, closed=false;
    const input=nodes.accEditFile;
    input.files=[{type:'image/png',size:1024}];
    ctx.createImageBitmap=()=>new Promise(resolve=>release=resolve);
    ctx.document.createElement=()=>({
        getContext(){return {drawImage(_,x,y,w,h){assert.deepEqual([x,y,w,h],[20,0,40,40]);}}},
        toDataURL(){return nodes.accNewAvatar.value;}
    });
    const read=ctx.accReadPhoto(input,'accEdit');
    assert(nodes.accSave.disabled);
    A.active='x1';nodes.accEditFile={};
    release({width:80,height:40,close(){closed=true}});
    await read;
    assert(closed);
    assert(!A.drafts.has('x1'));
    assert.deepEqual(A.drafts.get('x0'),{avatar:''});
})().catch(err=>{console.error(err);process.exitCode=1;});
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js"
    subprocess.run([require_node(), "-e", script, str(js), json.dumps(PLATFORMS)], check=True, timeout=10)
