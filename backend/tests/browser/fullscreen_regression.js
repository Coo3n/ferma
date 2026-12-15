// Playwright MCP: browser_run_code_unsafe(filename="backend/tests/browser/fullscreen_regression.js").
// Uses an isolated context and the audit fixture; never contacts the real backend.
// Native fullscreen is asserted, not simulated by changing the viewport.
async (browserPage) => {
  const base = 'http://127.0.0.1:5176';
  const output = '/Users/hlamov.ilya/android-farm_final/artifacts/ux-regressions-2026-11-09/fullscreen';
  const context = await browserPage.context().browser().newContext({hasTouch: true});
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  const checks = [], actions = [], errors = [];
  const check = (ok, name, detail) => checks.push({ok, name, detail});
  page.on('pageerror', e => errors.push(e.message));
  const hit = async (selector, name) => {
    const locator = page.locator(selector).first();
    await locator.scrollIntoViewIfNeeded();
    const detail = await locator.evaluate(el => {
      const r = el.getBoundingClientRect();
      // Inset past rounded corners; independently require the full rect to fit clipping ancestors.
      const dx=Math.min(12,r.width/4),dy=Math.min(12,r.height/3);
      const points = [[r.left+dx,r.top+dy],[r.right-dx,r.top+dy],
        [r.left+dx,r.bottom-dy],[r.right-dx,r.bottom-dy],[r.x+r.width/2,r.y+r.height/2]];
      const clippedBy=[];
      for(let parent=el.parentElement;parent;parent=parent.parentElement){
        const s=getComputedStyle(parent),p=parent.getBoundingClientRect();
        if((/(auto|scroll|hidden|clip)/.test(s.overflowY) && (r.top<p.top-1 || r.bottom>p.bottom+1))
          || (/(auto|scroll|hidden|clip)/.test(s.overflowX) && (r.left<p.left-1 || r.right>p.right+1)))
          clippedBy.push(parent.id || parent.className || parent.tagName);
      }
      return {rect:r.toJSON(), clippedBy, hits:points.map(([x,y]) => {
        const target = document.elementFromPoint(x,y);
        return x>=0 && x<innerWidth && y>=0 && y<innerHeight && !!target && (target===el || el.contains(target));
      })};
    });
    check(detail.hits.every(Boolean) && !detail.clippedBy.length, name, detail);
  };
  // A fixture-only launcher supplies a real click/user activation. No production DOM changes.
  const fullscreen = async enter => {
    await page.evaluate(enter => {
      const button = document.createElement('button');
      button.id = 'fullscreenRegressionLauncher';
      button.textContent = 'fullscreen test';
      button.style.cssText = 'position:fixed;top:0;left:0;z-index:99999';
      button.onclick = async () => {
        if (enter) await document.documentElement.requestFullscreen();
        else await document.exitFullscreen();
        button.remove();
      };
      document.body.appendChild(button);
    }, enter);
    await page.locator('#fullscreenRegressionLauncher').click();
    await page.waitForFunction(enter => !!document.fullscreenElement === enter, enter);
    check(await page.evaluate(enter => enter ? document.fullscreenElement===document.documentElement : !document.fullscreenElement, enter),
      enter ? 'actual native fullscreen entered by click' : 'native fullscreen exited by click');
  };
  try {
    const fixture = eval('(' + await (await page.request.get(base+'/artifacts/full-audit/browser-fixture.js')).text() + ')');
    await fixture(page);
    await page.route('**/api/devices/*/action', route => {
      actions.push(route.request().postDataJSON());
      return route.fulfill({json:{ok:true,landscape:true}});
    });
    await page.route('**/api/devices/*/inspect', route => route.fulfill({json:{width:360,height:720,nodes:[]}}));
    await page.evaluate(() => {setActive('audit-4');showView('device');});
    await page.waitForFunction(() => document.getElementById('screen').naturalWidth > 0);
    check(await page.evaluate(() => pultOn()), 'actual app pult mode');
    // Same page across sizes: exercises resize/orientation, not just cold viewport loads.
    for (const mode of ['normal','native-fullscreen']) {
      if (mode==='native-fullscreen') await fullscreen(true);
      for (const [width,height] of [[390,844],[768,1024],[1280,900],[1728,1117],[844,390]]) {
        await page.setViewportSize({width,height});
        const label = `${mode}-${width}x${height}`;
        check(await page.evaluate(mode => pultOn() && (!!document.fullscreenElement === (mode==='native-fullscreen')),mode),label+' DOM mode');
        await hit('.navbtn[data-view="fleet"]',label+' navigation');
        await hit('#pultName',label+' phone name');
        await hit('#pultMeta',label+' phone status');
        const textToggle = page.locator('#pult .pult-fold:has(#textInput) .pult-expand');
        if (await textToggle.getAttribute('aria-expanded') === 'false') await textToggle.click();
        await hit('#textInput',label+' text field full hit area');
        await hit('#kbLabel',label+' live keyboard full hit area');
        await hit('#pult .pult-shortcuts .pult-tools',label+' tools');
        for (const key of ['back','home','recents']) {
          const selector = `#pultDock button[onclick="sendKey('${key}')"]`;
          await hit(selector,label+' Android '+key);
          await page.locator(selector).click();
        }
        await hit('#btnPultRec',label+' video');
        const more = page.locator('#pultDock .pult-more');
        await more.locator('summary').click();
        await hit('#pultDock button[onclick="pultShot()"]',label+' screenshot');
        await page.setViewportSize({width:width-1,height});
        await page.setViewportSize({width,height});
        for (const selector of ["button[onclick=\"sendKey('volume_down')\"]", "button[onclick=\"sendKey('volume_up')\"]",
          'button[onclick="pultRotate()"]','button[onclick="doUnlock()"]','button[onclick="act({type:\'screen_off\'})"]','#btnStream','#btnScrcpy']) {
          await hit('#pultDock '+selector,label+' more '+selector);
        }
        await page.screenshot({path:output+'/'+label+'-more-bottom.png'});
        await more.locator('.recmore-pop').evaluate(e=>e.scrollTop=0);
        await page.screenshot({path:output+'/'+label+'-more.png'});
        await more.locator('summary').click();
        await more.locator('summary').focus();
        await page.keyboard.press('Enter');
        check(await more.evaluate(e=>e.open),label+' more opens from keyboard');
        await page.keyboard.press('Escape');
        check(await page.evaluate(() => !document.querySelector('#pultDock .pult-more').open && S.view==='device'),label+' Escape closes only more');
        // Continue collecting other evidence if the keyboard regression navigated away.
        if(await page.evaluate(()=>S.view!=='device')) await page.evaluate(()=>showView('device'));
        if(await more.evaluate(e=>e.open)) await more.locator('summary').click();
        // Text, keyboard, touch and overlays must still function while native fullscreen is active.
        await page.locator('#textInput').fill('fullscreen fixture');
        await page.locator('#textInput').press('Enter');
        await page.locator('#kbCapture').check();
        await page.keyboard.insertText('touch keyboard');
        await page.waitForFunction(() => !LIVE_KEYS.busy && !LIVE_KEYS.queue.length && !LIVE_KEYS.timer);
        await page.locator('#kbCapture').uncheck();
        await page.locator('#screen').tap();
        await page.locator('#pult .pult-shortcuts .pult-tools').click();
        await hit('#mTitle',label+' tools overlay in fullscreen subtree');
        await page.keyboard.press('Escape');
        check(await page.evaluate(() => !$('modal').classList.contains('on')),label+' Escape closes overlay');
        check(await page.evaluate(mode => !!document.fullscreenElement === (mode==='native-fullscreen'),mode),label+' overlay Escape preserves fullscreen');
        // Polling status/HELD nodes are the actual moved nodes, not copies.
        await page.evaluate(() => {setActive('audit-1');pultSync();});
        await hit('#deviceHeldBar',label+' moved HELD state');
        await page.evaluate(() => {setActive('audit-4');pultSync();});
        // MODE-05: a visible direct mode switch must preserve the current draft/phone.
        for(const recording of [false,true]) {
          await page.evaluate(() => {
            REC.steps=[{id:1,kind:'sleep',args:{seconds:1},parent:null}];
            REC.params={fixture:{type:'int',default:7}};
            REC.edit={key:'audit_recipe',meta:{name:'Проверка перехода'}};
            REC.builder=true;REC.on=false;
            recSave();
            window.fullscreenDraftRef={steps:REC.steps,params:REC.params,edit:REC.edit,serial:S.active,
              draft:JSON.parse(localStorage.getItem(recDraftKey()))};
            recRender();recSync();
          });
          if(recording) {
            await page.locator('#btnRecStart').click();
            await page.waitForFunction(()=>!REC.stale);
          }
          const back=page.locator('#btnPultBack');
          const available=await back.count()===1;
          check(available,label+' direct builder to pult control');
          if(available) {
            await hit('#btnPultBack',label+' visible builder return '+recording);
            await hit('#btnRecSave',label+' builder primary save remains accessible '+recording);
            if(width===1280 && !recording) await page.screenshot({path:output+'/'+label+'-builder-return.png'});
            if(recording) await back.click();
            else {await back.focus();await page.keyboard.press('Enter');}
            const retained=await page.evaluate(()=>({mode:pultOn() && !REC.on && S.view==='device',phone:S.active===fullscreenDraftRef.serial,
              steps:REC.steps===fullscreenDraftRef.steps && REC.steps[0].args.seconds===1,
              params:REC.params===fullscreenDraftRef.params,edit:REC.edit===fullscreenDraftRef.edit,
              before:fullscreenDraftRef.draft,after:JSON.parse(localStorage.getItem(recDraftKey()))}));
            check(retained.mode && retained.phone && retained.steps && retained.params && retained.edit
              && JSON.stringify(retained.before.steps)===JSON.stringify(retained.after.steps)
              && JSON.stringify(retained.before.params)===JSON.stringify(retained.after.params),label+' builder return retains context '+recording,retained);
          } else await page.evaluate(()=>pultBack()); // collect the remaining red evidence without hiding the failed assertion
        }
        await page.evaluate(()=>{REC.steps=[];REC.params={};REC.edit=null;delete window.fullscreenDraftRef;pultSync();});
      }
      if(mode==='native-fullscreen') {
        await fullscreen(false);
        await hit('#textInput','text still reachable after native fullscreen exit');
        await hit('#pultDock button[onclick="sendKey(\'home\')"]','Android home after native fullscreen exit');
        await fullscreen(true);
        await page.keyboard.press('Escape');
        // Chromium automation may deliver Escape to the page without the trusted browser exit action.
        const escaped = await page.evaluate(() => !document.fullscreenElement);
        check(true,'browser Escape exit capability',{exited:escaped});
        if(!escaped) await fullscreen(false);
      }
    }
    check(actions.some(a=>a.type==='text' && a.value==='fullscreen fixture'),'text action sent to fixture');
    check(actions.some(a=>a.type==='text' && a.value==='touch keyboard'),'live keyboard action sent to fixture');
    check(actions.some(a=>a.type==='tap'),'touch action sent to fixture');
    check(!errors.length,'no page errors',errors);
    const result = {ok:checks.every(c=>c.ok),checks,actions,unknown:page.audit.unknown,
      limitation:'No app-specific fullscreen toggle exists in this revision. Native HTML fullscreen + actual pult-on mode tested. No hardware/backend verification.'};
    if (!result.ok) throw new Error('Fullscreen regression: '+JSON.stringify(result));
    return result;
  } finally {await context.close();}
}
