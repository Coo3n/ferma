"""The offline composer must never treat a local preview as a device check."""
import subprocess
from pathlib import Path

from _node import require_node


def test_preview_files_target_and_edit_round_trip():
    source = Path(__file__).resolve().parents[2] / "frontend"
    script = r"""
const assert=require('node:assert/strict'), vm=require('vm'), fs=require('fs');
const words=JSON.parse(fs.readFileSync('strings/ru.json','utf8')), nodes={}, records=new Map();
const el=()=>({dataset:{},focus(){},classList:{toggle(){}},querySelectorAll:()=>[],querySelector:()=>el()});
for (const name of ['mTitle','mBody','storyPreview','storyDestination','storyCompose','storyNext','storyBack',
    'storyPhone','storyDone','storyState','storyCount','storyClear','storyExample','storySlide','storyPosition']) nodes[name]=el();
const c={STAGES:{},S:{devices:[],hidden:new Set(['hidden'])},$:id=>nodes[id],t:k=>words[k],recIcon:()=>'',
  esc:s=>String(s).replaceAll('<','&lt;').replaceAll('"','&quot;'),
  localStorage:{setItem:(k,v)=>records.set(k,v),getItem:k=>records.get(k)}};
vm.createContext(c);vm.runInContext(fs.readFileSync('js/story-drafts.js','utf8'),c);
const d=c.STAGES.draft={kind:'post',text:'<img src=x> hello\nthere',profile:'',serial:'',files:[]};
nodes.mBody.scrollTop=88;
c.storyReview(true);
assert(nodes.storyDone.hidden===false && nodes.storyPhone.hidden && nodes.storyDestination.hidden);
assert(nodes.storyPreview.innerHTML.includes('&lt;img src=x> hello\nthere'));
assert(!nodes.storyPreview.innerHTML.includes('<img src=x>'));
assert(c.storyIssue(d));
c.storyReview(false);
assert(!nodes.storyCompose.hidden && nodes.storyPreview.hidden && nodes.mBody.scrollTop===88);
assert.equal(nodes.storyPreview.innerHTML,'');
c.S.devices=['hidden','busy','one','disabled'].map(serial=>({serial,online:true,busy_job:serial==='busy',enabled:serial!=='disabled'}));
c.storyReview(true);
assert.equal(d.serial,'one');
assert(nodes.storyPhone.disabled && !nodes.storyPhone.hidden);
c.storyField('profile','@test');
assert(!nodes.storyPhone.disabled && !nodes.storyDestination.hidden);
assert.equal(c.storyRead('post').text,d.text);
c.storyReview(false);
c.S.devices[2].online=false;
c.S.devices.push({serial:'two',online:true});
c.storyReview(true);
assert.equal(d.serial,'one','do not silently change a selected phone');
assert(nodes.storyPhone.disabled);
c.storyReview(false);
c.S.devices[2].online=true;
d.serial='';
c.storyReview(true);
assert.equal(d.serial,'','several phones require a choice');
c.storyReview(false);
d.kind='album';
d.files=[{name:'a.png',file:{},size:1,url:'blob:a'},{name:'<b>.png',file:{},size:2,url:'blob:b'}];
const album=c.storyAlbumHtml(d);
assert.equal((album.match(/story-photo-actions/g)||[]).length,1);
assert(!album.includes('<b>.png'));
nodes.storySlide.dataset.index='0';
c.storyTurn(-1);
assert(nodes.storySlide.innerHTML.includes('blob:b'));
assert.equal(nodes.storyPosition.textContent,'2 / 2');
c.storyTurn(1);
assert(nodes.storySlide.innerHTML.includes('blob:a'));
c.storyStore(d);
const restored=c.storyRead('album');
assert(!JSON.stringify(restored).includes('blob:'));
assert(c.storySlide(restored,0).includes(words['story.missing']));
assert(!c.storySlide(restored,0).includes('<img'));
assert(c.storyIssue(restored).includes('Восстановлены только названия'));
"""
    result = subprocess.run([require_node(), "-e", script], cwd=source, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
