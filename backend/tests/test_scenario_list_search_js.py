"""Поиск по действиям сохраняет порядок строк и выбранный сценарий."""
from test_scenarios_scale_js import run_js


def test_search_step_text_and_rank_title_before_templates():
    run_js(r"""
ctx.esc=value=>String(value).replaceAll('<','&lt;');
S.scenarios=[
 {key:'tpl',template:true,name:'Тест WB',steps_text:[{text:'Назад'},{text:'Нажать «Ёлка <item>»'}]},
 {key:'first',name:'WB елка'},
 {key:'other',name:'Другой',params:{entry:{default:'секрет'}}}
];
ctx.filter.q='wb ЕлКА';
ctx.scRenderList();
const html=nodes.scCards.innerHTML;
assert(html.indexOf("pickScenario('first')")<html.indexOf("pickScenario('tpl')"));
assert(html.includes('scen.match_step')&&html.includes('Нажать «Ёлка &lt;item>»'));
assert(!html.includes('<item>')&&!html.includes('секрет'));
ctx.filter.q='секрет';assert.equal(ctx.scVisible(S.scenarios).length,0);
ctx.filter.q='Ёлка';ctx.filter.kind='mine';assert.equal(ctx.scVisible(S.scenarios).length,1);
""")


def test_sort_short_and_natural_name_does_not_mutate_source():
    run_js(r"""
S.scenarios=[{key:'a',name:'Тест 11',steps:3},{key:'b',name:'Тест 2',steps:6,template:true},
 {key:'c',name:'Тест 3',command:true}];
const order=()=>ctx.scOrdered(ctx.scVisible(S.scenarios)).map(item=>item.key).join('');
ctx.scSetKind('short');assert.equal(order(),'abc');
ctx.scSetKind('alpha');assert.equal(order(),'bca');
assert.equal(S.scenarios.map(item=>item.key).join(''),'abc');
ctx.scSetKind('all');assert.equal(order(),'bca');
""")
