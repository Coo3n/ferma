"""Lost gallery responses keep the command identity across UI reloads."""
import subprocess
from pathlib import Path
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js/gallery.js'


def test_gallery_retry_after_reload_preserves_command_and_resolves_original_copy():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert'),crypto=require('crypto');
const src=fs.readFileSync(process.argv[1],'utf8'), storage=new Map(), commands=new Map();
let copies=0, lose=true;
const api=async (url,options)=>{
  if(!options)return [{key:'example',added:copies>0,added_key:'example'}];
  const body=JSON.parse(options.body || '{}');
  assert.ok(body.command_id, 'add must carry an identity');
  let result=commands.get(body.command_id);
  if(!result){ copies++; result={key:copies===1?'example':`example_${copies}`}; commands.set(body.command_id,result); }
  if(lose){lose=false;throw Error('response lost after commit');}
  return result;
};
function context(){
  const ctx={api,crypto,sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
    $:()=>null,toast:()=>{},t:k=>k,loadScenarios:async()=>{}};
  vm.createContext(ctx);
  vm.runInContext(src+`;galleryRender=()=>{};galleryPreviewUpdate=()=>{};
    GALLERY.list=[{key:'example',added:false}];this.add=galleryAdd;this.state=GALLERY;`,ctx);
  return ctx;
}
(async()=>{
  let ui=context();await ui.add('example');
  assert.equal(copies,1);
  assert.equal(ui.state.list[0].added,false,'ambiguous response cannot claim confirmed success');
  ui=context();await ui.add('example');
  assert.equal(copies,1,'reload plus retry must not create another copy');
  assert.equal(ui.state.mine.example,'example');
  assert.equal(ui.state.list[0].added,true);
  await ui.add('example');
  assert.equal(copies,2,'a fresh intentional add after confirmation has a new command');
})().catch(e=>{console.error(e);process.exit(1)});
"""
    out = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_missing_original_copy_and_storage_failure_do_not_claim_success():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert'),crypto=require('crypto');
const src=fs.readFileSync(process.argv[1],'utf8'), storage=new Map(), toasts=[];
let requests=0,broken=false;
const ctx={crypto,$:()=>null,t:k=>k,toast:(text,kind)=>toasts.push({text,kind}),loadScenarios:async()=>{},
  sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>{if(broken)throw Error('disabled');storage.set(k,v)},removeItem:k=>storage.delete(k)},
  api:async(url,options)=>{if(!options)return [{key:'example',added:false}];requests++;return {key:'example',missing:true};}};
vm.createContext(ctx);
vm.runInContext(src+`;galleryRender=()=>{};galleryPreviewUpdate=()=>{};
GALLERY.list=[{key:'example',added:false}];this.add=galleryAdd;this.state=GALLERY;`,ctx);
(async()=>{
  await ctx.add('example');
  assert.equal(requests,1);
  assert.ok(!toasts.some(t=>t.kind==='ok'),'deleted original is not successful new addition');
  assert.ok(!ctx.state.list[0].added);
  assert.ok(!ctx.state.mine.example);
  broken=true;await ctx.add('example');
  assert.equal(requests,1,'no request when command cannot survive reload');
})().catch(e=>{console.error(e);process.exit(1)});
"""
    out = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_catalog_open_resolves_pending_add_before_opening_an_older_copy():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const storage=new Map([['farm.gallery.add.v1.example','pending-command']]);
let recovered=false, opened=false;
const ctx={sessionStorage:{getItem:k=>storage.get(k)||null},S:{scenarios:[{key:'example'}]},
  esc:String,t:k=>k,showView:()=>{opened=true},pickScenario:()=>{},document:{querySelector:()=>null}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`;
  GALLERY.list=[{key:'example',added:true,added_key:'example'}];
  galleryAdd=async()=>{recovered=true};this.open=galleryOpenMine;
`,ctx);
// Expose the result through the VM global rather than a replacement renderer.
ctx.recovered=false;
(async()=>{
  await ctx.open('example');
  assert.equal(ctx.recovered,true,'pending command owns the result, not catalogue oldest copy');
  assert.equal(opened,false,'must not open an unrelated older copy');
})().catch(e=>{console.error(e);process.exit(1)});
"""
    out = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_gallery_json_body_reaches_fetch_with_json_content_type():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert'),crypto=require('crypto');
const storage=new Map(),requests=[];
const ctx={crypto,$:()=>null,t:k=>k,toast:()=>{},loadScenarios:async()=>{},
  sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
  fetch:async(path,options)=>{
    const request=new Request('http://farm'+path,options);
    if(request.method!=='POST')return Response.json([{key:'example',added:true,added_key:'example'}]);
    requests.push(request);
    if(request.headers.get('Content-Type')!=='application/json')
      return Response.json({detail:[{loc:['body'],msg:'JSON body expected'}]},{status:422});
    const body=await request.json();
    assert.ok(body.command_id);
    return Response.json({key:'example'});
  }};
vm.createContext(ctx);
const core=fs.readFileSync(require('path').join(require('path').dirname(process.argv[1]),'core.js'),'utf8');
vm.runInContext(core.match(/^async function api\([^]*?^}/m)[0],ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`;
  galleryRender=()=>{};galleryPreviewUpdate=()=>{};
  GALLERY.list=[{key:'example',added:false}];this.add=galleryAdd;this.state=GALLERY;`,ctx);
(async()=>{
  await ctx.add('example');
  assert.equal(requests.length,1);
  assert.equal(requests[0].headers.get('Content-Type'),'application/json','real api forwards explicit JSON content type');
  assert.equal(ctx.state.mine.example,'example','server can parse command body');
})().catch(e=>{console.error(e);process.exit(1)});
"""
    out = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
