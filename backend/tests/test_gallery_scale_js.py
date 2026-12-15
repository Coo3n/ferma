"""Large catalog uses full results for search and stable keys for paging."""
import subprocess
from pathlib import Path

from _node import require_node


def test_catalog_navigation_and_search_at_scale():
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    script = r"""
const assert = require('node:assert/strict'), vm=require('node:vm'), fs=require('node:fs');
const translations=JSON.parse(fs.readFileSync('strings/ru.json','utf8'));
const c={t:k=>translations[k],esc:String};
vm.createContext(c);
vm.runInContext(fs.readFileSync('js/gallery.js','utf8')+';this.state=GALLERY',c);
const catalog=Array.from({length:521},(_,i)=>({
    key:'id'+i,name:'Шаблон '+(i+1),platform:i%3?'VK':'Telegram',
    steps_text:[{text:'Действие '+(i+1)}], params:[{label:'Параметр '+(i+1)}]
}));
const first=c.galleryWindow(catalog,0,'');
assert.equal(first.items.length,24);
assert.equal(first.last,21);
assert.equal(c.galleryWindow(catalog,0,'id520').items.at(-1).key,'id520');
assert.equal(c.galleryWindow(catalog,21,'id3').current,0);
assert.equal(c.galleryWindow(catalog.slice(0,42),21,'removed').current,1);
assert.equal(c.galleryWindow([{},...catalog],0,'id23').current,1);
assert.equal(c.galleryPager(c.galleryWindow(catalog.slice(0,24),0,''),'title',24),'title');
assert(c.galleryPager(first,'title',521).includes('505–521 из 521'));
assert.equal(c.galleryFilter(catalog,'Действие 521','VK')[0].key,'id520');
assert.equal(c.galleryFilter(catalog,'Параметр 521','VK').length,1);
assert.equal(c.galleryFilter(catalog,'','Telegram').length,174);
const state=c.state;
state.matches=state.list=catalog;
let focused,cards;
function update(){
    const page=c.galleryWindow(state.matches,state.page,state.focus);
    state.page=page.current;
    cards=page.items.map((item,n)=>({dataset:{key:item.key}, offsetTop:Math.floor(n/3),
                                   closest:s=>s==='button'?null:cards[n]}));
}
c.galleryRender=update;
c.galleryCards=()=>cards;
c.galleryFocusCard=key=>{focused=state.focus=key};
function move(from,key,to){
    state.focus='id'+from;
    update();
    let prevented=false;
    c.galleryKey({target:cards.find(card=>card.dataset.key===state.focus),key,preventDefault(){prevented=true}});
    assert(prevented);
    assert.equal(focused,'id'+to);
    assert.equal(state.page,Math.floor(to/24));
}
move(23,'ArrowRight',24);
move(24,'ArrowLeft',23);
move(22,'ArrowDown',25);
move(25,'ArrowUp',22);
move(7,'PageDown',31);
move(31,'PageUp',7);
move(7,'End',520);
move(520,'Home',0);
"""
    result = subprocess.run([require_node(), "-e", script], cwd=frontend,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
