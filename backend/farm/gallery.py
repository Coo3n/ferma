"""Галерея готовых сюжетов: карточки и копирование в «Мои».

Метаданные читаются через ast, файл не выполняется: карточка не должна
импортировать сюжет (а с ним TikTok-селекторы и прочее) и не должна
конфликтовать по имени модуля с копией того же сюжета в «Моих».
"""
from __future__ import annotations

import ast
import hashlib
import json
import logging
import re
import shutil

from . import config, steps_text, gallery_add_store
from .recorder import save as saver, steps as schema, codegen

log = logging.getLogger("farm.gallery")

KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_WANTED = ("NAME", "DESCRIPTION", "GALLERY", "STEPS", "PACKAGE")
RECIPE_SUFFIX = ".recipe.json"


def _literal(node, constants):
    """Литералы и ссылки на уже прочитанные константы, без исполнения кода."""
    if isinstance(node, ast.Name) and node.id in constants:
        return constants[node.id]
    if isinstance(node, ast.Dict):
        return {_literal(k, constants): _literal(v, constants)
                for k, v in zip(node.keys, node.values)}
    return ast.literal_eval(node)


def _meta(path):
    """NAME/DESCRIPTION/GALLERY из исходника или None, если файл негодный."""
    try:
        tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError, ValueError) as e:
        log.warning("галерея: %s не читается: %s", path.name, e)
        return None
    found = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id in _WANTED):
            try:
                found[node.targets[0].id] = _literal(node.value, found)
            except (ValueError, TypeError):
                continue
    doc = ast.get_docstring(tree) or ""
    found["_doc"] = doc.strip().splitlines()[0] if doc.strip() else ""
    return found


def _added_key(key: str) -> str | None:
    """Существующая копия: сначала оригинал, затем минимальный номер."""
    pattern = re.compile(rf"^{re.escape(key)}(?:_(\d+))?$")
    copies = []
    for path in config.SCENARIOS_DIR.glob("*.py"):
        match = pattern.fullmatch(path.stem)
        if match and path.is_file():
            copies.append((0 if path.stem == key else 1,
                           int(match[1] or 0), path.stem))
    return min(copies)[2] if copies else None


def _added(key: str) -> bool:
    return _added_key(key) is not None


def _copy_state(key: str) -> dict:
    target = _added_key(key)
    # added остаётся bool для старых клиентов; новое поле только у копий.
    return {"added": target is not None, **({"added_key": target} if target else {})}


def _code_steps(value) -> list:
    """STEPS кодового сюжета: список строк -> [{"text", "depth": 0}]."""
    if not isinstance(value, (list, tuple)):
        return []
    return [{"text": x, "depth": 0} for x in value if isinstance(x, str) and x.strip()]


def _code_card(path):
    meta = _meta(path)
    if not meta or "NAME" not in meta:
        return None
    tag = meta.get("GALLERY") if isinstance(meta.get("GALLERY"), dict) else {}
    return {
        "key": path.stem,
        "name": str(meta["NAME"]),
        "description": str(meta.get("DESCRIPTION") or meta["_doc"]),
        "platform": str(tag.get("platform", "")),
        "verified": bool(tag.get("verified", False)),
        "package": str(tag.get("package", "")),
        **_copy_state(path.stem),
        "kind": "code",
        "editable": False,
        "steps_text": _code_steps(meta.get("STEPS")),
        "params": [],
    }


def _recipe_key(path) -> str:
    return path.name[:-len(RECIPE_SUFFIX)]


def _load_recipe(path):
    """(meta, params, steps, gallery-тег) из файла рецепта; None, если негодный."""
    key = _recipe_key(path)
    try:
        data = json.loads(path.read_text("utf-8"))
        if not isinstance(data, dict):
            raise schema.StepError("рецепт должен быть объектом")
        meta = schema.normalize_meta(data.get("meta"))
        params = schema.normalize_params(data.get("params"))
        steps = schema.normalize_steps(data.get("steps"))
        schema.check_params(params, steps)
        if not steps:
            raise schema.StepError("нет ни одного шага")
    except (OSError, ValueError, schema.StepError) as e:  # JSONDecodeError - ValueError
        log.warning("галерея: рецепт %s пропущен: %s", key, e)
        return None
    tag = data.get("gallery") if isinstance(data.get("gallery"), dict) else {}
    return meta, params, steps, tag


def _recipe_card(path):
    key = _recipe_key(path)
    if not KEY_RE.match(key):
        return None
    loaded = _load_recipe(path)
    if loaded is None:
        return None
    meta, params, steps, tag = loaded
    return {
        "key": key,
        "name": str(meta.get("name") or key),
        "description": str(meta.get("description") or ""),
        "platform": str(tag.get("platform", "")),
        "verified": bool(tag.get("verified", False)),
        "package": str(tag.get("package", "")),
        **_copy_state(key),
        "kind": "recipe",
        "editable": True,
        "steps_text": steps_text.describe(steps),
        "params": [{"name": n, "label": str(spec.get("label") or n)} for n, spec in params.items()],
    }


def items() -> list:
    out = []
    for path in sorted(config.GALLERY_DIR.glob("*.py")):
        if path.name.startswith("_"):
            continue
        card = _code_card(path)
        if card:
            out.append(card)
    for path in sorted(config.GALLERY_DIR.glob(f"*{RECIPE_SUFFIX}")):
        if path.name.startswith("_"):
            continue
        card = _recipe_card(path)
        if card:
            out.append(card)
    out.sort(key=lambda c: c["key"])
    return out


def _add_recipe(key: str, path, reserved) -> str:
    loaded = _load_recipe(path)
    if loaded is None:
        raise KeyError(key)
    meta, params, steps, _ = loaded
    target = key
    n = 1
    while True:
        if target in reserved:
            n += 1
            target = f"{key}_{n}"
            continue
        try:
            saver.save(target, meta, params, steps, overwrite=False)
            return target
        except saver.Conflict:
            n += 1
            target = f"{key}_{n}"


def _copy_payload(key):
    recipe = config.GALLERY_DIR / f"{key}{RECIPE_SUFFIX}"
    if recipe.is_file():
        loaded = _load_recipe(recipe)
        if loaded is None:
            raise KeyError(key)
        meta, params, steps, _ = loaded
        code, line_map = codegen.render_mapped(meta, params, steps)
        compile(code, f"{key}.py", "exec", dont_inherit=True)
        data = code.encode("utf-8")
        return {"code": data, "recipe": saver._recipe_bytes(
            meta, params, steps, None, line_map, hashlib.sha256(data).hexdigest())}
    source = config.GALLERY_DIR / f"{key}.py"
    if not source.is_file():
        raise KeyError(key)
    return {"code": source.read_bytes()}


def add(key: str, command_id: str | None = None) -> str:
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        raise KeyError(key)
    with gallery_add_store.lock:
        if command_id is not None:
            return gallery_add_store.add(key, command_id, lambda: _copy_payload(key))
        return _add_new(key)


def _add_new(key: str) -> str:
    """Скопировать сюжет в «Мои». Возвращает ключ копии (key, key_2, …)."""
    if not KEY_RE.match(key or ""):
        raise KeyError(key)
    reserved = gallery_add_store.reserved_targets()
    recipe = config.GALLERY_DIR / f"{key}{RECIPE_SUFFIX}"
    if recipe.is_file():
        return _add_recipe(key, recipe, reserved)
    src = config.GALLERY_DIR / f"{key}.py"
    if not src.is_file():
        raise KeyError(key)
    target = key
    n = 1
    with src.open("rb") as source:
        while True:
            if target in reserved:
                n += 1
                target = f"{key}_{n}"
                continue
            dest = config.SCENARIOS_DIR / f"{target}.py"
            try:
                output = dest.open("xb")  # резервируем имя атомарно, без перезаписи
            except FileExistsError:
                n += 1
                target = f"{key}_{n}"
                continue
            try:
                with output:
                    shutil.copyfileobj(source, output)
            except BaseException:
                dest.unlink(missing_ok=True)
                raise
            return target
