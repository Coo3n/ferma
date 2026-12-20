"""Новые развилки, без подключения телефона и изменения сохранённых шагов."""
from test_selector_choice_js import node

SETUP = r"""
const opt = (args, extra={}) => ({call:'click', matches:1, args, ...extra});
const byId = (id,extra={}) => ({resourceId:'wb:id/'+id,selectors:[opt('resourceId="wb:id/'+id+'"')], ...extra});
const label = (text,extra={}) => ({text, selectors:[opt('text='+JSON.stringify(text))], ...extra});
"""


def test_new_arm_ignores_clock_and_shared_wb_navigation():
    arm = node(SETUP + """
    const nodes = [label('4:31'), label('4:31 AM'), label('Сеть', {package:'com.android.systemui'}),
        byId('snackbarCompose', {text:'Готово'}), byId('bottomBarShadow'),
        byId('bottomBarCompose',{id:5}), label('Главная',{id:6,parent:5}),
        label('Назад'), byId('title',{text:'Способы доставки',selectors:[
            opt('resourceId="wb:id/title"'),opt('text="Способы доставки"')]}),
        byId('deliveryMap')];
    globalThis.S={active:'fake'};
    recLoadDump=async()=>{REC.dump={nodes}};
    recBranchArm().then(result => console.log(JSON.stringify(result)));
    """)
    assert arm == {"name": "Способы доставки", "run": "",
                   "any": ['text="Способы доставки"', 'resourceId="wb:id/deliveryMap"']}


def test_only_foreground_modal_and_no_input_values():
    arm = node(SETUP + """
    const nodes = [byId('catalogTitle', {text:'Каталог'}), label('Секрет',{modalRoot:0,password:true}),
        label('Введённый код',{modalRoot:0,inputField:true}), label('Готово',{modalRoot:0,keyboard:true}),
        label('Пять минут',{modalRoot:0,textDynamic:true}), label('Адрес доставки',{modalRoot:0})];
    console.log(JSON.stringify(recBranchEvidence({nodes})));
    """)
    assert arm["name"] == "Адрес доставки"
    assert arm["any"] == ['text="Адрес доставки"']


def test_obfuscated_id_uses_exact_description_and_skips_duplicate_matches():
    arm = node(SETUP + """
    const nodes = [label('Изменить',{clickable:true,selectors:[opt('text="Изменить"',{matches:3})]}),
        byId('b2',{idObfuscated:true, description:'Сортировка товаров',selectors:[
            opt('resourceId="wb:id/b2"',{obfuscated:true}),opt('description="Сортировка товаров"')]}),
        byId('card',{selectors:[opt('resourceId="wb:id/card", instance=0',{fragile:true})]})];
    console.log(JSON.stringify(recBranchEvidence({nodes})));
    """)
    assert arm["any"] == ['description="Сортировка товаров"']
    assert arm["name"] == "Сортировка товаров"


def test_no_branch_when_only_common_chrome_is_visible():
    result = node(SETUP + """
    globalThis.S={active:'fake'}; globalThis.toast=()=>{};
    recLoadDump=async()=>{REC.dump={nodes:[label('4:31'),byId('bottom_bar_compose'),byId('snackbarCompose')]}};
    recBranchArm().then(result => console.log(JSON.stringify(result)));
    """)
    assert result is None
