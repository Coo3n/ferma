import copy
from types import SimpleNamespace

import pytest


def rule(scope='application', **changes):
    value = {'id': 'r1', 'revision': 'v1', 'scope': scope, 'scenario': 'parent' if scope == 'scenario' else '',
             'trigger': 'step_missing', 'step_uid': '', 'package': 'com.demo', 'app_version': '',
             'when': {'any': [{'all': [{'text': 'Offer'}], 'none': []}]},
             'expected': {'package': 'com.demo', 'any': [{'all': [{'text': 'Ready'}], 'none': []}]},
             'steps': [{'kind': 'key', 'args': {'name': 'back'}}], 'bindings': {},
             'enabled': True, 'max_attempts': 3}
    value.update(changes)
    return value


class Context:
    def __init__(self, rules):
        self.scenario_key = 'parent'
        self._situation_owner = 'parent'
        self._situation_step_uid = 'step1'
        self._situation_app = 'com.demo'
        self._execution_scenarios = SimpleNamespace(situation_rules={'parent': copy.deepcopy(rules)})
        self.params = {'accidental': 'caller-secret'}
        self.nodes = [{'text': 'Offer', 'package': 'com.demo'}]
        self.events = []
        self.actions = []
        self.reads = 0
        self.cancelled = False
        self.serial = 'fake'
    def situation_observe(self):
        self.reads += 1
        return {'nodes': copy.deepcopy(self.nodes), 'package': 'com.demo', 'origin_package': 'com.demo'}
    def check_cancel(self):
        if self.cancelled:
            from farm.context import Cancelled
            raise Cancelled('cancelled')
    def key(self, name):
        self.actions.append((name, dict(self.params)))
        self.nodes = [{'text': 'Ready', 'package': 'com.demo'}]
    def log(self, message):
        self.events.append(message)
    def account(self, platform):
        return {'login': 'current-device-user'}


def test_no_rules_does_not_observe():
    from farm.situation_runtime import SituationRuntime
    ctx = Context([])
    assert SituationRuntime(ctx).recover('step_missing') is False
    assert ctx.reads == 0


def test_legacy_context_without_scenario_metadata_keeps_no_rule_path():
    from farm.situation_runtime import SituationRuntime
    assert SituationRuntime(SimpleNamespace()).recover('step_missing') is False


def test_leaf_owner_does_not_require_parent_scenario_metadata():
    from farm.situation_runtime import SituationRuntime
    ctx = Context([rule()])
    del ctx.scenario_key
    assert SituationRuntime(ctx).recover('step_missing') is True
    assert ctx.actions == [('back', {})]


def test_application_handler_uses_only_own_bindings_and_checks_result():
    from farm.situation_runtime import SituationRuntime
    ctx = Context([rule(bindings={'login': {'source': 'account', 'platform': 'demo', 'field': 'login'}})])
    assert SituationRuntime(ctx).recover('step_missing') is True
    assert ctx.actions == [('back', {'login': 'current-device-user'})]
    assert ctx.params == {'accidental': 'caller-secret'}
    assert ctx.reads == 2


def test_local_priority_and_wrong_app():
    from farm.situation_runtime import SituationRuntime
    ctx = Context([rule(), rule('scenario', id='local', steps=[{'kind': 'key', 'args': {'name': 'home'}}])])
    assert SituationRuntime(ctx).recover('step_missing') is True
    assert ctx.actions[0][0] == 'home'
    other = Context([rule(package='com.other')])
    assert not SituationRuntime(other).recover('step_missing')
    assert not other.actions


def test_ambiguous_match_never_picks_first():
    from farm.situation_runtime import SituationRuntime, SituationBlocked
    ctx = Context([rule(), rule(id='r2')])
    with pytest.raises(SituationBlocked, match='несколько'):
        SituationRuntime(ctx).recover('step_missing')
    assert not ctx.actions


def test_failed_postcondition_is_terminal_for_legacy_rescue():
    from farm.situation_runtime import SituationRuntime, SituationBlocked
    ctx = Context([rule(expected={'package': 'com.demo', 'any': [{'all': [{'text': 'Never'}], 'none': []}]})])
    with pytest.raises(SituationBlocked, match='результат'):
        SituationRuntime(ctx).recover('step_missing')
    assert len(ctx.actions) == 1


def test_cancellation_and_episode_limit_do_not_act_again():
    from farm.situation_runtime import SituationRuntime, SituationBlocked
    from farm.context import Cancelled
    ctx = Context([rule(max_attempts=1)])
    rt = SituationRuntime(ctx)
    assert rt.recover('step_missing')
    ctx.nodes = [{'text': 'Offer', 'package': 'com.demo'}]
    with pytest.raises(SituationBlocked, match='лимит'):
        rt.recover('step_missing')
    assert len(ctx.actions) == 1
    cancelled = Context([rule()]); cancelled.cancelled = True
    with pytest.raises(Cancelled):
        SituationRuntime(cancelled).recover('step_missing')
    assert not cancelled.actions


def test_empty_screen_cannot_match_negative_only_condition():
    from farm.situation_runtime import matches
    assert not matches({'any': [{'all': [], 'none': [{'text': 'Absent'}]}]}, {'nodes': [], 'package': 'com.demo'})
    assert matches({'any': [{'all': [{'text': 'Ready'}], 'none': [{'text': 'Offer'}]}]}, {'nodes': [{'text': 'Ready'}]})


def test_unknown_application_parameter_is_not_read_from_caller():
    from farm.situation_runtime import SituationRuntime, SituationBlocked
    ctx = Context([rule(steps=[{'kind': 'type', 'param': 'accidental', 'args': {'value': 'literal'}}])])
    with pytest.raises(SituationBlocked):
        SituationRuntime(ctx).recover('step_missing')
    assert not ctx.actions


def test_call_validation_follows_branch_children_before_any_action():
    from farm.situation_runtime import SituationRuntime, SituationBlocked
    ctx = Context([])
    catalog = {'child': SimpleNamespace(execution_recipe={'steps':[
        {'kind':'branch','arms':[{'run':'leaf'}],'args':{'name':'branch'}}]}),
        'leaf': SimpleNamespace(execution_recipe={'steps':[{'kind':'key','args':{'name':'back'}}]})}
    ctx._execution_scenarios.get = catalog.get
    rt=SituationRuntime(ctx)
    rt._check_calls([{'kind':'call','args':{'scenario':'child'}}])
    catalog['leaf'].execution_recipe['steps']=[{'kind':'shell','args':{'cmd':'clear'}}]
    with pytest.raises(SituationBlocked):
        rt._check_calls([{'kind':'call','args':{'scenario':'child'}}])
    assert not ctx.actions


def test_successful_finish_still_requires_result_check():
    from farm.situation_runtime import SituationRuntime
    ctx=Context([rule(steps=[{'kind':'key','args':{'name':'back'}},
                             {'kind':'finish','args':{'result':'ok','reason':'done'}}])])
    from farm.context import Finished
    ctx.finish=lambda *args: (_ for _ in ()).throw(Finished('done'))
    assert SituationRuntime(ctx).recover('step_missing')


def test_missing_account_field_rejects_before_first_swipe():
    from farm.situation_runtime import SituationRuntime, SituationBlocked
    ctx=Context([rule(steps=[{'kind':'key','args':{'name':'back'}},
                             {'kind':'type','args':{'account':'tg','field':'password','value':''}}])])
    with pytest.raises(SituationBlocked):
        SituationRuntime(ctx).recover('step_missing')
    assert not ctx.actions


def test_changed_application_version_requires_new_proof(monkeypatch):
    from farm.situation_runtime import SituationRuntime, SituationBlocked
    from farm.control import facts
    monkeypatch.setattr(facts,'app_version',lambda serial,package:{'name':'1.0','code':2})
    ctx=Context([rule(app_version='1.0:1')])
    with pytest.raises(SituationBlocked,match='обновилось'):
        SituationRuntime(ctx).recover('step_missing')
    assert not ctx.actions


def test_exact_application_version_can_reuse_rule(monkeypatch):
    from farm.situation_runtime import SituationRuntime
    from farm.control import facts
    monkeypatch.setattr(facts,'app_version',lambda serial,package:{'name':'1.0','code':1})
    ctx=Context([rule(app_version='1.0:1')])
    assert SituationRuntime(ctx).recover('step_missing')


def test_stale_origin_never_allows_actions_in_foreign_foreground_app():
    from farm.situation_runtime import SituationRuntime
    ctx=Context([rule()])
    ctx.situation_observe=lambda:{'package':'com.foreign','origin_package':'com.demo',
        'nodes':[{'text':'Offer','package':'com.foreign'}]}
    assert not SituationRuntime(ctx).recover('step_missing')
    assert not ctx.actions


def test_system_window_needs_fresh_owner_evidence_not_only_last_launch():
    from farm.situation_runtime import SituationRuntime
    ctx=Context([rule()])
    ctx.situation_observe=lambda:{'package':'com.android.permissioncontroller','origin_package':'com.demo',
        'nodes':[{'text':'Offer','package':'com.android.permissioncontroller'}]}
    assert not SituationRuntime(ctx).recover('step_missing')
    assert not ctx.actions


def test_uncertain_tap_inside_solution_never_becomes_a_retry_prompt():
    from farm.context import TapUncertain
    from farm.situation_runtime import SituationRuntime

    ctx = Context([rule()])
    def timeout(name):
        ctx.actions.append(name)
        raise TapUncertain("uncertain")

    ctx.key = timeout
    runtime = SituationRuntime(ctx)
    with pytest.raises(TapUncertain):
        runtime.recover("step_missing")
    assert ctx.actions == ["back"]
    assert not runtime.active and ctx.reads == 1
