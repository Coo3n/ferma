"""Portable stories are inert JSON and must never overwrite a local scenario."""
import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException, Request

from farm import config, scenarios, story_share as share
from farm.api import recorder, scenarios as api
from farm.recorder import save as saver


@pytest.fixture(autouse=True)
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SCENARIOS_DIR", tmp_path)
    monkeypatch.setattr(scenarios, "_cache", {})
    monkeypatch.setattr(scenarios, "_stamps", {})


def story(*items):
    return {"format": share.FORMAT, "version": 1, "name": "Карусель",
            "steps": list(items) or [{"kind": "sleep", "seconds": 1}]}


def request(data, mime=b"application/json; charset=utf-8"):
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    chunks = iter((body[:64], body[64:]))

    async def receive():
        chunk = next(chunks)
        return {"type": "http.request", "body": chunk, "more_body": len(body) > 64 and len(chunk) == 64}

    return Request({"type": "http", "headers": [(b"content-type", mime)]}, receive)


def test_two_farms_round_trip_is_private_and_manual(tmp_path, monkeypatch):
    source, dest = tmp_path / "source", tmp_path / "dest"
    source.mkdir()
    dest.mkdir()
    monkeypatch.setattr(config, "SCENARIOS_DIR", source)
    recorder.save_scenario({
        "key": "private_key", "meta": {"name": "Карусель", "description": "private_description"},
        "steps": [
            {"kind": "click", "uid": "private_uid", "note": "private_note",
             "selector": {"call": "click", "args": 'text="Фото 1"', "fallbacks": ['text="private_fallback"']},
             "texts": ["private_text"], "window_key": "f" * 384, "crop": "private_crop.png",
             "stage": {"id": "private_stage", "title": "Фото"}},
            {"kind": "wait", "any": ['description="Далее"'], "args": {"timeout": 12},
             "stage": {"id": "private_stage", "title": "Фото"}},
            {"kind": "swipe", "args": {"x1": 0.3, "y1": 0.75, "x2": 0.3, "y2": 0.3}},
            {"kind": "wait_gone", "any": ['text="Загрузка"']},
            {"kind": "sleep", "args": {"seconds": 2}},
        ]})
    exported = api.share_story("private_key")
    assert not any(token in json.dumps(exported) for token in ("private_", "f" * 384, "fallbacks", "uid", ".py"))
    assert exported["story"]["steps"][0] == {"kind": "click", "stage": "Фото", "field": "text", "target": "Фото 1"}
    assert "Фото 1" in exported["steps_text"][0] and "Далее" in exported["steps_text"][1]
    monkeypatch.setattr(config, "SCENARIOS_DIR", dest)
    data = exported["story"]
    assert len(exported["warnings"]) == 1
    assert asyncio.run(api.preview_story(request(data))) == dict(exported, warnings=[])
    assert not list(dest.iterdir())
    first = asyncio.run(api.import_story(request({"story": data})))
    assert first["name"] == data["name"]
    assert first["key"].startswith("shared_")
    recipe = saver.load_recipe(first["key"])
    assert recipe["steps"][0]["stage"] == recipe["steps"][1]["stage"]
    assert recipe["steps"][0]["stage"]["id"] != "private_stage"
    assert len({s["uid"] for s in recipe["steps"]}) == 5
    assert not recipe["meta"]["watch_popups"] and not recipe["meta"]["human"]
    assert api.share_story(first["key"])["story"] == data
    assert api.share_story(first["key"])["warnings"] == []
    path = saver.target_path(first["key"])
    before = path.read_bytes()
    second = asyncio.run(api.import_story(request({"story": data})))
    assert second["key"] != first["key"] and second["name"] == "Карусель (копия)"
    assert path.read_bytes() == before
    assert len([s for s in scenarios.discover(force=True) if s.recorded and not s.error]) == 2


@pytest.mark.parametrize("bad", [
    {"kind": "shell", "cmd": "unused"}, {"kind": "launch_app", "package": "demo.app"},
    {"kind": "proxy"}, {"kind": "account_check"}, {"kind": "open_url"},
    {"kind": "unlock"}, {"kind": "type", "value": "test"}, {"kind": "call"},
    {"kind": "click", "field": "textMatches", "target": "Фото"},
    {"kind": "click", "field": "text", "target": "https://example.test"},
    {"kind": "click", "field": "text", "target": "demo@example.test"},
    {"kind": "click", "field": "text", "target": "личное: +7 000 111-22-33"},
    {"kind": "click", "field": "text", "target": "подмена\u202e"},
    {"kind": "click", "field": "text", "target": "{param}"},
    {"kind": "click", "field": "text", "target": "Фото", "selector": {}},
    {"kind": "sleep", "seconds": True}, {"kind": "sleep", "seconds": float("nan")},
    {"kind": "sleep", "seconds": 61}, {"kind": "sleep", "seconds": "12"},
    {"kind": "wait", "field": "text", "target": "Фото", "timeout": 10, "optional": True},
    {"kind": "swipe", "x1": -1, "y1": 0, "x2": 1, "y2": 1, "duration": 1},
    {"kind": "sleep", "seconds": 0, "stage": {"id": "test", "title": "bad"}},
    None, [{"kind": "sleep", "seconds": 1}],
])
def test_bad_action_rejected_at_both_boundaries(bad, tmp_path):
    payload = story({"kind": "sleep", "seconds": 2}, bad)
    for endpoint, body in [(api.preview_story, payload), (api.import_story, {"story": payload})]:
        with pytest.raises(HTTPException) as exc:
            asyncio.run(endpoint(request(body)))
        assert exc.value.status_code == 400
        assert "Шаг 2." in exc.value.detail
        assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("patch", [
    {"version": True}, {"format": "foreign"}, {"steps": []}, {"params": {}}, {"key": "old"},
    {"steps": [{"kind": "sleep", "seconds": 1}] * 101}, {"name": "../x"}, {"name": "x\ny"},
])
def test_strict_envelope(patch):
    with pytest.raises(share.ShareError):
        share.import_copy({"story": {**story(), **patch}})


@pytest.mark.parametrize(("body", "status"), [
    (b'{', 400), (b'{"story":{},"story":{}}', 400), (b"[" * 3000, 400),
    (b"x" * (share.MAX_BYTES + 1), 413), ({"story": story(), "overwrite": True}, 400)
])
def test_invalid_json_and_size_limits(body, status, tmp_path):
    with pytest.raises(HTTPException) as exc:
        asyncio.run(api.import_story(request(body)))
    assert exc.value.status_code == status and not list(tmp_path.iterdir())


def test_unsupported_export_is_not_truncated():
    recorder.save_scenario({"key": "mixed", "meta": {"name": "Напоминание"},
                            "steps": [{"kind": "sleep", "args": {"seconds": 2}},
                                      {"kind": "type", "args": {"value": "private_value"}}]})
    with pytest.raises(HTTPException) as exc:
        api.share_story("mixed")
    assert "Шаг 2." in exc.value.detail and "private_value" not in exc.value.detail


def test_import_does_not_load_files_from_disk_or_overwrite(tmp_path):
    foreign = tmp_path / "manual.py"
    source = "raise AssertionError()"
    foreign.write_text(source)
    with ThreadPoolExecutor(max_workers=3) as executor:
        copies = list(executor.map(share.import_copy, [{"story": story()}] * 3))
    assert len({c["key"] for c in copies}) == len({c["name"] for c in copies}) == 3
    assert foreign.read_text() == source
    assert not scenarios._cache


def test_long_name_can_be_exported_after_repeated_imports():
    data = dict(story(), name="Карусель · " * 9 + "Я")
    assert len(data["name"]) == 100
    copies = [share.import_copy({"story": data}) for _ in range(3)]
    assert copies[0]["name"] == data["name"]
    assert copies[1]["name"].endswith(" (копия)")
    assert copies[2]["name"].endswith(" (копия 2)")
    for copied in copies:
        assert len(copied["name"]) <= 100
        assert api.share_story(copied["key"])["name"] == copied["name"]


def test_name_collisions_use_the_name_as_stored_in_the_library():
    first = share.import_copy({"story": story(), "name": "Видео  недели"})
    second = share.import_copy({"story": story(), "name": "Видео  недели"})
    assert first["name"] == "Видео недели"
    assert second["name"] == "Видео недели (копия)"
