"""Выбор «как искать» в конструкторе (recorder.js) — под node, без браузера.

Оператор видит все способы найти элемент, у каждого понятная пометка:
«✓ один на экране», «⚠ похожих: 3», «⚠ текст меняется», «2-й из 3».
"""
import json
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js"

PRELUDE = r"""
const vm = require('vm'), fs = require('fs');
const noop = () => {};
const STR = JSON.parse(fs.readFileSync(process.argv[1] + '/../strings/ru.json', 'utf8'));
const ctx = {console, localStorage: {getItem: () => null, setItem: noop, removeItem: noop},
    document: {querySelector: () => null, addEventListener: noop, getElementById: () => null,
               readyState: 'complete'},
    setTimeout, clearTimeout, Image: function () {},
    esc: v => String(v ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c])),
    t: (k, v) => {
        const s = STR[k];
        if (s == null) throw new Error('нет строки ' + k);
        return v ? s.replace(/\{(\w+)\}/g, (m, n) => (v[n] != null ? v[n] : m)) : s;
    }};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1] + '/recorder.js', 'utf8'), ctx, {filename: 'recorder'});
ctx.run = code => vm.runInContext(code, ctx);
"""


def node(body: str):
    out = subprocess.run(
        [require_node(), "-e", PRELUDE + "vm.runInContext(" + json.dumps(body) + ", ctx);", str(JS)],
        capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


LIKES = """[
  {call: 'click', args: 'resourceId="app:id/like", instance=1', matches: 1, fragile: true, dynamic: false, nth: [2, 3]},
  {call: 'click', args: 'resourceId="app:id/like"', matches: 3, fragile: false, dynamic: false},
  {call: 'click', args: 'description="Нравится"', matches: 3, fragile: false, dynamic: false},
  {call: 'click', args: 'text="125"', matches: 1, fragile: false, dynamic: true},
  {call: 'tap', args: '0.1, 0.4', matches: 1, fragile: true, dynamic: false}]"""


def test_пометки_кандидатов_словами():
    got = node(f"""
    const a = {LIKES};
    console.log(JSON.stringify(a.map(recSelMark)));""")
    assert got[0] == "✓ 2-й из 3 похожих"
    assert got[1] == "⚠ похожих: 3"
    assert got[3] == "✓ один на экране · ⚠ текст меняется"


def test_номер_по_счёту_читается_по_человечески():
    got = node("""console.log(JSON.stringify(recFeatText('resourceId="app:id/like_button", instance=1')));""")
    assert "2-й по счёту" in got and "like button" in got


def test_как_искать_показывает_все_способы_нажатия_но_не_координаты():
    """Координаты — отдельный слой шага; выбор «tap» как основного ронял бы
    сохранение (steps.py принимает у click только call=click)."""
    html = node(f"""
    const step = {{id: 7, kind: 'click', args: {{}}, selector: {{call: 'click', args: 'resourceId="app:id/like", instance=1'}},
                  alts: {LIKES}}};
    console.log(JSON.stringify(recAlts(step)));""")
    assert html.count('name="sel7"') == 4
    assert "0.1, 0.4" not in html
    assert "2-й из 3 похожих" in html and "похожих: 3" in html and "текст меняется" in html


def test_меняющийся_текст_не_попадает_в_запасные_сам():
    got = node(f"""
    const step = {{kind: 'click', selector: {{call: 'click', args: 'resourceId="app:id/like", instance=1'}}, alts: {LIKES}}};
    const automatic = recFallbacks(step);
    step.or = ['resourceId="app:id/like"', 'description="Нравится"'];
    console.log(JSON.stringify([automatic,recFallbacks(step)]));""")
    automatic, manual = got
    assert automatic == []  # Neither the counter nor a selector matching three buttons.
    assert manual == ['resourceId="app:id/like"', 'description="Нравится"']


def test_меняющийся_текст_не_идёт_в_слой_поиска_по_тексту():
    got = node("""console.log(JSON.stringify([
        recTexts({text: '125', description: 'Нравится', textDynamic: true}),
        recTexts({text: 'Войти', description: ''})]));""")
    assert got == [["Нравится"], ["Войти"]]


def test_предупреждение_шага_для_номера_и_для_меняющегося_текста():
    got = node(f"""
    const a = {LIKES};
    console.log(JSON.stringify([recSelWarn(a[0]), recSelWarn(a[1]), recSelWarn(a[3]),
        recSelWarn({{call: 'click', args: 'x="y"', matches: 1, fragile: false}}), recSelWarn({{matches: null}})]));""")
    nth, many, dyn, ok, unknown = got
    assert "2-й" in nth and "3" in nth
    assert "3" in many and "другой" in many
    assert "изменения" in dyn and "не найтись" in dyn
    assert ok == "" and unknown == ""


def test_выбор_способа_пересчитывает_предупреждение():
    got = node(f"""
    REC.steps = [{{id: 7, kind: "click", args: {{}}, selector: {{call: "click", args: "x"}}, alts: {LIKES}}}];
    recRender = () => {{}}; recSave = () => {{}};
    recPickSelector(7, 3);
    const w1 = REC.steps[0].warn;
    recPickSelector(7, 0);
    console.log(JSON.stringify([w1, REC.steps[0].warn, REC.steps[0].selector]));""")
    assert "изменения" in got[0] and "не найтись" in got[0]
    assert "2-й" in got[1]
    assert got[2] == {"call": "click", "args": 'resourceId="app:id/like", instance=1'}


def test_якорь_экрана_не_берёт_меняющийся_текст():
    got = node("""
    const dump = {nodes: [
        {selectors: [{call: 'click', args: 'text="12:45"', matches: 1, fragile: false, dynamic: true}]},
        {selectors: [{call: 'click', args: 'text="Лента"', matches: 1, fragile: false, dynamic: false}]}]};
    console.log(JSON.stringify(recAnchorFeatures(dump)));""")
    assert got == ['text="Лента"']


def test_при_равной_площади_берётся_узел_поверх():
    """Обёртка и кнопка с одинаковыми рамками: нажимали кнопку (она позже в дампе)."""
    got = node("""
    const dump = {nodes: [
        {id: 0, bounds: [0, 0, 1, 1]},
        {id: 1, bounds: [0.1, 0.1, 0.3, 0.2]},
        {id: 2, bounds: [0.1, 0.1, 0.3, 0.2]},
        {id: 3, bounds: [0.5, 0.5, 0.6, 0.6]}]};
    console.log(JSON.stringify([recHit(0.2, 0.15, dump).id, recHit(0.9, 0.9, dump).id]));""")
    assert got == [2, 0]


def test_tap_в_выборе_основного_не_ломает_шаг():
    """Даже если индекс указывает на координаты (старая разметка), селектор шага
    остаётся вызовом click — иначе сохранение получило бы 400."""
    got = node(f"""
    REC.steps = [{{id: 7, kind: "click", args: {{}}, selector: {{call: "click", args: "x=1"}}, alts: {LIKES}}}];
    recRender = () => {{}}; recSave = () => {{}};
    recPickSelector(7, 4);
    console.log(JSON.stringify(REC.steps[0].selector));""")
    assert got == {"call": "click", "args": "x=1"}


def test_click_method_and_backup_survive_draft_without_a_screenshot():
    result = node(r"""
    const alts = [{call:'click',args:'resourceId="app:id/login"',matches:1},
                  {call:'click',args:'text="Войти"',matches:1}];
    REC.steps=[{kind:'click',id:10,uid:'u',args:{},selector:alts[0],alts,
        near:'text="Привет"',point_rel:[.2,.3],shot:'private image',crop:'crop data'}];
    let saved;localStorage.setItem=(_,value)=>{saved=value};recRender=()=>{};
    recPickSelector(10,1);
    const step=JSON.parse(saved).steps[0];
    console.log(JSON.stringify([step.selector.args,recFallbacks(step),step.point_rel,
        step.near,step.shot,step.crop]));
    """)
    assert result == ['text="Войти"', ['resourceId="app:id/login"'], None, None, None, None]


def test_saved_frame_is_only_used_for_the_same_device_and_step():
    result = node(r"""
    globalThis.S={active:'A'};
    const step={uid:'a',shot:'frame'};
    recRememberFrame(step,{screenshot:'frame',nodes:[]});
    const same=recTargetFrame(step);
    S.active='B';const other=recTargetFrame(step);
    S.active='A';step.shot='another';
    console.log(JSON.stringify([same.screenshot,other,recTargetFrame(step)]));
    """)
    assert result == ['frame', None, None]


def test_click_follows_card_when_two_actions_share_the_same_id_and_cards_move():
    from farm.recorder import steps
    from farm.ui import scope, selectors, tree
    from test_scope_js import node as record

    def cards(names):
        rows = []
        for i, name in enumerate(names):
            y = i * 400
            rows.append(f"""
              <node resource-id="app:id/card" bounds="[0,{y}][1000,{y+400}]">
                <node text="{name}" bounds="[20,{y+35}][260,{y+125}]"/>
                <node resource-id="app:id/action" content-desc="Открыть" clickable="true"
                      class="android.widget.Button" bounds="[300,{y+200}][590,{y+300}]"/>
                <node resource-id="app:id/action" content-desc="Сохранить" clickable="true"
                      class="android.widget.Button" bounds="[650,{y+200}][960,{y+300}]"/>
              </node>""")
        return tree.parse('<hierarchy>' + ''.join(rows) + '</hierarchy>', 1000, 1200)

    payload = selectors.to_payload(cards(['Утро', 'Вечер']))
    wire, manual_base = record("""
        REC.dump=DUMP; REC.steps=[]; recMaybeAnchor=recRender=recSave=recCropStep=()=>{};
        recNoteTap({x:.8,y:.54});
        console.log(JSON.stringify([recPayload({name:'pick'}).steps[0], recScopeBase(REC.steps[0])]));
    """, {'nodes': payload, 'screenshot': 'data:x'})
    step = steps.normalize_step(wire)
    assert step.get("near") == 'text="Вечер"'
    assert step["selector"]["args"] == manual_base == 'description="Сохранить"'
    assert not step["selector"].get("fallbacks")
    changed = cards(['Вечер', 'Утро'])
    picked, reason = scope.pick(changed, scope.parse_args(step["selector"]["args"]),
                                near=scope.parse_args(step["near"]))
    assert not reason and picked.description == "Сохранить"
    assert picked.bounds[1] < .3
    assert scope.pick(cards(['Утро']), scope.parse_args(step["selector"]["args"]),
                      near=scope.parse_args(step["near"])) == (None, 'near')


def test_shared_label_is_not_an_automatic_ocr_fallback_or_password_anchor():
    got = node(r"""
    const target={id:0,text:'Готово',selectors:[{call:'click',args:'resourceId="ok"',matches:1}],
                  bounds:[.2,.2,.3,.3]};
    const nodes=[target,{id:1,description:'Готово'}, {id:2,text:'Секрет',password:true}];
    const step=recBuildClickStep(target,{nodes});
    console.log(JSON.stringify([step.texts, recAnchorArgs(nodes,nodes[2])]));
    """)
    assert got == [[], None]


def test_preview_rejects_the_only_remaining_button_if_it_belongs_to_another_card():
    from farm.ui import scope, selectors, tree
    from test_scope_js import node as record

    xml = """<hierarchy><node class="androidx.recyclerview.widget.RecyclerView" bounds="[0,0][500,1000]">
      <node class="Row" bounds="[0,0][500,500]">
        <node text="Утро" bounds="[10,10][150,100]"/>
        <node resource-id="app:id/save" clickable="true" bounds="[10,300][450,400]"/>
      </node>
      <node class="Row" bounds="[0,500][500,1000]">
        <node text="Вечер" bounds="[10,510][150,600]"/>
      </node></node></hierarchy>"""
    ns = tree.parse(xml, 500, 1000)
    assert scope.pick(ns, {"resourceId": "app:id/save"}, near={"text": "Вечер"}) == (None, "target")
    first, _ = scope.pick(ns, {"resourceId": "app:id/save"}, near={"text": "Утро"})
    got = record("""
        const args='resourceId="app:id/save"', nodes=DUMP.nodes;
        const step={id:1,kind:'click',selector:{call:'click',args}};
        REC.steps=[step]; recRender=recSave=()=>{};
        recScopeOnScreen(1);
        const preview=name=>{
            VP.node=nodes.find(n=>n.text===name);
            const s={near:'text='+JSON.stringify(name)};
            const result=[recScopeCount(nodes,args,s),recScopePick(nodes,args,s)?.id,
                          VP.opts.acts(VP).includes('disabled')];
            VP.opts.applyScope(VP);
            return [...result,step.near];
        };
        const missing=preview('Вечер'), present=preview('Утро');
        const evening={near:'text="Вечер"'};
        nodes[0].class='android.widget.ScrollView';
        const noRow=recScopeCount(nodes,args,evening);
        nodes[1].resourceId=nodes[4].resourceId='app:id/card';
        const sameId=recScopeCount(nodes,args,evening);
        console.log(JSON.stringify([missing,present,noRow,sameId]));
    """, {"nodes": selectors.to_payload(ns), "screenshot": "data:x"})
    assert got == [[0, None, True, None], [1, first.id, False, 'text="Утро"'], 1, 0]


def test_compose_action_follows_short_code_after_reordering_and_stops_if_gone():
    from farm.recorder import steps
    from farm.ui import scope, selectors, tree
    from test_scope_js import node as record

    def cards(codes, merged):
        rows = []
        for i, code in enumerate(codes):
            y = i * 400
            title = '' if merged else (
                f'<node class="android.widget.TextView" text="{code}" '
                f'bounds="[40,{y+30}][250,{y+100}]"/>')
            rows.append(f"""
              <node class="android.view.View" text="{code if merged else ''}"
                    bounds="[0,{y}][1000,{y+400}]">
                {title}
                <node class="android.widget.TextView" text="2 ч" bounds="[30,{y+160}][180,{y+215}]"/>
                <node class="android.view.View" clickable="true" bounds="[530,{y+220}][960,{y+340}]">
                  <node class="android.widget.TextView" text="Дополнить"
                        bounds="[590,{y+245}][900,{y+315}]"/>
                </node>
              </node>""")
        xml = ('<hierarchy><node class="androidx.compose.ui.platform.ComposeView" '
               'bounds="[0,0][1000,2000]">' + ''.join(rows) + '</node></hierarchy>')
        return tree.parse(xml, 1000, 2000)

    for merged, kind in [(False, 'near'), (True, 'within')]:
        ns = cards(['QA002', 'QA003', 'QA004', 'QA005', 'QA006'], merged)
        wire = record("""
            REC.dump=DUMP; REC.steps=[]; recMaybeAnchor=recRender=recSave=recCropStep=()=>{};
            recNoteTap({x:.74,y:.34});
            console.log(JSON.stringify(recPayload({name:'pick'}).steps[0]));
        """, {'nodes': selectors.to_payload(ns), 'screenshot': 'data:x'})
        step = steps.normalize_step(wire)
        assert step['selector']['args'] == 'text="Дополнить"'
        assert step.get(kind) == 'text="QA003"'
        assert not step['selector'].get('fallbacks')
        sel = scope.parse_args(step['selector']['args'])
        place = {kind: scope.parse_args(step[kind])}
        moved, _ = scope.pick(cards(['QA003', 'QA002', 'QA006'], merged), sel, **place)
        assert moved.bounds[1] < .2
        assert scope.pick(cards(['QA002', 'QA006'], merged), sel, **place) == (None, kind)


def test_search_field_uses_the_app_edittext_without_recording_its_current_query():
    from farm.recorder import steps
    from farm.ui import selectors, tree
    from test_scope_js import node as record

    xml = """<hierarchy>
      <node class="android.widget.EditText" package="test.shop" focused="true" clickable="true"
            hint="Поиск" text="прошлый запрос" bounds="[30,100][970,240]">
        <node class="android.widget.ImageButton" content-desc="Очистить" clickable="true"
              package="test.shop" bounds="[850,110][960,230]"/>
      </node>
      <node class="android.widget.EditText" package="com.android.inputmethod.latin"
            bounds="[0,1300][1000,1450]"/>
    </hierarchy>"""
    ns = tree.parse(xml, 1000, 2000)
    wire, count = record("""
        REC.dump=DUMP; REC.steps=[]; recMaybeAnchor=recRender=recSave=recCropStep=()=>{};
        recNoteTap({x:.40,y:.09});
        const step=recPayload({name:'pick'}).steps[0];
        console.log(JSON.stringify([step, recSelFind(DUMP.nodes,recParseArgs(step.selector.args))?.length]));
    """, {'nodes': selectors.to_payload(ns), 'screenshot': 'data:x'})
    step = steps.normalize_step(wire)
    assert 'прошлый запрос' not in json.dumps(wire, ensure_ascii=False)
    assert count == 1
    assert step['selector']['args'] == 'className="android.widget.EditText", packageName="test.shop"'
    assert not step['selector'].get('fallbacks')
    assert 'Поиск' in step['note']
    ns[0].text = ''
    empty = selectors.to_payload(ns)
    assert empty[0]['selectors'][0]['args'] == step['selector']['args']
    assert empty[1]['selectors'][0]['args'] == 'description="Очистить"'


def test_keyboard_search_key_does_not_target_the_app_or_become_a_screen_anchor():
    from farm.recorder import steps
    from farm.ui import scope, selectors, tree
    from test_scope_js import node as record

    xml = """<hierarchy>
      <node class="android.widget.TextView" package="test.shop"
            text="Каталог" bounds="[0,0][1000,120]"/>
      <node class="android.widget.ImageButton" package="test.shop" clickable="true"
            content-desc="Поиск" bounds="[850,180][980,300]"/>
      <node class="android.widget.TextView" package="test.shop" clickable="true"
            text="Плитка" bounds="[855,1750][930,1810]"/>
      <node class="android.widget.Button" package="com.google.android.inputmethod.latin"
            clickable="true" content-desc="Поиск" bounds="[800,1700][1000,1900]"/>
      <node class="android.widget.Button" package="com.google.android.inputmethod.latin"
            clickable="true" content-desc="Пробел" bounds="[300,1700][750,1900]"/>
    </hierarchy>"""
    ns = tree.parse(xml, 1000, 2000)
    key, app, marks, sig = record("""
        REC.dump=DUMP; REC.steps=[]; recMaybeAnchor=recRender=recSave=recCropStep=()=>{};
        recNoteTap({x:.9,y:.89}); recNoteTap({x:.9,y:.12});
        console.log(JSON.stringify([...recPayload({name:'pick'}).steps,recAnchorFeatures(DUMP),recScreenSig(DUMP)]));
    """, {'nodes': selectors.to_payload(ns), 'screenshot': 'data:x'})
    key_sel = scope.parse_args(steps.normalize_step(key)['selector']['args'])
    app_sel = scope.parse_args(steps.normalize_step(app)['selector']['args'])
    assert key_sel == {'description': 'Поиск', 'packageName': 'com.google.android.inputmethod.latin'}
    assert app_sel == {'description': 'Поиск', 'packageName': 'test.shop'}
    assert not key.get('point') and not key.get('texts') and not key['selector'].get('fallbacks')
    assert not scope.find(ns[:3], key_sel) and scope.find(ns[:3], app_sel) == [ns[1]]
    assert all('Пробел' not in mark and 'inputmethod' not in mark for mark in marks + sig)


def test_same_title_uses_exact_publication_stamp_in_anonymous_compose_cards():
    from farm import resolve
    from farm.ui import scope, selectors, tree
    from test_scope_js import node as record

    def cards(*entries):
        rows = []
        for i, (title, stamp) in enumerate(entries):
            y = i * 400
            rows.append(f"""
              <node class="android.view.View" bounds="[0,{y}][1000,{y+400}]">
                <node class="android.view.View" clickable="true" bounds="[0,{y}][1000,{y+400}]">
                  <node class="android.widget.TextView" text="{title}" bounds="[30,{y+50}][800,{y+140}]"/>
                  <node class="android.widget.TextView" text="{stamp}" bounds="[30,{y+200}][800,{y+300}]"/>
                </node>
              </node>""")
        return tree.parse('<hierarchy><node class="android.view.View" bounds="[0,0][1000,800]">'
                          + ''.join(rows) + '</node></hierarchy>', 1000, 800)

    def choice(rows):
        return record("""
            REC.dump=DUMP;
            const target=DUMP.nodes.find(n=>n.text==='Вопрос' && n.bounds[1]>.5);
            const s=recBuildClickStep(target,DUMP);
            let tip=null;
            document.createElement=()=>({style:{},classList:{add(){}}});
            $=()=>({querySelector:()=>null,appendChild:n=>tip=n.textContent});
            recHoverTarget({target:target.id});
            if(s.near && (!tip.includes(recScopeName(s.near)) || tip.includes('проверьте цель')))
                throw Error('Hover differs from recorded scope: '+tip);
            console.log(JSON.stringify([s.near || null,s.selector.args,recLabel(s)]));
        """, {'nodes': selectors.to_payload(rows), 'screenshot': 'data:x'})

    a, b = ('Вопрос', '14 октября, 14:40'), ('Вопрос', '14 октября, 14:37')
    anchor, selected, title = choice(cards(a, b))
    assert anchor == 'text="14 октября, 14:37"' and selected == 'text="Вопрос"'
    assert b[1] in title
    from farm.recorder.steps import normalize_step
    clean = normalize_step({"kind":"click", "selector":{"call":"click","args":selected}, "near":anchor})
    assert clean["near"] == anchor
    near = scope.parse_args(anchor)
    sel = scope.parse_args(selected)
    assert scope.pick(cards(b, a), sel, near=near)[0].bounds[1] < .5
    assert scope.pick(cards(a, ('Заменено', b[1])), sel, near=near)[0] is None
    assert scope.pick(cards(b, b), sel, near=near)[0] is None
    assert resolve.place_of(cards(b, b), near=near) is None
    for unstable in ['сегодня, 14:37', '5 минут назад', '14:37', '23 мая, 42:70', a[1]]:
        assert choice(cards(a, ('Вопрос', unstable)))[0] is None
