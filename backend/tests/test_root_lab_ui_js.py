"""Headless browser, simulated REST responses; no running farm needed."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.parametrize("width", [1280, 1728])
def test_root_lab_preview_confirm_and_no_replay(tmp_path, width):
    root = Path(__file__).resolve().parents[2] / "frontend"
    chrome = next((p for p in (shutil.which("chromium"), shutil.which("google-chrome"),
                               "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
                   if p and Path(p).exists()), None)
    if not chrome:
        pytest.skip("Chrome/Chromium required")
    page = tmp_path / "panel.html"
    strings = json.loads((root / "strings/ru.json").read_text())
    page.write_text("""<!doctype html><meta charset="utf-8"><style>""" +
                    (root / "design/tokens.css").read_text() + (root / "css/lab-snapshots.css").read_text()
                    + (root / "css/root-lab.css").read_text() + """</style>
    <div id="modal" class="on"><div id="zonePanel" style="width:440px"><div id="rootLab"></div></div></div>
    <output id="result"></output><script>
    const STRINGS=""" + json.dumps({k: v for k, v in strings.items() if k.startswith("root.")}) + """;
    const t=k=>STRINGS[k]||k, esc=s=>String(s);
    const calls=[], lookups=[], host=document.querySelector('#rootLab');
    let state={state:'pending', terminal:true, feature_flags:{avd:true,adb_root:false},
      root_status:'missing', baseline_status:'mismatch', baseline_diff:['adb_uid','boot'],
      capability:{auto_root:{available:false,reason_code:'device_root_provider_disabled'},
        masking:{available:false,reason_code:'provider_absent_root_hiding'}},
      trigger:'reconnect', points:[], warnings:[],
      reason_codes:['baseline_missing','adb_scope_only']};
    async function post(url,b) {
      if(url.endsWith('/status')) {lookups.push(b);return state;}
      calls.push(b);
      state={...state,job_id:'job-'+calls.length,request_id:b.request_id,action:'snapshot',state:b.dry_run?'preview':'snapshot_saved',
             identity_digest:'a'.repeat(64),preview_id:'test',preview_expires_at:Date.now()/1000+120};
      if(!b.dry_run)throw Error('lost response');
      return state;
    }
    async function api(){return {events:[],commands:[],event_cursor:0};}
    """ + (root / "js/root-lab.js").read_text() + """
    (async()=>{
      const delay=()=>new Promise(r=>setTimeout(r,40));
      const get=s=>host.querySelector(s);
      rootLab.mount(host,{serial:'emulator-5554',lab_only:true});
      get('details').open=true; await delay();
      if(!host.textContent.includes('не проверяется')||!host.textContent.includes('не реализована'))throw Error('scope');
      if(!host.textContent.includes('переподключения')||!host.textContent.includes('UID ADB')||
         !host.textContent.includes('идентификатор загрузки'))throw Error('missing evidence');
      const auto=get('[data-action="auto-root"]');
      if(!auto.disabled||auto.hidden||!auto.title.includes('выключен'))throw Error('flag');
      if(!get('[data-mask]').disabled||!get('[data-mask]').title.includes('провайдера'))throw Error('mask');
       if(!get('[data-action="preview"]'))throw Error('preview button');
       if(!get('[role="alert"]').textContent.includes('Эталон отсутствует')||
          !get('[role="alert"]').textContent.includes('только для ADB'))throw Error('RU reason codes');
      get('[data-action="snapshot"]').click();await delay();
      if(!calls[0].dry_run||calls[0].confirm||!get('[data-apply]').disabled)throw Error('preview');
      get('input[type=checkbox]').click();get('[data-apply]').click();await delay();
      if(!calls[1].confirm||calls[1].dry_run||calls[1].preview_id!=='test')throw Error('consent');
      if(!lookups.some(b=>b.request_id===calls[1].request_id))throw Error('lost request id');
      get('details').open=false;await delay();get('details').open=true;await delay();
      if(calls.length!==2||host.scrollWidth>host.clientWidth)throw Error('replay/overflow');
      const n=lookups.length;
      await new Promise(r=>setTimeout(r,2100));
      if(n!==lookups.length)throw Error('poll after terminal');
      state.terminal=false;
      get('[data-refresh]').click();await delay();
      get('details').open=false;
      await new Promise(r=>setTimeout(r,2100));
      if(lookups.length!==n+1)throw Error('poll after close');
      document.querySelector('output').textContent='passed';
    })().catch(e=>document.querySelector('output').textContent=e.message);
    </script>""", encoding="utf8")
    out = subprocess.run([chrome, "--headless", "--no-first-run", "--disable-background-networking",
                          "--disable-gpu", "--user-data-dir=" + str(tmp_path / "profile"),
                          f"--window-size={width},860", "--virtual-time-budget=5500", "--dump-dom",
                          page.as_uri()], capture_output=True, timeout=30, text=True, check=True)
    assert '<output id="result">passed</output>' in out.stdout, out.stdout.split("<output")[-1][:160]


@pytest.mark.parametrize("panel_width", [360, 720])
def test_root_lab_physical_confirmation_and_lazy_polling(tmp_path, panel_width):
    root = Path(__file__).resolve().parents[2] / "frontend"
    chrome = next((p for p in (shutil.which("chromium"), shutil.which("google-chrome"),
                               "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
                   if p and Path(p).exists()), None)
    if not chrome:
        pytest.skip("Chrome/Chromium required")
    strings = json.loads((root / "strings/ru.json").read_text())
    page = tmp_path / "panel.html"
    page.write_text("""<!doctype html><meta charset="utf-8"><style>""" +
                    (root / "design/tokens.css").read_text() + (root / "css/lab-snapshots.css").read_text()
                    + (root / "css/root-lab.css").read_text() + """</style>
    <div id="modal" class="on"><div id="zonePanel" style="width:""" + str(panel_width) + """px">
    <div id="rootLab"></div></div></div><output id="result"></output><script>
    const STRINGS=""" + json.dumps({k: v for k, v in strings.items() if k.startswith("root.")}) + """;
    const t=k=>STRINGS[k]||k;
    const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const host=document.querySelector('#rootLab'), calls=[], lookups=[], logs=[];
    let response, failLogs=false;
    let state={state:'verified_root_via_su',terminal:true,job_id:'initial',event_cursor:5,
      adb_root_status:'verified_su_scope',adb_uid:2000,baseline_status:'matching',
      app_root_status:'not_checked_provider_absent',mask_status:'not_checked',
      feature_flags:{avd:false,adb_root:true},snapshot_ids:{baseline:'point'},
      identity_summary:{build_id:'B1',build_type:'userdebug'},identity_digest:'a'.repeat(64),
      points:[{id:'point',role:'baseline',created_at:1,rollback_allowed:true}],
      capability:{auto_root:{available:true,provider:'magisk_su'},
        masking:{available:true,provider:'magisk_denylist'}},warnings:[],reason_codes:[]};
    async function post(url,b) {
      if(url.endsWith('/status')){lookups.push(b);return state;}
      calls.push({url,b});
      if(response)return response;
      state={...state,job_id:'job-'+calls.length,action:url.split('/').pop(),
        state:b.dry_run?'preview':'mask_verified',terminal:true,event_cursor:6,
        preview_id:'preview',preview_expires_at:Date.now()/1000+120};
      return state;
    }
    async function api(url){
      logs.push(url);
      if(failLogs)throw Error('log network failure');
      return {events:[{id_sequence:6}],commands:[{command_id:'cmd',started_at:1,finished_at:2,
        result_state:'ok',argv_json:'["adb","-s","phone","shell","id","-u"]',
        stdout_bounded:'<img src=x onerror=alert(1)>',stderr_bounded:'',timeout_ms:6000,
        exit_code_if_known:0,ambiguity_flag:0}],event_cursor:6};
    }
    """ + (root / "js/root-lab.js").read_text() + """
    (async()=>{
      const delay=()=>new Promise(r=>setTimeout(r,40)), get=s=>host.querySelector(s);
      const visible=el=>!!el.getClientRects().length;
      rootLab.mount(host,{serial:'phone',lab_only:true,name:'Lab phone'});
      get('details').open=true;await delay();
      if(logs.length)throw Error('closed logs requested');
      if(get('[data-masking]').textContent!==t('root.reason_mask_status_unverified'))throw Error('fake masking success');
      const option=get('select').firstChild;
      get('[data-refresh]').click();await delay();
      if(get('select').firstChild!==option)throw Error('unchanged options rebuilt');
      get('[data-action="mask"]').click();await delay();
      if(!visible(get('[data-confirm]')))throw Error('physical confirmation hidden');
      get('input[type=checkbox]').click();
      if(get('[data-apply]').disabled)throw Error('physical apply disabled');
      const logPanel=get('[data-log]');
      if(!logPanel)throw Error('log disclosure missing');
      logPanel.open=true;await delay();
      if(logs.length!==1||get('pre').querySelector('img')||!get('pre').textContent.includes('<img'))
        throw Error('lazy/safe log rendering');
      get('[data-refresh]').click();await delay();
      if(logs.length!==1)throw Error('unchanged log cursor fetched again');
      state={...state,terminal:false,state:'waiting_for_device',event_cursor:7};
      failLogs=true;
      get('[data-refresh]').click();await delay();
      const n=lookups.length;
      await new Promise(r=>setTimeout(r,2100));
      if(lookups.length<=n)throw Error('log failure stopped status polling');
      get('details').open=false;await delay();
      state={...state,terminal:true};
      get('details').open=true;await delay();
      response=new Promise(resolve=>window.finish=resolve);
      get('[data-action="auto-root"]').click();await delay();
      const submitted=calls.length;
      get('details').open=false;await delay();get('details').open=true;await delay();
      state={...state,job_id:'delayed',state:'preview',preview_id:'old-preview'};
      window.finish(state);await delay();await delay();
      if(calls.length!==submitted||visible(get('[data-confirm]')))throw Error('stale preview on reopen');
      if(host.scrollWidth>host.clientWidth)throw Error('overflow');
      document.querySelector('output').textContent='passed';
    })().catch(e=>document.querySelector('output').textContent=e.stack);
    </script>""", encoding="utf8")
    out = subprocess.run([chrome, "--headless", "--no-first-run", "--disable-background-networking",
                          "--disable-gpu", "--user-data-dir=" + str(tmp_path / "profile"),
                          "--window-size=1280,1000", "--virtual-time-budget=7000", "--dump-dom",
                          page.as_uri()], capture_output=True, timeout=30, text=True, check=True)
    assert '<output id="result">passed</output>' in out.stdout, out.stdout.split("<output")[-1][:700]
