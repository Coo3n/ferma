"""A gesture belongs to the last frame read before dispatch, and to one draft."""
from pathlib import Path
import subprocess

from _node import require_node


def test_recording_refreshes_weak_target_and_finishes_after_acknowledgement():
    js = Path(__file__).resolve().parents[2] / "frontend/js"
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
const code=name=>fs.readFileSync(process.argv[1]+'/'+name+'.js','utf8');
const rec=code('recorder'),screen=code('screen');
const part=(source,a,b)=>source.slice(source.indexOf(a),source.indexOf(b,source.indexOf(a)+1));
const events=[],frame={classList:{contains:()=>false}};
const target=args=>({id:0,target:0,bounds:[.73,.08,.98,.12],
    selectors:[{call:'click',args,matches:1,fragile:args.startsWith('className')}]});
const recording=()=>({pending:0,stopping:false});
const c={REC:{steps:[],on:true,capture:recording(),stale:false,dumpAt:Date.now(),
    dump:{nodes:[target('className="android.view.View", instance=32')]}},
    S:{active:'one',view:'device'},location:{search:''},performance:{now:()=>1},
    $:id=>id==='screen'?frame:null,document:{hidden:false},syncRoute:()=>null,
    t:key=>key,toast(){},clearTimeout,canInteract:()=>true,activeOffline:()=>false,
    recSync(){},recBanner(){},recPause(){events.push('stop');c.REC.on=false;c.REC.capture=null},
    recNote(p){events.push('record:'+c.REC.dump.nodes[0].selectors[0].args)},
    recLoadDump:async()=>{events.push('inspect');c.REC.dump.nodes=[target('text="Фильтры"')]},
    fetch:async()=>{events.push('send');return {ok:true,json:async()=>({ok:true})}}};
c.window=c;
vm.createContext(c);
vm.runInContext([part(rec,'function recStopAfterActions()', 'function recPause()'),
 part(rec,'function recNeedsFrame(', 'function recRefreshDump('),
 part(rec,'function recHit(', 'function recNodeLabel('),
 part(rec,'function recButtonInCard(', 'function recBuildClickStep('),
 part(screen,'async function act(payload)', 'function sendKey(')].join('\n'),c);
(async()=>{
 const tap={type:'tap',x:.86,y:.10};
 const first=c.act(tap);c.recStopAfterActions();
 await c.act(tap);await first;
 assert.deepEqual(events,['inspect','send','record:text="Фильтры"','stop']);
 c.REC.on=true;c.REC.capture=recording();events.length=0;
 await c.act(tap);
 assert.deepEqual(events,['send','record:text="Фильтры"']);
 c.REC.stale=true;events.length=0;
 c.recLoadDump=async()=>{c.REC.stale=false;c.S.active='two'};
 await assert.rejects(c.act(tap),/mirror.cancelled/);
 assert.equal(events.length,0);
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    subprocess.run([require_node(), "-e", script, str(js)], check=True, timeout=15)
