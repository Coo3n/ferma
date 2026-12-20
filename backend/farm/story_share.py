"""Portable, inert story format. Never accept native recipes or Python from a file."""
from __future__ import annotations

import hashlib
import json
import re
import uuid

from . import scenarios, steps_text
from .recorder import codegen, save as saver, steps as recorder

FORMAT = "android-farm-story"
MAX_BYTES = 256 * 1024
MAX_STEPS = 100
# Deliberately conservative. Human review of every visible label is still needed.
_PRIVATE = re.compile(
    r"(?i)(?:[\\/@{}<>$=]|\.{2}|\b(?:token|bearer|password|пароль|секрет|api[_ -]?key)\b"
    r"|[a-z0-9_-]{24,}|\d(?:[ ()+-]*\d){5})")
_SWIPE = ("x1", "y1", "x2", "y2", "duration")


class ShareError(ValueError):
    """A message safe to display without echoing file contents."""


def _label(value, limit=100):
    if (not isinstance(value, str) or not 1 <= len(value) <= limit
            or not value.isprintable() or value != value.strip() or _PRIVATE.search(value)):
        raise ShareError("Проверьте название и надписи. Не передавайте контакты, ключи или ссылки.")
    return value


def _number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ShareError("Проверьте координаты и длительность шага.")
    return value


def _decode_step(item):
    """Translate a closed data schema into fresh recorder fields. Never splice selector syntax."""
    if not isinstance(item, dict):
        raise ShareError("Не удалось прочитать шаг.")
    kind = item.get("kind")
    fields = {"kind"}
    if "stage" in item:
        _label(item["stage"])
        fields.add("stage")
    step = {"kind": kind, "args": {}}
    if kind in ("click", "wait", "wait_gone"):
        field = item.get("field")
        if field not in ("text", "description"):
            raise ShareError("Нужна точная надпись или описание элемента.")
        target = _label(item.get("target"), 120)
        fields.update(("field", "target"))
        selector = field + "=" + codegen.literal(target)
        if kind == "click":
            step["selector"] = {"call": "click", "args": selector}
        else:
            fields.add("timeout")
            step["any"] = [selector]
            step["args"]["timeout"] = _number(item.get("timeout"), 1, 60)
    elif kind == "sleep":
        fields.add("seconds")
        step["args"]["seconds"] = _number(item.get("seconds"), 0, 60)
    elif kind == "swipe":
        fields.update(_SWIPE)
        if "path" in item:
            from .control.path import validate_path
            fields.add("path")
            try:
                step["args"]["path"] = validate_path(item["path"])
            except ValueError as exc:
                raise ShareError(str(exc)) from None
        for key in _SWIPE:
            bounds = (0.05, 2) if key == "duration" else (0, 1)
            step["args"][key] = _number(item.get(key), *bounds)
    else:
        raise ShareError("Для обмена доступны нажатия по надписи, ожидание, пауза и свайп.")
    if set(item) != fields:
        raise ShareError("Лишние или пропущенные поля шага.")
    return step


def _decode(story):
    if (not isinstance(story, dict) or set(story) != {"format", "version", "name", "steps"}
            or story["format"] != FORMAT or type(story["version"]) is not int or story["version"] != 1):
        raise ShareError("Нужен JSON-файл сюжета Android Farm версии 1.")
    _label(story["name"])
    items = story["steps"]
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_STEPS:
        raise ShareError(f"В файле должно быть от 1 до {MAX_STEPS} шагов.")
    result = []
    previous = None
    for i, item in enumerate(items, 1):
        try:
            step = _decode_step(item)
        except ShareError as e:
            raise ShareError(f"Шаг {i}. {e}") from None
        stage = item.get("stage")
        if stage:
            if stage != previous:
                stage_id = uuid.uuid4().hex
            step["stage"] = {"title": stage, "id": stage_id}
        result.append(step)
        previous = stage
    try:
        return recorder.normalize_steps(result)
    except recorder.StepError:
        raise ShareError("Шаги не прошли проверку конструктора.") from None


def preview(story):
    steps = _decode(story)
    texts = []
    for item, label in zip(story["steps"], steps_text.describe(steps)):
        text = label["text"]
        if item["kind"] in ("click", "wait", "wait_gone"):
            # Display the entire literal, even if it contains quotation marks.
            action = {"click": "Нажать", "wait": "Дождаться появления", "wait_gone": "Дождаться исчезновения"}
            text = action[item["kind"]] + " «" + item["target"] + "»"
            if "timeout" in item:
                text += f" · до {item['timeout']} с"
        if item["kind"] == "swipe":
            text += f" · {item['duration']} с"
            if "path" in item:
                text += " · по траектории"
        texts.append((item["stage"] + " · " if "stage" in item else "") + text)
    return {"name": story["name"], "story": story, "steps_text": texts, "warnings": []}


def _encode_step(step):
    kind, args = step["kind"], step["args"]
    if any(step.get(key) for key in ("param", "optional", "retries", "near", "within", "scroll",
                                     "expected_screen")):
        raise ShareError("У шага есть дополнительные условия, которые нельзя перенести.")
    item = {"kind": kind}
    if step.get("stage"):
        item["stage"] = step["stage"]["title"]
    if kind in ("click", "wait", "wait_gone"):
        if kind == "click":
            selector = step["selector"]["args"]
        else:
            if len(step["any"]) != 1 or args.get("on_fail", "fail") != "fail":
                raise ShareError("Можно перенести ожидание одного элемента с остановкой при ошибке.")
            selector = step["any"][0]
            item["timeout"] = args["timeout"]
        field, _, value = selector.partition("=")
        if field.strip() not in ("text", "description") or len(value) > 1024:
            raise ShareError("Для переноса выберите элемент по точной надписи или описанию.")
        try:
            target = json.loads(value)
        except (ValueError, RecursionError):
            raise ShareError("Для переноса нужна одна точная надпись.") from None
        item.update(field=field.strip(), target=target)
    elif kind == "sleep":
        if "seconds_max" in args:
            raise ShareError("Для переноса задайте постоянную паузу.")
        item["seconds"] = args["seconds"]
    elif kind == "swipe":
        item.update({k: args.get(k, 0.25) for k in _SWIPE})
        if "path" in args:
            item["path"] = args["path"]
    return item


def export(key: str):
    if not saver.KEY_RE.fullmatch(key):
        raise ShareError("Выберите сценарий из конструктора.")
    with saver._lock:
        path = saver.target_path(key)
        recipe = saver.load_recipe(key)
        if not recipe or not path.is_file() or not scenarios.is_recorded(path):
            raise ShareError("Для обмена нужен сценарий, сохранённый в конструкторе.")
        if recipe.get("code_sha256") and hashlib.sha256(path.read_bytes()).hexdigest() != recipe["code_sha256"]:
            raise ShareError("Файл изменился. Откройте и сохраните сценарий в конструкторе заново.")
    if recipe.get("situations") or recipe.get("params"):
        raise ShareError("У этого сценария есть параметры или правила окон. Их нельзя передавать.")
    try:
        name = recipe["meta"]["name"]
        steps = recorder.normalize_steps(recipe["steps"])
    except (ValueError, KeyError, TypeError):
        raise ShareError("Не удалось прочитать шаги. Пересохраните сценарий в конструкторе.") from None
    items = []
    for i, step in enumerate(steps, 1):
        try:
            items.append(_encode_step(step))
        except ShareError as e:
            raise ShareError(f"Шаг {i}. {e}") from None
    result = preview({"format": FORMAT, "version": 1, "name": name, "steps": items})
    if any((step.get("selector") or {}).get("fallbacks") or step.get("texts")
           or step.get("crop") or step.get("point") or step.get("point_rel") for step in steps):
        result["warnings"].append("Запасные способы поиска элементов не переносятся.")
    return result


def _copy_name(name, names):
    candidate = name
    i = 1
    while candidate.casefold() in names:
        suffix = " (копия)" if i == 1 else f" (копия {i})"
        candidate = name[:100 - len(suffix)].rstrip() + suffix
        i += 1
    return candidate


def import_copy(payload):
    if not isinstance(payload, dict) or set(payload) not in ({"story"}, {"story", "name"}):
        raise ShareError("Выберите файл сюжета и подтвердите добавление копии.")
    story = payload["story"]
    steps = _decode(story)
    name = _label(payload.get("name", story["name"]))
    meta = recorder.normalize_meta({"name": name, "watch_popups": False, "human": False})
    key = "shared_" + uuid.uuid4().hex
    # Keep display names unique across imports, without importing any Python modules from disk.
    with saver._lock:
        root = saver.target_path(key).parent
        names = {str(recipe.get("meta", {}).get("name", "")).casefold()
                 for path in root.glob("*.py") if (recipe := saver.load_recipe(path.stem))}
        meta["name"] = _copy_name(meta["name"], names)
        if saver.assets_dir(key).exists():
            raise saver.Conflict("Папка копии уже существует.")
        saver.save(key, meta, {}, steps, assign_uids=True, overwrite=False)
    return {"key": key, "name": meta["name"]}
