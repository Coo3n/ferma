"""ИИ-мастер: маршруты /api/ai. Сеть и телефон замоканы: client.chat/list_models
подменены, runner.submit/get/cancel — заглушки, сюжет — подмена saver.load_recipe."""
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.responses import JSONResponse

from farm import config, versions
from farm.api import ai
from farm.vlm import client, probe, review, settings

STEPS = [{"kind": "launch_app", "args": {"package": "com.example.app"}},
         {"kind": "sleep", "args": {"seconds": 2}},
         {"kind": "key", "args": {"name": "back"}}]


class Resp:
    def __init__(self, status, body):
        self.status_code, self._b = status, body

    def json(self):
        return self._b


class Shim:
    """starlette TestClient недоступен (нет httpx) — вызываем обработчики роутера напрямую."""

    def _call(self, method, url, body=None):
        path, _, qs = url.partition("?")
        query = dict(p.split("=") for p in qs.split("&") if p)
        for r in ai.router.routes:
            m = r.path_regex.match(path)
            if m and method in r.methods:
                kw = dict(m.groupdict(), **query)
                if body is not None and "payload" in r.endpoint.__code__.co_varnames[:r.endpoint.__code__.co_argcount]:
                    kw["payload"] = body
                try:
                    out = r.endpoint(**kw)
                except HTTPException as e:
                    return Resp(e.status_code, {"detail": e.detail})
                if isinstance(out, JSONResponse):
                    return Resp(out.status_code, json.loads(out.body))
                return Resp(200, out)
        raise AssertionError("no route " + url)

    def post(self, url, json=None):
        return self._call("POST", url, json if json is not None else {})

    def get(self, url):
        return self._call("GET", url)


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    ai._cache.clear()
    return Shim()


def _saved(monkeypatch, steps):
    monkeypatch.setattr(ai.saver, "load_recipe", lambda key: {"steps": steps} if key == "sc" else None)


def _fake_runner(monkeypatch, status="running"):
    job = SimpleNamespace(id="job1", status=status, step_index=1, step_total=3, timeline=[{"i": 0}],
                          error="", )
    cancelled = []
    monkeypatch.setattr(ai.runner, "submit", lambda key, serials, **kw: [job])
    monkeypatch.setattr(ai.runner, "get", lambda jid: job if jid == "job1" else None)
    monkeypatch.setattr(ai.runner, "job_dict", lambda j, **kw: {"id": j.id})
    monkeypatch.setattr(ai.runner, "cancel", lambda jid: cancelled.append(jid) or True)
    return job, cancelled


def test_finding_validation_binds_to_steps_and_drops_bad():
    good = {"id": "a", "steps": [1], "severity": "low", "title": "t", "why": "w", "basis": "analysis",
            "fix": {"op": "replace", "index": 1, "step": {"kind": "sleep", "args": {"seconds": 5}}}}
    bad = [dict(good, steps=[9]), dict(good, steps=[]), dict(good, severity="x"),
           dict(good, fix={"op": "replace", "index": 1, "step": {"kind": "nope", "args": {}}}),
           dict(good, fix={"op": "insert", "index": 99, "step": good["fix"]["step"]}), "junk"]
    out, dropped = review.validate_findings([good] + bad, STEPS)
    assert [f["id"] for f in out] == ["a"] and dropped == len(bad)
    assert out[0]["fix"]["step"]["args"]["seconds"] == 5.0
    ins = dict(good, fix={"op": "insert", "index": 3, "step": good["fix"]["step"]})
    assert review.validate_findings([ins], STEPS)[0]


def test_review_route_parses_strictly_and_is_idempotent(api, monkeypatch):
    calls = []
    reply = json.dumps({"findings": [
        {"steps": [0], "severity": "med", "title": "t", "why": "w", "basis": "assumption", "fix": None},
        {"steps": [7], "severity": "med", "title": "t", "why": "w", "basis": "assumption", "fix": None}]})
    monkeypatch.setattr(client, "chat", lambda *a, **k: calls.append(1) or reply)
    body = {"steps": STEPS, "request_id": "r1"}
    r = api.post("/api/ai/review", json=body).json()
    assert len(r["findings"]) == 1 and r["dropped"] == 1 and r["request_id"] == "r1"
    assert r["version"] == versions.version_of(ai._steps(STEPS))
    api.post("/api/ai/review", json=body)
    assert len(calls) == 1
    monkeypatch.setattr(client, "chat", lambda *a, **k: '{"findings": [{"steps": ')
    assert api.post("/api/ai/review", json={"steps": STEPS, "request_id": "r2"}).status_code == 502


def test_versions_idempotent_and_listing(api):
    a = api.post("/api/ai/versions", json={"scenario_key": "sc", "steps": STEPS, "label": "v1"}).json()
    b = api.post("/api/ai/versions", json={"scenario_key": "sc", "steps": STEPS}).json()
    assert a["created"] and not b["created"] and a["version"] == b["version"]
    lst = api.get("/api/ai/versions/sc").json()
    assert len(lst) == 1 and lst[0]["steps_count"] == 3 and lst[0]["label"] == "v1"
    assert api.get(f"/api/ai/versions/sc/{a['version']}").json()["steps"][0]["kind"] == "launch_app"
    assert api.get("/api/ai/versions/sc/nope").status_code == 404


def test_run_checks_version_then_runs_and_is_current_resets(api, monkeypatch):
    _saved(monkeypatch, STEPS)
    job, cancelled = _fake_runner(monkeypatch)
    ver = versions.version_of(ai._steps(STEPS))
    assert api.post("/api/ai/run", json={"scenario_key": "sc", "version": "bad", "serial": "S"}).status_code == 409
    r = api.post("/api/ai/run", json={"scenario_key": "sc", "version": ver, "serial": "S"}).json()
    assert r["job_id"] == "job1"
    rows = api.get("/api/ai/runs?scenario_key=sc").json()
    assert rows[0]["is_current"] and rows[0]["status"] == "running" and rows[0]["step_total"] == 3
    assert versions.get_steps("sc", ver)               # снимок снят сервером
    assert (config.DATA_DIR / "ai_runs.json").is_file()
    # сюжет изменён -> прежний запуск уже не текущий
    _saved(monkeypatch, STEPS + [{"kind": "key", "args": {"name": "home"}}])
    assert api.get("/api/ai/runs?scenario_key=sc").json()[0]["is_current"] is False
    # stop и офлайн
    monkeypatch.setattr(ai.registry, "get", lambda s: SimpleNamespace(online=False))
    d = api.get(f"/api/ai/runs/{r['run_id']}").json()
    assert d["phone_state"] == "offline" and d["timeline"] == [{"i": 0}]
    assert api.post(f"/api/ai/runs/{r['run_id']}/stop").json()["ok"] and cancelled == ["job1"]
    assert api.get("/api/ai/runs/zzz").status_code == 404


@pytest.mark.parametrize("patch,review_required,partial", [
    ({}, False, False),
    ({"operator_actions": [{"decision": "retry", "step_index": 1}]}, True, False),
    ({"review_flags": ["fallback"]}, True, False),
    ({"timeline": [{"i": 1, "status": "skipped"}]}, True, False),
    ({"timeline": [{"i": 1, "degraded": True}]}, True, False),
    ({"start_step": 1}, True, True),
    ({"stop_step": 2}, True, True),
])
def test_run_history_exposes_evidence_instead_of_treating_passed_as_verified(
        monkeypatch, patch, review_required, partial):
    job = SimpleNamespace(status="passed", step_index=2, step_total=3, start_step=0,
                          stop_step=None, operator_actions=[], review_flags=[], timeline=[])
    for key, value in patch.items():
        setattr(job, key, value)
    monkeypatch.setattr(ai.runner, "get", lambda key: job)
    rec = {"run_id": "r", "job_id": "j", "version": "v", "serial": "fake", "started_at": "now"}
    result = ai._run_view(rec, current="v")
    assert result["status"] == "passed" and result["is_current"]
    assert result["operator_actions"] == job.operator_actions
    assert result["review_flags"] == job.review_flags
    assert (result["start_step"], result["stop_step"]) == (job.start_step, job.stop_step)
    assert result["review_required"] is review_required and result["partial_run"] is partial


def test_run_detail_exposes_server_confirmed_screen_outcome(monkeypatch):
    job = SimpleNamespace(status="passed", step_index=0, step_total=1, start_step=0,
                          stop_step=None, operator_actions=[], review_flags=[],
                          timeline=[{"i": 0, "status": "ok"}], error="", finished_at=1,
                          _expected_outcome={"state": "not_confirmed", "scope": "screen",
                                             "step_index": 0, "text": "Готово", "package": "org.example.app"},
                          _expected_wait_returned=True, _execution_returned=True)
    monkeypatch.setattr(ai.runner, "get", lambda key: job)
    monkeypatch.setattr(ai.registry, "get", lambda serial: None)
    rec = {"run_id": "r", "job_id": "j", "version": "v", "serial": "fake", "started_at": "now"}
    job.finished_at = None
    job.timeline[0]["open"] = 1
    early = ai._run_view(rec, current="v", detail=True)
    assert early["trial_finalizing"] is True
    assert early["expected_outcome"]["state"] == "not_confirmed"
    job.finished_at = 1
    job.timeline[0].pop("open")
    assert ai._run_view(rec, current="v", detail=True)["expected_outcome"]["state"] == "confirmed"
    assert ai._run_view(rec, current="v", detail=True)["trial_finalizing"] is False
    job._expected_wait_returned = False
    assert ai._run_view(rec, current="v", detail=True)["expected_outcome"]["state"] == "not_confirmed"
    job._expected_outcome = {"state": "not_requested", "scope": "screen"}
    job.finished_at = None
    job.timeline[0]["open"] = 1
    assert ai._run_view(rec, current="v", detail=True)["trial_finalizing"] is True


def test_run_detail_exposes_only_retained_final_frame_of_its_trial(monkeypatch, tmp_path):
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path)
    job_id = 'abcdef123456'
    shot = tmp_path / job_id / 'step_01.jpg'
    shot.parent.mkdir()
    shot.write_bytes(b'jpeg')
    job = SimpleNamespace(id=job_id, serial='phone', scenario_key='demo', status='passed', step_index=0,
                          step_total=1, start_step=0, stop_step=None,
                          operator_actions=[], review_flags=[], error='', finished_at=1,
                          capture_final_shot_before_release=True,
                          _execution_returned=True,
                          artifacts=[str(shot)],
                          timeline=[{'i': 0, 'status': 'ok', 'shot': shot.name}])
    monkeypatch.setattr(ai.runner, 'get', lambda key: job)
    monkeypatch.setattr(ai.registry, 'get', lambda serial: None)
    rec = {'run_id': 'r', 'job_id': job_id, 'scenario_key': 'demo', 'version': 'v',
           'serial': 'phone', 'started_at': 'now'}
    assert ai._run_view(rec, current='v', detail=True)['final_frame'] == {'artifact': 'step_01.jpg', 'step_index': 0}
    job.artifacts = []  # runner publishes the list after finished_at and the frame file.
    assert ai._run_view(rec, current='v', detail=True)['final_frame'] == {'artifact': 'step_01.jpg', 'step_index': 0}
    job.artifacts = [str(shot)]
    assert ai._run_view({**rec, 'scenario_key': 'other'}, current='v', detail=True)['final_frame'] is None
    assert ai._run_view({**rec, 'scenario_key': None}, current='v', detail=True)['final_frame'] is None
    # Repeated scenarios sort timeline entries after capture; the last executed
    # step can therefore be earlier than the last row in the sorted list.
    other = shot.with_name('step_02.jpg')
    other.write_bytes(b'older jpeg')
    job.timeline.append({'i': 1, 'status': 'ok', 'shot': other.name})
    job.artifacts.append(str(other))
    assert ai._run_view(rec, current='v', detail=True)['final_frame'] == {'artifact': 'step_01.jpg', 'step_index': 0}
    job.timeline.pop()
    shot.unlink()
    assert ai._run_view(rec, current='v', detail=True)['final_frame'] is None
    shot.write_bytes(b'jpeg')
    job.timeline[0]['private_screen'] = True
    assert ai._run_view(rec, current='v', detail=True)['final_frame'] is None
    job.timeline[0].pop('private_screen')
    job.finished_at = None
    assert ai._run_view(rec, current='v', detail=True)['final_frame'] is None


def test_run_risky_requires_confirm(api, monkeypatch):
    risky = STEPS + [{"kind": "type", "args": {"value": "мой пароль 1234"}}]
    _saved(monkeypatch, risky)
    _fake_runner(monkeypatch)
    ver = versions.version_of(ai._steps(risky))
    body = {"scenario_key": "sc", "version": ver, "serial": "S"}
    r = api.post("/api/ai/run", json=body)
    assert r.status_code == 409 and r.json()["risky"][0]["index"] == 3
    assert api.post("/api/ai/run", json={**body, "confirm_risky": True}).status_code == 200


def test_analyze_uses_screenshots_only_with_vision(api, monkeypatch):
    _saved(monkeypatch, STEPS)
    job, _ = _fake_runner(monkeypatch)
    job.timeline = [{"i": 0, "label": "Открыть приложение", "status": "ok"}]
    ver = versions.version_of(ai._steps(STEPS))
    run = api.post("/api/ai/run", json={"scenario_key": "sc", "version": ver, "serial": "S"}).json()
    import farm.api.jobs as jobs
    monkeypatch.setattr(jobs, "load_report", lambda *a, **k: {"steps": [{"i": 0, "label": "x", "status": "ok"}]})
    monkeypatch.setattr(jobs, "load_shots", lambda *a, **k: {"a.jpg": b"img"})
    seen = []
    reply = json.dumps({"observations": [{"text": "Экран настроек открылся", "basis": "confirmed"},
                                         {"text": "Возможно, приложение зависло", "basis": "wild"},
                                         {"text": "..", "basis": "confirmed"}],
                        "suggestions": []})
    monkeypatch.setattr(client, "chat", lambda m, cfg=None, images=None, **k: seen.append(images) or reply)
    r = api.post("/api/ai/analyze", json={"run_id": run["run_id"], "request_id": "a"}).json()
    assert r["vision_used"] is False and r["note"] and seen[-1] is None
    # Only the runtime fact is confirmed; a model's own confidence is not proof.
    assert [o["basis"] for o in r["observations"]] == ["confirmed", "probable", "unverified"]
    settings.save({"url": "http://x/v1", "vision": "yes"})
    r = api.post("/api/ai/analyze", json={"run_id": run["run_id"], "request_id": "b"}).json()
    assert r["vision_used"] is True and seen[-1] == [b"img"] and r["version"] == ver
    assert [o["basis"] for o in r["observations"]] == ["confirmed", "probable", "unverified"]


def test_draft_text_only_rejects_partial_coordinates(api, monkeypatch):
    settings.save({"url": "http://x/v1"})
    reply = json.dumps({"steps": [{"kind": "launch_app", "args": {"package": "com.a.b"}},
                                  {"kind": "tap", "args": {"x": 0.5, "y": 0.5}},
                                  {"kind": "click", "args": {"text": "Войти"}}], "notes": []})
    monkeypatch.setattr(client, "chat", lambda *a, **k: reply)
    r = api.post("/api/ai/draft", json={"task": "открой приложение", "serial": "S"})
    assert r.status_code == 502 and "шаг 2" in r.json()["detail"]
    monkeypatch.setattr(client, "chat", lambda *a, **k: '{"questions": ["Какое приложение?"]}')
    assert api.post("/api/ai/draft", json={"task": "сделай"}).json() == {
        "status": "questions", "questions": ["Какое приложение?"]}


@pytest.mark.parametrize("vision,clarification", [("yes", False), ("no", False), ("yes", True), ("no", True)])
def test_draft_secret_goal_never_reaches_any_model(api, monkeypatch, vision, clarification):
    settings.save({"url": "http://fake/v1", "vision": vision, "enabled": True})
    called = []
    monkeypatch.setattr(ai.vlm_plan, "plan", lambda *a: called.append("vision") or STEPS)
    monkeypatch.setattr(client, "chat", lambda *a, **k: called.append("text") or '{"steps":[]}')
    body = {"task": "открой приложение" if clarification else "введи пароль test-password", "serial": "fake"}
    if clarification:
        body["clarify_answers"] = ["пароль test-password"]
    r = api.post("/api/ai/draft", json=body)
    assert r.status_code == 400 and "пароль" in r.json()["detail"] and not called
    assert "test-password" not in json.dumps(r.json())


def test_failed_vision_draft_is_not_silently_retried_as_text(api, monkeypatch):
    settings.save({"url": "http://fake/v1", "vision": "yes", "enabled": True})

    def invalid(*args, **kwargs):
        raise ai.vlm_plan.PlanError("шаг 2 в ответе модели недопустим")

    monkeypatch.setattr(ai.vlm_plan, "plan", invalid)
    monkeypatch.setattr(client, "chat", lambda *a, **k: pytest.fail("unexpected text fallback"))
    result = api.post("/api/ai/draft", json={"task": "открой приложение", "serial": "fake"})
    assert result.status_code == 400 and "шаг 2" in result.json()["detail"]


def test_probe_vision_states_and_reset(api, monkeypatch):
    settings.save({"url": "http://x/v1", "model": "m", "key": "SECRET"})

    def fake(msgs, cfg=None, images=None, **k):
        return "red" if images else "OK"
    monkeypatch.setattr(client, "chat", fake)
    r = api.post("/api/ai/probe", json={}).json()
    assert r["reachable"] and r["text_ok"] and r["vision"] == "yes"
    assert settings.get().vision == "yes" and "SECRET" not in json.dumps(r)
    settings.save({"model": "other"})
    assert settings.get().vision == "unknown"          # сброс при смене модели

    def reject(msgs, cfg=None, images=None, **k):
        if images:
            e = client.VlmError("нейросеть ответила ошибкой 400")
            e.status = 400
            raise e
        return "OK"
    monkeypatch.setattr(client, "chat", reject)
    assert api.post("/api/ai/probe", json={}).json()["vision"] == "no"
    monkeypatch.setattr(client, "chat", lambda m, cfg=None, images=None, **k: "green" if images else "OK")
    assert api.post("/api/ai/probe", json={}).json()["vision"] == "no"

    def down(*a, **k):
        raise client.VlmError("нейросеть недоступна: по этому адресу никто не отвечает")
    monkeypatch.setattr(client, "chat", down)
    r = api.post("/api/ai/probe", json={}).json()
    assert r["reachable"] is False and r["vision"] == "unknown"


@pytest.mark.parametrize("change", ["url", "model", "key", "vision_lock", None])
def test_probe_updates_vision_only_for_current_unlocked_connection(api, monkeypatch, change):
    for var, _ in settings.FIELDS.values():
        monkeypatch.delenv(var, raising=False)
    original = {"url": "http://saved/v1", "model": "m", "key": "fake-old-key"}
    settings.save({**original, "vision": "unknown"})
    result = {"reachable": True, "text_ok": True, "vision": "yes", "detail": ""}

    def delayed_probe(cfg):
        assert all(getattr(cfg, name) == value for name, value in original.items())
        # Emulate another settings save while the network probe is pending.
        if change in original:
            settings.save({change: "http://new/v1" if change == "url" else "new"})
        elif change == "vision_lock":
            monkeypatch.setenv("FARM_VLM_VISION", "no")
        return result

    monkeypatch.setattr(probe, "run", delayed_probe)
    assert api.post("/api/ai/probe", json={}).json() == result
    # A server lock must also prevent a hidden write that appears when unlocked.
    persisted = json.loads(config.VLM_FILE.read_text())
    assert persisted["vision"] == ("yes" if change is None else "unknown")
    if change == "vision_lock":
        assert settings.get().vision == "no"


def test_models_does_not_send_saved_key_to_other_url(api, monkeypatch):
    settings.save({"url": "http://saved/v1", "key": "SECRET"})
    keys = []
    monkeypatch.setattr(client, "list_models", lambda cfg: keys.append((cfg.url, cfg.key)) or [{"id": "m1"}])
    r = api.post("/api/ai/models", json={"url": "http://saved/v1"}).json()
    assert r == {"models": [{"id": "m1"}]}
    api.post("/api/ai/models", json={"url": "http://other/v1"})
    api.post("/api/ai/models", json={"url": "http://other/v1", "key": "NEW"})
    assert keys == [("http://saved/v1", "SECRET"), ("http://other/v1", ""), ("http://other/v1", "NEW")]

    def boom(cfg):
        raise client.VlmError("нейросеть ответила ошибкой 401")
    monkeypatch.setattr(client, "list_models", boom)
    out = api.post("/api/ai/models", json={"url": "http://saved/v1"}).json()
    assert out["models"] == [] and "401" in out["error"] and "SECRET" not in json.dumps(out)


def test_client_chat_builds_request(monkeypatch):
    seen = {}

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b'{"choices":[{"message":{"content":"hi"}}]}'

    def fake(req, timeout):
        seen["body"] = json.loads(req.data)
        seen["auth"] = req.headers.get("Authorization")
        return R()
    monkeypatch.setattr(client.urllib.request, "urlopen", fake)
    cfg = settings.Settings(url="http://x/v1", model="m", key="K")
    assert client.chat([{"role": "user", "content": "q"}], cfg, images=[b"notimage"]) == "hi"
    content = seen["body"]["messages"][0]["content"]
    assert content[0]["type"] == "image_url" and content[1]["text"] == "q" and seen["auth"] == "Bearer K"
