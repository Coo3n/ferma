"""Capture monotonic action time before the network queue, including startup lag."""
import subprocess
from pathlib import Path
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js/journey.js'
SCRIPT = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let now=1000,wall=900000,ack,releaseFirst,poll;
const listeners={},sent=[];
const context={URLSearchParams,crypto:require('crypto').webcrypto,performance:{now:()=>now},Date:{now:()=>wall},
 location:{search:'?measure=candidate&case=screen-result'},
 document:{createElement:()=>({style:{}}),body:{append(){}},addEventListener:(kind,fn)=>listeners[kind]=fn},
 addEventListener(){},setInterval:fn=>{poll=fn;return 1},clearInterval(){},
 api:(path,options)=>{
  if(!options)return Promise.resolve({first_confirmed_seconds:10});
  const body=JSON.parse(options.body);sent.push({path,body,deliveredAt:now});
  if(path==='/api/journey')return new Promise(resolve=>ack=resolve);
  if(sent.filter(x=>x.body.kind==='click').length===1&&!releaseFirst)return new Promise(resolve=>releaseFirst=resolve);
  return Promise.resolve({});
 }};
context.window=context;vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),context);
const flush=()=>new Promise(setImmediate);
(async()=>{
 now=1010;listeners.click({isTrusted:true,target:{closest:()=>null,value:'secret-not-sent'}});
 now=1020;ack({id:'measurement'});await flush();
 const first=sent.find(x=>x.body.kind==='click');
 assert.equal(first.body.elapsed_ms,10,'capture during startup was shifted to delivery');
 assert.equal(first.body.anchor_rtt_ms,20);
 now=1050;wall=-900000;listeners.change({isTrusted:true,target:{value:'another-secret'}});
 now=1060;context.journeyObserveResponse('/api/run',{jobs:[{id:'job1'}]});
 listeners.click({isTrusted:false,target:{closest:()=>null}});
 listeners.change({isTrusted:false});
 poll();await flush();
 assert(!sent.some(x=>x.path.endsWith('/complete')),'capture completed before queued actions were delivered');
 now=1200;releaseFirst({});await flush();await flush();
 await flush();
 const changes=sent.filter(x=>x.body.kind==='change');assert.equal(changes.length,1);
 assert.equal(changes[0].deliveredAt,1200);assert.equal(changes[0].body.elapsed_ms,50,'queue delay changed capture time');
 assert.equal(changes[0].body.anchor_rtt_ms,20);
 assert.deepEqual(Object.keys(changes[0].body).sort(),['anchor_rtt_ms','elapsed_ms','event_id','kind']);
 const submission=sent.find(x=>x.body.kind==='submitted');assert.equal(submission.body.job_id,'job1');
 assert(!('elapsed_ms' in submission.body));assert(!('anchor_rtt_ms' in submission.body));
 assert.equal(sent.filter(x=>x.body.kind==='click').length,1);
 const complete=sent.filter(x=>x.path.endsWith('/complete'));
 assert.equal(complete.length,1,'confirmed journey did not seal its delivered actions');
 const before=sent.length;listeners.click({isTrusted:true,target:{closest:()=>null}});await flush();
 assert.equal(sent.length,before,'actions after confirmation were recorded');
 assert(!JSON.stringify(sent).includes('secret'));
})().catch(error=>{console.error(error);process.exitCode=1});
'''


def test_journey_captures_action_time_before_serial_delivery():
    result = subprocess.run([require_node(), '-e', SCRIPT, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
