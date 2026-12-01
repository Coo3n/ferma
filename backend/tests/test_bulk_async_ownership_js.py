"""Bulk controls retain the context the user saw across deferred operations."""
import json
import subprocess
from pathlib import Path

import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]
SETUP = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={},calls=[],timers=new Map();let timerId=0;
const node=id=>nodes[id]||(nodes[id]={value:'',textContent:'',dataset:{},style:{},
 classList:{add(){},remove(){},contains(){return true}},querySelector(){return null;}});
const deferred=()=>{let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no});return {promise,resolve,reject}};
const ctx={console,assert,nodes,node,calls,deferred,TextDecoder,Buffer,
 window:{},store:{get:(_key,fallback)=>fallback},$:(id)=>nodes[id]||null,
 document:{addEventListener(){},getElementById:id=>nodes[id]||null},
 setTimeout:fn=>{timers.set(++timerId,fn);return timerId},clearTimeout:id=>timers.delete(id),timers,
 S:{selected:new Set(['A']),devices:[{serial:'A',online:true},{serial:'B',online:true}]},
 toast(){},t:x=>x,declOfNum:()=> 'телефоне',recApp:x=>x,localStorage:{getItem:()=>null,removeItem(){}}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1]+'/bulk.js','utf8'),ctx);
const core=fs.readFileSync(process.argv[1]+'/core.js','utf8');
vm.runInContext(core.slice(core.indexOf('function armConfirm('),core.indexOf('/* action —')),ctx);
vm.runInContext(`
node('modal');node('bulkPanel');
bulkRun=async (_what,serials,call)=>call(serials);phrasesRender=()=>{};bulkLinesPreview=()=>{};
post=async(path,payload)=>{calls.push({path,payload});return {}};
`,ctx);
'''


def run_bulk(body):
    script = SETUP + '\nvm.runInContext(' + json.dumps(
        '(async()=>{' + body + '})().catch(e=>{console.error(e);process.exitCode=1})'
    ) + ',Object.assign(ctx,{process}));'
    result = subprocess.run([require_node(), '-e', script, str(ROOT / 'frontend/js')],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize('change', ['package', 'phones'])
def test_clear_requires_fresh_confirmation_for_changed_target(change):
    run_bulk(r'''
const button=node('bulkAppClear');node('bulkApp').value='com.example.first';
bulkAppDo('clear',{currentTarget:button});assert.equal(calls.length,0);
''' + ("node('bulkApp').value='com.example.second';" if change == 'package'
       else "S.selected=new Set(['B']);") + r'''
bulkAppDo('clear',{currentTarget:button});
assert.equal(calls.length,0,'changed package/phones must ask for confirmation again');
bulkAppDo('clear',{currentTarget:button});assert.equal(calls.length,1);
''' + ("assert.equal(calls[0].payload.action.cmd,'pm clear com.example.second');"
       if change == 'package' else "assert.deepEqual(calls[0].payload.serials,['B']);"))


def test_clear_confirmation_is_consumed_after_dispatch():
    run_bulk(r'''
const button=node('bulkAppClear');node('bulkApp').value='com.example.first';
bulkAppDo('clear',{currentTarget:button});bulkAppDo('clear',{currentTarget:button});
assert.equal(calls.length,1);assert.deepEqual(calls[0].payload.serials,['A']);
bulkAppDo('clear',{currentTarget:button});
assert.equal(calls.length,1,'a completed operation must not leave the next one confirmed');
''')


@pytest.mark.parametrize('change', ['reopen', 'phones', 'edit', 'newer_request', 'current'])
def test_resolution_response_obeys_panel_selection_and_edits(change):
    run_bulk(r'''
node('bulkResInfo');node('bulkResW').value='720';node('bulkResH').value='1280';
node('bulkResD').value='';node('bulkResKeep').checked=true;
const reads=[];post=()=>{const d=deferred();reads.push(d);return d.promise};
const pending=bulkResLoad();
''' + {
        'reopen': "delete nodes.bulkResInfo;node('bulkResInfo');delete nodes.bulkResW;node('bulkResW').value='720';",
        'phones': "S.selected=new Set(['B']);",
        'edit': "node('bulkResW').value='900';bulkResWidthChanged();",
        'newer_request': "const fresh=bulkResLoad();reads[1].resolve({results:{A:{ok:true,size:[720,1280]}}});await fresh;",
        'current': '',
    }[change] + r'''
reads[0].resolve({results:{A:{ok:true,size:[1440,2560]}}});await pending;
''' + ("assert.equal(Number(node('bulkResW').value),1440);assert.equal(Number(node('bulkResH').value),2560);"
       if change == 'current' else
       "assert.equal(Number(node('bulkResW').value)," + ('900' if change == 'edit' else '720') + ",'stale read overwrote newer width');"))


@pytest.mark.parametrize('kind', ['lines', 'contacts'])
@pytest.mark.parametrize('change', ['newer_file', 'reopen', 'closed', 'current'])
def test_file_read_belongs_to_latest_selection_and_form(kind, change):
    run_bulk('const kind=' + json.dumps(kind) + ';' + r'''
node('bulkLines');node('bulkCtInfo');node('bulkCtAddBtn');
const old=deferred(),fresh=deferred();const read=kind==='lines'?bulkLinesLoad:bulkContactsFile;
const pending=read({arrayBuffer:()=>old.promise});
''' + {
        'newer_file': "const next=read({arrayBuffer:()=>fresh.promise});fresh.resolve(Buffer.from('New;79990000002'));await next;",
        'reopen': "for(const id of ['bulkLines','bulkCtInfo','bulkCtAddBtn']){delete nodes[id];node(id)}node('bulkLines').value='untouched';",
        'closed': "node('modal').classList.contains=()=>false;node('bulkLines').value='untouched';",
        'current': '',
    }[change] + r'''
old.resolve(Buffer.from('Old;79990000001'));await pending;
''' + ({
        'newer_file': "if(kind==='lines')assert.equal(node('bulkLines').value,'New;79990000002');else{bulkContactsAddFromFile();assert.equal(calls[0].payload.action.items[0].name,'New')}",
        'reopen': "if(kind==='lines')assert.equal(node('bulkLines').value,'untouched');else assert.equal(BULK_CT_ITEMS.length,0);",
        'closed': "if(kind==='lines')assert.equal(node('bulkLines').value,'untouched');else assert.equal(BULK_CT_ITEMS.length,0);",
        'current': "if(kind==='lines')assert.equal(node('bulkLines').value,'Old;79990000001');else{bulkContactsAddFromFile();assert.equal(calls[0].payload.action.items[0].name,'Old')}",
    }[change]))


def test_text_file_cannot_erase_manual_input_while_reading():
    run_bulk(r'''
node('bulkLines').value='initial';const read=deferred();
const pending=bulkLinesLoad({arrayBuffer:()=>read.promise});node('bulkLines').value='manual edit';
read.resolve(Buffer.from('file contents'));await pending;
assert.equal(node('bulkLines').value,'manual edit');
''')


@pytest.mark.parametrize('timing', ['before_load', 'during_load'])
def test_phrases_reload_preserves_dirty_edits_until_saved(timing):
    run_bulk(r'''
const base={active:'g',groups:[{id:'g',name:'Common',items:['saved']}]};
PH.state=phrClone(base);PH.saved=phrClone(base);
const read=deferred();api=(url,options)=>options?.method==='PUT'
 ? (calls.push(JSON.parse(options.body)),Promise.resolve(JSON.parse(options.body))) : read.promise;
''' + ("phrasesChange(phrAddItem(PH.state,'new edit').state);const pending=phrasesLoad();"
       if timing == 'before_load' else
       "const pending=phrasesLoad();phrasesChange(phrAddItem(PH.state,'new edit').state);") + r'''
read.resolve(base);await pending;
assert.deepEqual(PH.state.groups[0].items,['saved','new edit'],'late snapshot dropped local edit');
await phrasesFlush();assert.deepEqual(calls[0].groups[0].items,['saved','new edit']);
assert.deepEqual(PH.saved.groups[0].items,['saved','new edit']);
''')


def test_phrases_clean_reload_still_refreshes():
    run_bulk(r'''
const base={active:'g',groups:[{id:'g',name:'Common',items:['saved']}]};
PH.state=phrClone(base);PH.saved=phrClone(base);
api=async()=>({active:'g',groups:[{id:'g',name:'Common',items:['server change']}]});
await phrasesLoad();assert.deepEqual(PH.state.groups[0].items,['server change']);assert.equal(PH.loading,false);
''')
