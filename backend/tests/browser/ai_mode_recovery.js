async original => {
  const checks = [];
  const fixture = await (await original.request.get('http://127.0.0.1:5176/artifacts/full-audit/browser-fixture.js')).text();
  for (const width of [390, 768, 1280, 1728]) {
    const context = await original.context().browser().newContext({viewport:{width,height:900}});
    const page = await context.newPage();
    const expect = (ok, message) => { if (!ok) throw Error(width + ': ' + message); checks.push({width,message}); };
    try {
      await eval('(' + fixture + ')')(page);
      await page.route('**/api/recorder/presets', route => route.fulfill({json:[
        {key:'home',name:'Домой',description:'На главный экран',group:'system',steps:[{kind:'key',args:{name:'home'}}],inputs:[]}
      ]}));
      await page.route(/\/api\/ai\/runs(?:\/|\?|$)/, route => route.fulfill({json: new URL(route.request().url()).pathname.endsWith('/mode-run')
        ? {run_id:'mode-run',status:'passed',timeline:[]} : {runs:[]}}));
      await page.reload();
      await page.waitForFunction(() => window.S?.devicesLoaded);
      await page.evaluate(() => stopPolling());
      await page.locator('.navbtn[data-view="scen"]').click();
      await page.getByRole('button', {name:'Изменить шаги',exact:true}).click();
      await page.locator('#mBody .phone-pick button').filter({has:page.getByText('Телефон 4', {exact:true})}).click();
      await page.locator('#view-device button[onclick="recLibOpen()"]').click();
      await page.locator('#addChip-system').click();
      expect(await page.locator('#addChip-system').evaluate(el => el.getAttribute('aria-selected') === 'true'
        && getComputedStyle(el,'::after').content !== 'none'), 'selected category has visible indicator');
      await page.keyboard.press('Escape');
      await page.locator('.navbtn[data-view="scen"]').click();
      await page.locator('#btnScenRecord').click();
      await page.locator('#mBody button[onclick="scenarioCreateChoose(\'ai\')"]').click();
      // Seed a server-owned active run; generation and Android execution are not exercised here.
      await page.evaluate(() => {
        Object.assign(W,{dirty:false,saved:true,key:'audit_recipe',steps:[{kind:'sleep',args:{seconds:1}}],
          stage:2,run:{run_id:'mode-run',status:'running'}});
        aiRender(); aiPollStart();
      });
      await page.locator('#aiWiz [data-act="close"]').click();
      await page.locator('#btnScenRecord').click();
      await page.locator('#mBody button[onclick="scenarioCreateChoose(\'ai\')"]').click();
      await page.waitForFunction(() => W.run?.status === 'passed', {}, {timeout:8000}).catch(async error => {
        throw Error(width + ': AI resume state ' + JSON.stringify(await page.evaluate(() => ({poll:W.poll,open:W.open,
          stage:W.stage,run:W.run,runMsg:W.runMsg}))) + ' ' + error.message);
      });
      expect(await page.evaluate(() => W.open && W.run.status === 'passed'), 'reopened run reaches fresh server status without stage click');
      await page.locator('#aiWiz [data-act="stage"][data-i="1"]').first().click();
      await page.locator('#aiWiz [data-act="del"]').click();
      let prompts = 0;
      page.on('dialog', async dialog => { prompts++; await dialog.dismiss(); });
      await page.locator('#aiWiz [data-act="close"]').click();
      expect(prompts === 1 && await page.evaluate(() => W.open && W.dirty && W.steps.length === 0),
        'cancel protects a dirty draft after its final step is removed');
    } finally { await context.close(); }
  }
  return {checks};
}
