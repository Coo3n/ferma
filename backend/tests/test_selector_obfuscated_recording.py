"""Запись на синтетических карточках при смене технических имён."""
import pytest

from farm.recorder import steps
from farm.ui import scope, selectors, tree
from test_scope_js import node as record


def cards(order, rid, label="text", role="x.a", nested=False):
    rows = []
    for i, code in enumerate(order):
        y = 400 * i
        body = ""
        if label:
            body = f"""<node class="x.b" resource-id="shop:id/c2" bounds="[70,{y+240}][150,{y+300}]"/>
                       <node class="x.c" {label}="Дополнить" bounds="[200,{y+220}][700,{y+310}]"/>"""
        if nested:
            body += f'<node class="x.z" text="Удалить" clickable="true" bounds="[710,{y+210}][850,{y+310}]"/>'
        rows.append(f"""
          <node class="x.r" text="{code}" bounds="[0,{y}][1000,{y+400}]">
            <node class="{role}" resource-id="{rid}" package="test.shop" clickable="true"
                  bounds="[20,{y+180}][950,{y+350}]">{body}</node>
          </node>""")
    return tree.parse('<hierarchy>' + ''.join(rows) + '</hierarchy>', 1000, 1600)


def tap(ns):
    return record("""
        REC.dump=DUMP; REC.steps=[]; recMaybeAnchor=recRender=recSave=recCropStep=()=>{};
        recNoteTap({x:.42,y:.42});
        console.log(JSON.stringify([recPayload({name:'pick'}).steps[0], REC.steps[0].warn]));
    """, {'nodes': selectors.to_payload(ns), 'screenshot': 'data:x'})


@pytest.mark.parametrize('rid', ['shop:id/a', ''])
@pytest.mark.parametrize('label, key', [('text','text'), ('content-desc','description')])
def test_delegates_to_caption_even_with_an_obfuscated_icon(rid, label, key):
    wire, warning = tap(cards(['QA002', 'QA003'], rid, label))
    step = steps.normalize_step(wire)
    assert step['kind'] == 'click'
    assert step['selector']['args'] == f'{key}="Дополнить"'
    assert step.get('within') == 'text="QA003"'
    assert not warning and not step['selector']['fallbacks']
    assert not step.get('point_rel') and not step.get('point')
    assert 'Дополнить' in step['note']
    changed = cards(['QA003', 'QA002'], 'shop:id/z2', label)
    picked, reason = scope.pick(changed, scope.parse_args(step['selector']['args']),
                               within=scope.parse_args(step['within']))
    assert reason == '' and picked.bounds[1] < .25
    missing = cards(['QA003', 'QA002'], 'shop:id/z2', label)
    missing[3].text = missing[3].description = 'Удалить'
    assert scope.pick(missing, scope.parse_args(step['selector']['args']),
                      within=scope.parse_args(step['within'])) == (None, 'target')


def test_context_only_button_must_belong_to_the_same_card():
    wire, _ = tap(cards(['QA002', 'QA003'], 'shop:id/a', '', 'android.widget.ImageButton'))
    step = steps.normalize_step(wire)
    assert step['kind'] == 'click'
    assert step.get('within') == 'text="QA003"'
    assert not step.get('point_rel') and not step['selector']['fallbacks']
    target = scope.parse_args(step['selector']['args'])
    assert 'instance' not in target and 'resourceId' not in target
    assert target['className'] == 'android.widget.ImageButton'
    for codes, present in [(['QA003','QA002'], True), (['QA002'], False)]:
        current = cards(codes, '', '', 'android.widget.ImageButton')
        picked, reason = scope.pick(current, target, within=scope.parse_args(step['within']))
        if present:
            assert picked.bounds[1] < .25
        else:
            assert picked is None and reason == 'within'


@pytest.mark.parametrize('rid', ['shop:id/a', ''])
def test_unrecognizable_target_preserves_manual_tap_without_borrowing_a_nested_action(rid):
    wire, warning = tap(cards(['', ''], rid, '', nested=True))
    assert wire['kind'] == 'tap' and wire['args'] == {'x': .42, 'y': .42}
    assert warning and 'точк' in warning.lower()
