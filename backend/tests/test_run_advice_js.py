"""The launch plan remains operator-controlled whether AI is enabled or not."""
from test_run_command_recovery_js import run_js


def test_explicit_trial_phone_is_displayed_and_submitted():
    run_js(r"""
(async()=>{
 const a=make(), {c,nodes}=a, rd=c.window.RD;
 c.S.devices.push({serial:'b',name:'Beta',online:true});
 c.S.devices[0].busy_job='other';
 a.open(()=>true);
 nodes.rdTrialChoice={}; nodes.rdTrialFirst={}; nodes.rdFlowSummary={};
 rd.picked.add('b');
 rd.check={counts:{ready:1,busy:1},devices:{a:{status:'busy'},b:{status:'ready'}}};
 rd.checkKey=c.rdSelectionKey();
 c.rdRenderCheck();
 assert.equal(nodes.rdTrialFirst.value,'b','prefer a free device by default');
 assert(nodes.rdFlowSummary.innerHTML.includes('Beta'));
 assert.equal(nodes.rdTrialChoice.hidden,false);
 rd.trialFirst='removed'; c.rdRenderCheck();
 assert.equal(nodes.rdTrialFirst.value,'b','out of scope trial phone must be ignored');
 rd.trialFirst='a'; c.rdRenderCheck();
 assert.equal(nodes.rdTrialFirst.value,'a');
 nodes.rdTrial.checked=false; c.rdRenderCheck();
 assert.equal(nodes.rdTrialChoice.hidden,true);
 nodes.rdTrial.checked=true; c.rdRenderCheck();
 assert.equal(requests.length,0);
 const launch=c.rdGo(); await tick();
 assert.equal(requests[0].url,'/api/run');
 assert.equal(requests[0].data.trial_serial,'a');
 requests[0].resolve(receipt(requests[0].data.command_id)); await launch;
 console.log('DONE');
})().catch(e=>{console.error(e);process.exit(1)});
""")


def test_advice_requires_separate_consent_and_ignores_closed_or_stale_results():
    run_js(r"""
(async()=>{
 const a=make(), {c,nodes}=a;
 c.URL=URL; a.open();
 c.window.RD.flowStep=2;
 c.S.scenarios[0].steps_text='private'; c.S.scenarios[0].passed=5;
 c.S.scenarios[0].failed=2; c.S.devices[0].name='secret';
 const box=nodes.rdAdvice={open:true}, body=nodes.rdAdviceBody={};
 const target={url:'https://model.invalid/v1',model:'test'};
 async function open(){
   box.open=true;
   const pending=c.rdAdviceOpen(box);
   assert.equal(gets.at(-1).url,'/api/vlm');
   gets.at(-1).resolve(target); await pending;
   assert(body.innerHTML.includes('Отправить сводку в ИИ'));
 }
 await open(); assert.equal(requests.length,0);
 const first=c.rdAdviceSend(); c.rdAdviceSend(); assert.equal(requests.length,1);
 assert.equal(requests[0].url,'/api/ai/run-advice');
 assert.deepEqual(requests[0].data,{...target,consent:true,facts:{ready:1,login:0,busy:0,skipped:0,
   repeat:1,trial:false,passed:5,failed:2,steps:null,branches:null}});
 c.rdAdviceClose(); requests[0].resolve({risk:'OLD',check:'OLD'}); await first;
 assert(!body.innerHTML.includes('OLD'));
 await open(); nodes.rdRepeat.value='2';
 const changed=c.rdAdviceSend(); gets.at(-1).resolve(target); await changed;
 assert.equal(requests.length,1,'a changed plan needs fresh consent');
 const next=c.rdAdviceSend();
 requests[1].resolve({risk:'risk',check:'check'}); await next;
 assert(body.innerHTML.includes('risk') && body.innerHTML.includes('check'));
 assert(!requests.some(r=>r.url==='/api/run'));
 console.log('DONE');
})().catch(e=>{console.error(e);process.exit(1)});
""")
