"""Подписи и текст. Ввод, предпросмотр и отмена без провайдера и телефона."""
from pathlib import Path
import subprocess

from _node import require_node

ROOT = Path(__file__).resolve().parents[2] / "frontend/js"


def test_story_assist_explicit_preview_and_rollback():
    script = r"""
const assert = require('node:assert/strict'), vm = require('vm'), fs = require('fs');
const d = {kind:'album', text:'Мой текст', outline:'Начало\nФинал', profile:'@me', files:['1.png']};
const calls = [], target = {url:'https://mock.invalid/v1',model:'test'};
const nodes = {storyText:{value:d.text}, assistTopic:{value:''}, assistToggle:{},
    storyAssist:{}, modal:{classList:{contains:()=>true}}};
for (const el of Object.values(nodes)) el.focus = ()=>{};
const ctx = {assert, calls, nodes, d, target, URL, STAGES:{draft:d},
    $:id=>nodes[id], recIcon:()=>'', t:k=>k, esc:s=>s.replaceAll('<','&lt;'),
    storyField:(key,value)=>{d[key]=value}, api:async()=>target,
    post:async(path,body)=>{calls.push({path,body});return {text:'<вариант>'}}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1]+'/story-assist.js','utf8'),ctx);
vm.runInContext(`(async()=>{
    storyAssistHtml(d);
    await storyAssistToggle();
    storyAssistMode('draft');
    storyAssistPlan();
    assert.equal(nodes.assistTopic.value,d.outline);
    assert.equal(calls.length,0);
    await storyAssistSend();
    assert.equal(calls.length,1);
    assert.equal(calls[0].path,'/api/ai/story-text');
    assert.deepEqual(calls[0].body,{kind:'album',mode:'draft',text:d.outline,...target});
    assert.equal(d.text,'Мой текст');
    assert(nodes.storyAssist.outerHTML.includes('&lt;вариант>'));
    storyAssistToggle();
    assert.equal(d.text,'Мой текст');
    await storyAssistToggle();
    await storyAssistSend();
    assert.equal(calls[1].body.mode,'improve');
    storyAssistApply();
    assert.equal(d.text,'<вариант>');
    storyAssistUndo();
    assert.equal(d.text,'Мой текст');
    await storyAssistToggle();
    storyAssistMode('shorten');
    await storyAssistSend();
    d.text = 'Новая правка';
    storyAssistApply();
    assert.equal(d.text,'Новая правка');
    assert(nodes.storyAssist.outerHTML.includes('story.assist_changed'));
    let finish;
    post = ()=>new Promise(resolve=>{finish=resolve});
    const pending = storyAssistSend();
    storyAssistToggle();
    await storyAssistToggle();
    finish({text:'устарело'});
    await pending;
    assert(!nodes.storyAssist.outerHTML.includes('устарело'));
    post = async()=>{throw Object.assign(new Error('stale'),{status:409})};
    await storyAssistSend();
    assert(nodes.storyAssist.outerHTML.includes('story.assist_retry'));
    assert.equal(d.text,'Новая правка');
})()`,ctx).then(()=>console.log('ok')).catch(e=>{console.error(e);process.exitCode=1;});
"""
    result = subprocess.run([require_node(), "-e", script, str(ROOT)],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0 and result.stdout.strip() == "ok", result.stderr
