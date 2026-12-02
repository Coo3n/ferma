"""Connection helper: observed readiness and ownership of delayed replies."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend/js/device-connect.js"
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let panel={},opened=[],calls=[],route=()=>undefined,on=true;
const modalTitle={textContent:''},modalBody={innerHTML:''},modalActions={innerHTML:''};
const later=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {resolve,promise}};
const scan=devices=>({checked_at:1,scan_ok:true,error_code:null,message:'',devices});
function api(path,options={}){
 const call={path,method:options.method||'GET',body:options.body&&JSON.parse(options.body)};calls.push(call);
 const reply=route(call);if(reply!==undefined)return reply;
 return Promise.resolve(path==='/api/network'?{port:5555,targets:[]}:path==='/api/devices'?[]:scan([]));
}
const c={api,t:k=>k,esc:s=>String(s),document:{activeElement:null},
 $:id=>id==='deviceConnect'?panel:id==='modal'?{classList:{contains:()=>on}}:id==='mTitle'?modalTitle:id==='mBody'?modalBody:id==='mActs'?modalActions:null,
 modalSheet:()=>{},openModal:()=>on=true,
 closeModal:()=>on=false,openDevice:s=>{assert(c.S.devices.some(d=>d.serial===s),'device record must exist before opening the pult');opened.push(s)},pollDevices:()=>{},S:{devices:[]},
 startTaskOpen:(origin,serial)=>opened.push(['task',origin,serial]),startHasDraft:()=>false};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`
 this.render=dcRender;dcRender=()=>{};this.f={DC,dcScan,dcSubmit,dcReady,dcInput,deviceConnectOpen,deviceConnectMode,dcOpenDevice,dcStartTask,dcNetworkPath,dcResultHtml};`,c);
const {DC,...f}=c.f;
function reset(mode='usb'){
 panel={contains:()=>false};on=true;calls=[];route=()=>undefined;opened=[];c.S.devices=[];c.S.hidden=new Set();c.startHasDraft=()=>false;
 Object.assign(DC,{session:DC.session+1,req:0,mode,networkPath:'configured',address:'192.0.2.1:5555',label:'Test phone',
   scan:null,devices:[],targets:[],target:null,error:'',busy:false,port:5555});
}
(async()=>{
 reset('network');DC.address='';
 f.deviceConnectOpen('network');
 assert.equal(DC.networkPath,'first','new users should see setup before an unexplained address field');
 assert.equal(calls.length,0,'first-time guide does not connect or save anything');
 c.render();assert(panel.innerHTML.includes('dc-network-intro')&&panel.innerHTML.includes('connect.wifi_settings'));
 assert(!panel.innerHTML.includes('<form'),'first-time guide must not expose a premature submit action');
 reset();let openingScan=later();
 route=r=>r.path==='/api/connection/status'?openingScan.promise:
   r.path==='/api/devices'?Promise.resolve([{serial:'usb1',online:true}]):undefined;
 f.deviceConnectOpen();
 assert.deepEqual(calls.map(r=>r.path),['/api/connection/status'],
   'opening USB help should inspect connected devices without an extra click');
 assert(DC.busy,'automatic check should show an in-progress state');
 c.render();assert(!panel.innerHTML.includes('id="dcScanButton"'),
   'the first automatic check should not show a disabled duplicate action');
 openingScan.resolve(scan([{serial:'usb1',state:'device'}]));
 await new Promise(setImmediate);
 assert(f.dcReady('usb1'),'automatic check should reveal the ready phone');
 c.render();assert(panel.innerHTML.includes('id="dcScanButton"')
   && panel.innerHTML.includes('connect.scan_again'),
   'manual retry should be available after the automatic result');

 reset('network');
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan([{serial:'usb2',state:'device'}])):
   r.path==='/api/devices'?Promise.resolve([{serial:'usb2',online:true}]):undefined;
 await f.deviceConnectMode('usb');
 assert.deepEqual(calls.map(r=>r.path),['/api/connection/status','/api/devices'],
   'switching to USB should inspect devices without an extra click');
 assert(f.dcReady('usb2'));

 reset();route=r=>r.path==='/api/connection/status'?Promise.resolve({scan_ok:false,error_code:'adb_timeout',message:'ADB timeout',devices:[]}):undefined;
 await f.dcScan();assert.equal(DC.scan.scan_ok,false);assert(!calls.some(r=>r.path==='/api/devices'));
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan([{serial:'usb1',state:'unauthorized',model:'Phone'}])):undefined;
 await f.dcScan();assert.equal(DC.scan.scan_ok,true);assert(!f.dcReady('usb1'));
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan([{serial:'usb1',state:'device',model:'Phone'}])):undefined;
 await f.dcScan();assert(!f.dcReady('usb1'),'scan alone cannot open before registry catches up');
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan([{serial:'usb1',state:'device',model:'Phone'}])):
   r.path==='/api/devices'?Promise.resolve([{serial:'usb1',online:true,state:'device'}]):undefined;
 await f.dcScan();assert(f.dcReady('usb1'));f.dcOpenDevice('usb1');assert.deepEqual(opened,['usb1']);

 // The first ready phone can go straight to describing a task; no pult detour.
 reset();c.S.scenarios=[];c.S.scenariosLoaded=true;c.S.devicesLoaded=true;
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan([{serial:'usb1',state:'device',model:'Phone'}])):
   r.path==='/api/devices'?Promise.resolve([{serial:'usb1',online:true,name:'First phone'}]):undefined;
 await f.dcScan();assert(f.dcResultHtml().includes('start.step_describe'));
 f.dcStartTask('usb1');assert.deepEqual(opened,[['task','fleet','usb1']]);
 assert(c.S.devices.some(d=>d.serial==='usb1'&&d.online),'wizard needs the observed phone');
 reset();c.S.scenarios=[];c.S.scenariosLoaded=true;c.S.devicesLoaded=true;c.S.hidden.add('usb1');
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan([{serial:'usb1',state:'device'}])):
   r.path==='/api/devices'?Promise.resolve([{serial:'usb1',online:true,enabled:true}]):undefined;
 await f.dcScan();assert(!f.dcResultHtml().includes('start.step_describe'),'hidden phone must not offer a dead task route');
 assert(f.dcResultHtml().includes('connect.open'));
 reset();c.S.scenarios=[];c.S.scenariosLoaded=true;c.S.devicesLoaded=true;
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan([{serial:'usb1',state:'device'}])):
   r.path==='/api/devices'?Promise.resolve([{serial:'usb1',online:true,enabled:false}]):undefined;
 await f.dcScan();assert(!f.dcResultHtml().includes('start.step_describe'),'disabled phone must not offer a dead task route');
 reset();c.S.scenarios=[];c.S.scenariosLoaded=true;c.S.devicesLoaded=true;
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan([{serial:'usb1',state:'device'}])):
   r.path==='/api/devices'?Promise.resolve([{serial:'usb1',online:true,enabled:true}]):undefined;
 await f.dcScan();c.S.devices=[{serial:'usb1',online:false,enabled:true}];
 assert(!f.dcResultHtml().includes('start.step_describe'),'newer offline poll must not offer a dead task route');
 f.dcStartTask('usb1');
 assert.deepEqual(opened,[],'stale task button must not silently open the pult');
 assert(on && DC.error && f.dcResultHtml().includes(DC.error),'modal should explain changed readiness');
 reset();c.S.scenarios=[];c.S.scenariosLoaded=true;c.S.devicesLoaded=true;
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan([{serial:'usb1',state:'device'}])):
   r.path==='/api/devices'?Promise.resolve([{serial:'usb1',online:true,enabled:true}]):undefined;
 await f.dcScan();c.S.scenariosError=true;
 f.dcStartTask('usb1');
 assert.deepEqual(opened,[],'stale task button must not switch to a different action when scenarios fail');
 assert(on && DC.error,'scenario error should leave connection modal actionable');
 c.S.scenariosError=false;
 reset();c.S.scenarios=[];c.S.scenariosLoaded=true;c.S.devicesLoaded=true;
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan([{serial:'usb1',state:'device'}])):
   r.path==='/api/devices'?Promise.resolve([{serial:'usb1',online:true,enabled:true}]):undefined;
 await f.dcScan();c.startHasDraft=()=>true;
 assert(f.dcResultHtml().includes('Продолжить черновик'),'existing AI draft should be resumed, not replaced by a new task');
 f.dcStartTask('usb1');assert.deepEqual(opened,[['task','fleet','usb1']]);
 delete c.S.scenarios;delete c.S.scenariosLoaded;delete c.S.devicesLoaded;

 // Reconnecting a known phone must open with the newly observed registry record.
 reset();c.S.devices=[{serial:'usb1',online:false,name:'Old record'}];
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan([{serial:'usb1',state:'device'}])):
   r.path==='/api/devices'?Promise.resolve([{serial:'usb1',online:true,name:'Observed record'}]):undefined;
 await f.dcScan();assert(f.dcReady('usb1'));f.dcOpenDevice('usb1');
 assert.equal(c.S.devices[0].online,true,'observed-ready phone opened with stale offline registry record');
 assert.equal(c.S.devices[0].name,'Observed record');

 // A background poll after the diagnostic request starts still owns newer state.
 reset();c.S.devices=[{serial:'usb1',online:false}];let registryReply=later(),registryStarted=later();
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan([{serial:'usb1',state:'device'}])):
   r.path==='/api/devices'?(registryStarted.resolve(),registryReply.promise):undefined;
 const observing=f.dcScan();await registryStarted.promise;
 const newer={serial:'usb1',online:true,busy_job:'new-job'};c.S.devices=[newer];
 registryReply.resolve([{serial:'usb1',online:true,busy_job:null}]);await observing;f.dcOpenDevice('usb1');
 assert.strictEqual(c.S.devices[0],newer,'diagnostics overwrote a newer background poll');

 reset('network');route=r=>r.method==='POST'?Promise.resolve({ok:true,connected:true,target:{address:DC.address,label:DC.label,state:'pending'}}):undefined;
 await f.dcSubmit();assert.equal(DC.target.state,'pending');assert(!f.dcReady(DC.address),'accepted is not connected');
 assert.equal(calls.filter(r=>r.method==='POST').length,1);
 route=r=>r.method==='POST'?Promise.reject(Error('invalid address')):undefined;
 await f.dcSubmit();assert.equal(DC.address,'192.0.2.1:5555');assert.equal(DC.label,'Test phone');assert.equal(DC.error,'invalid address');
 assert(calls.some(r=>r.method==='POST'&&r.path==='/api/network/192.0.2.1%3A5555/connect'),'saved target retry must use existing connect route');

 // Saved address is not proof; a ready device does not need a duplicate card.
 reset('network');DC.target={address:DC.address,state:'pending'};
 assert(f.dcResultHtml().includes('dc-saved'));
 DC.scan=scan([{serial:DC.address,state:'device'}]);DC.devices=[{serial:DC.address,online:true}];
 assert(!f.dcResultHtml().includes('dc-saved'));assert(f.dcResultHtml().includes('connect.open'));
 DC.devices=[];assert(f.dcResultHtml().includes('dc-saved'));assert(!f.dcResultHtml().includes('connect.open'));

 // First-time preparation never saves/connects, and observes all ADB serial forms.
 reset('network');await f.dcNetworkPath('first');assert.equal(calls.length,0);
 c.render();assert(panel.innerHTML.includes('id="dcSetupPath"'));assert(panel.innerHTML.includes('connect.wifi_scan'));
 assert(!panel.innerHTML.includes('<form'),'first preparation must not expose target submission');
 assert(!panel.innerHTML.includes('192.168.1.50:5555'),'first preparation must not suggest legacy port');
 await f.dcSubmit();assert.equal(calls.length,0,'preparation must not submit a saved target');
 const serials=['usb1','emulator-5554','adb-phone._adb-tls-connect._tcp'];
 route=r=>r.path==='/api/connection/status'?Promise.resolve(scan(serials.map(serial=>({serial,state:'device'})))):
   r.path==='/api/devices'?Promise.resolve(serials.map(serial=>({serial,online:serial!=='usb1'}))):undefined;
 await f.dcScan();assert.deepEqual(calls.map(r=>r.path),['/api/connection/status','/api/devices']);
 const html=f.dcResultHtml();for(const serial of serials)assert(html.includes(serial));
 assert(!f.dcReady('usb1'));assert(f.dcReady(serials[2]));
 assert.equal((html.match(/connect.open/g)||[]).length,2);
 route=()=>undefined;await f.dcScan();assert(f.dcResultHtml().includes('connect.wifi_empty_hint'));
 route=r=>r.path==='/api/connection/status'?Promise.resolve({scan_ok:false,devices:[],message:'timeout'}):undefined;
 await f.dcScan();assert(f.dcResultHtml().includes('timeout'));assert(!f.dcResultHtml().includes('connect.wifi_empty_hint'));
 // A response from preparation cannot populate the configured-address branch.
 reset('network');await f.dcNetworkPath('first');const firstReply=later();
 route=r=>r.path==='/api/connection/status'?firstReply.promise:undefined;
 const firstScan=f.dcScan();await f.dcNetworkPath('configured');
 firstReply.resolve(scan([{serial:'old',state:'device'}]));await firstScan;
 assert.equal(DC.scan,null);assert.equal(DC.networkPath,'configured');
 c.render();assert(panel.innerHTML.includes('<form'));assert(!panel.innerHTML.includes('dc-wifi-guide'));
 // Configured targets still only show the exact address, not every observed device.
 DC.scan=scan([{serial:'emulator-5554',state:'device'}]);
 assert(!f.dcResultHtml().includes('emulator-5554'));

 reset();let held=later();route=r=>r.path==='/api/connection/status'?held.promise:undefined;
 let pending=f.dcScan();on=false;held.resolve(scan([{serial:'old',state:'device'}]));await pending;
 assert.equal(DC.scan,null,'closed modal accepted old scan');

 reset('network');held=later();const address=DC.address;
 route=r=>r.method==='POST'?held.promise:undefined;pending=f.dcSubmit();
 await f.deviceConnectMode('usb');held.resolve({ok:true,target:{address,state:'connected'}});await pending;
 assert.equal(DC.mode,'usb');assert.equal(DC.target,null,'old network reply replaced USB view');
 route=r=>r.path==='/api/network'?Promise.resolve({port:5555,targets:[{address,state:'pending'}]}):undefined;
 await f.deviceConnectMode('network');assert.equal(DC.target.address,address,'reopen must reveal accepted saved address');
 assert(!f.dcReady(address));
 assert(!calls.some(r=>/restart|tcpip|pair/.test(r.path)));
})().catch(e=>{console.error(e);process.exit(1)});
"""


def test_connection_helper_readiness_and_stale_replies():
    result = subprocess.run([require_node(), "-e", SCRIPT, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
