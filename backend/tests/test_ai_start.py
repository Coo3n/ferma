from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from farm.api import ai_local
from farm.localmodel import ollama


@pytest.fixture
def launch(monkeypatch):
    monkeypatch.setattr(ollama, "_server", None)
    monkeypatch.setattr(ollama, "_executable", lambda: "/local/bin/ollama")
    monkeypatch.setattr(ollama, "status", lambda: {"running": False})
    monkeypatch.setenv("OLLAMA_HOST", "0.0.0.0:1234")
    monkeypatch.setenv("FARM_SECRET", "test")
    popen = Mock()
    popen.return_value.poll.return_value = None
    monkeypatch.setattr(ollama.subprocess, "Popen", popen)
    return popen


def test_start_once_and_stop_owned_server(launch):
    for _ in range(2):
        assert ai_local.local_start() == {"state": "starting"}
    launch.assert_called_once()
    assert launch.call_args.args[0] == ["/local/bin/ollama", "serve"]
    env = launch.call_args.kwargs["env"]
    assert env["OLLAMA_HOST"] == "127.0.0.1:11434"
    assert "FARM_SECRET" not in env
    ollama.stop_server()
    ollama.stop_server()
    launch.return_value.terminate.assert_called_once()


def test_keep_user_server(launch, monkeypatch):
    monkeypatch.setattr(ollama, "status", lambda: {"running": True})
    assert ai_local.local_start() == {"state": "ready"}
    ollama.stop_server()
    launch.assert_not_called()


def test_missing_or_unavailable(launch, monkeypatch):
    launch.side_effect = PermissionError()
    with pytest.raises(HTTPException) as exc:
        ai_local.local_start()
    assert exc.value.status_code == 503
    monkeypatch.setattr(ollama, "_executable", lambda: None)
    with pytest.raises(HTTPException) as exc:
        ai_local.local_start()
    assert exc.value.status_code == 409


def test_find_app_before_cli_link_is_created(tmp_path, monkeypatch):
    monkeypatch.setattr(ollama.sys, "platform", "darwin")
    monkeypatch.setenv("HOME", str(tmp_path))
    binary = tmp_path / "Applications/Ollama.app/Contents/Resources/ollama"
    binary.parent.mkdir(parents=True)
    binary.touch(mode=0o700)
    original = ollama.Path.is_file
    monkeypatch.setattr(ollama.Path, "is_file", lambda p: p == binary and original(p))
    assert ollama._executable() == str(binary)


def test_model_progress_accumulates_distinct_layers():
    tid = ollama.start_pull("demo", spawn=False)
    chunks = [b'{"digest":"a","total":600,"completed":120}',
              b'{"digest":"a","total":600,"completed":450}',
              b'{"digest":"b","total":400,"completed":50}',
              b'{"status":"success"}']
    ollama._run(tid, opener=lambda req, timeout: iter(chunks))
    progress = ollama.task(tid)
    assert progress["total_bytes"] == 1000 and progress["completed_bytes"] == 500
    assert progress["percent"] == 50


def test_lazy_start_only_for_saved_auto_connection(monkeypatch, tmp_path):
    from dataclasses import replace
    from farm import config
    from farm.vlm import settings, client
    monkeypatch.setattr(config, "VLM_FILE", tmp_path / "vlm.json")
    for field in ("URL", "KEY", "MODEL"):
        monkeypatch.delenv("FARM_VLM_" + field, raising=False)
    monkeypatch.delenv("FARM_LOCAL_ON_DEMAND", raising=False)
    ready = Mock()
    monkeypatch.setattr(ollama, "ensure_ready", ready)
    settings.save(dict(url=ollama.V1_URL, model="demo"))
    client._prepare_local(settings.get())
    ready.assert_not_called()
    settings.save(dict(local_on_demand=True))
    cfg = settings.get()
    client._prepare_local(cfg)
    ready.assert_called_once()
    client._prepare_local(replace(cfg, key="unused"))
    client._prepare_local(replace(cfg, url="https://other.invalid"))
    settings.save(dict(model="manual"))
    assert not settings.get().local_on_demand
    client._prepare_local(cfg)
    ready.assert_called_once()


def test_waits_until_ollama_is_ready_without_downloading(launch, monkeypatch):
    state = iter([False, False, True])
    monkeypatch.setattr(ollama, "status", lambda: {"running": next(state)})
    monkeypatch.setattr(ollama.time, "sleep", lambda delay: None)
    ollama.ensure_ready()
    launch.assert_called_once()
