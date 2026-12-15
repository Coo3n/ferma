// Same real-click replay before/after MODE-01/02/03. Isolated context, all API mocked.
async (browserPage) => {
  const results=[];
  for(const width of [1280,1728,390]) {
    const context=await browserPage.context().browser().newContext({viewport:{width,height:900}});
    await context.addInitScript(()=>{localStorage.setItem('farm.onb.off','true');localStorage.setItem('farm.coach.off','true');});
    const page=await context.newPage(),errors=[],writes=[],inspect={};
    page.setDefaultTimeout(5000);page.on('pageerror',e=>errors.push(e.message));
    let holdInspect=false,holdSave=false,releaseSave;
    const recipe={meta:{name:'Fixture',command:true,human:false,watch_popups:false},params:{},steps:[{kind:'type',args:{value:'submitted'}},{kind:'sleep',args:{seconds:1}}]};
    await page.route('**/api/**',async route=>{
      const req=route.request(),path=new URL(req.url()).pathname;
      if(req.method()!=='GET')writes.push({path,body:req.postDataJSON()});
      let json=[];
      if(path==='/api/devices')json=['mode-a','mode-b'].map(serial=>({serial,name:serial,online:true,state:'device',warnings:[],tags:[],accounts:[],width:1080,height:1920}));
      else if(path==='/api/status')json={scrcpy:true,jobs:{}};
      else if(path==='/api/scenarios')json=[{key:'fixture',name:'Fixture',editable:true,params:{}}];
      else if(path==='/api/recorder/recipe/fixture')json=recipe;
      else if(path==='/api/recorder/save'&&holdSave){releaseSave=()=>route.fulfill({json:{}});return;}
      else if(path.endsWith('/inspect')){
        json={width:path.includes('mode-a')?1080:720,height:1920,nodes:[]};
        if(holdInspect){inspect[path.split('/')[3]]=()=>route.fulfill({json});return;}
      } else if(/\/(stream|frame|thumb)$/.test(path))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="108" height="192"/>'});
      return route.fulfill({json});
    });
    const measurements={width};
    try {
      await page.goto('http://127.0.0.1:5176/frontend/?recorder-mode-fix#fleet');
      await page.waitForFunction(()=>S.devices.length===2&&S.scenarios.length===1);await page.evaluate(()=>stopPolling());
      await page.locator('#fleet .tile[data-serial="mode-a"]').click();
      await page.evaluate(()=>editScenario('fixture'));
      await page.locator('#btnRecSave').click();await page.locator('#recCmd').uncheck();await page.locator('#recStay').check();
      await page.locator('#mActs .primary').click();await page.waitForFunction(()=>!$('modal').classList.contains('on'));
      await page.locator('#btnRecSave').click();
      measurements.command=await page.evaluate(()=>({checked:$('recCmd').checked,command:REC.command,meta:REC.edit.meta.command}));
      await page.keyboard.press('Escape');
      holdInspect=true;
      const aReq=page.waitForRequest(r=>new URL(r.url()).pathname==='/api/devices/mode-a/inspect');
      await page.locator('#btnRecStart').click();await aReq;
      await page.locator('#btnSwitchPhone').click();await page.locator('#mBody button[onclick*="mode-b"]').click();
      const bReq=page.waitForRequest(r=>new URL(r.url()).pathname==='/api/devices/mode-b/inspect');
      await page.locator('#btnRecStart').click();await bReq;
      await inspect['mode-b']();await page.waitForFunction(()=>!REC.stale);
      measurements.dumpBeforeOld=await page.evaluate(()=>REC.dump.width);
      await inspect['mode-a']();
      // Flush the fulfilled response's async continuation without assuming buggy dump content.
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      measurements.dump=await page.evaluate(()=>({serial:S.active,on:REC.on,width:REC.dump?.width,screenWidth:REC.screenWidth,stale:REC.stale}));
      await page.locator('#btnRecSave').click();await page.locator('#recStay').uncheck();holdSave=true;
      const saveReq=page.waitForRequest(r=>new URL(r.url()).pathname==='/api/recorder/save');
      await page.locator('#mActs .primary').click();await saveReq;await page.keyboard.press('Escape');
      await page.locator('#recSteps .rs-head').first().click();
      const input=page.locator('#recSteps :is(input,textarea)[oninput^="recEditValue(1,"]');
      await input.fill('live edit during save');
      measurements.pending=await page.evaluate(()=>({submitting:REC.submitting,value:REC.steps[0].args.value,view:S.view}));
      await releaseSave();await page.waitForFunction(()=>!REC.submitting);
      measurements.completed=await page.evaluate(()=>({value:REC.steps[0]?.args.value,steps:REC.steps.length,view:S.view,draft:localStorage.getItem(recDraftKey())}));
      measurements.geometry=await page.locator('#btnRecSave').evaluate(e=>{const r=e.getBoundingClientRect();return {pageWidth:document.documentElement.scrollWidth,hit:e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))};});
    } catch(e){measurements.error=e.message;}
    results.push({...measurements,errors,writes});await context.close();
  }
  return results;
}
