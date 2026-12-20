"""Behaviour regressions from the isolated scenarios/gallery/APK journey audit."""
import subprocess
import re
from pathlib import Path
from html.parser import HTMLParser

from _node import require_node

ROOT = Path(__file__).resolve().parents[2]


def run_js(file, body):
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={};
const ctx={console,Set,Map,window:{},S:{scenarios:[],scenariosLoaded:true},
  $:id=>nodes[id]||null,t:(k,v)=>k+(v?' '+JSON.stringify(v):''),esc:v=>String(v??''),
  toast:()=>{},disableWithReason:(b,on)=>{if(b)b.disabled=on;},
  emptyBig:o=>JSON.stringify(o),setText:(e,t)=>{e.textContent=t;},
  setHTML:(el,html)=>{if(el._html!==html){el.innerHTML=html;el._html=html;}},
  document:{querySelectorAll:()=>[],activeElement:null},CSS:{escape:x=>x}};
vm.createContext(ctx);
const core=fs.readFileSync(require('path').join(require('path').dirname(process.argv[1]),'core.js'),'utf8');
vm.runInContext(core.match(/^function startPanel\([^]*?^}/m)[0],ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
(async()=>{
""" + body + "\n})().catch(e=>{console.error(e);process.exit(1)});"
    result = subprocess.run([require_node(), "-e", script, str(ROOT / "frontend/js" / file)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_empty_list_returns_after_last_scenario_removed():
    run_js("scenarios.js", r"""
let html='';nodes.scList={querySelectorAll:()=>[],get innerHTML(){return html;},set innerHTML(v){html=v;
  if(v.includes('id="scCards"'))nodes.scCards={innerHTML:''};else delete nodes.scCards;}};
vm.runInContext('scRenderList()',ctx);
assert(nodes.scList.innerHTML.includes('aiOpen()'),'empty state offers the description path directly');
assert(nodes.scList.innerHTML.includes("scenarioCreateChoose('record')"),'empty state offers recording directly');
ctx.S.scenarios=[{key:'one',name:'One'}];
vm.runInContext('scRenderList()',ctx);
ctx.S.scenarios=[];
vm.runInContext('scRenderList()',ctx);
assert(nodes.scList.innerHTML.includes('aiOpen()'),'last removal returns to the direct empty state');
assert(nodes.scList.innerHTML.includes("scenarioCreateChoose('record')"));
""")


def test_gallery_add_survives_refresh_failure_without_duplicate_action():
    run_js("gallery.js", r"""
const pending=new Map();
ctx.crypto=require('crypto');
ctx.sessionStorage={getItem:k=>pending.get(k)||null,setItem:(k,v)=>pending.set(k,v),removeItem:k=>pending.delete(k)};
ctx.api=async path=>{if(path.endsWith('/add'))return {key:'copy'};throw Error('offline');};
ctx.loadScenarios=async()=>{};
vm.runInContext("GALLERY.list=[{key:'story',name:'Story'}];galleryRender=()=>{};",ctx);
await vm.runInContext("galleryAdd('story')",ctx);
assert.equal(vm.runInContext('GALLERY.list[0].added',ctx),true,'successful add immediately becomes Open even if refresh fails');
assert.equal(vm.runInContext('GALLERY.list[0].added_key',ctx),'copy');
""")


def test_apk_failure_keeps_file_and_inline_retry():
    run_js("apklib.js", r"""
nodes.apkList={innerHTML:'',classList:{toggle(){}},setAttribute:()=>{}};nodes.btnApkAdd={};
ctx.api=async()=>{throw Error('connection lost');};
vm.runInContext('APK_LIB.list=[]',ctx);
ctx.file={name:'demo.apk'};
await vm.runInContext('apkUpload(file)',ctx);
assert(nodes.apkList.innerHTML.includes('connection lost'),'error remains next to upload');
assert(nodes.apkList.innerHTML.includes('apkRetryUpload()'),'retry does not require selecting file again');
assert.equal(vm.runInContext('APK_LIB.file',ctx),ctx.file);
""")


def test_gallery_cached_refresh_error_is_not_silent():
    run_js("gallery.js", r"""
let error='';ctx.toast=message=>{error=message;};ctx.api=async()=>{throw Error('offline');};
vm.runInContext('GALLERY.list=[{key:"story"}];galleryRender=()=>{}',ctx);
await vm.runInContext('galleryLoad()',ctx);
assert.equal(error,'offline','cached cards cannot silently masquerade as refreshed data');
""")


def test_recipe_load_replaces_old_steps_and_offers_retry_on_failure():
    run_js("scenarios.js", r"""
nodes.scSteps={innerHTML:'Previous scenario steps',hidden:false};ctx.S.scenario='next';
let reject;ctx.api=()=>new Promise((_,r)=>{reject=r;});
const pending=vm.runInContext('renderScenarioSteps({key:"next",editable:true})',ctx);
assert(!nodes.scSteps.innerHTML.includes('Previous scenario'),'never show old steps under a new title');
reject(Error('offline'));await pending;
assert.equal(nodes.scSteps.hidden,false,'failure remains visible');
assert(nodes.scSteps.innerHTML.includes('scRetrySteps()'),'failed steps can be retried in context');
""")


def test_successful_apk_upload_does_not_retry_post_after_refresh_failure():
    run_js("apklib.js", r"""
nodes.apkList={innerHTML:'',classList:{toggle(){}}};nodes.btnApkAdd={};let posts=0;
ctx.api=async(path,options)=>{if(options?.method==='POST'){posts++;return {name:'VK',version_name:'9'};}throw Error('offline');};
vm.runInContext('APK_LIB.list=[]',ctx);ctx.file={name:'demo.apk'};
await vm.runInContext('apkUpload(file)',ctx);
assert.equal(posts,1);assert.equal(vm.runInContext('APK_LIB.file',ctx),null);
assert(nodes.apkList.innerHTML.includes('apkShow()'),'refresh failure retries list, not committed upload');
assert(!nodes.apkList.innerHTML.includes('apkRetryUpload()'));
""")


def test_apk_keyboard_focus_moves_to_recovery_without_stealing_other_focus():
    run_js("apklib.js", r"""
let focused=false;const retry={focus:()=>{focused=true;}};
nodes.apkList={innerHTML:'',classList:{toggle(){}},querySelector:()=>retry};nodes.btnApkAdd={};
nodes['view-apps']={classList:{contains:()=>true}};
ctx.document.body={};ctx.document.activeElement={closest:()=>nodes['view-apps']};
ctx.api=async()=>{ctx.document.activeElement=ctx.document.body;throw Error('offline');};
vm.runInContext('APK_LIB.list=[]',ctx);ctx.file={name:'focus.apk'};
await vm.runInContext('apkUpload(file)',ctx);
assert(focused,'keyboard user lands on inline retry after removed upload trigger');
focused=false;const elsewhere={};ctx.document.activeElement={closest:()=>nodes['view-apps']};
ctx.api=async()=>{ctx.document.activeElement=elsewhere;throw Error('offline');};
await vm.runInContext('apkUpload(file)',ctx);
assert(!focused,'completion must not steal focus after user moves elsewhere');
""")


def test_create_chooser_can_enter_gallery_without_starting_editor():
    run_js("scenarios.js", r"""
const calls=[];ctx.closeModal=()=>calls.push('close');ctx.showView=view=>calls.push(view);
ctx.recNew=()=>calls.push('record');ctx.aiOpen=()=>calls.push('ai');
vm.runInContext("scenarioCreateChoose('gallery')",ctx);
assert.deepEqual(calls,['close','gallery']);
""")


def test_editable_scenario_has_one_steps_surface_but_code_keeps_summary():
    run_js("scenarios.js", r"""
nodes.scParams={innerHTML:''};ctx.store={get:()=>false};let detailed=0;
ctx.renderScenarioSteps=()=>{detailed++;};
ctx.S.scenario='one';ctx.S.scenarios=[{key:'one',name:'One',editable:true,steps_text:[{text:'Open app'}]}];
vm.runInContext('renderParams()',ctx);
assert.equal(detailed,1);assert(!nodes.scParams.innerHTML.includes('sc-what'),'recipe uses its detailed steps, not a second summary');
ctx.S.scenarios[0].editable=false;vm.runInContext('renderParams()',ctx);
assert(nodes.scParams.innerHTML.includes('sc-what'),'code-only scenario still exposes its readable steps');
""")


def test_task_subnav_keeps_primary_routes_and_marks_current_section():
    class Tabs(HTMLParser):
        def __init__(self):
            super().__init__()
            self.area = None
            self.links = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "nav" and attrs.get("data-area") == "start":
                self.area = "start"
            if tag == "a" and self.area:
                self.links.append(attrs)

        def handle_endtag(self, tag):
            if tag == "nav":
                self.area = None

    html = (ROOT / "frontend/index.html").read_text()
    parser = Tabs()
    parser.feed(html)
    assert [(link["data-section"], link["href"]) for link in parser.links] == [
        ("scen", "#scen"), ("gallery", "#gallery"), ("schedule", "#schedule")]
    assert "showView('apps')" in html, "APK library remains available from secondary tools"

    inline = next(script for script in re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
                  if "window.syncAreaNav" in script)
    runtime = r"""
const vm=require('vm'),assert=require('assert'),fs=require('fs');
const active=new Map(), links=['scen','gallery','schedule'].map(section=>({dataset:{section},
  setAttribute:(key,value)=>{if(key==='aria-current') active.set(section,value);else if(key==='href')assert.equal(value,'#'+section)},
  removeAttribute:key=>{if(key==='aria-current')active.delete(section)}}));
const nav={dataset:{area:'start'},classList:{toggle(){}},hidden:false};
const make=()=>({classList:{add(){},toggle(){}},prepend(){}});
const ctx={location:{hash:'#scen'},document:{
  getElementById:id=>make(),querySelectorAll:selector=>selector==='.area-nav'?[nav]:
    selector==='.area-nav a[data-section]'?links:selector==='.navbtn'?[]:[],
  querySelector:()=>make()}};
ctx.window=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync(0,'utf8'),ctx);
for(const view of ['scen','gallery','schedule']){
  ctx.syncAreaNav(view);
  assert.equal(active.size,1,'exactly one task route should be active');
  assert.equal(active.get(view),'page');
  assert.equal(nav.hidden,false);
}
"""
    result = subprocess.run([require_node(), "-e", runtime], input=inline, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
