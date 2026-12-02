// Real Chromium layout/interaction regression with synthetic accounts only.
// Run: node backend/tests/browser/accounts_layout.js (no backend or live account writes).
const {chromium} = require('playwright-core');
const fs = require('node:fs/promises'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(__dirname, '../../..');
(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless:true});
  const page = await browser.newPage({viewport:{width:1160,height:850}, reducedMotion:'reduce'});
  const failures=[];
  const check=(ok,message)=>{if(!ok)failures.push(message)};
  const capture=process.env.ACCOUNT_LAYOUT_CAPTURE || 'after';
  await fs.mkdir(path.join(root,'output/playwright'),{recursive:true});
  const index=await fs.readFile(path.join(root,'frontend/index.html'),'utf8');
  const styles=[...index.matchAll(/<link rel="stylesheet" href="([^"]+)"/g)].map(match=>match[1]);
  try {
    await page.route('http://account-ui.test/**',async route=>{
      const file=new URL(route.request().url()).pathname;
      if(file==='/') return route.fulfill({contentType:'text/html',body:`<!doctype html><html lang="ru"><head><meta charset="utf-8">${styles.map(s=>`<link rel="stylesheet" href="/${s}">`).join('')}</head><body>
        <section id="view-accounts"><h1>Аккаунты · тестовые данные</h1><div class="acc-workspace"><div class="acc-master"><div id="accList"><ul class="acc-items"></ul></div></div><div class="acc-detail"></div></div></section>
        <div id="modal" class="modal" role="dialog" aria-modal="true" aria-labelledby="mTitle"><div class="sheet"><header class="mhead"><h2 id="mTitle"></h2><button onclick="closeModal()" aria-label="Закрыть">×</button></header><div class="mbody" id="mBody"></div><footer class="macts" id="mActs"></footer></div></div></body></html>`});
      const target=path.resolve(root,'frontend','.'+file);
      if(!target.startsWith(path.join(root,'frontend')+path.sep))return route.abort();
      try { return route.fulfill({body:await fs.readFile(target), contentType:file.endsWith('.css')?'text/css':file.endsWith('.woff2')?'font/woff2':file.endsWith('.svg')?'image/svg+xml':'text/javascript'}); }
      catch { return route.fulfill({status:404,body:''}); }
    });
    await page.goto('http://account-ui.test/');
    const strings=JSON.parse(await fs.readFile(path.join(root,'frontend/strings/ru.json'),'utf8'));
    await page.evaluate(strings=>{
      window.$=id=>document.getElementById(id);window.t=(key,values={})=>(strings[key]||key).replace(/\{(\w+)\}/g,(_,k)=>values[k]??'');
      window.esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
      window.PLATFORM_NAMES={vk:'VK',tg:'Telegram'};
      window.S={devicesLoaded:true,hidden:new Set(),view:'accounts',devices:[
        {serial:'fixture-1',name:'Телефон 1 — основной рабочий',group:'Основная группа для проверки длинных названий',online:true},
        {serial:'fixture-2',name:'Телефон 2',group:'Вечерняя смена',online:true},
        {serial:'fixture-3',name:'Телефон 3',group:'Резерв',online:false}]};
      window.setInterval=()=>0;
      window.modalSheet=(...classes)=>{$('modal').querySelector('.sheet').className=['sheet',...classes].join(' ')};
      window.openModal=()=>{$('modal').classList.add('on');$('accPhoneSearch')?.focus()};
      window.closeModal=()=>{$('modal').classList.remove('on')};
      window.armConfirm=button=>{if(button.dataset.armed)return true;button.dataset.armed='true';return false};
    },strings);
    await page.addScriptTag({url:'http://account-ui.test/js/accounts.js'});
    await page.evaluate(()=>{
      ACC.items=[{id:'fixture-account',platform:'vk',login:'very.long.account.name.for.layout@example.test',serial:'fixture-1',status:'active',proxy:''},
        {id:'fixture-other',platform:'vk',login:'another.test.account',serial:'fixture-2',status:'login',proxy:''}];
      ACC.active='fixture-account';document.querySelector('.acc-items').innerHTML=ACC.items.map(accRowHtml).join('');
      window.bindingCalls=[];accBind=(id,serial)=>bindingCalls.push({id,serial});
    });
    await page.evaluate(()=>document.fonts.ready);
    const row=page.locator('.acc-item-open').first();
    const geometry=()=>row.evaluate(el=>({display:getComputedStyle(el).display,box:el.getBoundingClientRect().toJSON(),children:[...el.children].map(c=>c.getBoundingClientRect().toJSON())}));
    await page.mouse.move(1100,800);const before=await geometry();await row.hover();const after=await geometry();
    check(before.display===after.display && JSON.stringify(before.children)===JSON.stringify(after.children),'account row changes layout on hover at 1160px');
    await page.screenshot({path:path.join(root,`output/playwright/accounts-row-${capture}-1160.png`)});
    await page.evaluate(()=>accPickPhone('fixture-account'));
    await page.screenshot({path:path.join(root,`output/playwright/accounts-picker-${capture}-1160.png`)});
    check(await page.locator('.acc-phone-pick button').count()===3,'three available phones are visible');
    check(await page.locator('.acc-phone-context button').count()===1,'the current phone has a clear unbind action');
    check(await page.locator('#mActs button').count()===0,'the header cross needs no duplicate footer action');
    check(await page.locator('#mBody').innerText().then(x=>x.includes('Телефон 1 — основной рабочий')),'current assignment is missing');
    await page.locator('#accPhoneSearch').fill('вечерняя');
    check(await page.locator('[data-phone-search]:visible').count()===1,'phone search did not filter by group');
    const duplicate=page.locator('[data-phone-search]:visible');await duplicate.click();
    check(await page.evaluate(()=>bindingCalls.length)===0,'duplicate assignment skipped confirmation');
    await duplicate.click();check(await page.evaluate(()=>bindingCalls[0]?.serial)==='fixture-2','confirmed choice assigned the wrong phone');
    await page.evaluate(()=>accPickPhone('fixture-account'));
    await page.locator('#accPhoneSearch').fill('нет совпадений');check(await page.locator('#accPhoneEmpty').isVisible(),'empty search has no feedback');
    const unlink=page.locator('.acc-phone-context button').filter({hasText:'Без телефона'});
    if(await unlink.count()){await unlink.click();check(await page.evaluate(()=>bindingCalls.at(-1)?.serial)==='','unlink changed binding semantics');}
    for(const width of [390,760,1160]){
      await page.setViewportSize({width,height:850});await page.evaluate(()=>accPickPhone('fixture-account'));
      check(await page.locator('.sheet').evaluate(el=>el.scrollWidth<=el.clientWidth),'dialog overflows at '+width);
      check(await page.locator('.acc-phone-pick').evaluate(el=>el.scrollWidth<=el.clientWidth),'phone list overflows at '+width);
      const overlap=await page.locator('[data-phone-search]').first().evaluate(el=>{
        const name=el.querySelector('b').getBoundingClientRect(),hint=el.querySelector('.acc-hint').getBoundingClientRect();
        return hint.width && hint.top<name.bottom-1 && hint.left<name.right && hint.right>name.left;
      });check(!overlap,'phone name/group overlap at '+width);
      if(width===390)await page.screenshot({path:path.join(root,`output/playwright/accounts-picker-${capture}-390.png`)});
    }
    await page.evaluate(()=>{
      closeModal();
      const view=document.getElementById('view-accounts');
      Object.assign(view.style,{display:'flex',flexDirection:'column',height:'850px'});
      document.querySelector('.acc-detail').innerHTML='<div class="acc-detail-empty"><h2>Откройте аккаунт</h2><p>Выберите аккаунт в списке.</p></div>';
    });
    const empty=await page.locator('.acc-detail-empty').evaluate(el=>{
      const parent=el.parentElement.getBoundingClientRect(),box=el.getBoundingClientRect();
      return {delta:Math.abs((parent.top+parent.bottom-box.top-box.bottom)/2),parent:parent.height};
    });
    check(empty.parent>300&&empty.delta<8,'empty account detail is not vertically centred');
    await page.screenshot({path:path.join(root,`output/playwright/accounts-empty-${capture}-1160.png`)});
    assert.deepEqual(failures,[]);
    console.log('Account layout: hover stability; phone search, empty state, duplicate confirmation and unlink; 390/760/1160 overflow checks passed.');
  } finally {await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
