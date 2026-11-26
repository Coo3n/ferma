// Run with Playwright MCP browser_run_code_unsafe(filename=...). No live API writes.
async (browserPage) => {
  const context = await browserPage.context().browser().newContext();
  await context.addInitScript(() => localStorage.setItem('farm.onb.off', 'true'));
  const results = [], errors = [];
  try {
    for (const width of [390, 1280]) {
      const page = await context.newPage();
      page.setDefaultTimeout(7000);
      await page.setViewportSize({width, height: 900});
      const requests = [], checks = [];
      let failRun = true, failSchedule = true, failJob = true;
      const schedules = [];
      const job = {id:'review-job',batch:'review-batch',scenario_key:'demo',scenario_name:'Проверка',
        serial:'review-phone',device_name:'Телефон проверки',status:'passed',created_at:1794200000,
        finished_at:1794200002,params:{},artifacts:[],log:['review log line'],steps:[]};
      page.on('pageerror', e => errors.push({width,message:e.stack}));
      await page.route('**/api/**', async route => {
        const req=route.request(), path=new URL(req.url()).pathname;
        requests.push({path,method:req.method(),data:req.postDataJSON()});
        let json=[];
        if(path==='/api/devices')json=[{serial:'review-phone',name:'Телефон проверки',online:true,group:'Тест',tags:[],rest:false,warnings:[],accounts:[],width:1080,height:1920}];
        else if(path==='/api/scenarios')json=[{key:'demo',name:'Проверка',description:'Проверка интерфейса',params:{},editable:false}];
        else if(path==='/api/status')json={devices:1,online:1,jobs:{},scrcpy:true};
        else if(path==='/api/run/preflight')json={devices:{'review-phone':{status:'ready'}},counts:{ready:1}};
        else if(path==='/api/run') {
          if(failRun){failRun=false;return route.fulfill({status:503,json:{detail:'review run unavailable'}});}
          json={jobs:[job],batch:job.batch};
        } else if(path==='/api/jobs')json=[job];
        else if(path==='/api/jobs/review-job') {
          if(failJob)return route.fulfill({status:503,json:{detail:'review report unavailable'}});
          json=job;
        } else if(path==='/api/schedules') {
          if(req.method()==='POST'){
            if(failSchedule){failSchedule=false;return route.fulfill({status:503,json:{detail:'review schedule unavailable'}});}
            const saved={...req.postDataJSON(),id:'review-schedule',enabled:true,scenario_name:'Проверка'};
            schedules.push(saved);json=saved;
          } else json=schedules;
        } else if(path==='/api/deviations')json={deviations:[]};
        else if(path.includes('/plan'))json={phones:[],working:true,window:{},totals:{}};
        else if(path.includes('/source'))return route.fulfill({body:'# fixture',contentType:'text/plain'});
        return route.fulfill({json});
      });
      const check = (ok, name, detail) => {checks.push({name,ok,detail});if(!ok)throw Error(name+': '+JSON.stringify(detail));};
      try {
        await page.goto('http://127.0.0.1:5176/frontend/#fleet');
        await page.reload();
        await page.waitForFunction(()=>S.devices.length===1 && S.scenarios.length===1);
        // Freeze background polls only after actual app bootstrap; all user actions remain real.
        await page.evaluate(()=>stopPolling());
        await page.locator('#view-fleet .fleet-more > summary').click();
        await page.locator('#groupRunBtn').click();
        await page.locator('.grun select').selectOption('demo');
        await page.waitForFunction(()=>document.querySelector('.grun select')._check);
        for(const value of ['0','1.5']){
          await page.locator('#rdRepeat').fill(value);
          await page.locator('#mActs .primary').click();
          check(await page.locator('#rdRepeat').getAttribute('aria-invalid')==='true','group invalid '+value);
          check(requests.filter(r=>r.path==='/api/run').length===0,'no run for '+value);
        }
        await page.locator('#rdRepeat').fill('1');
        failRun=false;
        await page.locator('#mActs .primary').click();
        await page.locator('#view-jobs.on').waitFor();
        check(requests.filter(r=>r.path==='/api/run').length===1,'group valid sends one run');
        failRun=true;
        // Discover the ordinary run entry from the fleet selection tray.
        await page.locator('.navbtn[data-view="fleet"]').click();
        await page.locator('#view-fleet button[onclick="selectAll(!S.selected.size)"]').click();
        await page.locator('#view-fleet button[onclick="openRunDialog()"]').click();
        await page.locator('#rdWho button').filter({hasText:'Все в сети'}).click();
        await page.waitForFunction(()=>!document.getElementById('rdGo').disabled);
        check(await page.locator('#rdGo').evaluate(e=>{const r=e.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth;}),'run submit fits viewport');
        await page.locator('#rdGo').click();
        await page.locator('#rdFormError').filter({hasText:'review run unavailable'}).waitFor();
        check(await page.locator('#modal').evaluate(e=>e.classList.contains('on')),'run error keeps form');
        await page.locator('#rdGo').click();
        await page.locator('#view-jobs.on').waitFor();
        check(requests.filter(r=>r.path==='/api/run').length===3,'ordinary run retry exactly two attempts after grouped success');
        // Discover simplified history menu and report details via visible controls.
        await page.locator('#view-jobs .runs-more > summary').click();
        check(await page.locator('#btnClearJobs').isVisible(),'history clear reachable via menu');
        check(await page.locator('#view-jobs a[href="/api/jobs/export.csv"]').isVisible(),'export reachable via menu');
        await page.locator('#view-jobs .runs-more > summary').click();
        await page.locator('#jobList .job').first().click();
        await page.locator('#jobLogEmpty button').waitFor();
        failJob=false;
        await page.locator('#jobLogEmpty button').click();
        await page.locator('#jobLogDetails > summary').click();
        check((await page.locator('#jobLog').innerText()).includes('review log line'),'report retry and disclosed log');
        check(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'jobs no page horizontal overflow');
        await page.screenshot({path:'artifacts/full-audit/run-review-jobs-'+width+'.png',fullPage:true});
        await page.locator('#jobSearch').fill('no-such-run');
        await page.locator('#jobFilterReset').click();
        check(await page.locator('#jobList .job').count()===1,'history filter reset restores job');
        await page.locator('.navbtn[data-view="scen"]').click();
        await page.locator('#view-scen button[onclick="showView(\'schedule\')"]').click();
        await page.locator('#schList button[onclick="schEdit()"]:visible').click();
        await page.locator('#schName').fill('Проверка смены');
        check(await page.locator('#schSave').evaluate(e=>{const r=e.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth;}),'schedule submit fits viewport');
        await page.locator('#schSave').click();
        await page.locator('#schFormError').filter({hasText:'review schedule unavailable'}).waitFor();
        check(await page.locator('#schSave').isEnabled(),'schedule failure unlocks save');
        await page.locator('#schSave').click();
        await page.waitForFunction(()=>!document.getElementById('modal').classList.contains('on'));
        check(schedules.length===1,'schedule retry creates exactly one schedule');
        check((await page.locator('#schList').innerText()).includes('Проверка смены'),'saved schedule visible');
        const geometry=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth}));
        check(geometry.scroll<=width,'schedule no page horizontal overflow',geometry);
        await page.screenshot({path:'artifacts/full-audit/run-review-schedule-'+width+'.png',fullPage:true});
      } catch(e) { checks.push({name:'flow stopped',ok:false,detail:e.message}); }
      results.push({width,checks,requests:requests.filter(r=>r.method!=='GET'),url:page.url(),body:(await page.locator('body').innerText()).slice(-3500)});
      await page.close();
    }
    return {results,errors};
  } finally {await context.close();}
}
