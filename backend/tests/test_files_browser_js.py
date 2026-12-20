"""Downloads search, sorting and selection use source indices, even beyond page one."""
from pathlib import Path
import subprocess

from _node import require_node


def run_browser(body):
    script = r"""
const assert=require('node:assert/strict'), vm=require('vm'), fs=require('fs');
const node=()=>({dataset:{},innerHTML:'',classList:{contains:()=>true,toggle(){},add(){},remove(){}},
 querySelector:()=>({}),querySelectorAll:()=>[]});
const nodes=Object.fromEntries(['files','filesList','filesFind','filesStats','filesAllButton','filesAllLabel','filesGet','filesDel','filesNewFolder','modal'].map(id=>[id,node()]));
const calls=[];
const items=Array.from({length:121},(_,i)=>({name:'Ролик '+i+'.mp4',size:(i+1)*1024,dir:false,
 path:'/sdcard/Download/clip '+i,mtime:'2026-03-01 10:00'}));
items[74].mtime='2026-03-02 12:45';
items.push({name:'Альбом',path:'/sdcard/Download/Album',size:8192,dir:true,mtime:'2026-03-02 11:30'});
const ctx={document:{querySelectorAll:()=>[]},$:id=>nodes[id],t:(k,p)=>p?.n!=null?k+' '+p.n:k,
 esc:String,setText:(node,text)=>node.textContent=text,disableWithReason:(el,d)=>el.disabled=d,
 emptyBig:x=>x.title,api:async()=>({path:'/sdcard/Download',parent:'/sdcard',items,total:5001}),
 toast(){},pultDownload:url=>calls.push(url),setTimeout:()=>1,clearTimeout(){}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+';this.F=FILES',ctx);
const state=ctx.F;
state.serial='test';
(async()=>{
 await ctx.filesGo('/sdcard/Download');
""" + body + "\n})().catch(err=>{console.error(err);process.exit(1)});"
    source = Path(__file__).resolve().parents[2] / "frontend/js/files.js"
    result = subprocess.run([require_node(), "-e", script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_downloads_latest_sort_size_sort_and_full_folder_search():
    run_browser(r"""
assert.equal(state.order,'recent');
assert.equal(ctx.filesIndices()[0],74);
assert.equal((nodes.files.innerHTML.match(/data-i=/g)||[]).length,50);
assert.match(nodes.files.innerHTML,/files.limit/);
ctx.filesMore();
assert.equal((nodes.filesList.innerHTML.match(/data-i=/g)||[]).length,100);
ctx.filesFind('', 'size');
assert.equal(ctx.filesIndices()[0],120);
assert.equal(ctx.filesIndices().at(-1),121,'directory size must not be added as file content');
ctx.filesFind(' 120.MP4 роЛИК ');
assert.deepEqual([...ctx.filesIndices()],[120]);
assert.match(nodes.filesList.innerHTML,/data-i="120"/);
assert.match(nodes.filesStats.textContent,/121 КБ/);
ctx.filesClick(120);
ctx.filesDownload();
assert.deepEqual(calls,['/api/devices/test/fs/download?path=%2Fsdcard%2FDownload%2Fclip%20120']);
assert.equal(nodes.filesNewFolder.hidden,true);
assert.equal(nodes.filesDel.hidden,false);
ctx.filesFind('', 'name');
assert.deepEqual([...ctx.filesIndices()].slice(0,4),[121,0,1,2]);
assert.deepEqual([...ctx.filesSelectedPaths()],['/sdcard/Download/clip 120']);
""")


def test_matching_selection_never_submits_hidden_or_outdated_entries():
    run_browser(r"""
ctx.filesFind('mp4');
ctx.filesAll();
assert.equal(state.sel.size,121);
assert.equal(nodes.filesAllButton.checked,true);
assert.equal(ctx.filesConfirmDelete(nodes.filesDel,ctx.filesSelectedPaths()),false);
ctx.filesFind('120.mp4');
assert.equal(state.sel.size,1);
assert.ok(!nodes.filesDel.dataset.armed,'changing the filter must reset delete confirmation');
ctx.filesFind('нет совпадений');
assert.equal(nodes.filesList.innerHTML,'files.no_match');
assert.equal(nodes.filesAllButton.disabled,true);
assert.equal(nodes.filesGet.hidden,true);
assert.equal(nodes.filesNewFolder.hidden,false);
state.sel.add('/sdcard/Download/clip 120');
ctx.filesDownload();
assert.equal(calls.length,0);
ctx.filesSelSync();
ctx.filesFind('Ролик 0.mp4');
ctx.filesAll();
assert.equal(state.sel.size,13);
ctx.filesFind('');
assert.equal(nodes.filesAllButton.indeterminate,true);
ctx.filesAll();
assert.equal(state.sel.size,0);
""")
