"""Import reaches a validated preview without dispatching work or adopting stale reads."""
from pathlib import Path
import subprocess
from _node import require_node


def test_csv_import_preview_and_dialog_ownership():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/task-package.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={tpRoot:{},mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>true}}};
const calls=[],pending=[];let focused=null;
nodes.tpPreview={focus(options){focused={id:'tpPreview',options};}};
const c={window:{},console,S:{scenarios:[{key:'demo',name:'Demo',params:{message:{type:'string'}}}],devices:[]},
 $:id=>nodes[id],esc:String,modalSheet(){},openModal(){},sessionStorage:{getItem:()=>null},
 api:async()=>[],post:(url,data)=>new Promise((resolve,reject)=>{calls.push({url,data});pending.push({resolve,reject});})};
vm.createContext(c);
vm.runInContext(fs.readFileSync(require('path').join(require('path').dirname(process.argv[1]),'task-package-list.js'),'utf8'),c);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const tick=()=>new Promise(setImmediate);
const preview={preview_id:'p',preview_revision:'r',valid:true,headers:['serial','message'],rows:[{row_id:'one',line:2,serial:'A',params_preview:{message:'hello'},errors:[]}]};
async function open(){nodes.tpRoot={};c.tpOpen('demo');await tick();return c.window.TP;}
(async()=>{
 let s=await open();
 assert.equal(nodes.mTitle.textContent,'Запуск с разными данными');
 assert.ok(nodes.tpRoot.innerHTML.includes('телефон 01 → текст А, телефон 02 → текст Б'));
 assert.match(nodes.mActs.innerHTML,/<button id="tpPreviewButton"[^>]* hidden disabled>/,'empty import must not offer a dead check button');
 nodes.mBody.scrollTop=420;
 const imported=c.tpFile({name:'tasks.csv',size:22,text:async()=> 'serial,message\nA,hello'});await tick();
 assert.equal(calls.length,1,'file selection should request a preview without another click');
 assert.equal(calls[0].url,'/api/task-packages/preview');assert.equal(calls[0].data.csv,'serial,message\nA,hello');
 pending.shift().resolve(preview);await tick();
 assert.equal(calls.length,2,'exact column mapping must still receive server validation');
 assert.equal(calls[1].data.mapping.message,'param:message');pending.shift().resolve(preview);await tick();
 assert.equal(calls.at(-1).url,'/api/devices/readiness');pending.shift().resolve({devices:{A:{status:'measured',age_ms:0,report:{}}}});await imported;
 assert.equal(nodes.mBody.scrollTop,0,'validated result retained file-picker scroll');
 assert.equal(focused?.id,'tpPreview','explicit validation did not focus the result');assert.equal(focused.options.preventScroll,true);
 focused=null;nodes.mBody.scrollTop=210;c.tpRender();
 assert.equal(nodes.mBody.scrollTop,210,'ordinary render resets current reading position');assert.equal(focused,null,'ordinary render steals focus');
 assert.equal(s.preview.preview_id,'p');assert.equal(s.trial,'one');assert.equal(s.busy,false);
 assert.equal(s.csvFileName,'tasks.csv');assert.equal(s.csvFileEdited,false);
 assert.ok(nodes.tpRoot.innerHTML.includes('Импортирован: tasks.csv'));
 assert.match(nodes.tpRoot.innerHTML,/<input id="tpCsvFile"[^>]*hidden/);
 const sourceTag=()=>nodes.tpRoot.innerHTML.match(/<details id="tpSourceOptions"[^>]*>/)?.[0] || '';
 assert.ok(sourceTag(),'source must have one accessible disclosure');
 assert.ok(!sourceTag().includes(' open'),'validated source obscures the result');
 assert.ok(nodes.tpRoot.innerHTML.indexOf('Задания из таблицы')<nodes.tpRoot.innerHTML.indexOf('class="tp-launch-options"'),'launch settings precede rows');
 assert.ok(nodes.tpRoot.innerHTML.indexOf('class="tp-launch-options"')<nodes.tpRoot.innerHTML.indexOf('class="tp-readiness"'),'readiness precedes its scope settings');
 assert.match(nodes.tpRoot.innerHTML,/<div class="tp-table" tabindex="0" role="region" aria-label="Задания из таблицы">/);
 // Revealing the source must preserve bytes, mapping and the exact readiness receipt.
 const originalCsv=s.csv,originalMapping=s.mapping;
 s.readiness={key:'keep'};const originalReadiness=s.readiness;
 nodes.tpSourceOptions={open:true};c.tpSourceToggle(nodes.tpSourceOptions);c.tpRender();
 assert.ok(sourceTag().includes(' open'));assert.equal(s.csv,originalCsv);assert.equal(s.mapping,originalMapping);assert.equal(s.readiness,originalReadiness);
 c.tpSourceToggle({open:false});assert.equal(s.sourceOpen,true,'detached toggle adopted');
 nodes.tpSourceOptions.open=false;c.tpSourceToggle(nodes.tpSourceOptions);c.tpRender();assert.ok(!sourceTag().includes(' open'));
 nodes.tpSourceOptions.open=true;c.tpSourceToggle(nodes.tpSourceOptions);

 nodes.tpCsvSource={textContent:''};
 // Editing validated CSV hides stale launch choices without replacing the input DOM.
 const launchOptions={hidden:false},buttonClasses=new Set();
 nodes.tpRoot.querySelector=selector=>selector==='.tp-launch-options'?launchOptions:null;
 nodes.tpAccept={disabled:false,hidden:false};
 nodes.tpPreviewButton={disabled:false,classList:{add:name=>buttonClasses.add(name)}};
 const renderedRoot=nodes.tpRoot.innerHTML;
 c.tpChange('csv','serial,message\nA,edited',false);
 assert.equal(s.preview,null);assert.equal(nodes.tpRoot.innerHTML,renderedRoot,'typing replaced input DOM');assert.equal(s.sourceOpen,true);
 assert.equal(launchOptions.hidden,true);assert.equal(nodes.tpAccept.hidden,true);assert.equal(nodes.tpAccept.disabled,true);
 assert.equal(nodes.tpPreviewButton.disabled,false);assert.ok(buttonClasses.has('primary'));
 assert.equal(s.csvFileEdited,true);assert.equal(nodes.tpCsvSource.textContent,'Текст изменён после импорта: tasks.csv');
 // A new valid result restores the normal actions on the next render.
 s.preview=preview;s.trial='one';c.tpRender();
 assert.match(nodes.tpRoot.innerHTML,/<div class="tp-launch-options">/);
 assert.match(nodes.mActs.innerHTML,/<button id="tpPreviewButton" onclick=/);
 assert.ok(nodes.mActs.innerHTML.includes('tpAccept'));
 assert.ok(nodes.tpRoot.innerHTML.includes('tpRollout(this.value)'));assert.ok(nodes.mActs.innerHTML.includes('tpAccept'));
 assert.ok(calls.every(call=>['/api/task-packages/preview','/api/devices/readiness'].includes(call.url)),'import dispatched work');

 // Replacing a file cannot reuse its predecessor's validated trial while the bytes load.
 let read;const replacement=c.tpFile({name:'replacement.csv',size:10,text:()=>new Promise(resolve=>read=resolve)});
 assert.equal(s.preview,null);assert.equal(s.trial,'');assert.equal(s.busy,true);
 assert.ok(!nodes.mActs.innerHTML.includes('tpAccept'),'old trial remains actionable while reading replacement');
 read('serial,message\nB,new');await tick();pending.shift().resolve(preview);await tick();pending.shift().resolve(preview);await tick();pending.shift().resolve({devices:{A:{status:'measured',age_ms:0,report:{}}}});await replacement;
 assert.equal(s.csvFileName,'replacement.csv');assert.equal(s.csvFileEdited,false);
 assert.ok(nodes.tpRoot.innerHTML.includes('Импортирован: replacement.csv'));
 await c.tpFile({name:'unreadable.csv',size:10,text:async()=>{throw Error('read failed');}});
 assert.equal(s.csvFileName,'replacement.csv','failed replacement must not mislabel retained text');
 assert.equal(s.csvFileEdited,false);assert.ok(s.error);

 // An old dialog cannot send a preview after the new dialog takes ownership.
 const count=calls.length;let late;
 const old=c.tpFile({size:10,text:()=>new Promise(resolve=>late=resolve)});s=await open();late('serial\nSTALE');await old;
 assert.equal(calls.length,count);assert.equal(s.csv,'');assert.equal(s.preview,null);assert.equal(s.busy,false);assert.equal(s.csvFileName,'');
 let fail;const staleError=c.tpFile({size:10,text:()=>new Promise((_,reject)=>fail=reject)});s=await open();fail(Error('old read'));await staleError;
 assert.equal(s.error,'');assert.equal(s.busy,false);

 // Empty, oversize and unreadable files do not create requests; recoverable errors stay visible.
 await c.tpFile({size:0,text:async()=>''});assert.equal(calls.length,count);assert.equal(s.busy,false);
 await c.tpFile({size:1048577,text:()=>{throw Error('must not read');}});assert.equal(calls.length,count);assert.ok(s.error);
 await c.tpFile({size:10,text:async()=>{throw Error('read failed');}});assert.equal(calls.length,count);assert.ok(s.error);assert.equal(s.busy,false);
 const failed=c.tpFile({size:12,text:async()=> 'serial\nA'});await tick();pending.shift().reject(Error('server unavailable'));await failed;
 assert.equal(s.error,'server unavailable');assert.equal(s.busy,false);assert.equal(s.preview,null);
 assert.ok(sourceTag().includes(' open'),'failed validation hides correction fields');
 assert.ok(nodes.tpRoot.innerHTML.indexOf('id="tpError"')<nodes.tpRoot.innerHTML.indexOf('id="tpSourceOptions"'),'request error is buried below source');
 // Invalid rows are explicit, with correction fields open and no launch offered.
 s.preview={...preview,valid:false,errors:['Укажите телефон'],rows:[{...preview.rows[0],errors:['Телефон не найден']}]};s.error='';s.sourceOpen=false;c.tpRender();
 assert.ok(sourceTag().includes(' open'));assert.ok(nodes.tpRoot.innerHTML.includes('Телефон не найден'));
 assert.ok(nodes.tpRoot.innerHTML.indexOf('Телефон не найден')<nodes.tpRoot.innerHTML.indexOf('id="tpSourceOptions"'));
 assert.ok(nodes.tpRoot.innerHTML.includes('Назначение колонок'));assert.ok(!nodes.mActs.innerHTML.includes('tpAccept'));

 assert.ok(!nodes.mActs.innerHTML.includes('tpAccept'));

 // Pasted text keeps one explicit validation step and exposes no launch controls prematurely.
 s=await open();assert.ok(!nodes.tpRoot.innerHTML.includes('tpRollout(this.value)'));
 assert.ok(!nodes.mActs.innerHTML.includes('tpAccept'));
 nodes.tpPreviewButton={disabled:true};c.tpChange('csv','serial,message\nC,pasted',false);
 assert.equal(nodes.tpPreviewButton.disabled,false);assert.equal(s.preview,null);
 assert.equal(nodes.tpPreviewButton.hidden,false);
 c.tpChange('csv','   ',false);assert.equal(nodes.tpPreviewButton.disabled,true);assert.equal(nodes.tpPreviewButton.hidden,true);
 // Optional attachments collapse by default; meaningful state and user choice stay visible.
 const asset={id:'a'.repeat(32),name:'clip.mp4',size:4,sha256:'b'.repeat(64)};
 s.assetsSupported=true;s.assets=[];s.assetError='';s.assetsOpen=false;s.uploadProgress='';
 const assetsTag=()=>c.tpAssetsHtml(s,c.S.scenarios[0]).match(/<details id="tpAssetsOptions"[^>]*>/)[0];
 assert.ok(!assetsTag().includes(' open'),'empty optional files expanded');
 s.readiness={key:'keep'};const measured=s.readiness;
 nodes.tpAssetsOptions={open:true};c.tpAssetsToggle(nodes.tpAssetsOptions);c.tpRender();assert.ok(assetsTag().includes(' open'));
 assert.equal(s.readiness,measured,'disclosure invalidated readiness');
 nodes.tpAssetsOptions.open=false;c.tpAssetsToggle(nodes.tpAssetsOptions);assert.ok(!assetsTag().includes(' open'));
 c.tpAssetsToggle({open:true});assert.equal(s.assetsOpen,false,'detached toggle adopted');
 s.assets=[asset];assert.ok(assetsTag().includes(' open'));assert.ok(c.tpAssetsHtml(s,c.S.scenarios[0]).includes('clip.mp4'));
 s.assets=[];s.uploadProgress='Загружаю clip.mp4';assert.ok(assetsTag().includes(' open'));
 s.uploadProgress='';s.assetError='Upload failed';assert.ok(assetsTag().includes(' open'));assert.ok(c.tpAssetsHtml(s,c.S.scenarios[0]).includes('Upload failed'));
 s.assetsSupported=null;assert.ok(assetsTag().includes(' open'),'availability failure hidden');
 s.assetsSupported=false;assert.equal(c.tpAssetsHtml(s,c.S.scenarios[0]),'');
 // A slow attachment catalog must not replace the packages list with a create form.
 let catalogResolve;const listed=[{package_id:'a'.repeat(32),scenario:'demo',total:3,trial_status:'passed'}];
 c.api=url=>url==='/api/task-assets'?new Promise(resolve=>catalogResolve=resolve):Promise.resolve(listed);
 await c.tpList();const listHtml=nodes.tpRoot.innerHTML;
 assert.ok(listHtml.includes('data-package='));assert.equal(nodes.mTitle.textContent,'Запуски с разными данными');
 assert.ok(nodes.mActs.innerHTML.includes('openRunDialog({dataMode:true})'),'list has no native preparation action');
 catalogResolve([]);await tick();assert.equal(nodes.tpRoot.innerHTML,listHtml,'late asset catalog replaced package list');
 c.api=async()=>[];await c.tpList();await tick();
 assert.ok(nodes.tpRoot.innerHTML.includes('Запусков пока нет'),'empty history not explained');
 assert.ok(!nodes.tpRoot.innerHTML.includes('tpCsvFile'),'empty history must not open CSV import');
 assert.ok(nodes.mActs.innerHTML.includes('openRunDialog({dataMode:true})'),'native preparation is unavailable');
 assert.ok(nodes.mActs.innerHTML.includes('tpOpen()'),'optional CSV import is unavailable');
 console.log('DONE');
})().catch(error=>{console.error(error);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
