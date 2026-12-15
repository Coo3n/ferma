"""Manual story planning, local persistence, and gallery bookmarks."""
import subprocess
from pathlib import Path

from _node import require_node


def test_story_plans_and_gallery_bookmarks():
    root = Path(__file__).resolve().parents[2] / "frontend"
    script = r"""
const assert = require('node:assert/strict'), vm = require('vm'), fs = require('fs');
const translations = JSON.parse(fs.readFileSync('strings/ru.json','utf8'));
const records = new Map(), nodes = {};
const context = {STAGES:{}, S:{}, $:id=>nodes[id], esc:String, recIcon:()=>'', t:key=>translations[key],
    localStorage:{getItem:k=>records.get(k),setItem:(k,v)=>records.set(k,v),removeItem:k=>records.delete(k)}};
vm.createContext(context);
for (const name of ['story-drafts','gallery'])
    vm.runInContext(fs.readFileSync('js/'+name+'.js','utf8'),context);
for (const kind of ['video','album','post']) {
    const d = context.STAGES.draft = {kind,profile:'',text:'Исходный текст',files:[],serial:''};
    const field = value => ({value,focus(){},setSelectionRange(a,b){this.range=[a,b]}});
    nodes.storyText = field(d.text);
    nodes.storyOutline = field('');
    nodes.storyPlanUse = {disabled:true};
    const plans = context.storyPlans(kind);
    assert.equal(plans.length,3);
    const captions = plans.map((_,planIndex)=>context.storyExampleText({kind,planIndex}));
    assert.equal(new Set(captions).size,3);
    assert(captions.every(value=>value && value.length>20));
    for (const [label,body] of plans) assert(label && body.includes('\n'));
    context.storyPlanAdd(0);
    assert.equal(nodes.storyPlanUse.disabled,false);
    assert.equal(context.storyExampleText(context.storyRead(kind)),captions[0]);
    assert.equal(nodes.storyText.placeholder,captions[0]);
    assert.equal(context.storyRead(kind).outline,plans[0][1]);
    assert.equal(context.storyRead(kind).text,'Исходный текст');
    context.storyPlanAdd(1);
    const plan = plans[0][1]+'\n\n'+plans[1][1];
    assert.equal(d.outline,plan);
    context.storyPlanAdd();
    context.storyPlanAdd();
    assert.equal(context.storyRead(kind).text,'Исходный текст\n\n'+plan);
    assert(!context.storyCards().includes(plan));
    context.STAGES.pending = true;
    context.storyPlanAdd(2);
    assert.equal(d.outline,plan);
    context.STAGES.pending = false;
    context.storyField('outline','');
    assert(nodes.storyPlanUse.disabled);
    assert.equal(context.storyRead(kind).planIndex,null);
}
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
