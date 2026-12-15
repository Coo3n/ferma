// Independent audit: isolated contexts, all API traffic intercepted, no live phones/stores.
async (browserPage) => {
  const results = [];
  const recipe = {key:'mode_fixture',meta:{name:'Mode fixture',description:'Keep description',human:false,watch_popups:false},params:{},
    steps:[{kind:'click',args:{},selector:{call:'click',args:'text="Continue"',fallbacks:['description="Continue"']},
      texts:['Continue'],point:[0.5,0.5],optional:true,retries:2,within:'resourceId="container"',point_rel:[0.1,0.2],scroll:{dir:'down',max:3}},
      {kind:'type',args:{value:'old',clear:true}},{kind:'sleep',args:{seconds:1,seconds_max:2}}]};
  for (const width of [1280,1728,390]) {
    const context = await browserPage.context().browser().newContext({viewport:{width,height:900}});
    await context.addInitScript(() => {
      localStorage.setItem('farm.onb.off','true');localStorage.setItem('farm.coach.off','true');
      localStorage.setItem('farm.work.mirror',JSON.stringify({width:480,off:false}));
    });
    const page=await context.newPage(), errors=[], requests=[], checks=[];
    page.setDefaultTimeout(4000);
    page.on('pageerror',e=>errors.push(e.message));
    const releaseInspect={};let inspectHeld=false,commandRecipe=false,holdSave=false,releaseSave;
    await page.route('**/api/**',async route=>{
      const request=route.request(),path=new URL(request.url()).pathname;
      requests.push({path,method:request.method(),body:request.postDataJSON()});
      let json=[];
      if(path==='/api/devices')json=['mode-a','mode-b'].map((serial,i)=>({serial,name:'Mode phone '+(i+1),online:true,state:'device',group:'Test',warnings:[],tags:[],accounts:[],width:1080,height:1920}));
      else if(path==='/api/status')json={scrcpy:true,jobs:{}};
      else if(path==='/api/scenarios')json=[{key:'mode_fixture',name:'Mode fixture',editable:true,params:{},description:'Fixture'}];
      else if(path==='/api/recorder/recipe/mode_fixture')json={...recipe,meta:{...recipe.meta,command:commandRecipe}};
      else if(path==='/api/recorder/save'&&holdSave){releaseSave=()=>route.fulfill({json:{}});return;}
      else if(path==='/api/recorder/presets')json=[{key:'home',name:'Home fixture',description:'Go home',group:'system',steps:[{kind:'key',args:{name:'home'}}],inputs:[]}];
      else if(path.endsWith('/inspect')) {
        json={width:path.includes('mode-a')?1080:720,height:1920,nodes:[],screenshot:''};
        if(inspectHeld){releaseInspect[path.split('/')[3]]=()=>route.fulfill({json});return;}
      }
      else if(path==='/api/ai/versions')json={version:'fixture-v1'};
      else if(path==='/api/ai/runs/mode-run')json={run_id:'mode-run',status:'passed',timeline:[]};
      else if(path.endsWith('/stream')||path.endsWith('/frame')||path.endsWith('/thumb'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="108" height="192"><rect width="108" height="192" fill="#333"/></svg>'});
      return route.fulfill({json});
    });
    const record=(name,value)=>checks.push({name,value});
    try {
      await page.goto('http://127.0.0.1:5176/frontend/?mode-review#fleet');
      await page.waitForFunction(()=>S.devices.length===2&&S.scenarios.length===1);
      await page.evaluate(()=>stopPolling());
      record('stored split restored under hidden ancestor',await page.evaluate(()=>({hidden:!$('view-device').classList.contains('on'),width:mirrorWidth(),limit:mirrorLimit()})));
      await page.locator('#fleet .tile[data-serial="mode-a"]').click();
      await page.locator('#btnRecBegin').click();
      await page.locator('#btnRecPause').click();
      record('builder entered by pult record',await page.evaluate(()=>({builder:REC.builder,on:REC.on,pult:pultOn()})));
      record('builder geometry',await page.locator('#btnRecSave').evaluate(e=>{const r=e.getBoundingClientRect();return {viewport:innerWidth,pageWidth:document.documentElement.scrollWidth,left:r.left,right:r.right,hit:e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))};}));
      record('reachable direct return to pult',await page.evaluate(()=>[...$('work').querySelectorAll('button,a,[role="button"]')].filter(e=>e.checkVisibility()).map(e=>({text:e.textContent.trim(),action:e.getAttribute('onclick')}))));
      await page.locator('#view-device .crumb:visible').click();
      await page.locator('#fleet .tile[data-serial="mode-a"]').click();
      record('fleet workaround returns pult',await page.evaluate(()=>pultOn()));
      // Load fixture only; the ordinary controls below are actual user clicks.
      await page.evaluate(()=>editScenario('mode_fixture'));
      await page.locator('#recSteps .rs-head').first().click();
      await page.locator('#recSteps details.rs-more > summary').first().click();
      record('advanced disclosure',await page.locator('#recSteps details.rs-more').first().evaluate(e=>({open:e.open,fields:[...e.querySelectorAll('input,select')].map(x=>({id:x.id,value:x.value,visible:x.checkVisibility()}))})));
      await page.locator('#orKind1').selectOption('text');
      await page.locator('#orVal1').fill('Alternate target');
      await page.locator('#recSteps .rs-or-add button').click();
      await page.locator('#recSteps select[onchange^="recSetFail"]').first().selectOption('6');
      await page.locator('#recSteps select[onchange^="recSetFail"]').nth(1).selectOption('0');
      await page.locator('#btnRecSave').click();
      record('save details initially closed',await page.locator('.rec-save-options').evaluate(e=>!e.open));
      await page.locator('#recName').fill('Changed fixture');
      await page.locator('#recDesc').fill('Changed description');
      await page.locator('#recStay').check();
      await page.locator('#mActs .primary').click();
      await page.waitForFunction(()=>!$('modal').classList.contains('on'));
      record('posted payload',requests.find(r=>r.path==='/api/recorder/save')?.body);
      await page.locator('#view-device button[onclick="recLibOpen()"]').click();
      await page.locator('#addChip-system').click();
      record('category active visual',await page.locator('#addChip-system').evaluate(e=>({selected:e.getAttribute('aria-selected'),pressed:e.getAttribute('aria-pressed'),after:getComputedStyle(e,'::after').content,visible:e.checkVisibility()})));
      await page.keyboard.press('Escape');
      commandRecipe=true;
      await page.evaluate(()=>editScenario('mode_fixture'));
      await page.locator('#btnRecSave').click();
      await page.locator('#recCmd').uncheck();
      await page.locator('#recStay').check();
      await page.locator('#mActs .primary').click();
      await page.waitForFunction(()=>!$('modal').classList.contains('on'));
      await page.locator('#btnRecSave').click();
      record('command flag after save and reopen',await page.evaluate(()=>({checkbox:$('recCmd').checked,meta:REC.edit.meta.command,command:REC.command})));
      await page.keyboard.press('Escape');
      // Polling should resume when a closed active AI run is reopened.
      await page.locator('.navbtn[data-view="scen"]').click();
      await page.evaluate(()=>{Object.assign(W,{dirty:false,saved:true,key:'mode_fixture',steps:[{kind:'sleep',args:{seconds:1}}],stage:2,run:{run_id:'mode-run',status:'running'}});aiOpen();aiPollStart();});
      await page.locator('#aiWiz [data-act="close"]').click();
      await page.locator('#view-scen button[onclick="scenarioCreateOpen()"]:visible').first().click();
      await page.locator('#mBody button[onclick="scenarioCreateChoose(\'ai\')"]').click();
      record('reopened active AI polling',await page.evaluate(()=>({open:W.open,poll:!!W.poll,run:W.run.status,stage:W.stage})));
      // Empty-but-dirty drafts must be protected just like nonempty drafts.
      await page.locator('#aiWiz [data-act="stage"][data-i="1"]').first().click();
      await page.locator('#aiWiz [data-act="del"]').click();
      let confirms=0;page.on('dialog',d=>{confirms++;d.dismiss();});
      await page.locator('#aiWiz [data-act="close"]').click();
      record('deleted-all close confirmation',await page.evaluate(n=>({confirms:n,open:W.open,dirty:W.dirty,steps:W.steps.length}),confirms));
      // Inspect response from A must not overwrite B after switching phones.
      await page.locator('.navbtn[data-view="fleet"]').click();
      await page.locator('#fleet .tile[data-serial="mode-a"]').click();
      inspectHeld=true;
      await page.locator('#btnRecBegin').click();
      await page.locator('#btnRecStart').click();
      await page.waitForFunction(()=>REC.stale);
      await page.locator('#btnSwitchPhone').click();
      await page.locator('#mBody button[onclick*="mode-b"]').click();
      record('switched before old inspect completes',await page.evaluate(()=>({active:S.active,on:REC.on,dump:REC.dump})));
      const bRequest=page.waitForRequest(r=>new URL(r.url()).pathname==='/api/devices/mode-b/inspect');
      await page.locator('#btnRecStart').click();
      await bRequest;
      await releaseInspect['mode-b']();
      await page.waitForFunction(()=>!REC.stale);
      record('new phone inspect initially correct',await page.evaluate(()=>({active:S.active,on:REC.on,dumpWidth:REC.dump?.width})));
      await releaseInspect['mode-a']();
      await page.waitForFunction(()=>REC.dump?.width===1080);
      record('old inspect accepted for new phone',await page.evaluate(()=>({active:S.active,on:REC.on,stale:REC.stale,dumpWidth:REC.dump?.width,screenWidth:REC.screenWidth,banner:REC.bannerMsg})));
      // Escape still closes a submitting save form; live edits after it must not disappear.
      await page.locator('#btnRecSave').click();
      holdSave=true;
      const saving=page.waitForRequest(r=>new URL(r.url()).pathname==='/api/recorder/save');
      await page.locator('#mActs .primary').click();await saving;
      await page.keyboard.press('Escape');
      await page.locator('#recSteps .rs-head').nth(1).click();
      await page.locator('#recSteps :is(input,textarea)[oninput^="recEditValue(2,"]').fill('live edit during save');
      record('editable after escaping pending save',await page.evaluate(()=>({submitting:REC.submitting,value:REC.steps[1].args.value,modal:$('modal').classList.contains('on')})));
      await releaseSave();
      await page.waitForFunction(()=>!REC.submitting);
      record('live edits after pending save completes',await page.evaluate(()=>({steps:REC.steps.length,value:REC.steps[1]?.args.value,view:S.view})));
    } catch(e) {record('flow stopped',e.message);}
    results.push({width,checks,errors,writes:requests.filter(r=>r.method!=='GET')});
    await context.close();
  }
  return results;
}
