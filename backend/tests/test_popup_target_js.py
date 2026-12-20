"""Popup target selection is local to the snapshot and cannot write on incidental clicks."""
from test_mode_regressions_js import run_js


SETUP = r"""
REC={edit:null}; S.scenarios=[]; S.active='demo';
const writes=[],notices=[];
const shell={inert:false};
let shots=0,opened=true;
node('vpSide').isConnected=true;
node('vpSide').closest=()=>shell;
node('modal').classList.contains=()=>opened;
recIcon=()=>'';recNodeLabel=n=>n.text||n.description||n.resourceId;
recApp=p=>p;repairParseSel=vpParse;
popRerender=()=>{};
vpRender=()=>{node('mActs').innerHTML=VP.opts.acts(VP)};
closeModal=()=>opened=false;
toast=m=>notices.push(m);
post=async(url,payload)=>{writes.push({url,payload});return {name:payload.name}};
api=async(url,params)=>{writes.push({url,method:params.method,payload:JSON.parse(params.body)});return {ok:true}};
vpCrop=async()=> 'crop';
const opt=(args,extra={})=>({call:'click',args,...extra});
const make=(text,extra={})=>({text,package:'demo.app',clickable:true,
    selectors:[opt('text='+JSON.stringify(text))],modalRoot:0,...extra});
let data=[];
vpOpen=opts=>{
    shots++;opened=true;
    const visible=popWindowNodes(data);
    Object.assign(VP,{opts:{...opts,noCrop:true},token:shots,serial:'demo',node:null,choice:null,
      popupNodes:visible,list:visible,dump:{nodes:data}});
};
const pick=(data_,idx=0)=>{data=data_;popNew('','demo');vpPick(data[idx])};
"""


def popup(body):
    output = run_js(['vpick.js', 'popups.js'], SETUP + body + "\nconsole.log('done');")
    assert output.strip().endswith("done")


def test_popup_reselect_on_same_snapshot_and_keep_only_top_window():
    popup(r"""
const behind=make('Фон',{modalRoot:null});
const good=make('Применить',{idObfuscated:true,resourceId:'demo.app:id/a',
    selectors:[opt('resourceId="demo.app:id/a"',{obfuscated:true}),opt('text="Применить"')]});
pick([make('Закрыть'),good,behind]);
assert(!VP.list.includes(behind));
assert(popChoiceHtml(VP).includes('Выбрать другую кнопку'));
popChooseAgain();assert.equal(VP.node,null);assert.equal(VP.choice,null);
vpPick(behind);assert.equal(VP.node,null);
vpPick(good);assert.equal(VP.choice,'text="Применить"');
assert.equal(shots,1);assert.equal(writes.length,0);
await popSave();
assert.deepEqual(writes[0].payload.when,[{text:'Применить'}]);
assert(!('anchor' in writes[0].payload));
""")


def test_popup_blocks_ambiguous_unknown_app_and_missing_or_transient_anchor():
    popup(r"""
pick([make('Применить'),make('Применить')]);
assert.equal(VP.options[0].n,2);
await popSave();assert.equal(writes.length,0);
pick([make('Применить',{package:''})]);
await popSave();assert.equal(writes.length,0);
POP.scope='all';await popSave();assert.equal(writes[0].payload.package,'');
pick([make('ОК'),make('Фон',{modalRoot:null}),make('Чужое',{package:'demo.other'}),
    make('Счётчик',{textDynamic:true}),make('Данные',{inputField:true}),make('Секрет',{password:true}),
    make('Дубликат'),make('Дубликат'),make('',{description:'Обновление приложения',clickable:false})]);
assert.deepEqual(VP.popupAnchors,[{description:'Обновление приложения'}]);
assert(node('mActs').innerHTML.includes('disabled'));
await popSave();assert.equal(writes.length,1);
popAnchorChange(0);assert(!node('mActs').innerHTML.includes('disabled'));
await popSave();assert.deepEqual(writes[1].payload.anchor,{description:'Обновление приложения'});
pick([make('',{resourceId:'demo.app:id/ab',idObfuscated:true,selectors:[opt('resourceId="demo.app:id/ab"')]}),make('Новый заказ')]);
await popSave();assert.equal(writes.length,2);
popAnchorChange(0);await popSave();
assert.deepEqual(writes[2].payload.anchor,{text:'Новый заказ'});
""")


def test_popup_edits_existing_target_atomically_and_locks_selection_while_saving():
    popup(r"""
const original={name:'Моё правило',source:'demo.app',when:{any:[{text:'Отмена'}]},
    action:{click:{text:'Отмена'}},anchor:{text:'Уведомления'}};
POP.rules=[original];
assert(popRuleRow(original).includes('Уведомления'));
assert(popEditHtml(original).includes('popReplace('));
data=[make('Применить'),make('По умолчанию'),make('Уведомления')];
popReplace(original.name,original.source);
vpPick(data[0]);
await popSave();
assert.equal(writes.length,0);
popAnchorChange(1);
let crop;
vpCrop=()=>new Promise(resolve=>{crop=resolve});
const pending=popSave();
assert(shell.inert);popChooseAgain();vpPick(data[1]);popAnchorChange(0);
assert.equal(VP.node,data[0]);assert.equal(VP.popupAnchor.text,"Уведомления");
crop('new crop');await pending;
assert(!shell.inert);assert.equal(writes.length,1);
assert.deepEqual(writes[0],{url:'/api/detours/rules',method:'PUT',payload:{
  name:'Моё правило',package:'demo.app',to_package:'demo.app',action:{click:{text:'Применить'}},
  when:[{text:'Применить'}],img:'new crop',anchor:original.anchor,expected_when:original.when.any,
  expected_action:original.action,expected_anchor:original.anchor}});
""")


def test_popup_suggestion_never_saves_a_rule_from_a_bare_word():
    popup(r"""
schObstacleLabel=()=>({title:'Окно'});
const html=popSideHtml({rules:[],obstacles:[{job:'j',texts:['OK']}]},'demo.app');
assert(!html.includes('popQuickRule('));assert(html.includes('popTeachGap(0)'));
assert.equal(writes.length,0);
""")
