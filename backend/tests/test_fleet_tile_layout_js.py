"""Fleet tile hierarchy at desktop and narrow viewport widths."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]
PLAYWRIGHT = next((p for p in Path.home().glob('.npm/_npx/*/node_modules/playwright-core')
                   if (p / 'package.json').exists()), None)


def test_fleet_tile_layout():
    script = r"""
const fs = require('fs');
const {chromium} = require(process.argv[2]);
const root = process.argv[1];
const fleet = fs.readFileSync(root + '/frontend/js/fleet.js', 'utf8');
const devices = fs.readFileSync(root + '/frontend/js/devices.js', 'utf8');
function fn(source, name) {
  const start = source.indexOf('function ' + name + '(');
  if (start < 0) throw Error('missing ' + name);
  return source.slice(start, source.indexOf('\n}', start) + 2);
}
(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true});
  try {
    for (const width of [1676, 1160, 390]) {
      const page = await browser.newPage({viewport: {width, height: 900}});
      await page.setContent('<div class="tiles" id="fleet"></div>');
      for (const css of ['design/tokens.css', 'css/base.css', 'css/fleet.css', 'css/bulk.css', 'css/desk-fleet.css'])
        await page.addStyleTag({path: root + '/frontend/' + css});
      const setup = `var S={selected:new Set(),hidden:new Set(),active:null,jobs:[{serial:'E',status:'held'}]}, MARQUEE={justDone:false};
        var PLATFORM_NAMES={tiktok:'TikTok'}, BATTERY_LOW=20, BATTERY_MID=45, OFFLINE_GRACE_POLLS=2;
        function esc(x){return String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;')}
        function setText(n,x){n.textContent=x} function t(x){return x}
        function thumbArm(){} function thumbStop(){} function setHref(n,x){if(n)n.setAttribute('href',x)}
        function fleetAvailable(d){return d.online && !d.busy_job}
        function tileScreenState(){} function openDevice(){} function toggleSel(){} function renderFleet(){}
        function selectRange(){} function deviceInfo(){} function tileEdit(){} function fleetShowTag(){}`;
      const names = ['tileAccountFlag','tileCreate','tileName','tileUpdate','statusWord','tileStatusWord','tileLabels','tileMetrics'];
      await page.addScriptTag({content: setup + '\n' + fn(devices,'deviceHeld') + '\n' + fn(devices,'statusClass') + '\n' + names.map(n => fn(fleet,n)).join('\n')});
      const rows = await page.evaluate(() => {
        const base = {online:true,android:14,battery:75,temperature:25,charging:false,
          transport:'usb',warnings:[],accounts:[],group:'',tags:[],busy_job:null};
        const cases = [
          {serial:'A',name:'Телефон 1'},
          {serial:'B',name:'Очень длинное имя телефона 2',group:'Группа для проверки длинного имени',tags:['длинный-тег-проверки','второй','третий'],accounts:[{status:'banned',platform:'tiktok'}]},
          {serial:'C',name:'Телефон 3',warnings:['Требуется внимание'],group:'Группа',tags:['тег']},
          {serial:'D',name:'Телефон 4',online:false,accounts:[{status:'login',platform:'tiktok'}]},
          {serial:'E',name:'Телефон 5',busy_job:'job',accounts:[{status:'login',platform:'tiktok'}]},
          {serial:'F',name:'Телефон 6',tags:['рабочий']},
          {serial:'G',name:'Телефон 7',group:'Группа'}
        ];
        const tiles = cases.map(item => {
          const d = {...base,...item}; const el = tileCreate(d.serial);
          document.getElementById('fleet').append(el); tileUpdate(el,d,false);
          return el;
        });
        return tiles.map(el => {
          const rect = x => {const r=x.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right}};
          return {height:rect(el).h,top:rect(el.querySelector('.top')).y,
            state:el.querySelector('.state')?.textContent?.trim(),
            stateClipped:el.querySelector('.state-text')?.scrollWidth > el.querySelector('.state-text')?.clientWidth + 1,
            stateBox:el.querySelector('.state') ? rect(el.querySelector('.state')) : null,
            accountBox:el.querySelector('.accflag:not([hidden])') ? rect(el.querySelector('.accflag')) : null,
            accountClipped:!!el.querySelector('.accflag:not([hidden])') && el.querySelector('.accflag').scrollWidth > el.querySelector('.accflag').clientWidth + 1,
            labels:rect(el.querySelector('.device-labels')),
            group:el.querySelector('.device-group') ? rect(el.querySelector('.device-group')) : null,
            metrics:rect(el.querySelector('.metrics')),
            tags:el.querySelector('.tags') ? rect(el.querySelector('.tags')) : null,
            alert:el.querySelector('.alert:not([hidden])') ? rect(el.querySelector('.alert')) : null,
            cap:rect(el.querySelector('.cap'))};
        });
      });
      if (new Set(rows.map(r => r.height)).size !== 1) throw Error(width + ': unequal card heights ' + JSON.stringify(rows));
      for (const r of rows) {
        if (!r.state || !r.stateBox || r.stateBox.w < 35 || r.stateClipped) throw Error(width + ': hidden state ' + JSON.stringify(r));
        if (r.accountBox && (r.accountBox.w < 40 || r.accountBox.right > r.cap.right + 1 || r.accountClipped)) throw Error(width + ': clipped account ' + JSON.stringify(r));
        if (r.accountBox && Math.abs((r.accountBox.y + r.accountBox.h/2) - (r.stateBox.y + r.stateBox.h/2)) > 2)
          throw Error(width + ': account badge wraps below state ' + JSON.stringify(r));
        if (r.tags && r.tags.right > r.cap.right + 1) throw Error(width + ': overflowing tags ' + JSON.stringify(r));
        if (r.group && r.tags && Math.abs(r.group.y - r.tags.y) > 2) throw Error(width + ': group and tag drift apart ' + JSON.stringify(r));
        const lastMeta = Math.max(r.stateBox.y + r.stateBox.h, ...[r.accountBox,r.group,r.tags].filter(Boolean).map(x => x.y + x.h));
        if (r.metrics.y - lastMeta > 12) throw Error(width + ': empty rows before metrics ' + JSON.stringify(r));
        if (r.alert && r.alert.y - (r.metrics.y + r.metrics.h) > 12) throw Error(width + ': empty row before warning ' + JSON.stringify(r));
      }
      const onlineMetrics = rows.filter(r => r.metrics.h > 0).map(r => r.metrics.y - r.cap.y);
      if (Math.max(...onlineMetrics) - Math.min(...onlineMetrics) > 36)
        throw Error(width + ': charge/connection metrics drift down across cards ' + JSON.stringify(rows));
      await page.evaluate(() => {document.getElementById('fleet').dataset.density = 'm'});
      const mediumBadges = await page.evaluate(() => [...document.querySelectorAll('.tile .accflag:not([hidden])')].map(badge => {
        const chip = badge.getBoundingClientRect(), cap = badge.closest('.cap').getBoundingClientRect();
        return {right:chip.right,capRight:cap.right,width:chip.width};
      }));
      if (mediumBadges.some(row => row.right > row.capRight + 1 || row.width < 28))
        throw Error(width + ': medium tile account badge escapes card ' + JSON.stringify(mediumBadges));
      await page.evaluate(() => {document.getElementById('fleet').dataset.density = 'l'});
      if (process.env.FLEET_SCREENSHOT_DIR) await page.screenshot({path: process.env.FLEET_SCREENSHOT_DIR + '/fleet-' + width + '.png', fullPage: true});
      await page.close();
    }
  } finally { await browser.close(); }
})().catch(e => {console.error(e);process.exit(1)});
"""
    if not PLAYWRIGHT:
        pytest.skip('playwright-core is not installed')
    out = subprocess.run([require_node(), "-e", script, str(ROOT), str(PLAYWRIGHT)], capture_output=True, text=True)
    if out.returncode and ('Operation not permitted' in out.stderr or 'kill EPERM' in out.stderr):
        pytest.skip('browser launch is blocked by the process sandbox')
    assert out.returncode == 0, out.stderr
