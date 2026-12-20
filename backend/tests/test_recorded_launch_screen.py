"""A full trial does not rewind the phone. Stop if the target app never arrived."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from farm import control
from farm.context import Cancelled, DeviceContext, LaunchNotConfirmed
from test_functional_async_ownership_js import RUN_PANEL_SETUP, run_js


@pytest.fixture
def recorded(monkeypatch):
    ctx = DeviceContext("fixture")
    ctx._situation_leaf = SimpleNamespace(recorded=True)
    ctx.sleep = Mock()
    ctx.wait_app = Mock(return_value=False)
    monkeypatch.setattr(control, "launch_app", Mock())
    return ctx


@pytest.mark.parametrize("error", [None, TimeoutError("raw transport detail"), RuntimeError("adb")])
def test_unconfirmed_launch_blocks_skip_and_retry(recorded, error):
    recorded.wait_app.side_effect = error
    with pytest.raises(LaunchNotConfirmed, match="экран"):
        recorded.attempt(lambda: recorded.launch_app("shop.test"), retries=2, optional=True, delay=0)
    control.launch_app.assert_called_once_with("fixture", "shop.test", None, stop_first=False)
    recorded.wait_app.assert_called_once_with("shop.test", timeout=15)
    recorded.sleep.assert_not_called()


def test_confirmed_launch_allows_draw_and_cancellation_propagates(recorded):
    recorded.wait_app.return_value = True
    recorded.launch_app("shop.test")
    recorded.sleep.assert_called_once_with(1)
    recorded.wait_app.side_effect = Cancelled()
    with pytest.raises(Cancelled):
        recorded.launch_app("shop.test")


def test_manual_launch_explicit_activity_and_zero_wait_remain_compatible(recorded):
    recorded.launch_app("shop.test", wait=0)
    recorded.wait_app.assert_not_called()
    recorded.launch_app("shop.test", activity=".Redirect")
    recorded._situation_leaf = SimpleNamespace(recorded=False)
    recorded.launch_app("shop.test", stop_first=True)
    assert recorded.wait_app.call_count == recorded.sleep.call_count == 2


def test_trial_explains_start_screen_and_does_not_send_actions():
    run_js(["recorder.js", "blocks.js", "steptools.js"], RUN_PANEL_SETUP + r"""
const note=node('runNote');
REC.steps[0]={id:1,kind:'swipe',args:{x1:.5,y1:.7,x2:.5,y2:.1}};
recRunOpen();
assert.ok(!note.hidden && note.textContent.includes('текущего экрана'));
REC.steps[0]={id:1,kind:'launch_app',args:{package:'shop.test'}};
stRunNote();
assert.ok(note.textContent.includes('последнем экране'));
$('runFrom').value='2';stRunNote();
assert.ok(note.textContent.includes('С текущего экрана телефона'));
assert.equal(calls.length,0);
""")
