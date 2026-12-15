"""Offline audit: shipped assets, durable copy identity and add collisions."""
import importlib.util
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock, create_autospec

import pytest

from farm import config, gallery, scenarios
from farm.recorder import codegen, save as saver, steps as schema, validate
from farm.context import DeviceContext, StepFailed

ASSETS = Path(config.ROOT) / "scenarios" / "gallery"
CODE = ["spotify_listener", "telegram_channels", "tiktok_feed"]
RECIPES = ["shorts_autoscroll", "spotify_one", "telegram_one", "vk_feed", "youtube_shorts"]
ALL = sorted(CODE + RECIPES)


@pytest.fixture
def mine(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "GALLERY_DIR", ASSETS)
    monkeypatch.setattr(config, "SCENARIOS_DIR", tmp_path)
    yield tmp_path
    for path in tmp_path.glob("*.py"):
        scenarios.invalidate(path.stem)


def imported(path):
    spec = importlib.util.spec_from_file_location("audit_" + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("key", ALL)
def test_shipped_asset_roundtrip(mine, key):
    card = next(c for c in gallery.items() if c["key"] == key)
    assert card["name"] and card["description"] and card["steps_text"]
    assert card["platform"] and card["package"]
    assert card["verified"] is False
    assert gallery.add(key) == key
    path = mine / f"{key}.py"
    compile(path.read_text(), str(path), "exec")
    mod = imported(path)
    assert callable(mod.run)
    specs = getattr(mod, "PARAMS", {})
    sc = scenarios.Scenario(key, mod.NAME, mod.DESCRIPTION, specs, "", 0.0)
    resolved = scenarios.resolve_params(sc, {})
    assert set(specs) <= set(resolved)
    if key in RECIPES:
        raw = json.loads((ASSETS / f"{key}.recipe.json").read_text())
        meta = schema.normalize_meta(raw["meta"])
        params = schema.normalize_params(raw["params"])
        steps = schema.normalize_steps(raw["steps"])
        schema.check_params(params, steps)
        assert validate.validate(raw)["errors"] == []
        assert saver.load_recipe(key)["steps"] == steps
        assert path.read_text() == codegen.render(meta, params, steps)
    else:
        assert path.read_bytes() == (ASSETS / path.name).read_bytes()


@pytest.mark.parametrize("key", ALL)
def test_copy_identity_survives_base_deletion(mine, key):
    for expected in (key, key + "_2", key + "_3"):
        assert gallery.add(key) == expected
    saver.delete(key)
    card = next(c for c in gallery.items() if c["key"] == key)
    assert card["added"] is True
    assert card.get("added_key") == key + "_2"
    assert (mine / (card["added_key"] + ".py")).is_file()
    assert gallery._added(key) is True  # boolean compatibility


@pytest.mark.parametrize("key", ["tiktok_feed", "vk_feed"])
def test_concurrent_add_never_reuses_or_overwrites_copy(mine, monkeypatch, key):
    original = gallery.shutil.copyfile

    def slow_copy(*args, **kwargs):
        time.sleep(0.025)  # widen the existing check-then-copy race
        return original(*args, **kwargs)

    monkeypatch.setattr(gallery.shutil, "copyfile", slow_copy)
    with ThreadPoolExecutor(max_workers=8) as pool:
        keys = list(pool.map(lambda _: gallery.add(key), range(8)))
    assert len(set(keys)) == 8
    assert set(keys) == {key, *(f"{key}_{n}" for n in range(2, 9))}
    for target in keys:
        assert callable(imported(mine / f"{target}.py").run)
        if key in RECIPES:
            assert saver.load_recipe(target)


def test_metadata_never_executes_source(mine, monkeypatch):
    source = mine / "source"
    source.mkdir()
    monkeypatch.setattr(config, "GALLERY_DIR", source)
    (source / "safe.py").write_text('''
PACKAGE = "org.example"
NAME = "Safe"
GALLERY = {"platform": "Example", "package": PACKAGE, "verified": False}
raise RuntimeError("must not execute")
''')
    assert gallery.items()[0]["package"] == "org.example"


def test_copy_selection_numeric_order_and_exact_family(mine):
    for name in ["tiktok_feed_10.py", "tiktok_feed_2.py", "tiktok_feed_extra.py"]:
        (mine / name).write_text("# existing user copy")
    card = next(c for c in gallery.items() if c["key"] == "tiktok_feed")
    assert card.get("added_key") == "tiktok_feed_2"
    (mine / "tiktok_feed.py").write_text("# original")
    card = next(c for c in gallery.items() if c["key"] == "tiktok_feed")
    assert card.get("added_key") == "tiktok_feed"


def context(mod, **overrides):
    """Signature-checked offline context: no ADB, waits, network or phone."""
    ctx = create_autospec(DeviceContext, instance=True)
    specs = getattr(mod, "PARAMS", {})
    sc = scenarios.Scenario("audit", mod.NAME, mod.DESCRIPTION, specs, "", 0.0)
    ctx.params = scenarios.resolve_params(sc, overrides)
    ctx.size = (1080, 1920)
    ctx.loop.side_effect = lambda **kw: range(kw["times"])
    ctx.fail.side_effect = lambda message: (_ for _ in ()).throw(StepFailed(message))
    ctx.wait_app.return_value = True
    return ctx


@pytest.mark.parametrize("key", RECIPES)
@pytest.mark.parametrize("chance", [False, True])
@pytest.mark.parametrize("optional_missing", [False, True])
def test_recipe_runtime_branches(mine, key, chance, optional_missing):
    gallery.add(key)
    mod = imported(mine / f"{key}.py")
    ctx = context(mod)
    ctx.chance.return_value = chance

    def attempt(fn, **kw):
        assert kw["optional"] is True
        if optional_missing:
            return False
        fn()
        return True

    ctx.attempt.side_effect = attempt
    mod.run(ctx)
    ctx.launch_app.assert_called_once()
    ctx.watch_popups.assert_called_once()
    ctx.humanize.assert_called_once()
    expected_swipes = {"shorts_autoscroll": 50, "telegram_one": 8,
                       "vk_feed": 40, "youtube_shorts": 40, "spotify_one": 0}
    assert ctx.swipe.call_count == expected_swipes[key]
    expected_budget = {"spotify_one": 1, "vk_feed": 40, "youtube_shorts": 40}.get(key, 0)
    assert ctx.budget.call_count == (expected_budget if chance else 0)
    if key == "telegram_one":
        ctx.open_telegram_channel.assert_called_once_with(ctx.params["channel"])
        ctx.key.assert_not_called()
    if key == "spotify_one":
        ctx.type.assert_called_once_with("lofi", clear=True)
        assert ctx.sleep_between.call_args.args == (30, 90)


@pytest.mark.parametrize("key,field", [("spotify_listener", "words"), ("telegram_channels", "channels")])
def test_code_empty_list_fails_before_launch(key, field):
    mod = imported(ASSETS / f"{key}.py")
    ctx = context(mod, **{field: " \n "})
    with pytest.raises(StepFailed, match="пуст"):
        mod.run(ctx)
    ctx.launch_app.assert_not_called()


@pytest.mark.parametrize("key", CODE)
def test_code_launch_failure(key):
    mod = imported(ASSETS / f"{key}.py")
    values = {"spotify_listener": {"words": "lofi"}, "telegram_channels": {"channels": "news"}}
    ctx = context(mod, **values.get(key, {}))
    ctx.wait_app.return_value = False
    with pytest.raises(StepFailed, match="не открылся"):
        mod.run(ctx)


def test_telegram_all_channels_rounds_and_direct_navigation():
    mod = imported(ASSETS / "telegram_channels.py")
    ctx = context(mod, channels="news\ntech", rounds=2, scrolls=3)
    mod.run(ctx)
    assert [c.args[0] for c in ctx.open_telegram_channel.call_args_list] == ["news", "tech"] * 2
    assert ctx.swipe.call_count == 12
    ctx.back.assert_not_called()
    ctx.type.assert_not_called()


@pytest.mark.parametrize("mode", ["Целиком", "Диапазон секунд"])
@pytest.mark.parametrize("result", ["missing_search", "missing_track", "found"])
def test_spotify_run_modes_and_missing_results(mode, result):
    mod = imported(ASSETS / "spotify_listener.py")
    ctx = context(mod, words="lofi\njazz", mode=mode, range_lo=5, range_hi=6, max_minutes=1)
    ctx.exists.return_value = result != "missing_search"
    el = MagicMock()
    el.bounds.return_value = (300, 0, 600, 100)
    el.get_text.return_value = "track"
    ctx.find.return_value = None if result == "missing_track" else el
    ctx.chance.return_value = False
    mod.run(ctx)
    assert ctx.set_text.call_count == 2
    assert ctx.tap.call_count == (2 if result == "found" else 0)
    if result == "found":
        assert ctx.back.call_count == (2 if mode == "Диапазон секунд" else 0)


def test_spotify_invalid_range_before_launch():
    mod = imported(ASSETS / "spotify_listener.py")
    ctx = context(mod, words="lofi", mode=mod.LISTEN_RANGE, range_lo=10, range_hi=6)
    with pytest.raises(StepFailed, match="меньше"):
        mod.run(ctx)
    ctx.launch_app.assert_not_called()


@pytest.mark.parametrize("cap,chance,panel", [(0, True, True), (10, False, True),
                                            (10, True, True), (10, True, False)])
def test_spotify_like_budget_and_panel(cap, chance, panel):
    mod = imported(ASSETS / "spotify_listener.py")
    ctx = context(mod)
    ctx.chance.return_value = chance
    ctx.shell.return_value = "PageActivity" if panel else "other"
    mod.maybe_like(ctx, 20, cap)
    active = cap > 0 and chance
    assert ctx.budget.call_count == int(active)
    assert ctx.click_target.call_count == int(active)
    assert ctx.back.call_count == int(active and panel)


@pytest.mark.parametrize("state", ["missing", "changed", "timeout", "temporarily_missing"])
def test_spotify_full_listen_exit_paths(state):
    mod = imported(ASSETS / "spotify_listener.py")
    ctx = context(mod)
    first, changed = MagicMock(), MagicMock()
    first.get_text.return_value, changed.get_text.return_value = "first", "second"
    if state == "missing":
        ctx.find.return_value = None
    elif state == "changed":
        ctx.find.side_effect = [first, changed]
    elif state == "temporarily_missing":
        ctx.find.side_effect = [first, None, changed]
    else:
        ctx.find.return_value = first
    mod.listen_full(ctx, 1)
    assert ctx.sleep.call_count == {"missing": 1, "changed": 1, "timeout": 30,
                                    "temporarily_missing": 2}[state]
    if state == "missing":
        ctx.sleep.assert_called_once_with(60)


@pytest.mark.parametrize("seek", [False, True])
def test_spotify_range_seek_and_total_duration(seek):
    mod = imported(ASSETS / "spotify_listener.py")
    ctx = context(mod)
    ctx.chance.return_value = seek
    ctx.find.return_value.bounds.return_value = (0, 0, 100, 20)
    mod.listen_range(ctx, 20, 20, random.Random(0))
    assert sum(c.args[0] for c in ctx.sleep.call_args_list) == 21
    assert bool(ctx.swipe.call_count) is seek
    ctx.back.assert_called_once()


@pytest.mark.parametrize("action", ["like", "favorite", "follow", "comment", "unknown"])
@pytest.mark.parametrize("available", [False, True])
def test_tiktok_action_branches(monkeypatch, action, available):
    mod = imported(ASSETS / "tiktok_feed.py")
    ctx = context(mod)
    ui = mod.TikTokUI(ctx, random.Random(0))
    ui.column = list(range(6 if available else 5))
    monkeypatch.setattr(mod.structure, "follow_plus", lambda *a: 99 if available else None)
    monkeypatch.setattr(mod.structure, "center", lambda n: (n, n))
    monkeypatch.setattr(ui, "_comment", lambda *a: True)
    assert ui.can("favorite") is available
    assert ui.can("follow") is available
    assert ui.can("like") is True
    assert ui.perform(action, "hello") is (action in ("like", "comment") or
                                           (available and action in ("favorite", "follow")))


@pytest.mark.parametrize("field,send", [(False, False), (True, False), (True, True)])
def test_tiktok_comment_exit_paths(monkeypatch, field, send):
    mod = imported(ASSETS / "tiktok_feed.py")
    ctx = context(mod)
    ctx.find.return_value = MagicMock() if field else None
    monkeypatch.setattr(mod.tree, "parse", lambda *a: [])
    monkeypatch.setattr(mod.structure, "center", lambda n: (1, 2))
    monkeypatch.setattr(mod.structure, "send_after_input", lambda n: 1 if send else None)
    ui = mod.TikTokUI(ctx, random.Random(0))
    assert ui._comment(0, "hello") is (field and send)
    assert ctx.back.call_count == (1 if not field else 0 if send else 2)
    if field:
        ctx.type.assert_called_once_with("hello")


@pytest.mark.parametrize("field,tiles", [(False, False), (True, False), (True, True)])
def test_tiktok_search_exit_paths(monkeypatch, field, tiles):
    mod = imported(ASSETS / "tiktok_feed.py")
    ctx = context(mod)
    ctx.find.return_value = MagicMock() if field else None
    monkeypatch.setattr(mod.tree, "parse", lambda *a: [])
    monkeypatch.setattr(mod.structure, "grid_tiles", lambda n: [1] if tiles else [])
    monkeypatch.setattr(mod.structure, "center", lambda n: (1, 2))
    ui = mod.TikTokUI(ctx, random.Random(0))
    monkeypatch.setattr(ui, "recover", lambda: None)
    ui.search("cats")
    assert ctx.back.call_count == int(not (field and tiles))
    if field:
        ctx.type.assert_called_once_with("cats", clear=True)
        ctx.key.assert_called_once_with("enter")


@pytest.mark.parametrize("ready", [False, True])
def test_tiktok_recover_home_and_next(monkeypatch, ready):
    mod = imported(ASSETS / "tiktok_feed.py")
    ctx = context(mod)
    ctx.current_app.return_value = mod.PACKAGE if ready else "other"
    monkeypatch.setattr(mod.tree, "parse", lambda *a: [])
    monkeypatch.setattr(mod.structure, "action_column", lambda n: [1] * 5 if ready else [])
    monkeypatch.setattr(mod.structure, "tab_bar", lambda n: [1] if ready else [])
    monkeypatch.setattr(mod.structure, "center", lambda n: (1, 2))
    ui = mod.TikTokUI(ctx, random.Random(0))
    assert ui.ready() is ready
    assert ui.has_actions() is ready
    ui.go_home()
    assert ctx.tap.call_count == int(ready)
    ui.recover()
    assert ctx.back.call_count == (0 if ready else 5)
    ui.next()
    ctx.swipe.assert_called_once()


def test_tiktok_run_delegates_validated_params(monkeypatch):
    mod = imported(ASSETS / "tiktok_feed.py")
    ctx = context(mod)
    monkeypatch.setattr(mod.tree, "parse", lambda *a: [])
    run = MagicMock()
    monkeypatch.setattr(mod.feed, "run_feed", run)
    mod.run(ctx)
    assert run.call_args.args[0] is ctx
    assert isinstance(run.call_args.args[1], mod.TikTokUI)
    assert run.call_args.args[2].views == 30
