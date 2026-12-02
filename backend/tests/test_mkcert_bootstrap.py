"""Windows bootstrap without downloads, trust changes, or executable launches."""
import hashlib
from http.client import BadStatusLine
import io
import subprocess
from pathlib import Path
from urllib.error import URLError

import pytest

from tools import mkcert_bootstrap as boot
from tools import setup_https as setup


@pytest.fixture
def windows(monkeypatch, tmp_path):
    monkeypatch.setattr(boot, "is_windows", lambda: True)
    monkeypatch.setattr(boot.shutil, "which", lambda _: None)
    monkeypatch.setenv("PROCESSOR_ARCHITECTURE", "AMD64")
    monkeypatch.delenv("PROCESSOR_ARCHITEW6432", raising=False)
    payload = b"mock verified executable"
    monkeypatch.setitem(boot.HASHES, "windows-amd64.exe", hashlib.sha256(payload).hexdigest())
    return tmp_path, payload


class Download(io.BytesIO):
    def geturl(self):
        return "https://release-assets.githubusercontent.com/mkcert.exe"


def test_first_download_then_verified_cache_without_network(windows, monkeypatch):
    root, payload = windows
    requests = []
    monkeypatch.setattr(boot, "urlopen", lambda url, timeout: requests.append((url, timeout)) or Download(payload))
    exe = boot.ensure_mkcert(root)
    assert Path(exe).read_bytes() == payload
    assert requests == [(boot.URL.format(target="windows-amd64.exe"), boot.SOCKET_TIMEOUT)]
    monkeypatch.setattr(boot, "urlopen", lambda *a, **k: pytest.fail("cached download"))
    assert boot.ensure_mkcert(root) == exe
    assert not list(Path(exe).parent.glob("*.part"))


@pytest.mark.parametrize("cached", [False, True])
def test_bad_hash_never_executes_or_publishes(windows, monkeypatch, cached):
    root, _ = windows
    target = root / ".deps" / "mkcert" / "mkcert.exe"
    if cached:
        target.parent.mkdir(parents=True); target.write_bytes(b"corrupt")
        # A local cache appearing on PATH must not bypass verification.
        monkeypatch.setattr(boot.shutil, "which", lambda _: str(target))
    monkeypatch.setattr(boot, "urlopen", lambda *a, **k: Download(b"corrupt"))
    monkeypatch.setattr(boot.subprocess, "run", lambda *a, **k: pytest.fail("executed bad binary"))
    with pytest.raises(ValueError, match="SHA256"):
        boot.bootstrap_windows(root)
    assert target.exists() is cached
    assert not list(target.parent.glob("*.part"))


@pytest.mark.parametrize("failure", ["network", "interrupted", "oversized", "protocol"])
def test_download_failures_leave_no_ready_binary(windows, monkeypatch, failure):
    root, _ = windows
    class Broken(Download):
        def read1(self, size):
            raise OSError("connection interrupted")
    def download(*args, **kwargs):
        if failure == "network": raise URLError("offline")
        if failure == "protocol": raise BadStatusLine("broken response")
        return Broken(b"x") if failure == "interrupted" else Download(b"x" * 32)
    monkeypatch.setattr(boot, "urlopen", download)
    monkeypatch.setattr(boot, "MAX_BYTES", 16)
    with pytest.raises(ValueError): boot.ensure_mkcert(root)
    assert not (root / ".deps/mkcert/mkcert.exe").exists()
    assert not list((root / ".deps/mkcert").glob("*.part"))


def test_native_arm_arch_and_unsupported_arch(windows, monkeypatch):
    monkeypatch.setenv("PROCESSOR_ARCHITECTURE", "x86")
    monkeypatch.setenv("PROCESSOR_ARCHITEW6432", "ARM64")
    assert boot.architecture() == "arm64"
    monkeypatch.delenv("PROCESSOR_ARCHITEW6432")
    with pytest.raises(ValueError, match="архитектур"):
        boot.architecture()


@pytest.mark.parametrize("answer", ["y", "YES", " да "])
def test_explicit_trust_consent_scopes_environment(windows, monkeypatch, answer):
    root, _ = windows
    monkeypatch.setattr(boot.shutil, "which", lambda _: "C:/user/bin/mkcert.exe")
    monkeypatch.setattr(boot, "urlopen", lambda *a, **k: pytest.fail("user-installed download"))
    monkeypatch.setattr("builtins.input", lambda _: answer)
    monkeypatch.setenv("TRUST_STORES", "java,nss")
    calls = []
    monkeypatch.setattr(boot.subprocess, "run", lambda args, **kw: calls.append((args, kw)))
    assert boot.bootstrap_windows(root) == "C:/user/bin/mkcert.exe"
    assert calls[0][0] == ["C:/user/bin/mkcert.exe", "-install"]
    assert calls[0][1]["env"]["TRUST_STORES"] == "system"
    assert calls[0][1]["check"] and calls[0][1]["timeout"] == boot.TRUST_TIMEOUT
    assert boot.os.environ["TRUST_STORES"] == "java,nss"


@pytest.mark.parametrize("answer", ["", "n", "нет", None])
def test_decline_and_closed_stdin_never_install(windows, monkeypatch, answer):
    root, _ = windows
    monkeypatch.setattr(boot.shutil, "which", lambda _: "mkcert.exe")
    def reply(_):
        if answer is None: raise EOFError
        return answer
    monkeypatch.setattr("builtins.input", reply)
    monkeypatch.setattr(boot.subprocess, "run", lambda *a, **k: pytest.fail("trust changed"))
    with pytest.raises(ValueError, match="отменена"):
        boot.bootstrap_windows(root)


@pytest.mark.parametrize("failure", [subprocess.CalledProcessError(1, "mkcert"), subprocess.TimeoutExpired("mkcert", 120)])
def test_trust_failure_is_actionable(windows, monkeypatch, failure):
    root, _ = windows
    monkeypatch.setattr(boot.shutil, "which", lambda _: "mkcert.exe")
    monkeypatch.setattr("builtins.input", lambda _: "да")
    def failed(*a, **k): raise failure
    monkeypatch.setattr(boot.subprocess, "run", failed)
    with pytest.raises(ValueError, match="доверие"):
        boot.bootstrap_windows(root)


@pytest.fixture
def setup_env(windows, monkeypatch):
    root, _ = windows
    cert, key = root / "tls/cert.pem", root / "tls/key.pem"
    monkeypatch.setattr(setup.tls, "enabled", lambda: True)
    monkeypatch.setattr(setup.tls, "certificate_paths", lambda: (cert, key))
    monkeypatch.setattr(setup.tls, "uvicorn_options", lambda: {})
    monkeypatch.setattr(setup.sys, "argv", ["setup_https.py", "--bootstrap-windows"])
    for name in ("FARM_TLS_CERT", "FARM_TLS_KEY"):
        monkeypatch.delenv(name, raising=False)
    return cert, key


@pytest.mark.parametrize("state", ["custom", "existing", "incomplete"])
def test_certificate_early_paths_do_not_bootstrap(setup_env, monkeypatch, state):
    cert, key = setup_env
    monkeypatch.setattr(boot, "bootstrap_windows", lambda *a: pytest.fail("unnecessary bootstrap"))
    if state == "custom": monkeypatch.setenv("FARM_TLS_CERT", "custom.pem")
    else:
        cert.parent.mkdir(); cert.write_text("cert")
        if state == "existing": key.write_text("key")
    if state == "incomplete":
        with pytest.raises(ValueError, match="Неполная"): setup.main()
    else: setup.main()


def test_bootstrap_flag_cannot_change_mac_trust(setup_env, monkeypatch):
    monkeypatch.setattr(boot, "is_windows", lambda: False)
    monkeypatch.setattr(boot, "bootstrap_windows", lambda *a: pytest.fail("Mac trust"))
    with pytest.raises(ValueError, match="Windows"): setup.main()


def test_success_installs_before_generating_and_validates_pair(setup_env, monkeypatch):
    cert, key = setup_env
    events = []
    monkeypatch.setattr(boot, "bootstrap_windows", lambda root: events.append("trust") or "verified.exe")
    def generate(args, **kw):
        assert events == ["trust"] and args[0] == "verified.exe"
        events.append("generate")
        Path(args[2]).write_text("certificate"); Path(args[4]).write_text("key")
    monkeypatch.setattr(setup.subprocess, "run", generate)
    monkeypatch.setattr(setup.tls, "uvicorn_options", lambda: events.append("validate"))
    setup.main()
    assert events == ["trust", "generate", "validate"]
    assert cert.read_text() == "certificate" and key.read_text() == "key"


def test_corrupt_managed_cache_is_repaired_once_before_execution(windows, monkeypatch):
    root, payload = windows
    target = root / ".deps/mkcert/mkcert.exe"
    target.parent.mkdir(parents=True); target.write_bytes(b"corrupt")
    requests = []
    monkeypatch.setattr(boot.shutil, "which", lambda _: str(target))
    monkeypatch.setattr(boot, "urlopen", lambda *a, **k: requests.append(a) or Download(payload))
    monkeypatch.setattr("builtins.input", lambda _: "y")
    def install(*a, **k): assert target.read_bytes() == payload
    monkeypatch.setattr(boot.subprocess, "run", install)
    assert boot.bootstrap_windows(root) == str(target)
    assert len(requests) == 1


@pytest.mark.parametrize("system,arch,target", [
    ("darwin", "x86_64", "darwin-amd64"), ("darwin", "arm64", "darwin-arm64"),
    ("linux", "x86_64", "linux-amd64"), ("linux", "aarch64", "linux-arm64"),
])
def test_unix_download_target_verified_and_executable(tmp_path, monkeypatch, system, arch, target):
    monkeypatch.setattr(boot, "is_windows", lambda: False)
    monkeypatch.setattr(boot.sys, "platform", system)
    monkeypatch.setattr(boot.platform, "machine", lambda: arch)
    monkeypatch.setattr(boot.shutil, "which", lambda _: None)
    data = b"mock Unix executable"
    monkeypatch.setitem(boot.HASHES, target, hashlib.sha256(data).hexdigest())
    requests = []
    monkeypatch.setattr(boot, "urlopen", lambda url, **kw: requests.append(url) or Download(data))
    path = Path(boot.ensure_mkcert(tmp_path))
    assert requests == [boot.URL.format(target=target)]
    assert path.read_bytes() == data and path.stat().st_mode & 0o111


@pytest.mark.parametrize("system,stores", [("darwin", "system"), ("linux", "system,nss")])
def test_unix_trust_scope(tmp_path, monkeypatch, system, stores):
    monkeypatch.setattr(boot, "is_windows", lambda: False)
    monkeypatch.setattr(boot.sys, "platform", system)
    monkeypatch.setattr(boot.shutil, "which", lambda name: '/usr/bin/' + name)
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    calls = []
    monkeypatch.setattr(boot.subprocess, "run", lambda *a, **k: calls.append(k))
    boot.bootstrap(tmp_path)
    assert calls[0]["env"]["TRUST_STORES"] == stores


def test_linux_missing_certutil_fails_without_trust_change(tmp_path, monkeypatch):
    monkeypatch.setattr(boot, "is_windows", lambda: False)
    monkeypatch.setattr(boot.sys, "platform", "linux")
    monkeypatch.setattr(boot.shutil, "which", lambda name: '/usr/bin/mkcert' if name == 'mkcert' else None)
    monkeypatch.setattr(boot.subprocess, "run", lambda *a, **k: pytest.fail("trust changed"))
    with pytest.raises(ValueError, match="certutil"):
        boot.bootstrap(tmp_path)


def test_general_bootstrap_flag_wires_helper_and_failure_prevents_generation(setup_env, monkeypatch):
    monkeypatch.setattr(setup.sys, "argv", ["setup_https.py", "--bootstrap"])
    def declined(root): raise ValueError("отменена")
    monkeypatch.setattr(boot, "bootstrap", declined)
    monkeypatch.setattr(setup.subprocess, "run", lambda *a, **k: pytest.fail("generated after decline"))
    with pytest.raises(ValueError, match="отменена"): setup.main()
    assert not any(path.exists() for path in setup_env)


def test_download_deadline_cleans_partial_file(windows, monkeypatch):
    root, payload = windows
    times = iter([0, boot.DOWNLOAD_BUDGET + 1])
    monkeypatch.setattr(boot.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(boot, "urlopen", lambda *a, **k: Download(payload))
    with pytest.raises(ValueError, match="время"): boot.ensure_mkcert(root)
    assert not list((root / '.deps/mkcert').iterdir())


def test_failed_generation_does_not_replace_existing_pair(setup_env, monkeypatch):
    cert, key = setup_env
    cert.parent.mkdir(); cert.write_text("old certificate"); key.write_text("old key")
    monkeypatch.setattr(setup.sys, "argv", ["setup_https.py", "--bootstrap", "--renew"])
    monkeypatch.setattr(boot, "bootstrap", lambda _: "verified.exe")
    def generate(args, **kw):
        Path(args[2]).write_text("partial new certificate")
        raise subprocess.CalledProcessError(1, args)
    monkeypatch.setattr(setup.subprocess, "run", generate)
    with pytest.raises(subprocess.CalledProcessError): setup.main()
    assert cert.read_text() == "old certificate" and key.read_text() == "old key"
    assert sorted(p.name for p in cert.parent.iterdir()) == ["cert.pem", "key.pem"]


def test_explicit_local_http_does_not_download_or_install(setup_env, monkeypatch):
    monkeypatch.setattr(setup.tls, "enabled", lambda: False)
    monkeypatch.setattr(boot, "bootstrap_windows", lambda *a: pytest.fail("HTTP bootstrap"))
    setup.main()
    assert not any(path.exists() for path in setup_env)
