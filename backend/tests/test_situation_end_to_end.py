"""Real saved recipes, frozen catalog, Context search and recovery; fake USB only."""
import base64
from html import escape

import pytest

from farm import config, execution, scenarios, situations
from farm import context as context_module
from farm.context import DeviceContext, StepFailed
from farm.recorder import save, steps


class Phone:
    def __init__(self):
        self.ready = False
        self.events = []
        self.ctx = None
        self.clock = 1000.0
        self.on_key = None

    def now(self):
        # Model time spent by a missing USB/UI wait without sleeping in tests.
        self.clock += 20
        return self.clock

    def reset(self):
        self.ready = False
        self.events.clear()

    def hierarchy(self, serial):
        assert serial == 'isolated-phone'
        labels = ['Каталог', 'Показать ещё'] if self.ready else ['Каталог', 'Прокрутите вниз']
        nodes = ''.join(f'<node text="{escape(label)}" resource-id="com.demo:id/item_{i}" '
                        f'class="android.widget.Button" package="com.demo" clickable="true" '
                        f'bounds="[0,{i * 200}][1080,{i * 200 + 160}]" />'
                        for i, label in enumerate(labels))
        return '<hierarchy>' + nodes + '</hierarchy>'

    def key(self, serial, name):
        assert serial == 'isolated-phone'
        ctx = self.ctx
        image, scale = ctx.asset('close.png')
        self.events.append(('key', name, ctx._situation_owner, image, dict(ctx.params)))
        if name == 'back':
            self.ready = True
        if self.on_key:
            self.on_key(name)

    def __call__(self, **selector):
        phone = self
        class Element:
            info = {'bounds': {'left': 100, 'top': 700, 'right': 300, 'bottom': 780}}
            def wait(self, timeout=0):
                return selector.get('text') == 'Показать ещё' and phone.ready

            def click(self):
                assert self.wait(), 'Context must not click a missing target'
                phone.events.append(('click', selector['text'], phone.ctx._situation_owner))
        return Element()


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path / 'data')
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path / 'scenarios')
    monkeypatch.setattr(config, 'GUARDS_DIR', tmp_path / 'guards')
    monkeypatch.setattr(config, 'HOLD', False)
    monkeypatch.setattr(config, 'SETTLE', False)
    phone = Phone()
    monkeypatch.setattr(context_module.time, 'time', phone.now)
    monkeypatch.setattr(context_module.u2pool, 'get', lambda serial: phone)
    monkeypatch.setattr(context_module.control, 'key', phone.key)
    monkeypatch.setattr(context_module.control, 'tap', lambda serial, x, y: phone.events.append(('tap', phone.ctx._situation_owner)))
    monkeypatch.setattr(context_module.control, 'screenshot', lambda *args, **kwargs: b'')
    monkeypatch.setattr(context_module.control, 'current_app', lambda serial: 'com.demo')
    monkeypatch.setattr(context_module.control, 'size', lambda serial: (1080, 1920))
    monkeypatch.setattr(context_module.control, 'dump_hierarchy', phone.hierarchy)
    monkeypatch.setattr(context_module.control, 'bind_log', lambda *args: None)
    monkeypatch.setattr(context_module.control, 'bind_cancel', lambda *args: None)
    from farm.vision import ocr
    monkeypatch.setattr(ocr, 'backend', lambda: '')
    meta = {'name': 'Demo', 'watch_popups': False, 'human': False}
    child = steps.normalize_steps([{'kind': 'key', 'args': {'name': 'back'}, 'uid': 'child_back'}])
    save.save('child', meta, {}, child)
    for key in ['first', 'second']:
        recipe = steps.normalize_steps([
            {'kind': 'click', 'selector': {'call': 'click', 'args': 'text="Показать ещё"'}, 'uid': key + '_target'},
            {'kind': 'key', 'args': {'name': 'home'}, 'uid': key + '_home'}])
        save.save(key, meta, {}, recipe)
    return phone


def remembered(scope='application'):
    return {'id': 'show_catalog', 'name': 'Показать нижнюю кнопку', 'scope': scope,
            'scenario': 'first' if scope == 'scenario' else '',
            'trigger': 'step_missing', 'step_uid': 'first_target' if scope == 'scenario' else '',
            'package': 'com.demo',
            'when': {'any': [{'all': [{'text': 'Каталог'}, {'text': 'Прокрутите вниз'}], 'none': []}]},
            'steps': [{'kind': 'call', 'args': {'scenario': 'child'}}, {'kind': 'key', 'args': {'name': 'menu'}}],
            'expected': {'package': 'com.demo', 'any': [{'all': [{'text': 'Показать ещё'}], 'none': []}]},
            'assets': {'close.png': base64.b64encode(b'portable-handler-picture').decode()},
            'screen_width': 1080}


def run_saved(phone, key):
    accepted = execution.freeze(scenarios._load_file(save.target_path(key)))
    ctx = DeviceContext('isolated-phone', scenario_key=key, params={'caller': 'kept'}, logger=lambda message: None)
    ctx._execution_scenarios = accepted.execution_scenarios
    ctx._situation_owner = key
    phone.ctx = ctx
    ctx.run(key)
    return accepted, ctx


def test_missing_target_uses_frozen_shared_rule_in_two_scenarios_and_restores_nested_owner(project):
    phone = project
    stored = situations.save_rule(remembered(), command_id='learn-shared')['rule']
    first, ctx = run_saved(phone, 'first')
    assert 'child' in first.execution_dependencies
    assert phone.events == [
        ('key', 'back', 'child', None, {}),
        ('key', 'menu', 'first', b'portable-handler-picture', {}),
        ('click', 'Показать ещё', 'first'),
        ('key', 'home', 'first', None, {}),
    ]
    assert ctx._situation_owner == 'first'
    assert ctx.params == {'caller': 'kept'}
    assert ctx._situation_runtime.total == 1
    assert ctx.asset('close.png')[0] is None
    assert first.execution_scenarios.situation_assets[stored['revision']].is_dir()
    phone.reset()
    second, other = run_saved(phone, 'second')
    assert phone.events[0][:3] == ('key', 'back', 'child')
    assert phone.events[1][:4] == ('key', 'menu', 'second', b'portable-handler-picture')
    assert [event[0] for event in phone.events] == ['key', 'key', 'click', 'key']
    assert other._situation_runtime.total == 1


def test_local_rule_does_not_handle_the_same_missing_target_in_another_scenario(project):
    phone = project
    situations.save_rule(remembered('scenario'), scenario='first', command_id='learn-local')
    run_saved(phone, 'first')
    assert [event[0] for event in phone.events] == ['key', 'key', 'click', 'key']
    phone.reset()
    with pytest.raises(StepFailed, match='не найден элемент'):
        run_saved(phone, 'second')
    assert phone.events == []
    assert phone.ready is False


def test_recorded_package_name_selector_matches_real_inspector_node_shape(project):
    value = remembered()
    value['when'] = {'any': [{'all': [{'text': 'Каталог', 'packageName': 'com.demo'}], 'none': []}]}
    situations.save_rule(value, command_id='learn-package-qualified')
    accepted, ctx = run_saved(project, 'first')
    assert ctx._situation_runtime.total == 1
    assert [event[0] for event in project.events] == ['key', 'key', 'click', 'key']


@pytest.mark.parametrize('legacy_uid', ['', 'malformed legacy uid'])
def test_teaching_shared_rule_does_not_rewrite_legacy_source_uids(project, tmp_path, legacy_uid):
    import json
    import threading
    from types import SimpleNamespace
    from farm.situation_runtime import observe
    from farm.situation_teaching import TeachingService

    phone = project
    path = save.save('legacy', {'name': 'Legacy', 'watch_popups': False, 'human': False}, {},
                     steps.normalize_steps([{'kind': 'click', 'selector': {'call': 'click', 'args': 'text="Показать ещё"'}}]))
    recipe_path = save.recipe_path('legacy')
    if legacy_uid:
        value = json.loads(recipe_path.read_text())
        value['steps'][0]['uid'] = legacy_uid
        recipe_path.write_text(json.dumps(value), encoding='utf-8')
    before_source, before_recipe = path.read_bytes(), recipe_path.read_bytes()
    accepted = execution.freeze(scenarios._load_file(path))
    ctx = DeviceContext('isolated-phone', scenario_key='legacy', logger=lambda message: None)
    ctx._execution_scenarios = accepted.execution_scenarios
    ctx._situation_owner = 'legacy'
    ctx._situation_leaf = accepted
    ctx._situation_step_index = 0
    ctx._situation_step_uid = legacy_uid
    ctx._situation_app = 'com.demo'
    phone.ctx = ctx
    job = SimpleNamespace(id='held-legacy', serial='isolated-phone', status='held', held_at=12.5,
                          scenario_key='legacy', held_kind='', _decided=threading.Event(),
                          _cancel=threading.Event(), _situation_context=ctx, _scenario=accepted,
                          _situation_hold_miss=json.dumps({'sel': [{'text': 'Показать ещё'}]}))
    runner = SimpleNamespace(jobs={job.id: job}, _lock=threading.RLock())
    service = TeachingService(tmp_path / 'teaching', runner,
                              inspect_fn=lambda serial: observe(ctx),
                              action_fn=lambda serial, action: phone.key(serial, action['name']))
    session = service.begin({'job_id': job.id, 'held_at': 12.5, 'command_id': 'begin'})
    service.action(session['id'], {'command_id': 'shown-back', 'action': {'type': 'key', 'name': 'back'}})
    result = service.finish(session['id'], {
        'command_id': 'publish', 'scope': 'application', 'name': 'Вернуться к каталогу',
        'when': remembered()['when'], 'expected': remembered()['expected'],
        'steps': [{'kind': 'key', 'args': {'name': 'back'}}]})
    assert result['saved'] is True
    assert result['rule']['step_uid'] == ''
    assert result['rule']['scope'] == 'application'
    assert path.read_bytes() == before_source
    assert recipe_path.read_bytes() == before_recipe
    assert phone.events == [('key', 'back', 'legacy', None, {})]


def test_two_known_windows_are_resolved_sequentially_from_fresh_observations(project, monkeypatch):
    phone = project
    phone.stage = 0
    observations = []
    def hierarchy(serial):
        observations.append((phone.stage, len(phone.events)))
        label = ['Первое окно', 'Второе окно', 'Показать ещё'][phone.stage]
        return ('<hierarchy><node text="Каталог" resource-id="com.demo:id/title" '
                'class="android.widget.TextView" package="com.demo" bounds="[0,0][1080,100]"/>'
                f'<node text="{label}" resource-id="com.demo:id/content" '
                'class="android.widget.Button" package="com.demo" clickable="true" bounds="[100,700][300,780]"/></hierarchy>')
    def transition(key):
        if key == 'back':
            assert phone.stage == 0
            phone.stage = 1
        elif key == 'escape':
            assert phone.stage == 1
            phone.stage = 2
        phone.ready = phone.stage == 2
    phone.on_key = transition
    monkeypatch.setattr(context_module.control, 'dump_hierarchy', hierarchy)
    save.save('chain', {'name': 'Chain', 'watch_popups': False, 'human': False}, {}, steps.normalize_steps([
        {'kind': 'click', 'selector': {'call': 'click', 'args': 'text="Показать ещё"'},
         'texts': ['Показать ещё'], 'uid': 'chain_target'}]))
    for identity, before, key, after in [
        ('first-window', 'Первое окно', 'back', 'Второе окно'),
        ('second-window', 'Второе окно', 'escape', 'Показать ещё'),
    ]:
        value = remembered()
        value.update(id=identity, name=before,
                     when={'any': [{'all': [{'text': before}], 'none': []}]},
                     steps=[{'kind': 'key', 'args': {'name': key}}],
                     expected={'package': 'com.demo', 'any': [{'all': [{'text': after}], 'none': []}]})
        situations.save_rule(value, command_id=identity)
    accepted, ctx = run_saved(phone, 'chain')
    assert [event[:2] for event in phone.events] == [('key', 'back'), ('key', 'escape'), ('tap', 'chain')]
    assert ctx._situation_runtime.total == 2
    # Postcondition, original target search and second rule matching all inspect
    # the intermediate state instead of applying two handlers to the first dump.
    assert sum(stage == 1 and count == 1 for stage, count in observations) >= 3


def test_nested_handler_call_does_not_reset_original_episode_attempt_budget(project):
    phone = project
    phone.on_key = lambda name: setattr(phone, 'ready', False)
    value = remembered()
    value['steps'] = [{'kind': 'call', 'args': {'scenario': 'child'}}]
    value['expected'] = {'package': 'com.demo', 'any': [{'all': [{'text': 'Каталог'}], 'none': []}]}
    situations.save_rule(value, command_id='bounded-child')
    with pytest.raises(StepFailed):
        run_saved(phone, 'first')
    assert len(phone.events) == 3
    assert all(event[:2] == ('key', 'back') for event in phone.events)
