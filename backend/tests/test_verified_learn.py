"""Learned repair uses fake screens/provider; no device or model calls."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import json
import threading

import pytest

from farm import config, resolve
from farm.context import Cancelled, DeviceContext, StepFailed
from farm.vlm import client, learn, locate, settings, usage

XML = ('<hierarchy><node bounds="[0,0][1000,2000]" package="com.app">'
       '<node bounds="[400,1000][600,1100]" resource-id="com.app:id/go" '
       'text="Continue" class="android.widget.Button" clickable="true" '
       'package="com.app"/></node></hierarchy>')
TARGET = [{"resourceId": "com.app:id/old"}]
REPLY = '{"x":500,"y":525,"confidence":0.95,"why":"button"}'


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(learn, '_flights', {}, raising=False)
    for name in ("VLM_FILE", "VLM_USAGE_FILE", "VLM_LEARNED_FILE"):
        monkeypatch.setattr(config, name, tmp_path / (name + ".json"))
    for key in list(__import__('os').environ):
        if key.startswith('FARM_VLM'):
            monkeypatch.delenv(key)
    monkeypatch.setattr(config, 'TAPCHECK', True)
    monkeypatch.setattr(locate, 'screen_gate', lambda *_: '')
    monkeypatch.setattr(locate, '_ocr_items', lambda *_: [])
    monkeypatch.setattr(locate, '_record', lambda *_: None)
    settings.save({'enabled': True, 'url': 'http://fake/v1', 'model': 'fake',
                   'max_per_job': 100, 'max_per_day': 100})
    usage.reset_jobs()
    calls = []
    monkeypatch.setattr(client, 'ask', lambda *a, **k: calls.append(1) or REPLY)

    def context(revision='r1', package='com.app', xml=XML):
        ctx = DeviceContext('fake', scenario_key='recipe', logger=lambda _: None)
        ctx._execution_scenarios = SimpleNamespace(bundle_revision=revision)
        ctx.xml, ctx.package, ctx.taps = xml, package, []
        monkeypatch.setattr(type(ctx), 'size', property(lambda _: (1000, 2000)))
        monkeypatch.setattr(ctx, 'current_app', lambda: ctx.package)
        monkeypatch.setattr(ctx, 'dump_hierarchy', lambda: ctx.xml)
        monkeypatch.setattr(ctx, 'screen_bytes', lambda: b'fake')
        monkeypatch.setattr(ctx, 'find', lambda **_: None)
        monkeypatch.setattr(ctx, 'tap', lambda x, y: ctx.taps.append((x, y)))
        monkeypatch.setattr(ctx, '_probe', lambda **_: ('before', None))
        monkeypatch.setattr(ctx, '_tap_changed', lambda _: True)
        monkeypatch.setattr(ctx, '_report_noeffect', lambda *_: None)
        return ctx
    return context, calls


def locate_target(ctx):
    k = learn.key(ctx, TARGET, [], None, None)
    return locate.locate(ctx, {'sel': TARGET, 'key': k}), k


def test_model_candidate_is_not_saved_until_observed_tap_change(setup, monkeypatch):
    context, calls = setup
    ctx = context()
    hit, key = locate_target(ctx)
    assert hit.layer == 'vlm'
    assert not config.VLM_LEARNED_FILE.exists()
    assert not getattr(ctx, 'vlm_patch', None)
    # Exercise the real before/after hierarchy comparison, with only device I/O fake.
    monkeypatch.setattr(ctx, '_probe', DeviceContext._probe.__get__(ctx))
    monkeypatch.setattr(ctx, '_tap_changed', DeviceContext._tap_changed.__get__(ctx))
    monkeypatch.setattr(ctx, 'sleep', lambda _: None)
    monkeypatch.setattr(ctx, '_settle', lambda: None)
    monkeypatch.setattr(ctx, 'screen_bytes', lambda: b'')
    def tap(x, y):
        ctx.taps.append((x, y))
        ctx.xml = XML.replace('Continue', 'Next screen')
    monkeypatch.setattr(ctx, 'tap', tap)
    ctx._tap_checked(hit, sel=TARGET)
    entries = list(json.loads(config.VLM_LEARNED_FILE.read_text()).values())
    assert len(entries) == 1 and entries[0]['evidence'] == 'tap_changed'
    assert len(ctx.taps) == 1
    second = context()
    replay = resolve.resolve(second, sel=TARGET, timeout=0)
    assert replay.layer == 'selector' and len(calls) == 1


@pytest.mark.parametrize('changed', [False, None])
def test_wrong_or_unobservable_candidate_does_not_teach(setup, monkeypatch, changed):
    context, _ = setup
    ctx = context()
    hit, _ = locate_target(ctx)
    monkeypatch.setattr(ctx, '_tap_changed', lambda _: changed)
    ctx._tap_checked(hit, sel=TARGET)
    assert len(ctx.taps) == 1
    assert not config.VLM_LEARNED_FILE.exists()


def test_candidate_is_revalidated_before_tap_and_ambiguous_replay_is_refused(setup):
    context, calls = setup
    ctx = context()
    hit, _ = locate_target(ctx)
    ctx.xml = XML.replace('text="Continue"', 'text="Other button"')
    with pytest.raises(StepFailed):
        ctx._tap_checked(hit, sel=TARGET)
    assert ctx.taps == [] and not config.VLM_LEARNED_FILE.exists()
    valid = context()
    hit, _ = locate_target(valid)
    valid._tap_checked(hit, sel=TARGET)
    # Same resource id duplicated; a first-match device selector is not evidence.
    ambiguous = context(xml=XML.replace('</node></hierarchy>',
        '<node bounds="[400,1300][600,1400]" resource-id="com.app:id/go" '
        'text="Other" clickable="true" package="com.app"/></node></hierarchy>'))
    before = len(calls)
    hit = resolve.resolve(ambiguous, sel=TARGET, timeout=0)
    assert hit is not None and hit.layer == 'vlm' and len(calls) == before + 1


@pytest.mark.parametrize('revision,package', [('r2', 'com.app'), ('r1', 'other.app'), ('', 'com.app')])
def test_incompatible_execution_or_app_does_not_replay(setup, revision, package):
    context, calls = setup
    first = context()
    hit, _ = locate_target(first)
    first._tap_checked(hit, sel=TARGET)
    changed = context(revision=revision, package=package)
    hit = resolve.resolve(changed, sel=TARGET, timeout=0)
    assert hit.layer == 'vlm' and len(calls) == 2


def test_concurrent_followers_wait_for_execution_not_just_model_response(setup, monkeypatch):
    context, calls = setup
    leader = context()
    hit, _ = locate_target(leader)
    waiting = threading.Event()
    follower = context()
    monkeypatch.setattr(follower, 'check_cancel', waiting.set)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(locate_target, follower)
        assert waiting.wait(1)
        assert not future.done() and len(calls) == 1
        leader._tap_checked(hit, sel=TARGET)
        result, _ = future.result(timeout=2)
    assert result.layer == 'selector' and len(calls) == 1
    assert follower.taps == []


def test_failed_leader_never_shares_candidate_and_wait_is_bounded(setup, monkeypatch):
    context, calls = setup
    leader = context()
    hit, _ = locate_target(leader)
    monkeypatch.setattr(learn, 'WAIT_SECONDS', 0.01, raising=False)
    follower_hit, _ = locate_target(context())
    assert follower_hit is None and len(calls) == 1
    monkeypatch.setattr(leader, '_tap_changed', lambda _: False)
    leader._tap_checked(hit, sel=TARGET)
    fresh_hit, _ = locate_target(context())
    assert fresh_hit.layer == 'vlm' and len(calls) == 2


def test_published_between_lookup_and_claim_does_not_call_model_twice(setup, monkeypatch):
    context, calls = setup
    leader = context()
    hit, _ = locate_target(leader)
    claim = learn.claim
    def racing_claim(*args):
        leader._tap_checked(hit, sel=TARGET)
        return claim(*args)
    monkeypatch.setattr(learn, 'claim', racing_claim)
    result, _ = locate_target(context())
    assert result.layer == 'selector' and len(calls) == 1


def test_cancelled_follower_does_not_release_leader(setup, monkeypatch):
    context, calls = setup
    leader = context()
    hit, _ = locate_target(leader)
    follower = context()
    def cancelled():
        raise Cancelled()
    monkeypatch.setattr(follower, 'check_cancel', cancelled)
    with pytest.raises(Cancelled):
        locate_target(follower)
    leader._tap_checked(hit, sel=TARGET)
    result, _ = locate_target(context())
    assert result.layer == 'selector' and len(calls) == 1


def test_expired_leader_cannot_publish_or_release_new_owner(setup, monkeypatch):
    context, calls = setup
    old = context()
    old_hit, _ = locate_target(old)
    now = learn.time.monotonic()
    monkeypatch.setattr(learn.time, 'monotonic', lambda: now + 121)
    new = context()
    new_hit, _ = locate_target(new)
    old._tap_checked(old_hit, sel=TARGET)
    assert not config.VLM_LEARNED_FILE.exists()
    new._tap_checked(new_hit, sel=TARGET)
    replay, _ = locate_target(context())
    assert replay.layer == 'selector' and len(calls) == 2


def test_disk_failure_does_not_fail_tap_or_keep_singleflight(setup, monkeypatch):
    context, calls = setup
    leader = context()
    hit, _ = locate_target(leader)
    replace = learn.os.replace
    def disk_failure(source, destination):
        if destination == config.VLM_LEARNED_FILE:
            raise OSError('disk full')
        return replace(source, destination)
    monkeypatch.setattr(learn.os, 'replace', disk_failure)
    leader._tap_checked(hit, sel=TARGET)
    assert len(leader.taps) == 1 and not config.VLM_LEARNED_FILE.exists()
    next_hit, _ = locate_target(context())
    assert next_hit.layer == 'vlm' and len(calls) == 2
    assert list(config.VLM_LEARNED_FILE.parent.glob('*.tmp')) == []


def test_tap_failure_and_disabled_check_never_publish(setup, monkeypatch):
    context, calls = setup
    failed = context()
    hit, _ = locate_target(failed)
    def failed_tap(*_):
        raise OSError('device lost')
    monkeypatch.setattr(failed, 'tap', failed_tap)
    with pytest.raises(OSError):
        failed._tap_checked(hit, sel=TARGET)
    unchecked = context()
    new_hit, _ = locate_target(unchecked)
    monkeypatch.setattr(config, 'TAPCHECK', False)
    unchecked._tap_checked(new_hit, sel=TARGET)
    assert len(unchecked.taps) == 1 and len(calls) == 2
    assert not config.VLM_LEARNED_FILE.exists()


def test_replay_uses_clickable_parent_and_avoids_its_overlay(setup, monkeypatch):
    context, calls = setup
    xml = ('<hierarchy><node bounds="[0,0][1000,2000]" package="com.app">'
           '<node bounds="[400,1000][600,1200]" clickable="true">'
           '<node bounds="[420,1020][580,1180]" text="Continue"/></node>'
           '<node bounds="[440,1040][560,1160]" clickable="true" text="Other"/>'
           '</node></hierarchy>')
    monkeypatch.setattr(client, 'ask', lambda *a, **k:
                        calls.append(1) or '{"x":410,"y":550,"confidence":0.95,"why":"button"}')
    monkeypatch.setattr(locate, '_ocr_items', lambda _: [('Continue', 0.41, 0.55)])
    leader = context(xml=xml)
    hit, _ = locate_target(leader)
    assert hit.repair is not None
    leader._tap_checked(hit, sel=TARGET)
    follower = context(xml=xml)
    replay, _ = locate_target(follower)
    assert replay.layer == 'selector' and len(calls) == 1
    assert not (0.44 <= replay.x <= 0.56 and 0.52 <= replay.y <= 0.58)
    # A corrupted/stale candidate point must also fail the final local guard.
    from dataclasses import replace
    assert not learn.valid(follower, replace(replay.repair, point=(0.5, 0.55)))


def test_step_label_is_part_of_the_goal_identity(setup):
    context, calls = setup
    leader = context()
    leader.step_label = 'Open profile'
    hit, key = locate_target(leader)
    leader._tap_checked(hit, sel=TARGET)
    other_goal = context()
    other_goal.step_label = 'Open settings'
    other_hit, other_key = locate_target(other_goal)
    assert key != other_key
    assert other_hit.layer == 'vlm' and len(calls) == 2


def test_cancel_during_candidate_validation_stays_cancelled(setup, monkeypatch):
    context, _ = setup
    ctx = context()
    hit, _ = locate_target(ctx)
    def cancelled():
        raise Cancelled('operator cancelled')
    monkeypatch.setattr(ctx, 'dump_hierarchy', cancelled)
    with pytest.raises(Cancelled):
        ctx._tap_checked(hit, sel=TARGET)
    assert ctx.taps == [] and not config.VLM_LEARNED_FILE.exists()
    assert not learn._flights
