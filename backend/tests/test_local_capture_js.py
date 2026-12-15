"""Browser-only recording using synthetic tracks and a fake mirror."""
from pathlib import Path
import subprocess

import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]

SCRIPT = r"""
const assert = require('node:assert/strict'), vm=require('node:vm'), fs=require('node:fs');
const scenario=process.argv[1], root=process.argv[2], events={}, timers=new Map(), actions=[], downloads=[], draws=[], alerts=[];
const controls={setAttribute(){},classList:{toggle(){}},querySelector(){return this}};
const img={dataset:{mirrorSerial:'A'},naturalWidth:480,naturalHeight:800,style:{},classList:{contains:()=>false}};
const track={stop(){this.stopped=true},getSettings:()=>({displaySurface:scenario==='monitor'?'monitor':'window'})};
const stream={getTracks:()=>[track],getVideoTracks:()=>[track]};
const canvas={
 getContext:()=>({fillRect(){},drawImage:(...args)=>draws.push(args)}),
 toBlob:cb=>cb(new Blob(['png'],{type:'image/png'})),
 captureStream:()=>stream
};
const node=tag=>{
 if(tag==='a') return {remove(){},click(){downloads.push([this.href,this.download])}};
 if(tag==='canvas')return canvas;
 if(tag==='video')return {videoWidth:860,videoHeight:640,play:async()=>{}};
 throw Error('unexpected element '+tag);
};
let pending,recorder,selected=0,id=0;
const display=opts=>{
 selected++;assert.equal(opts.audio,false);assert.equal(opts.monitorTypeSurfaces,'exclude');
 if(scenario==='deny')return Promise.reject({name:'NotAllowedError'});
 if(scenario==='picker-switch')return new Promise(resolve=>pending=resolve);
 return Promise.resolve(stream);
};
class Recorder {
 constructor(source,opts){assert.equal(source,stream);this.mimeType=opts.mimeType;recorder=this}
 static isTypeSupported(m){return m==='video/webm;codecs=vp8'}
 start(){if(scenario==='fail')throw Error('start failed');this.state='recording'}
 stop(){
  this.state='inactive';
  queueMicrotask(()=>{
   if(scenario!=='empty')this.ondataavailable({data:new Blob(['vid'],{type:this.mimeType})});
   this.onstop();
  });
 }
}
const addEventListener=(name,fn)=>events[name]=fn;
const timer=(f,delay)=>{timers.set(++id,{f,delay});return id};
const clear=key=>timers.delete(key);
const c={
 Date,Blob,window:{addEventListener},document:{addEventListener,createElement:node,body:{appendChild(){}},querySelector:()=>null},
 navigator:{mediaDevices:{getDisplayMedia:display}},MediaRecorder:Recorder,URL:{createObjectURL:b=>'blob:'+b.type,revokeObjectURL(){}},
 S:{active:'A',view:'device',streaming:true,hidden:new Set(),devices:[{serial:'A',online:true},{serial:'B',online:true}]},
 REC:{steps:[],builder:false},captureAvailable:()=>true,
 $:key=>({screen:img,modal:{classList:{contains:()=>false}},btnPultRec:controls,work:{classList:{contains:()=>true}}})[key],
 setInterval:timer,setTimeout:timer,clearInterval:clear,clearTimeout:clear,setText(){},t:x=>x,
 toast:(...args)=>alerts.push(args),api:(...args)=>actions.push(args),post:(...args)=>actions.push(args),fetch:(...args)=>actions.push(args)
};
vm.createContext(c);
const run=s=>vm.runInContext(s,c);
for(const file of ['local-capture','pult'])run(fs.readFileSync(root+'/frontend/js/'+file+'.js','utf8'));
function unloadProtected(){
 const event={preventDefault(){this.cancelled=true}};
 events.beforeunload(event);
 return event.cancelled===true && event.returnValue==='';
}
(async()=>{
 assert.equal(unloadProtected(),false);
 if(scenario==='photo'){
   c.S.streaming=false;await c.pultShot();
   assert.equal(draws[0][0],img);assert.deepEqual(draws[0].slice(1),[0,0,480,800]);
   assert.equal(downloads[0][0],'blob:image/png');assert.match(downloads[0][1],/^mirror-.*\.png$/);
 } else if(scenario==='unavailable'){
   c.S.streaming=false;await c.pultRecord();assert.equal(alerts.at(-1)[0],'capture.paused');
   c.S.active='B';await c.pultShot();assert.equal(alerts.at(-1)[0],'capture.not_ready');
   c.S.active='A';img.naturalWidth=0;await c.pultRecord();assert.equal(alerts.at(-1)[0],'capture.not_ready');
   assert.equal(draws.length+downloads.length,0);assert.equal(selected,0);
 } else if(scenario==='unsupported'){
   canvas.captureStream=null;await c.pultRecord();assert.equal(alerts.at(-1)[0],'capture.unsupported');
   assert.equal(selected,0);
 } else if(['external','external-photo','deny','monitor','picker-switch'].includes(scenario)){
   const starting=run('LocalCapture.start('+String(scenario!=='external-photo')+',true)');
   assert.equal(unloadProtected(),false,'the source picker is not a recording');
   if(scenario==='picker-switch'){c.S.active='B';events['farm-stream-reset']();pending(stream)}
   await starting;assert.equal(selected,1);
   if(scenario==='external'){assert.equal(recorder.state,'recording');assert(unloadProtected());track.onended();assert(unloadProtected());await Promise.resolve()}
   if(scenario.startsWith('external'))assert.match(downloads[0][1],/^window-.*\.(webm|png)$/);
   else assert.equal(downloads.length,0);
   if(scenario!=='deny')assert(track.stopped);
   assert.equal(run('PULT.latestVideo'),null);
 } else {
   await c.pultRecord();
   if(scenario!=='fail'){
     assert.equal(recorder.state,'recording');assert.equal(draws[0][0],img);
     assert(unloadProtected(),'active recording is not protected');
     if(scenario==='reset')events['farm-stream-reset']();
     else if(scenario==='hide'){c.document.hidden=true;events.visibilitychange()}
     else if(scenario==='switch'){
       c.S.active='B';[...timers.values()].find(x=>x.delay<100).f();
       assert.equal(draws.length,1,'did not mix devices');
     } else if(scenario==='limit')[...timers.values()].find(x=>x.delay===180000).f();
     else if(scenario==='error')recorder.onerror();
     else {c.pultRecord();c.pultRecord()}
     assert(unloadProtected(),'last chunk pending after stop');
     await Promise.resolve();
   }
   assert(track.stopped);assert.equal(selected,0);
   if(['empty','fail'].includes(scenario)) {
     assert.equal(downloads.length,0);assert.equal(alerts.at(-1)[0],'capture.video_failed');
   } else {
     assert.equal(downloads.length,1);assert.match(downloads[0][1],/^mirror-.*\.webm$/);
     if(scenario==='switch')assert.equal(run('PULT.latestVideo'),null);
     else assert.equal(await run('PULT.latestVideo.file').text(),'vid');
   }
 }
 if(scenario==='inspect-same-phone'){
   const action=alerts.at(-1)[2];
   const viewed=[];
   c.recNew=()=>{c.REC.builder=true;viewed.push(c.S.active)};
   c.captureOpen=recent=>viewed.push(recent.serial);
   const device=c.S.devices[0];
   for(const [key,value,message] of [
       ['lab_only',true,'zone.isolated'],['lab_state_error',true,'zone.failure'],
       ['busy_job','running','device.picker_busy_hint'],['busy_action',true,'device.picker_busy_hint'],
       ['enabled',false,'run.device_disabled'],['online',false,'ai.phone_offline']]){
     const before=device[key];
     device[key]=value;action.onClick();device[key]=before;
     assert.equal(alerts.at(-1)[0],message);
   }
   c.S.hidden.add('A');action.onClick();c.S.hidden.clear();
   assert.equal(alerts.at(-1)[0],'fleet.hidden_hint');
   assert.deepEqual(viewed,[],'unavailable source must never enter auto-selection');
   assert.equal(c.S.active,'A');
   action.onClick();assert.deepEqual(viewed,['A','A']);
 }
 assert.equal(unloadProtected(),false,'stale unload prompt');
 assert.equal(run('LocalCapture.active'),null);
 assert.equal(controls.disabled||false,false);
 assert.equal(actions.length,0,'local capture must not contact the server');
 assert(![...timers.values()].some(t=>t.delay<2000),'no running recording timers');
})().catch(e=>{console.error(e);process.exitCode=1});
"""


@pytest.mark.parametrize('scenario', ['photo','unavailable','unsupported','external','external-photo',
                                      'deny','monitor','picker-switch','mirror','reset','hide','switch',
                                      'limit','fail','error','empty','inspect-same-phone'])
def test_local_capture(scenario):
    result = subprocess.run([require_node(), '-e', SCRIPT, scenario, str(ROOT)],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
