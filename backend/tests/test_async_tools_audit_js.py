"""Async tool regressions, real scripts with deferred API and a minimal DOM."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend' / 'js'

HARNESS = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const nodes = {}, calls = [];
function element(id) {
  const classes = new Set();
  const el = {id, textContent: '', disabled: false, dataset: {}, checked: false,
    classList: {add: x => classes.add(x), remove: x => classes.delete(x), contains: x => classes.has(x)},
    querySelector: () => null, contains: () => false,
    remove() { if (nodes[id] === el) delete nodes[id]; },
    insertAdjacentHTML(_, html) {
      this.previews = (this.previews || []).filter(x => nodes.filesPrev === x);
      const p = element('filesPrev'); p.html = html;
      this.previews.push(p);
    }};
  if (id === 'filesUploadInput') {
    el.parentElement = {attrs:{},setAttribute(name,value){this.attrs[name]=value;}};
  }
  Object.defineProperty(el, 'innerHTML', {set(html) {
    this.html = html;
    for (const m of html.matchAll(/id="([^"]+)"/g)) element(m[1]);
  }, get() {return this.html || '';}});
  nodes[id] = el; return el;
}
for (const id of ['mTitle','mBody','mActs','modal']) element(id);
nodes.modal.classList.add('on');
const ctx = {console, Set, encodeURIComponent, toolsRegister() {}, toolsBackButton: () => '',
  $: id => nodes[id] || null, t: k => k, esc: String, toast() {},
  modalSheet() {}, openModal() {nodes.modal.classList.add('on');},
  emptyBig: () => '', setText() {}, disableWithReason() {},
  document: {querySelectorAll: () => []},
  armConfirm(btn) {if (btn.dataset.armed) return true; btn.dataset.armed = '1'; return false;},
  S: {active: 'A', devices: [{serial:'A',online:true},{serial:'B',online:true}]},
  api(url, options) {return new Promise((resolve,reject) => calls.push({url,options,resolve,reject}));}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1]+'/files.js','utf8') + '\nthis.state=FILES;', ctx);
vm.runInContext(fs.readFileSync(process.argv[1]+'/tool-backup.js','utf8'), ctx);
const tick = async () => {await Promise.resolve(); await Promise.resolve();};
const listing = path => ({path,parent:'/sdcard',items:[],total:0});
const inspect = n => ({files:['accounts.json'],has_adb_key:false,scenarios:n});
function fileSetup() {element('files'); element('filesList'); ctx.state.serial='A'; ctx.state.path='/sdcard/one';}
function backupSetup() {ctx.backupOpen();}
"""

CASES = {
    'latest_directory_wins': r"""
fileSetup(); const a=ctx.filesGo('/sdcard/old'), b=ctx.filesGo('/sdcard/new');
calls[1].resolve(listing('/sdcard/new')); await b;
calls[0].resolve(listing('/sdcard/old')); await a;
assert.equal(ctx.state.path, '/sdcard/new');
""",
    'stale_directory_error_keeps_pending_state': r"""
fileSetup(); const a=ctx.filesGo('/sdcard/old'), b=ctx.filesGo('/sdcard/new');
calls[0].reject(new Error('old error')); await a;
assert.equal(ctx.state.busy, true); assert.notEqual(ctx.state.error, 'old error');
calls[1].resolve(listing('/sdcard/new')); await b;
assert.equal(ctx.state.busy,false);
""",
    'folder_actions_require_successful_listing': r"""
ctx.filesOpen();
const locked = state => {
  assert.strictEqual(nodes.filesUploadInput.disabled, state);
  assert.strictEqual(nodes.filesUploadInput.parentElement.attrs['aria-disabled'], String(state));
  assert.strictEqual(nodes.filesNewFolder.disabled, state);
};
locked(true);
calls[0].reject(new Error('No access')); await tick(); locked(true);
const before = calls.length;
await ctx.filesUpload([{name:'draft.txt'}]); ctx.filesMkdir();
assert.equal(calls.length,before);
const retry=ctx.filesGo('/sdcard'); locked(true);
calls.at(-1).resolve(listing('/sdcard')); await retry; locked(false);
""",
    'places_bound_to_open_dialog': r"""
ctx.filesOpen(); const old=calls.find(c=>c.url.includes('/places'));
ctx.S.active='B'; ctx.filesOpen();
const latest=calls.filter(c=>c.url.includes('/places'))[1];
latest.resolve({root:'/storage/B',places:[{id:'downloads',path:'/storage/B/download'}]}); await tick();
old.resolve({root:'/storage/A',places:[{id:'camera',path:'/storage/A/camera'}]}); await tick();
assert.equal(ctx.state.root,'/storage/B'); assert.equal(ctx.state.places[0].id,'downloads');
""",
    'places_do_not_override_user_navigation': r"""
ctx.filesOpen(); const places=calls.find(c=>c.url.includes('/places'));
const navigation=ctx.filesGo('/sdcard/chosen');
places.resolve({root:'/sdcard',places:[{id:'camera',path:'/sdcard/DCIM'}]}); await tick();
assert.equal(calls.length,3);
calls[2].resolve(listing('/sdcard/chosen')); await navigation;
assert.equal(ctx.state.path,'/sdcard/chosen');
""",
    'places_error_from_previous_dialog_does_not_erase_new_places': r"""
ctx.filesOpen(); const old=calls.find(c=>c.url.includes('/places'));
ctx.filesOpen(); const latest=calls.filter(c=>c.url.includes('/places'))[1];
latest.resolve({root:'/sdcard',places:[{id:'downloads',path:'/sdcard/Download'}]}); await tick();
old.reject(new Error('old failure')); await tick(); assert.equal(ctx.state.places.length,1);
""",
    'old_phone_listing_cannot_replace_new_phone': r"""
ctx.filesOpen(); const old=calls[0]; ctx.S.active='B'; ctx.filesOpen();
const latest=calls.find(c=>c.url.startsWith('/api/devices/B/fs?'));
latest.resolve(listing('/sdcard/B')); await tick(); old.resolve(listing('/sdcard/A')); await tick();
assert.equal(ctx.state.path,'/sdcard/B');
""",
    'upload_batch_pins_destination_and_does_not_refresh_new_view': r"""
fileSetup(); const a={name:'a.txt'}, b={name:'b.txt'};
const upload=ctx.filesUpload([a,b]);
ctx.state.serial='B'; ctx.state.path='/sdcard/two';
const navigation=ctx.filesGo('/sdcard/three');
calls[0].resolve({}); await tick();
assert.equal(calls[2].url,'/api/devices/A/fs/upload?path=%2Fsdcard%2Fone&name=b.txt');
assert.strictEqual(calls[2].options.body,b);
calls[2].resolve({}); await upload;
assert.equal(calls.length,3); assert.equal(ctx.state.busy,true);
calls[1].resolve(listing('/sdcard/three')); await navigation;
""",
    'preview_replaces_previous_preview': r"""
fileSetup(); ctx.filesPreview({path:'/a.png',name:'a.png'}); ctx.filesPreview({path:'/b.png',name:'b.png'});
const live=nodes.filesList.previews.filter(p=>nodes.filesPrev===p);
assert.equal(nodes.filesList.previews.length,1); assert.equal(live.length,1);
assert.ok(live[0].html.includes('b.png'));
""",
    'backup_disables_immediately_when_replacing_file': r"""
backupSetup(); let p=ctx.backupPick({name:'old.zip'}); calls[0].resolve(inspect(2)); await p;
assert.equal(nodes.backupRestoreBtn.disabled,false);
p=ctx.backupPick({name:'new.zip'});
assert.equal(nodes.backupRestoreBtn.disabled,true);
ctx.backupRestore({currentTarget:nodes.backupRestoreBtn});
ctx.backupRestore({currentTarget:nodes.backupRestoreBtn});
assert.equal(calls.length,2);
calls[1].resolve(inspect(3)); await p;
""",
    'backup_stale_success_cannot_validate_new_file': r"""
backupSetup(); const a=ctx.backupPick({name:'old.zip'}), b=ctx.backupPick({name:'new.zip'});
calls[0].resolve(inspect(99)); await a;
assert.equal(nodes.backupRestoreBtn.disabled,true);
calls[1].reject(new Error('invalid archive')); await b;
assert.equal(nodes.backupInfo.textContent,'invalid archive');
""",
    'backup_stale_failure_cannot_disable_valid_file': r"""
backupSetup(); const a=ctx.backupPick({name:'old.zip'}), b=ctx.backupPick({name:'new.zip'});
calls[1].resolve(inspect(3)); await b;
calls[0].reject(new Error('old error')); await a;
assert.equal(nodes.backupRestoreBtn.disabled,false); assert.ok(nodes.backupInfo.textContent.includes('3'));
""",
    'backup_cancel_invalidates_inspection': r"""
backupSetup(); const a=ctx.backupPick({name:'old.zip'});
await ctx.backupPick(null); calls[0].resolve(inspect(99)); await a;
assert.equal(nodes.backupRestoreBtn.disabled,true); assert.equal(nodes.backupInfo.textContent,'');
""",
    'backup_cancel_disables_validated_file': r"""
backupSetup(); const a=ctx.backupPick({name:'old.zip'}); calls[0].resolve(inspect(2)); await a;
await ctx.backupPick(null); assert.equal(nodes.backupRestoreBtn.disabled,true);
""",
    'backup_hidden_dialog_ignores_response': r"""
backupSetup(); const a=ctx.backupPick({name:'old.zip'});
nodes.modal.classList.remove('on'); calls[0].resolve(inspect(2)); await a;
assert.equal(nodes.backupRestoreBtn.disabled,true); assert.equal(nodes.backupInfo.textContent,'');
""",
    'backup_response_after_leaving_dialog_is_ignored': r"""
backupSetup(); const a=ctx.backupPick({name:'old.zip'});
delete nodes.backupInfo; delete nodes.backupRestoreBtn;
calls[0].resolve(inspect(99)); await a;
""",
    'backup_reopen_does_not_keep_previous_file': r"""
backupSetup(); const a=ctx.backupPick({name:'old.zip'}); calls[0].resolve(inspect(2)); await a;
backupSetup(); ctx.backupRestore({currentTarget:nodes.backupRestoreBtn});
ctx.backupRestore({currentTarget:nodes.backupRestoreBtn}); assert.equal(calls.length,1);
""",
    'backup_new_file_requires_fresh_confirmation': r"""
backupSetup(); const a=ctx.backupPick({name:'old.zip'}); calls[0].resolve(inspect(2)); await a;
await ctx.backupRestore({currentTarget:nodes.backupRestoreBtn});
const file={name:'new.zip'}, b=ctx.backupPick(file); calls[1].resolve(inspect(3)); await b;
ctx.backupRestore({currentTarget:nodes.backupRestoreBtn}); assert.equal(calls.length,2);
const restore=ctx.backupRestore({currentTarget:nodes.backupRestoreBtn});
assert.strictEqual(calls[2].options.body,file);
calls[2].resolve({restored:[],skipped:[]}); await restore;
""",
    'backup_restore_cannot_submit_twice_while_pending': r"""
backupSetup(); const file={name:'valid.zip'}, p=ctx.backupPick(file);
calls[0].resolve(inspect(2)); await p;
await ctx.backupRestore({currentTarget:nodes.backupRestoreBtn});
const restore=ctx.backupRestore({currentTarget:nodes.backupRestoreBtn});
assert.equal(nodes.backupRestoreBtn.disabled,true);
ctx.backupRestore({currentTarget:nodes.backupRestoreBtn}); assert.equal(calls.length,2);
calls[1].reject(new Error('restore failed')); await restore;
assert.equal(nodes.backupRestoreBtn.disabled,false);
""",
}


@pytest.mark.parametrize('case', CASES)
def test_async_tools(case):
    script = HARNESS + '\n(async () => {\n' + CASES[case] + '\nconsole.log("DONE");})().catch(e => {console.error(e);process.exit(1)});'
    out = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True, timeout=10)
    assert out.returncode == 0, out.stderr
    assert 'DONE' in out.stdout, 'Test did not finish (unresolved promise)'
