"""Freeze accepted code, assets and scenario blocks once per submission."""
from __future__ import annotations

import ast
import builtins
import importlib.util
import types
import hashlib
import json
import os
import shutil
import tempfile
import sys
import threading
import weakref
from contextlib import nullcontext
from pathlib import Path
from copy import deepcopy
from dataclasses import dataclass

from . import config, scenarios
from .recorder import save

_SITUATIONS_FILE = '_situations_applications.json'


@dataclass(frozen=True)
class _RuleSnapshot:
    """Immutable bytes: receipt changes do not change executable behavior."""
    data: bytes

    def is_file(self):
        return True

    def is_dir(self):
        return False

    def read_bytes(self):
        return self.data


def _recipe_rules(source, key):
    from .situations import normalize_rules
    recipe = source.with_name(source.stem + '_assets') / save.RECIPE
    if not recipe.is_file():
        return []
    data = json.loads(recipe.read_text('utf-8'))
    return normalize_rules(data.get('situations', []), data.get('steps'), owner=key)


def _rule_blocks(rules):
    from .recorder import codegen
    from .situation_store import _validate_calls
    keys = set()
    for rule in rules:
        if not rule.get('enabled', True):
            continue
        _validate_calls(rule['steps'])
        source = codegen.render({'name': rule['name'], 'watch_popups': False, 'human': False}, {}, rule['steps'])
        found, dynamic = _blocks(source.encode('utf-8'))
        if dynamic:
            raise ValueError('Решение должно вызывать явно выбранный записанный сюжет.')
        keys.update(found)
    return keys


def _append_rule_assets(plan, rules, seen):
    for rule in rules:
        if not rule.get('assets') or rule['revision'] in seen:
            continue
        seen.add(rule['revision'])
        directory = Path('_situation_assets') / rule['revision']
        for name, data in save._decode_assets(rule['assets']).items():
            plan.append((_RuleSnapshot(data), directory / name, False))
        if rule.get('screen_width'):
            data = json.dumps({'screen_width': rule['screen_width']}, sort_keys=True).encode('utf-8')
            plan.append((_RuleSnapshot(data), directory / 'meta.json', False))


def _blocks(raw: bytes) -> tuple[set[str], bool]:
    keys, dynamic = set(), False
    tree = ast.parse(raw)
    context_names = {node.args.args[0].arg for node in tree.body
                     if isinstance(node, ast.FunctionDef) and node.name == "run" and node.args.args}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == 'run':
            # An alias/helper may hide the receiver and key. Capture all blocks.
            if not isinstance(node.value, ast.Name) or node.value.id not in context_names:
                dynamic = True
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'run' and isinstance(node.func.value, ast.Name)
                and node.func.value.id in context_names):
            arg = node.args[0] if node.args else next(
                (kw.value for kw in node.keywords if kw.arg == 'key'), None)
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                keys.add(arg.value)
            else:
                dynamic = True
    return keys, dynamic


def _release(temporary, module_names):
    for name in module_names:
        sys.modules.pop(name, None)
    temporary.cleanup()


def _digest_files(files, cache=None):
    digest = hashlib.sha256()
    for name, path in sorted(files.items()):
        encoded = name.as_posix().encode()
        if cache is not None:
            if path not in cache:
                cache[path] = path.read_bytes()
            data = cache[path]
        else:
            data = path.read_bytes()
        digest.update(len(encoded).to_bytes(8, 'big') + encoded)
        digest.update(len(data).to_bytes(8, 'big') + data)
    return digest.hexdigest()


def _bundle_plan(sc):
    """Shared copy/read plan; callers hold save._lock. Never imports code."""
    plan, copied = [], {}
    rule_assets = set()
    pending = [(sc.key, Path(sc.path))]
    from .situation_store import read_application_rules
    app_rules = read_application_rules()
    if app_rules:
        snapshot = json.dumps({'rules': app_rules}, ensure_ascii=False,
                              sort_keys=True, separators=(',', ':')).encode('utf-8')
        plan.append((_RuleSnapshot(snapshot), Path(_SITUATIONS_FILE), False))
        _append_rule_assets(plan, app_rules, rule_assets)
        pending.extend((key, Path(config.SCENARIOS_DIR) / (key + '.py')) for key in _rule_blocks(app_rules))
    while pending:
        key, source = pending.pop()
        if key in copied:
            continue
        raw = source.read_bytes()
        if key == sc.key and hashlib.sha256(raw).hexdigest() != sc.sha256:
            raise ValueError('сценарий изменён: обновите его и повторите запуск')
        if not scenarios.is_recorded(source):
            plan.append((source.parent, Path('.'), True))
            copied.update({p.stem: p for p in source.parent.glob('*.py')})
            break
        plan.append((source, Path(source.name), False))
        assets = source.with_name(source.stem + '_assets')
        if assets.is_dir():
            plan.append((assets, Path(assets.name), False))
        copied[key] = source
        try:
            keys, dynamic = _blocks(raw)
        except SyntaxError:
            keys, dynamic = set(), False
        if dynamic:
            keys.update(p.stem for p in Path(config.SCENARIOS_DIR).glob('*.py'))
        local_rules = _recipe_rules(source, key)
        keys.update(_rule_blocks(local_rules))
        _append_rule_assets(plan, local_rules, rule_assets)
        for child in keys - copied.keys():
            if child in ('', '.', '..') or Path(child).name != child or '\\' in child:
                raise ValueError(f'недопустимое имя блока: {child}')
            child_path = Path(config.SCENARIOS_DIR) / (child + '.py')
            if child_path.is_file():
                pending.append((child, child_path))
            elif not dynamic:
                raise ValueError(f'блок «{child}» не найден')
    return plan, copied


def bundle_info(sc, memo=None):
    """Exact identity; a shared memo requires the caller to hold save._lock."""
    with save._lock if memo is None else nullcontext():
        plan, sources = _bundle_plan(sc)
        files = {}
        for source, relative, ignored in plan:
            if source.is_file():
                files[relative] = source
                continue
            for directory, dirs, names in os.walk(source, followlinks=True):
                if ignored:
                    dirs[:] = [n for n in dirs if n not in ('__pycache__', '.git') and not n.endswith('.pyc')]
                    names = [n for n in names if n not in ('__pycache__', '.git') and not n.endswith('.pyc')]
                for name in names:
                    path = Path(directory) / name
                    files[relative / path.relative_to(source)] = path
        memo = memo if memo is not None else {}
        identity = tuple(sorted(files.items()))
        revisions = memo.setdefault('revisions', {})
        if identity not in revisions:
            revisions[identity] = _digest_files(files, memo.setdefault('bytes', {}))
        return {'revision': revisions[identity], 'sources': sources}


class _Catalog:
    """Load only invoked blocks; each submission owns a private module namespace."""
    def __init__(self, paths, temporary):
        self.paths = paths
        # Includes shared resources and dependency code, not just the root recipe.
        directory = Path(temporary.name)
        self.bundle_revision = _digest_files({file.relative_to(directory): file
                                             for file in directory.rglob('*') if file.is_file()})
        self.loaded = {}
        self.revisions = {key: save.execution_revision(path) for key, path in paths.items()}
        self.prefix = "farm_execution_" + hashlib.sha256(temporary.name.encode()).hexdigest()[:20]
        self.directory = Path(temporary.name)
        from .situations import normalize_rules
        app_file = self.directory / _SITUATIONS_FILE
        apps = normalize_rules(json.loads(app_file.read_text('utf-8'))['rules']) if app_file.is_file() else []
        self.situation_rules = {key: _recipe_rules(path, key) + deepcopy(apps) for key, path in paths.items()}
        self.situation_assets = {rule['revision']: self.directory / '_situation_assets' / rule['revision']
                                 for rules in self.situation_rules.values() for rule in rules if rule.get('assets')}
        namespace = types.ModuleType(self.prefix)
        namespace.__path__ = [temporary.name]
        namespace.__package__ = self.prefix
        sys.modules[self.prefix] = namespace
        self.module_names = {self.prefix}
        owner = weakref.ref(self)
        def import_hook(name, globals=None, locals=None, fromlist=(), level=0):
            catalog = owner()
            if catalog is None:
                raise ImportError('execution snapshot has been released')
            return catalog._import(name, globals, locals, fromlist, level)
        self.import_hook = import_hook
        self.lock = threading.RLock()
        self.release = weakref.finalize(self, _release, temporary, self.module_names)

    def _local_path(self, name):
        parts = name.split('.')
        if not all(part.isidentifier() for part in parts):
            return None
        base = self.directory.joinpath(*parts)
        if base.with_suffix('.py').is_file():
            return base.with_suffix('.py')
        if base.is_dir():
            return base / '__init__.py'
        return None

    def _local_module(self, name):
        full = self.prefix + '.' + name
        if full in sys.modules:
            return sys.modules[full]
        path = self._local_path(name)
        if path is None:
            raise ModuleNotFoundError(name)
        parent_name, _, child = name.rpartition('.')
        parent = self._local_module(parent_name) if parent_name else sys.modules[self.prefix]
        if full in sys.modules:  # parent __init__ may have imported this child
            return sys.modules[full]
        package = path.name == '__init__.py'
        spec = importlib.util.spec_from_file_location(full, path,
                    submodule_search_locations=[str(path.parent)] if package else None)
        module = importlib.util.module_from_spec(spec)
        module.__dict__['__builtins__'] = dict(vars(builtins), __import__=self.import_hook)
        sys.modules[full] = module
        self.module_names.add(full)
        try:
            if path.is_file():  # a directory without __init__.py is a namespace package
                exec(compile(path.read_bytes(), str(path), 'exec', dont_inherit=True), module.__dict__)
        except BaseException:
            sys.modules.pop(full, None)
            raise
        setattr(parent, child, module)
        return module

    def _import(self, name, globals, locals, fromlist, level):
        resolved = name
        if level:
            resolved = importlib.util.resolve_name('.' * level + name, (globals or {}).get('__package__', ''))
            if resolved == self.prefix:
                resolved = ''
            elif resolved.startswith(self.prefix + '.'):
                resolved = resolved[len(self.prefix) + 1:]
            else:
                return builtins.__import__(name, globals, locals, fromlist, level)
        # External packages retain normal Python import behavior. Only files in
        # this accepted directory get private identities and neighbour paths.
        external = resolved.split('.')[0] in sys.stdlib_module_names
        if not level and (external or self._local_path(resolved.split('.')[0]) is None):
            return builtins.__import__(name, globals, locals, fromlist, level)
        with self.lock:
            module = self._local_module(resolved) if resolved else sys.modules[self.prefix]
            for item in fromlist or ():
                members = getattr(module, '__all__', ()) if item == '*' else (item,)
                for member in members:
                    child = resolved + '.' + member if resolved else member
                    if not hasattr(module, member) and self._local_path(child):
                        self._local_module(child)
            return module if fromlist or level else self._local_module(resolved.split('.')[0])

    def get(self, key):
        with self.lock:
            if key not in self.paths:
                return None
            if key not in self.loaded:
                target = self.paths[key]
                name = self.prefix + "." + key
                self.module_names.add(name)
                frozen = scenarios._load_file(target, module_name=name, import_hook=self.import_hook)
                recipe = target.with_name(target.stem + '_assets') / save.RECIPE
                try:
                    data = json.loads(recipe.read_text('utf-8')) if recipe.is_file() else {}
                    if not isinstance(data, dict):
                        raise ValueError('повреждён рецепт сценария')
                except (OSError, ValueError) as e:
                    frozen.error = str(e)
                    data = {}
                frozen.execution_recipe = data
                frozen.execution_revision = self.revisions[key]
                self.loaded[key] = frozen
            return self.loaded[key]


def freeze(sc):
    if getattr(sc, 'execution_revision', '') or not getattr(sc, 'sha256', ''):
        return sc
    temporary = tempfile.TemporaryDirectory(prefix='farm-execution-')
    try:
        with save._lock:
            plan, sources = _bundle_plan(sc)
            for source, relative, ignored in plan:
                target = Path(temporary.name) / relative
                if source.is_dir():
                    shutil.copytree(source, target, dirs_exist_ok=True,
                                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.git') if ignored else None)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(source.read_bytes())
            copied = {key: Path(temporary.name) / path.name for key, path in sources.items()}
        if hashlib.sha256(copied[sc.key].read_bytes()).hexdigest() != sc.sha256:
            raise ValueError('сценарий изменён: обновите его и повторите запуск')
        catalog = _Catalog(copied, temporary)
        root = catalog.get(sc.key)
        if root.error:
            catalog.release()
            raise ValueError(f'не удалось зафиксировать «{sc.key}»: {root.error}')
        root.execution_scenarios = catalog
        root.execution_bundle_revision = catalog.bundle_revision
        root.execution_dependencies = {key: revision for key, revision in catalog.revisions.items() if key != sc.key}
        return root
    except (OSError, ValueError, SyntaxError) as e:
        temporary.cleanup()
        raise ValueError(f'не удалось подготовить запуск: {e}') from e
