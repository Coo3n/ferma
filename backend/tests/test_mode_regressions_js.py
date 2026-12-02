"""Independent mode-transition audit. Known failures intentionally remain red.

Only production JS in Node VMs / static markup; no Android, HTTP or farm store.
Browser click/hit-test reproduction: browser/review_mode_transitions.js.
"""
import json
import re
import subprocess
from pathlib import Path

from _node import require_node

ROOT = Path(__file__).resolve().parents[2]


def run_js(files, body, setup_code=""):
    setup = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const timers=new Map(),nodes=new Map(),storage=new Map();let timerId=0;
const node=id=>{if(!nodes.has(id))nodes.set(id,{innerHTML:'',hidden:false,
  classList:{add(){},remove(){},contains(){return false}},addEventListener(){},
  querySelector(){return null},querySelectorAll(){return []}});return nodes.get(id)};
const ctx={console,assert,nodes,node,timers,storage,Date,Set,Map,
  setTimeout:(fn)=>{const id=++timerId;timers.set(id,fn);return id},
  clearTimeout:id=>timers.delete(id),
  document:{hidden:false,addEventListener(){},querySelector(){return null},querySelectorAll(){return []}},
  localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
  $:node,t:k=>k,esc:String,toast(){},closeModal(){},openModal(){},setText(){},disableWithReason(el,off){if(el)el.disabled=off},
  S:{active:'phone-a',view:'device',devices:[]}};
ctx.window=ctx;vm.createContext(ctx);
"""
    script = setup + "\nvm.runInContext(" + json.dumps(setup_code) + ",ctx);\n" + "\n".join(
        f"vm.runInContext(fs.readFileSync({json.dumps(str(ROOT / 'frontend/js' / name))},'utf8'),ctx);"
        for name in files
    )
    script += "\nvm.runInContext(" + json.dumps(
        "(async()=>{" + body + "})().catch(e=>{console.error(e);process.exitCode=1})"
    ) + ",Object.assign(ctx,{process}));"
    result = subprocess.run([require_node(), "-e", script], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def test_ai_reopen_resumes_active_run_polling():
    run_js(["ai-wizard.js"], r"""
aiRender=()=>{};
W.wired=true;W.open=true;W.stage=2;W.dirty=false;
W.steps=[{kind:'sleep',args:{seconds:1}}];W.run={run_id:'fixture-run',status:'running'};
aiPollStart();assert.ok(W.poll);aiClose();assert.equal(W.poll,null);
aiOpen();
assert.ok(W.poll,'reopening an active check must resume polling without an extra stage click');
""")


def test_old_inspect_cannot_replace_new_phone_dump():
    run_js(["recorder.js"], r"""
recSync=()=>{};recBanner=()=>{};recOverlayOff=()=>{};recOverlayRender=()=>{};
const pending={};api=path=>new Promise(resolve=>pending[path]=resolve);
REC.on=true;const old=recLoadDump();
S.active='phone-b';REC.dump=null;
const current=recLoadDump();
pending['/api/devices/phone-b/inspect']({width:720,nodes:[{text:'B'}]});await current;
assert.equal(REC.dump.width,720);
pending['/api/devices/phone-a/inspect']({width:1080,nodes:[{text:'A'}]});await old;
assert.equal(S.active,'phone-b');
assert.equal(REC.dump.width,720,'old phone A inspect overwrote the active phone B dump');
assert.equal(REC.screenWidth,720,'crop reference width must belong to active phone');
""")


def test_unchecked_command_stays_unchecked_after_stay_save():
    run_js(["recorder.js", "blocks.js", "steptools.js"], r"""
recSync=()=>{};recRender=()=>{};recBanner=()=>{};loadScenarios=async()=>{};
blockEmptyCheck=()=>true;
REC.steps=[{id:1,kind:'sleep',args:{seconds:1}}];
REC.command=true;REC.edit={key:'fixture',meta:{name:'Fixture',command:true}};
await recStayAfterSave('fixture',{name:'Fixture',command:false,human:false,watch_popups:false},true);
assert.equal(REC.edit.meta.command,false);
recSaveForm();
const checkbox=node('mBody').innerHTML.match(/<input\b[^>]*id="recCmd"[^>]*>/)[0];
assert.ok(!/\bchecked\b/.test(checkbox),'saving command=false must not recheck the next save form');
""")


def test_builder_exposes_direct_return_to_pult():
    html = (ROOT / "frontend/index.html").read_text()
    builder = html.split('<div class="col build">', 1)[1].split('id="workSplit"', 1)[0]
    assert re.search(r'onclick="[^"\n]*\bpultBack\(', builder), (
        "Builder has no direct return to pult; navigating through fleet is not a mode toggle"
    )


def test_category_selected_markup_matches_active_css():
    markup = run_js(["addstep.js"], r"""
const html=addStepActionPane([{tab:'action',key:'home',preset:'home',group:'system',html:()=>'<button>Home</button>'}]);
console.log(html);
""")
    active = re.search(r'<button\b[^>]*class="addpick-chip"[^>]*aria-selected="true"[^>]*>', markup)[0]
    css = (ROOT / "frontend/css/recorder.css").read_text()
    selectors = re.findall(r'\.addpick-chip\[([\w-]+)="true"\](?:::after)?\s*\{', css)
    assert any(f'{attribute}="true"' in active for attribute in selectors), (
        "Selected category has no matching active CSS rule (aria-selected vs aria-pressed)"
    )


def test_deleted_all_ai_steps_still_require_unsaved_confirmation():
    run_js(["ai-wizard.js"], r"""
aiRender=()=>{};aiLive=()=>{};let prompts=0;confirm=()=>{prompts++;return false};
W.open=true;W.steps=[{kind:'sleep',args:{seconds:1}}];W.dirty=false;
aiClick({target:{closest:()=>({dataset:{act:'del',i:'0'}})}});
assert.equal(W.steps.length,0);assert.equal(W.dirty,true);
aiClose();
assert.equal(prompts,1,'deleting the final step is an unsaved edit, not a clean draft');
assert.equal(W.open,true,'cancelled close must leave the editor open');
""")


def test_recorder_save_does_not_discard_edits_made_while_request_pending():
    run_js(["recorder.js", "blocks.js"], r"""
recRender=()=>{};recSync=()=>{};recBanner=()=>{};recDone=()=>{};
loadScenarios=async()=>{};pickScenario=()=>{};
REC.steps=[{id:1,kind:'type',args:{value:'submitted'}}];REC.edit={key:'fixture',meta:{name:'Fixture'}};
Object.assign(node('recName'),{value:'Fixture'});Object.assign(node('recDesc'),{value:''});
node('recStay').checked=false;
let release;post=()=>new Promise(resolve=>release=resolve);
const saving=recSubmit(true);assert.equal(REC.submitting,true);
// Same live model change as the actual input after Escape in the browser fixture.
REC.steps[0].args.value='live edit during save';
release({});await saving;
assert.equal(REC.steps[0]?.args.value,'live edit during save','an older save response discarded newer editor changes');
""")


def test_hidden_workspace_restores_saved_split_width():
    run_js(["workspace.js"], r"""
assert.equal(mirrorWidth(),480,'hidden device view must not clamp stored width to 240px');
function resize(width){window.innerWidth=width;resizeHandler();for(const f of [...timers.values()])f();timers.clear()}
resize(390);mirrorApply(false,true);mirrorApply(true,true);resize(1280);
assert.equal(mirrorWidth(),480,'narrow viewport and collapse must retain the preferred desktop width');
""", setup_code=r"""
const work={clientWidth:0,style:{setProperty:(k,v)=>work.width=v},classList:{contains:()=>false,toggle(){}}};
let resizeHandler;$=id=>id==='work'?work:null;window.innerWidth=1280;
window.addEventListener=(event,fn)=>{if(event==='resize')resizeHandler=fn};
getComputedStyle=()=>({getPropertyValue:()=>work.width||'380px'});
storage.set('farm.work.mirror',JSON.stringify({width:480,off:false}));
""")
