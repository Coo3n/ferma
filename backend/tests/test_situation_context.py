from types import SimpleNamespace

import pytest
from farm.context import DeviceContext


def test_unknown_branch_ask_can_be_handled_once(monkeypatch):
    from farm import config
    from farm.context import HOLD_HANDLED
    monkeypatch.setattr(config, 'HOLD', True)
    ctx = DeviceContext('fake', hold=lambda reason, **kw: HOLD_HANDLED)
    ctx.exists = lambda **kw: False
    ctx._rescue = lambda: False
    ctx._report_branch = lambda *a: None
    assert ctx.which_screen({'known': [{'text': 'Known'}]}, timeout=0, on_unknown='ask') == ''


def test_strict_branch_never_selects_incidental_first_match(monkeypatch):
    from farm import config
    from farm.context import StepFailed
    monkeypatch.setattr(config, 'HOLD', False)
    ctx = DeviceContext('fake')
    ctx.exists = lambda **kw: True
    with pytest.raises(StepFailed, match='несколько'):
        ctx.which_screen({'one': [{'text': 'A'}], 'two': [{'text': 'B'}]}, timeout=0, strict=True)


def test_rescue_has_no_extra_device_io_without_frozen_rules():
    ctx = DeviceContext('fake')
    ctx._execution_scenarios = SimpleNamespace(situation_rules={})
    ctx._guards.try_all = lambda ctx: []
    ctx.situation_observe = lambda: pytest.fail('unexpected observation')
    assert ctx._rescue() is False


def test_safe_original_search_retried_after_situation(monkeypatch):
    from farm.situation_runtime import SituationRuntime
    from test_situation_runtime import Context, rule
    ctx = Context([rule()])
    rt = SituationRuntime(ctx)
    ctx._situation_runtime = rt
    assert DeviceContext._situation_probe(ctx, 'step_missing') is True
    assert ctx.nodes[0]['text'] == 'Ready'


def test_public_retry_after_failed_branch_rule_rechecks_branch(monkeypatch):
    from farm import config
    from farm.context import HOLD_RETRY
    from test_situation_runtime import rule
    monkeypatch.setattr(config,'HOLD',True)
    ctx=DeviceContext('fake',scenario_key='parent')
    ctx._situation_owner='parent'
    ctx._execution_scenarios=SimpleNamespace(situation_rules={'parent':[
        rule(trigger='branch_unknown',expected={'package':'com.demo','any':[{'all':[{'text':'Never'}],'none':[]}]})]})
    screen={'nodes':[{'text':'Offer','package':'com.demo'}],'package':'com.demo'}
    ctx.situation_observe=lambda:screen
    ctx.exists=lambda **kwargs: any(n.get('text')==kwargs.get('text') for n in screen['nodes'])
    ctx.key=lambda name:None
    def held(reason,**kwargs):
        screen['nodes']=[{'text':'Known','package':'com.demo'}]
        return HOLD_RETRY
    ctx._hold=held
    assert ctx.which_screen({'known':[{'text':'Known'}]},timeout=0,on_unknown='ask')=='known'


@pytest.mark.parametrize('kind',['wait','until'])
def test_missing_wait_uses_the_same_rule_mechanism(kind):
    from test_situation_runtime import rule
    ctx=DeviceContext('fake',scenario_key='parent')
    ctx._execution_scenarios=SimpleNamespace(situation_rules={'parent':[rule()]})
    screen={'nodes':[{'text':'Offer','package':'com.demo'}],'package':'com.demo'}
    ctx.situation_observe=lambda:screen
    ctx._wait_features=lambda *args:screen['nodes'][0]['text']=='Ready'
    ctx.key=lambda name:screen.update(nodes=[{'text':'Ready','package':'com.demo'}])
    if kind=='wait':
        ctx.wait_for([{'text':'Ready'}],timeout=0,on_fail='fail')
    else:
        assert list(ctx.until_found([{'text':'Ready'}],tries=1,on_fail='fail'))==[0]
    assert screen['nodes'][0]['text']=='Ready'


def test_strict_branch_rechecks_ambiguity_after_rescue(monkeypatch):
    from farm.context import StepFailed
    from farm import config
    monkeypatch.setattr(config,'HOLD',False)
    ctx=DeviceContext('fake')
    ready={'value':False}
    ctx._wait_features=lambda *args:ready['value']
    ctx._situation_probe=lambda event:False
    ctx._rescue=lambda:(ready.update(value=True) or True)
    with pytest.raises(StepFailed,match='несколько'):
        ctx.which_screen({'first':[{'text':'A'}],'second':[{'text':'B'}]},timeout=0,strict=True)
