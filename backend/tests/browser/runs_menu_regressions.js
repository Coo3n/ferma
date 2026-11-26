// Run via Playwright MCP browser_run_code_unsafe(filename=...). Uses a private
// context; API requests are intercepted. This MCP browser cancels native
// downloads before routing them; assert their emitted URL, not saved contents.
async (browserPage) => {
  const context = await browserPage.context().browser().newContext({viewport:{width:1280,height:900}});
  await context.addInitScript(() => localStorage.setItem('farm.onb.off','true'));
  const checks=[], errors=[], writes=[], downloads=[], nativeDownloads=[];
  const job={id:'menu-job',batch:'menu-batch',serial:'menu-phone',device_name:'Телефон проверки',
    scenario_key:'menu',scenario_name:'Проверка меню',status:'passed',params:{},
    created_at:1794200000,finished_at:1794200002,artifacts:[],log:['Fixture log'],steps:[]};
  const problem={id:'menu-problem',kind:'fail',title:'Проверка проблемы',detail:'Fixture detail',
    job_id:job.id,scenario_key:'menu',scenario_name:job.scenario_name,devices:[job.device_name],
    hits:1,last_at:1794200002,seen:false};
  await context.route('**/api/**', async route => {
    const req=route.request(), path=new URL(req.url()).pathname;
    if(req.method()!=='GET')writes.push({path,method:req.method(),body:req.postDataJSON()});
    if(path.endsWith('.csv')) {
      downloads.push(path);
      return route.fulfill({body:'id\nfixture',contentType:'text/csv',headers:{'Content-Disposition':'attachment; filename="fixture.csv"'}});
    }
    let json={};
    if(path==='/api/devices')json=[{serial:'menu-phone',name:job.device_name,online:true,group:'Тест',tags:[],warnings:[],accounts:[],width:1080,height:1920}];
    else if(path==='/api/scenarios')json=[{key:'menu',name:job.scenario_name,params:{},editable:false}];
    else if(path==='/api/status')json={devices:1,online:1,jobs:{}};
    else if(path==='/api/jobs')json=[job];
    else if(path==='/api/jobs/menu-job')json=job;
    else if(path==='/api/deviations')json={deviations:[problem]};
    else if(path==='/api/vlm/status')json={enabled:false,configured:false};
    else if(path==='/api/vlm/settings')json={enabled:false,provider:'openai',model:'fixture',api_key_set:false};
    else if(path==='/api/schedules')json=[];
    else if(path==='/api/jobs/clear'||path==='/api/deviations/clear')json={removed:1};
    else if(path==='/api/deviations/seen')json={marked:1};
    return route.fulfill({json});
  });
  const page=await context.newPage();
  page.setDefaultTimeout(5000);
  page.on('pageerror',e=>errors.push(e.message));
  const record=(name,ok,detail)=>checks.push({name,ok:!!ok,...(detail?{detail}: {})});
  const menus=[{view:'jobs',selector:'#view-jobs .jobs-toolbar .runs-more'},
    {view:'deviations',selector:'#view-deviations > .bar .runs-more'}];
  try {
    await page.goto('http://127.0.0.1:5176/frontend/?runs-menu-regressions#jobs');
    await page.waitForFunction(()=>typeof S!=='undefined' && S.jobs?.length===1 && S.scenarios.length===1);
    await page.evaluate(()=>stopPolling());
    for(const spec of menus) {
      // Navigation remains real input, not synthetic DOM clicks.
      if(spec.view==='deviations')await page.locator('.runs-tab[data-view="deviations"], button[onclick="showView(\'deviations\')"]').first().click();
      await page.waitForFunction(view=>S.view===view,spec.view);
      const menu=page.locator(spec.selector), summary=menu.locator(':scope > summary');
      if(spec.view==='deviations')await page.waitForFunction(()=>S.deviationsLoaded);
      await summary.click();
      await menu.locator('.runs-more-body button').first().waitFor({state:'visible'});
      for(const width of [1280,390,1280]) {
        await page.setViewportSize({width,height:width===390?844:900});
        const geometry=await menu.locator('.runs-more-body').evaluate(pop=>{
          const r=pop.getBoundingClientRect();
          return {x:r.x,right:r.right,width:r.width,viewport:innerWidth,actions:[...pop.querySelectorAll('button,a')].filter(e=>e.checkVisibility()).map(e=>{
            const b=e.getBoundingClientRect();return {text:e.textContent.trim(),x:b.x,right:b.right,hit:e.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2))};
          })};
        });
        record(spec.view+' placement '+width,geometry.x>=0&&geometry.right<=width&&geometry.actions.length===3&&geometry.actions.every(a=>a.x>=0&&a.right<=width&&a.hit),geometry);
      }
      await summary.click();
      await summary.press('Enter');
      await summary.press('Escape');
      record(spec.view+' Escape summary closes and restores focus',await menu.evaluate(e=>!e.open&&document.activeElement===e.querySelector('summary')));
      if(await menu.evaluate(e=>e.open))await summary.click();
      await summary.click();await summary.press('Tab');await page.keyboard.press('Escape');
      record(spec.view+' Escape action restores summary',await menu.evaluate(e=>!e.open&&document.activeElement===e.querySelector('summary')));
      if(await menu.evaluate(e=>e.open))await summary.click();
      await summary.click();
      const outside=spec.view==='jobs'?page.locator('#jobSearch'):page.locator('.navbtn[data-view="deviations"]');
      await outside.click();
      record(spec.view+' outside closes without stealing focus',await menu.evaluate(e=>!e.open)&&await outside.evaluate(e=>document.activeElement===e),await page.evaluate(()=>({focus:document.activeElement.outerHTML.slice(0,200)})));
      if(await menu.evaluate(e=>e.open))await summary.click();
      await summary.click();await page.mouse.click(500,600);
      record(spec.view+' blank outside dismisses',await menu.evaluate(e=>!e.open));
      if(await menu.evaluate(e=>e.open))await summary.click();
      // Every toolbar action must remain actionable at mobile width.
      await page.setViewportSize({width:390,height:844});
      const actions=spec.view==='jobs'?['a[href="/api/jobs/export.csv"]','a[href="/api/jobs/steps.csv"]','#btnClearJobs']:
        ['#vlmChip','button[onclick="deviationsSeenAll()"]','button[onclick="deviationsClear()"]'];
      for(const selector of actions) {
        await summary.click();
        const action=menu.locator(selector), path=selector.includes('steps.csv')?'/api/jobs/steps.csv':'/api/jobs/export.csv';
        const hit=await action.evaluate(e=>{const r=e.getBoundingClientRect();return {x:r.x,right:r.right,hit:e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))};});
        record(spec.view+' mobile action hit '+selector,hit.x>=0&&hit.right<=390&&hit.hit,hit);
        if(selector.startsWith('a[')) {
          const received=page.waitForEvent('download');await action.click();const download=await received;
          nativeDownloads.push({url:download.url(),failure:await download.failure()});
          record('download requested '+path,new URL(download.url()).pathname===path);
        } else await action.click();
        record(spec.view+' action closes '+selector,await menu.evaluate(e=>!e.open));
        if(selector==='#vlmChip'||selector.includes('deviationsClear')) {
          await page.locator('#modal.on').waitFor();
          record('modal owns focus '+selector,await page.locator('#modal').evaluate(e=>e.contains(document.activeElement)));
          await page.keyboard.press('Escape');
          record('modal return is visible '+selector,await page.evaluate(()=>document.activeElement.tagName!=='BODY'&&document.activeElement.checkVisibility()));
        } else if(!selector.startsWith('a[')) {
          record('no hidden focus after '+selector,await page.evaluate(()=>document.activeElement.tagName!=='BODY'&&document.activeElement.checkVisibility()));
        }
        if(await menu.evaluate(e=>e.open))await summary.click();
      }
      // An open mobile overlay must not keep intercepting the list after an
      // outside click; exercise the formerly covered run/problem action.
      await summary.click();
      await page.mouse.click(220,700);
      record(spec.view+' mobile outside dismisses',await menu.evaluate(e=>!e.open));
      const listAction=spec.view==='jobs'?page.locator('#jobList .job').first():page.locator('#dvnList button[onclick^="deviationToJob("]').first();
      const listHit=await listAction.evaluate(e=>{const r=e.getBoundingClientRect();return e.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));});
      record(spec.view+' underlying list hit after dismiss',listHit);
      await listAction.click();
      await page.waitForFunction(()=>S.view==='jobs'&&S.job==='menu-job');
      record(spec.view+' underlying list real click selects run',true);
      if(spec.view==='deviations')await page.locator('.navbtn[data-view="deviations"]').click();
      await page.setViewportSize({width:1280,height:900});
    }
    const cardInfo=page.locator('#dvnList .runs-more').first();
    await cardInfo.locator('summary').click();await cardInfo.locator('summary').press('Escape');
    await page.mouse.click(500,600);
    record('in-flow runs-more remains open',await cardInfo.evaluate(e=>e.open));
    // The shared runs-more class also decorates in-flow information/actions.
    // Neither those nor raw logs may acquire popup-only dismissal behavior.
    await page.locator('.runs-tab[data-view="jobs"], button[onclick="showView(\'jobs\')"]').first().click();
    await page.locator('#jobList .job').first().click();
    const info=page.locator('#jobLogDetails');await info.locator('summary').click();
    await info.locator('summary').press('Escape');await page.locator('#jobSearch').click();
    record('informational log remains open',await info.evaluate(e=>e.open));
    record('clear dispatched once',writes.filter(r=>r.path==='/api/jobs/clear').length===1);
    record('mark read dispatched once',writes.filter(r=>r.path==='/api/deviations/seen').length===1);
    record('clear confirmation cancelled without write',!writes.some(r=>r.path==='/api/deviations/clear'));
    record('no page errors',errors.length===0,errors);
    const result={passed:checks.filter(c=>c.ok).length,failed:checks.filter(c=>!c.ok),checks,writes,downloads,nativeDownloads,errors};
    if(result.failed.length)throw Error(JSON.stringify(result));
    return result;
  } finally {await context.close();}
}
