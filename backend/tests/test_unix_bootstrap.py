"""Run launcher code with a closed stub PATH: no host package installs or devices."""
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]


def executable(path, body):
    path.write_text(body)
    path.chmod(0o755)


@pytest.fixture
def sandbox(tmp_path):
    bins = tmp_path / "bin"
    bins.mkdir()
    for name in ("dirname", "cmp", "cp", "mkdir", "rm", "mktemp"):
        (bins / name).symlink_to(shutil.which(name))
    executable(bins / "uname", "#!/bin/bash\necho Linux\n")
    executable(bins / "id", "#!/bin/bash\necho 1000\n")
    executable(bins / "sudo", '#!/bin/bash\nprintf "sudo %s\\n" "$*" >> "$TRACE"\nexec "$@"\n')
    env = {"PATH": str(bins), "HOME": str(tmp_path), "TRACE": str(tmp_path / "trace"),
           "FIXTURE": str(tmp_path), "LANG": "en_US.UTF-8"}
    return tmp_path, bins, env


def helpers():
    return (ROOT / "run.sh").read_text().split("# ---------------------------------------------------------------- Python 3.10+")[0].replace('cd "$(dirname "$0")"', ":")


@pytest.mark.parametrize("manager,feature,expected", [
    ("apt-get", "python", ["update", "install -y python3 python3-venv"]),
    ("dnf", "python", ["install -y python3"]),
    ("pacman", "python", ["-S --needed --noconfirm python"]),
    ("apt-get", "scrcpy", ["update", "install -y scrcpy"]),
    ("dnf", "scrcpy", ["install -y scrcpy"]),
    ("pacman", "scrcpy", ["-S --needed --noconfirm scrcpy"]),
    ("apt-get", "nss", ["update", "install -y libnss3-tools"]),
    ("dnf", "nss", ["install -y nss-tools"]),
    ("pacman", "nss", ["-S --needed --noconfirm nss"]),
    ("apt-get", "adb", ["update", "install -y adb"]),
    ("dnf", "adb", ["install -y android-tools"]),
    ("pacman", "adb", ["-S --needed --noconfirm android-tools"]),
])
def test_linux_supported_manager_uses_sudo_and_exact_packages(sandbox, manager, feature, expected):
    root, bins, env = sandbox
    executable(bins / manager, '#!/bin/bash\necho "$*" >> "$FIXTURE/packages"\n')
    result = subprocess.run(["/bin/bash", "-c", helpers() + f"\nlinux_install {feature}\n"], env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert (root / "packages").read_text().splitlines() == expected
    assert "sudo " + manager in (root / "trace").read_text()


def test_unsupported_linux_fails_without_installing(sandbox):
    root, _, env = sandbox
    result = subprocess.run(["/bin/bash", "-c", helpers() + "\nlinux_install python\n"], env=env, text=True, capture_output=True)
    assert result.returncode != 0
    assert "apt-get, dnf или pacman" in result.stderr
    assert not (root / "trace").exists()


@pytest.mark.parametrize("answer,allowed", [("n\n", False), ("", False), ("y\n", True)])
def test_homebrew_requires_consent_and_executes_downloaded_file(sandbox, answer, allowed):
    root, _, env = sandbox
    # Override discovery/download only; execute the actual consent/install helper.
    fixture = r'''
find_brew() { [ -f "$FIXTURE/installed" ]; }
download() {
  echo "$1" > "$FIXTURE/url"
  printf '#!/bin/bash\necho installed > "$FIXTURE/installed"\n' > "$2"
}
ensure_brew
'''
    result = subprocess.run(["/bin/bash", "-c", helpers() + fixture], env=env, input=answer, text=True, capture_output=True)
    assert (result.returncode == 0) is allowed, result.stderr
    assert (root / "installed").exists() is allowed
    if allowed:
        assert (root / "url").read_text().strip() == "https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"
    else:
        assert not (root / "url").exists()


@pytest.mark.parametrize("missing_python,missing_venv,missing_tools,arm", [
    (False, False, False, False), (True, False, False, False),
    (False, True, False, False), (False, False, True, False), (False, False, False, True),
])
def test_full_launcher_bootstraps_then_tls_failure_preserves_old_server(sandbox, missing_python, missing_venv, missing_tools, arm):
    root, bins, env = sandbox
    if arm:
        executable(bins / "uname", '#!/bin/bash\nif [ "$1" = -m ]; then echo aarch64; else echo Linux; fi\n')
    shutil.copyfile(ROOT / "run.sh", root / "run.sh")
    (root / "backend").mkdir()
    (root / "backend/requirements.txt").write_text("")
    (root / ".venv/bin").mkdir(parents=True)
    (root / ".venv/.requirements.installed").write_text("")
    if not missing_python:
        (root / "python-ready").touch()
    stub = f'''#!{sys.executable}
import os,sys,pathlib,shutil
root=pathlib.Path(os.environ['FIXTURE'])
with open(root/'calls','a') as f: f.write(' '.join(sys.argv[1:])+'\\n')
if sys.argv[1:2]==['-c']:
    marker='venv-ready' if 'import venv' in sys.argv[2] else 'python-ready'
    sys.exit(0 if (root/marker).exists() else 1)
if sys.argv[1:3]==['-m','venv']:
    (root/'.venv/bin').mkdir(parents=True,exist_ok=True)
    shutil.copyfile(__file__,root/'.venv/bin/python')
    (root/'.venv/bin/python').chmod(0o755)
if sys.argv[1:2]==['backend/tools/setup_https.py']: sys.exit(43)
sys.exit(0)
'''
    executable(bins / "python3", stub)
    if not missing_venv:
        executable(root / ".venv/bin/python", stub)
    executable(bins / "apt-get", '#!/bin/bash\necho "$*" >> "$FIXTURE/packages"\n: > "$FIXTURE/python-ready"\n: > "$FIXTURE/venv-ready"\n')
    if arm:
        with (bins / "apt-get").open("a") as script:
            script.write('if [ "$1" = install ]; then cp "$FIXTURE/bin/scrcpy" "$FIXTURE/bin/adb"; fi\n')
    for name in ("adb", "scrcpy", "certutil", "pgrep", "open"):
        if missing_tools and name in ("scrcpy", "certutil") or arm and name == "adb":
            continue
        executable(bins / name, f'#!/bin/bash\necho {name} >> "$TRACE"\n')
    result = subprocess.run(["/bin/bash", str(root / "run.sh")], cwd=root, env=env, text=True, capture_output=True)
    assert result.returncode == 43, result.stderr
    calls = (root / "calls").read_text()
    assert "backend/tools/setup_https.py --bootstrap\n" in calls
    assert "farm.tls" not in calls and "farm.server" not in calls
    trace = (root / "trace").read_text() if (root / "trace").exists() else ""
    assert "pgrep" not in trace and "open" not in trace
    assert (root / "packages").exists() is (missing_python or missing_venv or missing_tools or arm)
    if missing_venv:
        assert "-m venv .venv" in calls
        assert "install -y python3 python3-venv" in (root / "packages").read_text()
    if missing_tools:
        assert (root / "packages").read_text().splitlines() == [
            "update", "install -y scrcpy", "install -y libnss3-tools"]
    if arm:
        assert (root / "packages").read_text().splitlines() == ["update", "install -y adb"]
        assert not (root / ".deps/pt.zip").exists()


@pytest.mark.parametrize("state,needs_bootstrap", [
    ("fresh", True), ("custom", False), ("existing", False), ("partial", False), ("http", False),
])
def test_nss_probe_only_installs_for_fresh_default_tls(tmp_path, state, needs_bootstrap):
    source = (ROOT / "run.sh").read_text()
    probe = re.search(r'PYTHONPATH="\$PWD/backend" "\$VENV/bin/python" -c \'(.*?)\'; then', source, re.S).group(1)
    data = tmp_path / "data"
    env = {"PYTHONPATH": str(ROOT / "backend"), "FARM_DATA_DIR": str(data)}
    if state == "custom":
        env["FARM_TLS_CERT"] = str(tmp_path / "custom.pem")
        env["FARM_TLS_KEY"] = str(tmp_path / "custom.key")
    elif state == "http":
        env["FARM_HTTPS"] = "0"
    elif state in ("existing", "partial"):
        tlsdir = data / "tls"
        tlsdir.mkdir(parents=True)
        (tlsdir / "cert.pem").write_text("existing, validated by setup not probe")
        if state == "existing":
            (tlsdir / "key.pem").write_text("existing")
    result = subprocess.run([sys.executable, "-c", probe], env=env, text=True, capture_output=True)
    assert (result.returncode == 0) is needs_bootstrap, result.stderr


def test_downloader_sets_finite_timeouts_and_https_only(sandbox):
    root, bins, env = sandbox
    executable(bins / "curl", '#!/bin/bash\nprintf "%s\\n" "$@" > "$FIXTURE/curl-args"\n')
    result = subprocess.run(["/bin/bash", "-c", helpers() + '\ndownload https://example.invalid/file "$FIXTURE/file"\n'], env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    args = (root / "curl-args").read_text().splitlines()
    for flag in ("--connect-timeout", "--max-time", "--retry-max-time"):
        assert 0 < int(args[args.index(flag) + 1]) <= 180
    assert args[args.index("--proto") + 1] == "=https"
    assert args[args.index("--proto-redir") + 1] == "=https"

@pytest.mark.parametrize("system,estimate", [("Darwin", "16,6"), ("Linux", "9,6")])
def test_preview_is_offline_and_does_not_install(sandbox, system, estimate):
    root, bins, env = sandbox
    executable(bins / "uname", f'#!/bin/bash\nif [ "$1" = -m ]; then echo x86_64; else echo {system}; fi\n')
    executable(bins / "python3", "#!/bin/bash\nexit 0\n")
    for name in ("curl", "apt-get", "brew", "sudo"):
        executable(bins / name, '#!/bin/bash\necho called >> "$TRACE"; exit 1\n')
    shutil.copyfile(ROOT / "run.sh", root / "run.sh")
    (root / "backend").mkdir()
    (root / "backend/requirements.txt").write_text("# Hidden\nPillow>=10\n")
    result = subprocess.run(["/bin/bash", str(root / "run.sh"), "--plan", "--minimal"],
                            env=env, text=True, capture_output=True, timeout=5)
    assert result.returncode == 0, result.stderr
    assert estimate in result.stdout and "4,6–5,3 МБ" in result.stdout
    assert "Pillow>=10" in result.stdout and "Hidden" not in result.stdout
    assert "0 МБ" in result.stdout and "пропустим" in result.stdout
    assert not any((root / p).exists() for p in (".venv", ".deps", "trace"))


@pytest.mark.parametrize("answer", ["3\n0\n", "0\n", ""])
def test_interactive_menu_can_abort_before_install(sandbox, answer):
    root, bins, env = sandbox
    executable(bins / "python3", "#!/bin/bash\nexit 0\n")
    shutil.copyfile(ROOT / "run.sh", root / "run.sh")
    (root / "backend").mkdir()
    (root / "backend/requirements.txt").write_text("Pillow>=10\n")
    result = subprocess.run(["/bin/bash", str(root / "run.sh"), "--interactive"],
                            env=env, text=True, capture_output=True, input=answer, timeout=5)
    assert result.returncode == 0, result.stderr
    assert ("Pillow>=10" in result.stdout) == answer.startswith("3")
    assert "[1/5]" not in result.stdout and not (root / ".venv").exists()
