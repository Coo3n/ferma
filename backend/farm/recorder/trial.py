"""Compile an editor snapshot into the existing private execution catalog, never publish it."""
from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

from .. import execution, guards, scenarios
from . import codegen, save, steps, validate


def freeze_draft(recipe, source_scenario=None):
    if source_scenario is not None and (not isinstance(source_scenario, str) or not save.KEY_RE.fullmatch(source_scenario)):
        raise steps.StepError('Недопустимый исходный сценарий проверки.')
    if not isinstance(recipe, dict):
        raise steps.StepError('Черновик должен содержать объект сценария.')
    meta = steps.normalize_meta(recipe.get('meta'))
    params = steps.normalize_params(recipe.get('params'))
    items = steps.normalize_steps(recipe.get('steps'))
    from ..situations import normalize_rules
    rules = normalize_rules(recipe['situations'], items) if 'situations' in recipe else None
    steps.check_params(params, items)
    if not items:
        raise steps.StepError('Добавьте хотя бы один шаг для проверки.')
    width = save._width(recipe.get('screen_width'))
    assets = save._decode_assets(recipe.get('assets'))
    check = validate.validate({'meta': meta, 'params': params, 'steps': items}, assets=set(assets))
    if not check['ok']:
        raise steps.StepError(check['errors'][0]['text'])
    code, line_map = codegen.render_mapped(meta, params, items)
    code_bytes = code.encode('utf-8')
    digest = hashlib.sha256(code_bytes).hexdigest()
    key = 'draft_' + digest[:24]
    # Staging is private and is removed even if dependency freezing fails.
    # Construct only metadata here; the catalog loads generated code once,
    # in its own namespace, and owns the accepted files for the job lifetime.
    with tempfile.TemporaryDirectory(prefix='farm-draft-') as temporary:
        path = Path(temporary) / (key + '.py')
        compile(code_bytes, str(path), 'exec', dont_inherit=True)
        directory = path.with_name(key + '_assets')
        directory.mkdir()
        path.write_bytes(code_bytes)
        for name, data in assets.items():
            (directory / name).write_bytes(data)
        if width:
            (directory / 'meta.json').write_text(json.dumps({'screen_width': width}), encoding='utf-8')
        (directory / save.RECIPE).write_bytes(save._recipe_bytes(meta, params, items, width, line_map, digest, rules))
        sc = scenarios.Scenario(key, meta['name'], meta.get('description', ''), params,
                                str(path), path.stat().st_mtime, recorded=True, sha256=digest)
        frozen = execution.freeze(sc)
    frozen.execution_origin = 'recorder_draft'
    frozen.execution_guards_enabled = source_scenario is None or source_scenario not in guards.scenarios_off()
    return frozen


def release(frozen):
    """Only call when no registered job owns this newly prepared snapshot."""
    catalog = getattr(frozen, 'execution_scenarios', None)
    if catalog is not None:
        catalog.release()
