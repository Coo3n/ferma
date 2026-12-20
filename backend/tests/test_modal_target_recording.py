"""Как Android и браузер выбирают цель на пересечении двух окон."""
import pytest

from farm.recorder import steps
from farm.ui import scope, selectors, tree
from test_scope_js import node as record


BACKGROUND = """
<node class="android.view.View" bounds="[0,0][1000,1000]">
  <node text="Фильтры" clickable="true" bounds="[50,70][160,100]"/>
  <node text="Готово" clickable="true" bounds="[490,740][550,810]"/>
  <node text="Удалить" clickable="true" bounds="[400,440][600,480]"/>
</node>"""


def screen(overlay, background=BACKGROUND):
    return tree.parse(f'<hierarchy><node bounds="[0,0][1000,1000]">{background}{overlay}</node></hierarchy>',
                      1000, 1000)


def tap(ns):
    data = {"nodes": selectors.to_payload(ns), "screenshot": "data:x"}
    return record("""
        REC.dump=DUMP; REC.steps=[]; recMaybeAnchor=recRender=recSave=recCropStep=()=>{};
        const ids=[[.51,.77],[.1,.08],[.5,.46]].map(([x,y])=>recHit(x,y,DUMP)?.id);
        recNoteTap({x:.51,y:.77});
        console.log(JSON.stringify([ids, recPayload({name:'pick'}).steps[0]]));
    """, data)


@pytest.mark.parametrize('kind', ['dialog', 'mask', 'sheet'])
def test_modal_target_displaces_the_small_background_button(kind):
    prefix = '<node class="x.a" clickable="true" bounds="[0,0][1000,1000]"/>' if kind == 'mask' else ''
    marker = {'dialog':'class="android.app.AlertDialog"', 'mask':'class="x.b"',
              'sheet':'class="android.widget.FrameLayout" resource-id="shop:id/design_bottom_sheet"'}[kind]
    ns = screen(prefix + f"""
        <node {marker} bounds="[50,300][950,900]">
          <node class="x.c" text="Параметры" bounds="[100,310][800,400]"/>
          <node class="x.d" resource-id="shop:id/a" text="Готово" clickable="true"
                bounds="[180,700][870,850]"/>
        </node>""")
    ids, wire = tap(ns)
    assert ids == [ns[-1].id, None, None]
    assert tree.node_at(ns, .51, .77) is ns[-1]
    assert tree.node_at(ns, .1, .08) is None
    assert tree.node_at(ns, .5, .46) is None
    step = steps.normalize_step(wire)
    assert step['selector']['args'] == 'text="Готово"'
    place = {k:scope.parse_args(step[k]) for k in ('within','near') if step.get(k)}
    assert place and not step.get('point_rel') and not step.get('point')
    assert scope.pick(ns, {"text":"Готово"}, **place)[0] is ns[-1]
    assert scope.pick(screen(''), {"text":"Готово"}, **place)[0] is None


def test_a_regular_layout_over_a_list_does_not_hide_its_buttons():
    ns = screen('<node class="android.view.View" bounds="[0,0][1000,1000]"/>')
    ids, _ = tap(ns)
    assert ids == [3, 2, 4]
    assert tree.node_at(ns, .51, .77) is ns[3]


def test_keyboard_key_keeps_priority_over_dialog():
    ns = screen("""
      <node class="android.app.Dialog" bounds="[0,300][1000,900]">
        <node class="x.c" text="Удалить" clickable="true" bounds="[500,760][530,800]"/>
      </node>
      <node class="android.widget.Button" package="com.android.inputmethod.latin" clickable="true"
            content-desc="Поиск" bounds="[450,700][700,850]"/>""")
    ids, _ = tap(ns)
    assert ids[0] == ns[-1].id
    assert tree.node_at(ns, .51, .77) is ns[-1]


def test_compose_split_scrim_and_radio_use_the_title_and_same_action_as_the_row():
    ns = screen("""
      <node class="android.view.View" bounds="[0,0][1000,1000]">
        <node class="android.view.View" content-desc="Закрыть лист" clickable="true"
              bounds="[0,0][1000,500]"/>
        <node class="android.view.View" clickable="true" bounds="[0,500][1000,1000]">
          <node class="android.widget.TextView" text="Порядок товаров" bounds="[0,520][600,575]"/>
          <node class="android.view.View" clickable="true" bounds="[0,620][1000,715]">
            <node class="android.widget.TextView" text="Дешевле" bounds="[20,622][820,712]"/>
            <node class="android.widget.RadioButton" clickable="true" checkable="true"
                  bounds="[850,620][1000,715]"/>
          </node>
          <node class="android.widget.TextView" clickable="true" text="Применить"
                bounds="[90,850][910,980]"/>
        </node>
      </node>""")
    modal = tree.modal_root(ns)
    assert modal.id == 5
    assert all(n.modal_root == (modal.id if n.id >= 5 else None) for n in ns)
    wire = record("""
        REC.dump=DUMP; REC.steps=[]; recMaybeAnchor=recRender=recSave=recCropStep=()=>{};
        for (const [x,y] of [[.25,.67],[.91,.67],[.5,.9],[.5,.42]]) recNoteTap({x,y});
        console.log(JSON.stringify(recPayload({name:'pick'}).steps));
    """, {"nodes": selectors.to_payload(ns), "screenshot": "data:x"})
    for raw, expected in zip(wire, ['text="Дешевле"', 'text="Дешевле"', 'text="Применить"',
                                   'description="Закрыть лист"'], strict=True):
        step = steps.normalize_step(raw)
        assert step['selector']['args'] == expected
        assert step['near'] == 'text="Порядок товаров"'
        assert not step.get('point_rel') and not step.get('point')
