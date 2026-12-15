"""Local persistence of gallery bookmarks."""
import subprocess
from pathlib import Path

from _node import require_node


def test_gallery_bookmarks():
    root = Path(__file__).resolve().parents[2] / "frontend"
    script = r"""
const assert = require('node:assert/strict'), vm = require('vm'), fs = require('fs');
const translations = JSON.parse(fs.readFileSync('strings/ru.json','utf8'));
const records = new Map(), nodes = {};
const context = {STAGES:{}, S:{}, $:id=>nodes[id], esc:String, recIcon:()=>'', t:key=>translations[key],
    localStorage:{getItem:k=>records.get(k),setItem:(k,v)=>records.set(k,v),removeItem:k=>records.delete(k)}};
vm.createContext(context);
for (const name of ['gallery'])
    vm.runInContext(fs.readFileSync('js/'+name+'.js','utf8'),context);
const items = [{key:'a',name:'Задача'},{key:'b',name:'Видео'}];
context.galleryBookmark('a');
assert.equal(context.galleryFilter(items,'','@saved').length,1);
assert.equal(context.galleryFilter(items,'видео','@saved').length,0);
context.galleryBookmark('a');
assert.equal(context.galleryFilter(items,'','@saved').length,0);
"""
    result = subprocess.run([require_node(), "-e", script], cwd=root,
                            text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
