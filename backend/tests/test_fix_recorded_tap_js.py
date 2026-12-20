"""Последний шаг можно поправить на сохранённом снимке, не посылая команд."""
from test_mode_regressions_js import run_js


def test_repick_from_modal_with_no_point_and_reject_stale_deletion():
    run_js(['recorder.js', 'findhow.js'], r"""
const step={id:7,uid:'wb7',kind:'click',shot:'screen',selector:{args:'text="Дешевле"'},
    bounds:[.1,.6,.9,.8],point:null,args:{},near:'text="Сортировка"'};
const frame={screenshot:'screen',nodes:[]};
S.active='demo'; REC.on=true; REC.steps=[step];
recRememberFrame(step, frame);
let opts,deleted=null;
vpOpen=o=>opts=o; recDelete=id=>deleted=id;
recFixTarget(7);
assert.strictEqual(opts.snapshot,frame);
assert.deepEqual(opts.initialPoint,[.5,.7]);
assert(opts.acts({choice:null}).includes('Убрать шаг'));
VP={opts};
REC.steps.push({id:8});howDiscardTap(7);assert.equal(deleted,null);
REC.steps.pop();howDiscardTap(7);assert.equal(deleted,7);
""")


def test_popup_list_uses_child_label_and_unique_window_title():
    run_js(['recorder.js','vpick.js','popups.js'], r"""
const root={id:0,target:0,modalRoot:0};
const heading={id:1,target:1,modalRoot:0,text:'Сортировка',package:'test'};
const row={id:2,target:2,modalRoot:0,class:'android.view.View',clickable:true,
    package:'test',selectorNode:3,selectors:[{args:'text="Дороже"',call:'click'}]};
const label={id:3,target:2,modalRoot:0,text:'Дороже',package:'test'};
Object.assign(VP,{opts:{context:'popup-rule',noCrop:true},token:111,
    list:[row],popupNodes:[root,heading,row,label],dump:{nodes:[root,heading,row,label]}});
repairParseSel=vpParse;vpRender=()=>{};recIcon=()=>'';
assert(popChoiceHtml(VP).includes('Дороже'));
vpPick(row);
assert.equal(VP.popupAnchor.text,'Сортировка');
assert.equal(VP.choice,'text="Дороже"');
""")
