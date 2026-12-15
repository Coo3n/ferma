"""The recipients and assignments reviewed by the user must be the ones sent."""
import json
import subprocess
from pathlib import Path

from _node import require_node

ROOT = Path(__file__).resolve().parents[2]
SETUP = r"""
const fs = require('fs'), vm = require('vm'), assert = require('node:assert/strict');
const nodes = {}, calls = [], notices = [], reviews = [];
const node = id => nodes[id] ||= {value:'',children:[],focus(){this.focused = true}};
const ctx = {assert, calls, notices, reviews, node, process, console, window:{},
    store:{get:(_key,v)=>v}, document:{addEventListener(){},querySelectorAll:()=>[]},
    $:id=>nodes[id], esc:x=>String(x).replaceAll('<','&lt;'), t:x=>x,
    S:{selected:new Set(['A','B']), devices:[{serial:'A',online:true,name:'<first>'},{serial:'B',online:true}]},
    FLEET:{tiles:new Map([['A',{}]])}, toast:msg=>notices.push(msg),
    post:async(path,payload)=>{calls.push({path,payload});return {}},
    confirmModal:(title,html,ok,accept,danger)=>reviews.push({title,html,ok,accept,danger})};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1]+'/bulk.js','utf8'),ctx);
vm.runInContext(`
node('mCancel');
bulkRun=async (_what,serials,call)=>bulkReceipts(serials,await call([...serials]));
api=async(path,payload)=>{calls.push({path,payload});return {results:{A:{ok:true},B:{ok:true}}}};
for(const name of ['Lines','LinesMode','LinesSep','LinesTpl','LinesInfo','LinesClear','LineList',
    'Reroll','LineSearch','LineRows','LineCount'])node('bulk'+name);
`,ctx);
"""


def run_check(body):
    script = SETUP + '\nvm.runInContext(' + json.dumps(
        '(async()=>{' + body + '})().catch(e=>{console.error(e);process.exitCode=1})'
    ) + ',ctx);'
    result = subprocess.run([require_node(), '-e', script, str(ROOT / 'frontend/js')],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


def test_apk_picker_and_drop_wait_for_explicit_install_review():
    run_check(r"""
const apk={name:'<danger>.APK'};
uploadFiles(['A'],[apk],'push');
uploadFiles(['A','B'],[apk]);
assert.equal(reviews.length,2);
assert.equal(calls.length,0);
assert.ok(node('mCancel').focused);
assert.ok(reviews.every(r=>r.danger && r.ok==='Установить APK'));
assert.match(reviews[1].html,/&lt;danger>/);
assert.match(reviews[1].html,/&lt;first>/);
assert.match(reviews[1].html,/B/);
await reviews[1].accept();
assert.equal(calls.length,1);
assert.match(calls[0].path,/^\/api\/bulk\/install\?serials=A%2CB/);
""")


def test_mixed_files_and_changed_availability_do_not_dispatch():
    run_check(r"""
const photo={name:'01.jpg'};
uploadFiles(['A'],[photo,{name:'test.apk'}]);
uploadFiles(['A'],[photo],'install');
assert.equal(reviews.length,0);
uploadFiles(['A','B'],[photo]);
assert.equal(reviews.length,1);
assert.equal(reviews[0].danger,false);
S.devices[1].busy_job='live';
await reviews[0].accept();
assert.equal(calls.length,0);
assert.match(notices.at(-1),/изменился/);
""")


def test_single_material_upload_requires_individual_positive_receipt():
    run_check(r"""
const photo={name:'01.jpg'};
assert.equal(await bulkUpload(['A'],photo),true);
assert.equal(await bulkUpload(['A','B'],photo),false);
assert.equal(await bulkUpload(['A'],{name:'bad.apk'}),false);
assert.equal(await bulkUpload(['A'],{name:'bad.apk'},'install'),false);
assert.equal(calls.length,1);
for(const results of [{B:{ok:true}},{A:{ok:false}},{A:{ok:true,reason:'outcome_unknown'}},{}]){
    api=async()=>({ok:true,done:1,results});
    assert.equal(await bulkUpload(['A'],photo),false);
}
""")


def test_full_preview_includes_missing_lines_and_duplicates():
    run_check(r"""
const field=$('bulkLines');
field.value='<text>;one\n\n<text>;two\n3;three\n4;four';
$('bulkLinesMode').value='order';
$('bulkLinesSep').value=';';
$('bulkLinesTpl').value='{1}';
for(const size of [5,100]){
    S.devices=Array.from({length:size},(_,i)=>({serial:'T'+i,online:true}));
    S.selected=new Set(S.devices.map(d=>d.serial));
    bulkLinesPreview();
    const html=$('bulkLineRows').innerHTML;
    assert.equal(html.split('<li>').length-1,size);
    assert.ok(html.includes('T'+(size-1)));
    assert.ok(html.includes('&lt;text>'));
    assert.equal($('bulkLineSearch').hidden,size<6);
    assert.match($('bulkLinesInfo').textContent,/повторов текста: 1/);
    assert.ok($('bulkLinesInfo').textContent.includes('без текста: '+(size-4)));
    assert.match($('bulkLinesInfo').textContent,/пустых строк: 1/);
}
""")


def test_random_lines_are_stable_until_reshuffled_or_recipients_change():
    run_check(r"""
$('bulkLines').value='one\ntwo';
$('bulkLinesMode').value='random';
Math.random=()=>0;
bulkLinesPreview();
Math.random=()=>0.99;
bulkLinesPreview();
await bulkSendLines();
assert.equal(calls[0].payload.assignments.B,'one');
bulkLinesPreview(true);
Math.random=()=>0;
await bulkSendLines();
assert.equal(calls[1].payload.assignments.B,'two');
S.devices[1].online=false;
await bulkSendLines();
assert.equal(calls.length,2);
assert.match(notices.at(-1),/изменился/);
assert.match(bulkRecipientsHtml(),/вне фильтра · нет связи · пропущен/);
assert.match(bulkRecipientsHtml('tags'),/вне фильтра: 1/);
""")
