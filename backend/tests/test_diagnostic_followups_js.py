"""Diagnostic follow-ups never replace a task draft or its launch readiness."""
from pathlib import Path
import subprocess
from _node import require_node


def test_inline_followups_ownership_singleflight_and_recovery():
    root = Path(__file__).resolve().parents[2]
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={modal:{classList:{contains:()=>true}},mTitle:{},mBody:{},mActs:{},tpRoot:{}};
const requests=[],pending=[],storage=new Map();let uuid=0,modals=0;
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const c={window:{},console,S:{devices:[]},$:id=>nodes[id],esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),
 sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},crypto:{randomUUID:()=>`request-${++uuid}`},modalSheet(){},openModal(){modals++},
 post:(url,data)=>new Promise((resolve,reject)=>{requests.push({method:'POST',url,data});pending.push({resolve,reject});}),
 api:url=>new Promise((resolve,reject)=>{requests.push({method:'GET',url});pending.push({resolve,reject});})};
vm.createContext(c);for(const file of process.argv.slice(1))vm.runInContext(fs.readFileSync(file,'utf8'),c);
const before={id:'app:test',status:'mismatch',expected:'42',observed:'41',method:'adb',observed_at:'2026-12-01T10:00:00Z'};
const after={...before,status:'matched',observed:'42'};
const obs={serial:'B',status:'measured',checked_at:before.observed_at,requirements_check:{status:'mismatch',checks:[before]}};
const card={id:'card-1',serial:'B',device_name:'Phone B',requirements_revision:'r1',source:{receipt_id:'receipt-1',serial:'B'},baseline:obs,rechecks:[]};
const done={...card,rechecks:[{request_id:'request-1',checked_at:before.observed_at,observation:{...obs,requirements_check:{status:'matched',checks:[after]}},changes:[{id:before.id,before,after,status:'resolved'}]}]};
function install(){const state={root:nodes.tpRoot,csv:'serial,param\nB,keep',params:{message:'keep'},readiness:{receipt_id:'receipt-1',devices:[obs,{...obs,serial:'A'}]}};c.window.TP=state;vm.runInContext('TP=window.TP',c);return state;}
function inline(state,source){const html=c.dfInlineHtml(state,source,obs);const id=html.match(/id="([^"]+)"/)[1];nodes[id]={innerHTML:'',querySelector:()=>null};return {id,html};}
(async()=>{
 const state=install(),preflight=state.readiness;
 Object.assign(state,{requirements:{min_api:'33',apps:[],emulator_policy:'unspecified'},preview:{valid:true,preview_revision:'v1',rows:[{serial:'B'},{serial:'A'}]},trial:'1'});
 Object.assign(preflight,c.tpReadinessScope(state,'accept'),{receivedAt:Date.now(),receipt_saved:true});
 assert.ok(c.tpReadinessHtml(state,'accept').includes('Сохранить для перепроверки'));
 preflight.receipt_saved=false;assert.ok(!c.tpReadinessHtml(state,'accept').includes('Сохранить для перепроверки'));preflight.receipt_saved=true;
 const slot=inline(state,{receipt_id:'receipt-1',serial:'B'});
 assert.ok(slot.html.includes('Сохранить для перепроверки'));
 let task=c.dfInlineSave(slot.id);c.dfInlineSave(slot.id);assert.equal(requests.length,1,'duplicate save');
 assert.deepEqual(requests[0].data,{receipt_id:'receipt-1',serial:'B'});
 pending.shift().resolve(card);await task;assert.equal(modals,0,'inline opened/replaced modal');
 assert.equal(state.csv,'serial,param\nB,keep');assert.deepEqual(state.params,{message:'keep'});assert.strictEqual(state.readiness,preflight);
 assert.ok(nodes[slot.id].innerHTML.includes('Перепроверить телефон'));
 task=c.dfInlineRecheck(slot.id);c.dfInlineRecheck(slot.id);assert.equal(requests.length,2,'duplicate recheck');
 assert.deepEqual(requests.at(-1).data,{request_id:'request-1'});assert.equal(requests.at(-1).url,'/api/diagnostic-followups/card-1/recheck');
 pending.shift().reject(Error('lost response'));await flush();assert.equal(requests.at(-1).method,'GET');
 pending.shift().resolve(done);await task;assert.ok(nodes[slot.id].innerHTML.includes('41 → 42'));assert.ok(nodes[slot.id].innerHTML.includes('Расхождение устранено'));
 assert.strictEqual(state.readiness,preflight);assert.equal(preflight.devices.length,2);assert.equal(preflight.receipt_id,'receipt-1');
 task=c.dfInlineRecheck(slot.id);pending.shift().reject(Error('lost'));await flush();pending.shift().resolve(done);await task;
 assert.ok(nodes[slot.id].innerHTML.includes('Получить результат'));const count=requests.filter(r=>r.method==='POST').length;
 task=c.dfInlineRecheck(slot.id);assert.equal(requests.at(-1).method,'GET');pending.shift().resolve(done);await task;assert.equal(requests.filter(r=>r.method==='POST').length,count,'uncertain request repeated');
 assert.ok(nodes[slot.id].innerHTML.includes('Повторить запрос'));
 task=c.dfInlineRecheck(slot.id,true);c.dfInlineRecheck(slot.id,true);assert.equal(requests.filter(r=>r.method==='POST').length,count+1);assert.deepEqual(requests.at(-1).data,{request_id:'request-2'},'manual replay changed ID');
 const done2={...done,rechecks:[...done.rechecks,{...done.rechecks[0],request_id:'request-2'}]};pending.shift().resolve(done2);await task;assert.ok(!nodes[slot.id].innerHTML.includes('Повторить запрос'));assert.equal(storage.size,0);
 const stale=inline(state,{receipt_id:'old',serial:'B'});task=c.dfInlineSave(stale.id);const staleHTML=nodes[stale.id].innerHTML;
 install();pending.shift().resolve(card);await task;assert.equal(nodes[stale.id].innerHTML,staleHTML,'old owner repainted');
 const unknown={...done,rechecks:[{...done.rechecks[0],changes:[{before:{...before,status:'unknown',observed:null},after,status:'confirmed'}]}]};
 assert.ok(c.dfCardHtml(unknown).includes('Теперь подтверждено'));assert.ok(!c.dfCardHtml(unknown).includes('Расхождение устранено'));
 const missing={...done,rechecks:[{...done.rechecks[0],changes:[{before,after:{...after,status:'unknown',observed:null},status:'unknown'}]}]};
 assert.ok(c.dfCardHtml(missing).includes('Не хватает данных'));assert.ok(!c.dfCardHtml(missing).includes('Расхождение устранено'));
 const concise=c.dfCardHtml(done);assert.ok(concise.includes('class="df-comparison">41 → 42'));assert.ok(concise.indexOf('Условия сохранены;')>concise.indexOf('<details class="df-reference">'));assert.ok(concise.includes('<strong>Phone B</strong>'));assert.ok(!concise.includes('<strong>Phone B · B</strong>'));
 assert.ok(c.dfCardHtml(card).includes('Исторические измерения'));assert.ok(!c.dfCardHtml({...card,serial:'<script>'}).includes('<script>'));
 assert.equal(c.dfInlineHtml(state,{receipt_id:'x',serial:'B'},{...obs,requirements_check:{status:'matched'}}),'');
 const history=c.tpReadinessHistoryHtml({package_id:'pkg',rows:[],readiness_history:[{status:'recorded',command_id:'cmd',checked_serials:['B'],devices:{B:obs}}]});
 assert.ok(history.includes('Сохранить для перепроверки'));assert.ok(!history.includes('tpCheckReadiness'));
 const historySlot=history.match(/id="(dfInline\d+)"/)[1];nodes[historySlot]={innerHTML:''};task=c.dfInlineSave(historySlot);assert.deepEqual(requests.at(-1).data,{package_id:'pkg',command_id:'cmd',serial:'B'});pending.shift().resolve(card);await task;
 const unsafe=c.dfInlineHtml(c.window.TP,{receipt_id:'"<script>',serial:'<B>'},obs);assert.ok(!unsafe.includes('<script>'));assert.ok(!unsafe.includes('<B>'));
 nodes.dfRoot={innerHTML:'',querySelector:()=>null};task=c.dfOpen();assert.equal(modals,1);
 pending.shift().resolve({items:[]});await task;assert.ok(nodes.dfRoot.innerHTML.includes('Сохранённых проверок пока нет'));
 task=c.dfLoad();pending.shift().resolve({items:[{...card,latest_status:'mismatch'}]});await task;assert.ok(nodes.dfRoot.innerHTML.includes('Phone B'));
 task=c.dfShow(card.id);pending.shift().resolve(done);await task;assert.ok(nodes.dfRoot.innerHTML.includes('41 → 42'));
 task=c.dfRecheck();const diskFailure=Error('storage failure');diskFailure.status=503;pending.shift().reject(diskFailure);await flush();assert.equal(requests.at(-1).method,'GET');pending.shift().reject(Error('offline'));await task;assert.ok(!nodes.dfRoot.innerHTML.includes('Повторить запрос'),'GET error treated as absence');
 const networkCount=requests.length;await c.dfRecheck(true);assert.equal(requests.length,networkCount,'retry allowed before GET absence');
 task=c.dfShow(card.id);pending.shift().resolve(done2);await task;assert.ok(nodes.dfRoot.innerHTML.includes('Получить результат'),'reopen lost uncertain request');
 task=c.dfRecheck(true);assert.equal(requests.at(-1).method,'POST');assert.deepEqual(requests.at(-1).data,{request_id:'request-3'});pending.shift().resolve({...done2,rechecks:[...done2.rechecks,{...done.rechecks[0],request_id:'request-3'}]});await task;assert.equal(storage.size,0);
 task=c.dfShow('another');const oldRoot=nodes.dfRoot;nodes.dfRoot={innerHTML:'new owner'};pending.shift().resolve(card);await task;assert.equal(nodes.dfRoot.innerHTML,'new owner');
 nodes.dfRoot={innerHTML:''};task=c.dfOpen();pending.shift().reject(Error('storage offline'));await task;assert.ok(nodes.dfRoot.innerHTML.includes('storage offline'));assert.ok(!nodes.dfRoot.innerHTML.includes('пока нет'));
 task=c.dfLoad();pending.shift().resolve({items:[]});await task;assert.ok(nodes.dfRoot.innerHTML.includes('пока нет'));
 console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(root/'frontend/js/task-package.js'), str(root/'frontend/js/diagnostic-followups.js')], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout


def test_followup_root_does_not_inherit_horizontal_diff_utility():
    """Use actual stylesheet order: the step-diff .df rule loaded later won."""
    import re
    root = Path(__file__).resolve().parents[2] / 'frontend'
    source = (root/'js/diagnostic-followups.js').read_text()
    root_classes = re.search(r'id="dfRoot" class="([^"]+)"', source).group(1).split()
    styles = re.findall(r'<link rel="stylesheet" href="([^"]+)"', (root/'index.html').read_text())
    display = None
    for sheet in styles:
        css = (root/sheet).read_text()
        for selectors, declarations in re.findall(r'([^{}]+)\{([^{}]*)\}', css):
            if any(selector.strip() in ['.'+name for name in root_classes] for selector in selectors.split(',')):
                match = re.search(r'(?:^|;)\s*display\s*:\s*([^;]+)', declarations)
                if match:
                    display = match.group(1).strip()
    assert display == 'grid', f'Component root is overridden by later CSS: {display}'
    assert 'df' not in root_classes, 'Step-diff utility must not style follow-up dialog'
