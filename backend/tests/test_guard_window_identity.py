"""Два одинаковых действия в разных окнах. Повтор с другим ID и правка правила."""
import pytest
from fastapi import HTTPException

from farm import config, guards, obstacle, resolve, situation_runtime
from farm.api import detours
from farm.context import DeviceContext, StepFailed

PKG = "shop.test"
TITLE = {"text": "Сортировка"}
OK = {"text": "Готово"}
RULE = dict(name="Закрыть", package=PKG, when=[OK], action={"click": OK},
            anchor=TITLE, max_fires=1, img="data:image/jpeg;base64,abc")


def frame(title="Сортировка", rid="b", duplicate=False, pkg=PKG):
    button = (f'<node package="{PKG}" text="Готово" clickable="true" '
              f'resource-id="shop.test:id/{rid}" bounds="[20,70][80,90]"/>')
    return f"""<hierarchy><node package="{PKG}" bounds="[0,0][100,100]">
        <node package="{PKG}" text="Сортировка" bounds="[0,0][80,10]"/>
        <node package="{PKG}" text="Готово" bounds="[50,70][60,90]"/>
        <node package="{PKG}" class="android.app.AlertDialog" bounds="[0,20][100,100]">
            <node text="{title}" package="{pkg}" bounds="[10,25][90,35]"/>
            {button}{button if duplicate else ''}
        </node>
        </node></hierarchy>"""


def test_situation_does_not_combine_background_title_with_modal_button():
    screen = situation_runtime._observation(PKG, 100, 100, frame("Оплата"))
    assert not situation_runtime.matches({"any":[{"all":[TITLE, OK]}]}, screen)
    assert situation_runtime.matches({"any":[{"all":[{"text": "Оплата"}, OK]}]}, screen)


class Screen:
    size = (100, 100)
    xml = ""
    taps = None

    def current_app(self):
        return PKG

    def check_cancel(self):
        pass

    def dump_hierarchy(self):
        return self.xml

    def log(self, msg):
        pass

    def _tap_recovered(self, hit):
        assert resolve.observation_valid(self, hit.observation)
        self.taps = (hit.x, hit.y)


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GUARDS_DIR", tmp_path)
    monkeypatch.setattr(detours, "scan_obstacles", lambda pkg: [])
    monkeypatch.setattr(detours.saver, "load_recipe", lambda key: {"steps": [{"args":{"package": PKG}}]})
    detours.add_rule(RULE)
    return tmp_path / f"{PKG}.json"


def test_title_and_target_must_be_unique_in_the_same_window(saved):
    ctx, engine = Screen(), guards.GuardEngine()
    for xml in ["", frame("Оплата"), frame(duplicate=True), frame(pkg="other"),
                frame().replace('text="Готово" clickable', 'text="Отмена" clickable')]:
        ctx.xml = xml
        assert engine.try_all(ctx) == []
        assert not ctx.taps
    ctx.xml = frame(rid="zz")
    assert engine.try_all(ctx) == ["Закрыть"]
    assert ctx.taps == (.5, .8)
    assert engine.try_all(ctx) == []


def test_recheck_before_dispatch(saved, monkeypatch):
    ctx = Screen()
    ctx.xml = frame()
    hit = guards._window_match(ctx, PKG, guards.load(PKG)[0])
    ctx.xml = frame("Оплата")
    ctx._pre_action = lambda: None
    ctx.serial = "test"
    monkeypatch.setattr("farm.context.control.to_pixels", lambda *args: (50, 80))
    with pytest.raises(StepFailed):
        DeviceContext._tap_recovered(ctx, hit)


@pytest.mark.parametrize("change", [{"anchor": OK}, {"anchor": {"text": ""}},
                                    {"anchor": {"textContains": "Да"}},
                                    {"when": [{"resourceId": "a", "instance": 1}]}])
def test_bad_identity_is_not_published(saved, change):
    before = saved.read_bytes()
    with pytest.raises(HTTPException) as exc:
        detours.add_rule(dict(RULE, **change))
    assert exc.value.status_code == 400
    assert saved.read_bytes() == before


def test_repick_in_place_and_reject_stale_save(saved):
    original = detours.detour_map(PKG)["rules"][0]
    assert original["anchor"] == TITLE
    target = {"description":"Закрыть"}
    new = dict(name=original["name"], package=PKG, when=[target], action={"click":target},
               anchor=TITLE, expected_when=original["when"]["any"],
               expected_action=original["action"], expected_anchor=TITLE)
    detours.edit_rule(new)
    updated, = detours.scenario_rules("wb")["rules"]
    assert updated["anchor"] == TITLE and not updated["img"]
    assert updated["action"]["click"] == target
    assert guards.load(PKG)[0].max_fires == 1
    before = saved.read_bytes()
    with pytest.raises(HTTPException) as exc:
        detours.edit_rule(new)
    assert exc.value.status_code == 409 and saved.read_bytes() == before


def test_partial_evidence_does_not_hide_unhandled_window():
    rule = dict(RULE, when={"any": [OK]})
    missing = dict(texts=["Готово", "Оплата"], candidates=[{"selector": OK}])
    assert obstacle.uncovered([missing], [rule])
    assert not obstacle.uncovered([dict(missing, texts=["Сортировка", "Готово"])], [rule])


def test_clickable_sheet_is_not_a_shared_button(saved):
    ctx = Screen()
    ctx.xml = frame().replace('class="android.app.AlertDialog" bounds="[0,20][100,100]"',
                              'class="android.app.AlertDialog" clickable="true" bounds="[0,20][100,69]"')
    ctx.xml = ctx.xml.replace('[20,70][80,90]', '[20,42][80,62]')
    assert guards.GuardEngine().try_all(ctx) == ["Закрыть"]
    assert ctx.taps == (.5, .52)


def test_two_labels_belonging_to_one_button_are_not_independent(saved):
    ctx = Screen()
    ctx.xml = f"""<hierarchy><node class="android.app.AlertDialog" bounds="[0,0][100,100]">
        <node package="{PKG}" clickable="true" bounds="[10,30][90,50]">
            <node package="{PKG}" text="Готово" bounds="[10,30][50,50]"/>
            <node package="{PKG}" text="Сортировка" bounds="[50,30][90,50]"/>
        </node></node></hierarchy>"""
    assert guards.GuardEngine().try_all(ctx) == []
    assert not ctx.taps
