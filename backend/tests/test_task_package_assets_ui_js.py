"""Asset selection invalidates consent; upload never launches a package."""
from pathlib import Path
import subprocess
from _node import require_node


def test_package_assets_selection_upload_and_delivery_truth():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={tpRoot:{},mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>true}}};
const calls=[],uploads=[],posts=[],storage=new Map();let catalog=[];
const asset={id:'a'.repeat(32),name:'clip.mp4',size:4,sha256:'b'.repeat(64)};
const c={console,window:{},sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},crypto:{randomUUID:()=> 'command'},
 S:{scenarios:[{key:'demo',name:'Demo',params:{path:{type:'string'},password:{type:'string'},hidden:{type:'string',secret:true},choice:{type:'string',options:['a']},number:{default:5}}}],devices:[]},
 $:id=>nodes[id],esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),modalSheet(){},openModal(){},
 api:async(url,opts)=>{calls.push({url,opts});if(opts?.method==='POST')return new Promise((resolve,reject)=>uploads.push({resolve,reject}));return catalog;},
 post:async(url,data)=>{posts.push({url,data});return {preview_id:'p',preview_revision:'r',valid:true,headers:['serial','file'],rows:[{row_id:'1',serial:'A',params_preview:{},files:[{...asset,parameter:'path',remote_path:'/sdcard/Download/FarmTasks/x/clip.mp4'}]}]};}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
(async()=>{
c.tpOpen('demo');await new Promise(setImmediate);let state=c.window.TP;
state.preview={valid:true,headers:['file'],rows:[]};state.trial='1';state.readiness={key:'old'};c.tpRender();
assert.ok(nodes.tpRoot.innerHTML.includes('value="file:path"'),'no file parameter mapping');
for(const name of ['password','hidden','choice','number'])assert.ok(!nodes.tpRoot.innerHTML.includes('value="file:'+name+'"'),'unsafe file target');
const upload=c.tpUploadAssets([{name:'clip.mp4',size:4}]);await c.tpUploadAssets([{name:'second.mp4',size:4}]);
assert.equal(calls.filter(x=>x.opts?.method==='POST').length,1,'double upload');
assert.equal(state.preview,null,'upload retained preview');assert.equal(state.readiness,null);
assert.equal(calls.at(-1).url,'/api/task-assets?name=clip.mp4');assert.equal(calls.at(-1).opts.body.name,'clip.mp4');
uploads.shift().resolve(asset);await upload;
assert.equal(state.assets[0].id,asset.id);assert.equal(posts.length,0,'upload starts package');
await c.tpUploadAssets([{name:'clip.mp4',size:4}]);assert.equal(calls.filter(x=>x.opts?.method==='POST').length,1,'duplicate uploaded');
assert.ok(state.assetError);state.csv='serial,file\nA,clip.mp4';state.mapping={serial:'serial',file:'file:path'};await c.tpPreview();
assert.equal(JSON.stringify(posts.find(p=>p.url==='/api/task-packages/preview').data.assets),JSON.stringify({'clip.mp4':asset.id}));
assert.ok(nodes.tpRoot.innerHTML.includes('clip.mp4'));assert.ok(nodes.tpRoot.innerHTML.includes('Не передан'));
c.tpRemoveAsset(asset.id);assert.equal(state.preview,null);assert.equal(state.assets.length,0);
state.package={scenario:'demo',rows:[{line:2,serial:'A',status:'passed',files:[{...asset,parameter:'path'}],attempts:[{file_delivery:[{...asset,parameter:'path',status:'failed',error:'checksum unavailable'}]}]}]};c.tpRender();
assert.ok(nodes.tpRoot.innerHTML.includes('checksum unavailable'));assert.ok(!nodes.tpRoot.innerHTML.includes('Доставка проверена'),'completion invented delivery');
state.package.rows[0].attempts[0].file_delivery[0].status='verified';c.tpRender();assert.ok(nodes.tpRoot.innerHTML.includes('Доставка проверена'));
state.package=null;catalog=[asset,{...asset,id:'c'.repeat(32),sha256:'d'.repeat(64)}];c.tpOpen('demo');await new Promise(setImmediate);state=c.window.TP;
c.tpSelectAsset(asset.id);c.tpSelectAsset('c'.repeat(32));assert.equal(state.assets.length,1,'same filename selected twice');
assert.equal(state.assets[0].id,asset.id,'ambiguous filename silently replaced');assert.ok(state.assetLibraryOpen);
c.tpRemoveAsset(asset.id);const count=calls.length;
await c.tpUploadAssets([{name:'large.mp4',size:134217729}]);assert.equal(calls.length,count,'oversize sent');
const failed=c.tpUploadAssets([{name:'first.mp4',size:4},{name:'bad.mp4',size:4}]);
uploads.shift().resolve({...asset,name:'first.mp4'});await new Promise(setImmediate);
uploads.shift().reject(Error('connection lost'));await failed;
assert.equal(state.assets.length,1);assert.equal(state.assets[0].name,'first.mp4');assert.equal(state.busy,false);assert.ok(state.assetError.includes('connection lost'));
assert.equal(posts.filter(x=>x.url==='/api/task-packages').length,0);
catalog=[];c.tpOpen('demo');await new Promise(setImmediate);state=c.window.TP;
const late=c.tpUploadAssets([{name:'late.mp4',size:4}]);c.tpOpen('demo');uploads.shift().resolve({...asset,name:'late.mp4'});await late;
assert.equal(c.window.TP.assets.length,0,'late upload adopted');
c.api=async()=>{throw Object.assign(Error('not found'),{status:404});};c.tpOpen('demo');await new Promise(setImmediate);
assert.equal(c.window.TP.assetsSupported,false);assert.equal(c.window.TP.error,'');assert.ok(!nodes.tpRoot.innerHTML.includes('tpUploadAssets'));
c.api=async()=>{throw Object.assign(Error('temporary failure'),{status:503});};c.tpOpen('demo');await new Promise(setImmediate);
assert.equal(c.window.TP.error,'');assert.ok(nodes.tpRoot.innerHTML.includes('temporary failure'));assert.ok(nodes.tpRoot.innerHTML.includes('tpLoadAssets()'));
console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
