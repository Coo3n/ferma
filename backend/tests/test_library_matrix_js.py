"""Generate and inspect the complete library in isolation. No action gets executed."""
import ast
import json

import pytest

from farm.recorder import codegen, presets, steps
from test_mode_regressions_js import run_js


FILES = ["recorder.js", "blocks.js", "stepfail.js", "steptools.js", "findhow.js",
         "phrases.js", "apppick.js", "addstep.js"]

EXTRA = [
    dict(kind='long_tap',args={'x':.4,'y':.35,'duration':.8}),
    dict(kind='click',args={},selector={'call':'click','args':'text="Корзина"'}),
    dict(kind='wait',args={'timeout':15},any=['text="Термос"']),
    dict(kind='wait_gone',args={'timeout':12},any=['text="Подождите"']),
    dict(kind='telegram_channel',args={'channel':'@example_channel'}),
    dict(kind='expect',args={'name':'Каталог'},any=['text="Каталог"']),
    dict(kind='budget',args={'name':'test','limit':12}),
    dict(kind='finish',args={'result':'ok','reason':'Готово'}),
    dict(kind='call',args={'scenario':'example_test'}),
    dict(kind='account_check',args={'resource_id':'org.example:id/profile','package':'org.example','platform':'vk'}),
]


def _values(row):
    fields = dict(package='org.example.app', min_version='1.2', name='result',
                  first="Москва", second="Тверская", query="Термос №2", cmd="echo test",
                  text="{синий|белый}", url="https://example.com/")
    result = {}
    for field in row['inputs']:
        key = field['name']
        if field.get('choices'):
            result[key] = next(iter(field['choices']))
        elif 'default' in field:
            result[key] = str(field['default'])
        else:
            result[key] = fields[key]
    return result


RUN = r"""
modalSheet=()=>{};recRender=()=>{};recSave=()=>{};appPickFill=()=>{};
PLATFORM_NAMES={vk:'VK',inst:'Instagram',tg:'Telegram',tiktok:'TikTok'};
APK_LIB={list:[]};declOfNum=(n,forms)=>forms[0];S.scenarios=[];REC.lib=LIBRARY;
const cases=[], plan=addStepPlan({sel:0,depth:0,depthMax:3,phone:true});
const cards=addStepBuildCards(plan,REC.lib);
function collect(key){
    const raw=JSON.parse(JSON.stringify(recPayload({name:'Test'}).steps));
    const views=REC.steps.map((step,i)=>{
        const html=recStepBody(step,i);
        return {label:recLabel(step),code:recCode(step,i),
            fields:[...new Set(Array.from(html.matchAll(/(?:onclick|onchange|oninput)="([a-zA-Z]+)\(/g),m=>m[1]))]};
    });
    for (const step of [...REC.steps]) {
        const {id,kind,args}=step;
        switch(kind){
            case 'key':recCommandEdit(id,'name',args.name==='enter'?'back':'enter'); break;
            case 'type':if(args.account) recSetTypeSource(id,(args.account==='vk'?'tg':'vk')+':'+args.field);
                else recEditValue(id,'Тест');break;
            case 'sleep':recEditValue(id,'.25');break;
            case 'shell':recEditValue(id,'echo changed');break;
            case 'open_url':recEditValue(id,'https://example.org/');break;
            case 'telegram_channel':recEditValue(id,'@another_channel');break;
            case 'screenshot':recEditValue(id,'second');break;
            case 'launch_app':case 'stop_app':case 'ensure_app':recEditValue(id,'org.another.app');break;
            case 'finish':recCommandEdit(id,'result','fail');recCommandEdit(id,'reason','Нет результата');break;
            case 'proxy':recNewSet(id,'proxy',args.off?'vk':'off');break;
            case 'wait':case 'wait_gone':recNewSet(id,'timeout',31);break;
            case 'budget':recBudgetSet(id,'limit',3);break;
            case 'account_check':recAccountSet(id,'timeout',20);break;
            case 'expect':recEditAnchor(id,'Обновлено');break;
            case 'double_tap':case 'tap':case 'long_tap':
                if(kind==='long_tap') recCommandEdit(id,'duration','1.25');
                VP={point:[.45,.32]};howApply(id,'point');
                if(kind==='long_tap') assert.equal(step.args.duration,1.25);
                break;
            case 'swipe':recDrawSwipe(id);node('gestureTime').value='0.61';node('gestureApply').onclick();break;
            case 'click':case 'call':case 'unlock':recSetRepeat(id,2);break;
        }
    }
    const edited=recPayload({name:'Test'}).steps;
    cases.push({key,raw,views,edited,editedCode:REC.steps.map((s,i)=>recCode(s,i))});
}
for(const [i,row] of REC.lib.entries()) {
    REC.steps=[];REC.open=null;REC.nextId=1;
    const values=VALUES[i];
    try {
        const card=cards.find(c=>c.preset===row.key);
        assert.ok(card && card.html().includes('recLibPick('+i+')'));
        const select={focus(){},removeAttribute(){}};
        appPickValue=()=>values.package;
        for(const field of row.inputs){
            Object.assign(node('lib_'+field.name),select,{value:values[field.name],querySelector:()=>select});
        }
        node('addTextMode').value='replace';node('addTextMethod').value='auto';
        recLibPick(i);
        if (!REC.steps.length) {
            for(const field of row.inputs) assert.ok(node('mBody').innerHTML.includes('lib_'+field.name), field.name);
            recLibSubmit(i);
        }
        assert.equal(REC.steps.length,row.steps.length);
        collect(row.key);
    } catch (e) {cases.push({key:row.key,error:e.stack.slice(0,240)})}
}
for(const step of EXTRAS) {
    REC.steps=[];REC.nextId=1;REC.open=null;
    try{recPush(step);collect('+'+step.kind)} catch(e){cases.push({key:'+'+step.kind,error:e.stack.slice(0,240)})}
}
console.log(JSON.stringify(cases));
"""


def rows():
    return json.loads(run_js(FILES, RUN.replace('LIBRARY',json.dumps(presets.PRESETS))
                          .replace('VALUES',json.dumps(list(map(_values,presets.PRESETS))))
                          .replace('EXTRAS',json.dumps(EXTRA))))


@pytest.fixture(scope="module")
def result():
    return {row['key']:row for row in rows()}


@pytest.mark.parametrize('key', [r['key'] for r in presets.PRESETS]+['+'+s['kind'] for s in EXTRA])
def test_library_form_preview_and_codegen(result,key):
    row=result[key]
    assert 'error' not in row, row.get('error')
    normalized=steps.normalize_steps(row['raw'])
    assert len(normalized)==len(row['views'])
    if not key.startswith('+'):
        preset=next(p for p in presets.PRESETS if p['key']==key)
        expected=steps.normalize_steps(presets.fill(preset,_values(preset)))
        assert [(s['kind'],s['args']) for s in normalized]==[(s['kind'],s['args']) for s in expected]
    compile(codegen.render({'name':'Test'}, {},normalized),'library','exec')
    for index,(s,view) in enumerate(zip(normalized,row['views']),1):
        assert view['label'] and view['code']
        assert view['fields']
        if s['kind']=='account_check':
            s=dict(s,step_id=str(index))
        if s['kind'] not in steps.BLOCKS:
            assert ast.dump(ast.parse(view['code'])) == ast.dump(ast.parse(codegen._call(s)))
    edited=steps.normalize_steps(row['edited'])
    assert edited!=normalized
    compile(codegen.render({'name':'Test'}, {}, edited),'edited-library','exec')
    for index,(s,code) in enumerate(zip(edited,row['editedCode']),1):
        if s['kind']=='account_check':
            s=dict(s,step_id=str(index))
        if s['kind'] not in steps.BLOCKS:
            assert ast.dump(ast.parse(code)) == ast.dump(ast.parse(codegen._call(s)))
