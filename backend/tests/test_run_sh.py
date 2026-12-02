"""Launcher recovery with shell stubs: never inspect or signal real processes."""
import os
from pathlib import Path
import subprocess

import pytest


RUN_SH = Path(__file__).resolve().parents[2] / "run.sh"


def run_stop_old(*, ports="", lsof_status=0, foreign=False, stuck=False):
    source = RUN_SH.read_text()
    function = source[source.index("stop_old() {"):source.index("\nstop_old\n")]
    script = r'''
set -euo pipefail
ROOT=/fake/farm
PORT=8777
pgrep() { printf '12345\n'; }
proc_cwd() {
  if [ "$TEST_FOREIGN" = 1 ]; then printf '/another/farm/backend\n'
  else printf '/fake/farm/backend\n'; fi
}
lsof() { printf '%s' "$TEST_PORTS"; return "$TEST_LSOF_STATUS"; }
kill() {
  printf 'SIGNAL %s\n' "$*"
  if [ "$1" = -0 ] && [ "$TEST_STUCK" = 0 ]; then return 1; fi
  return 0
}
sleep() { :; }
say() { :; }
''' + function + '\nstop_old\nprintf "START_REACHED\\n"\n'
    return subprocess.run(
        ["bash", "-c", script], capture_output=True, text=True, timeout=5,
        env={**os.environ, "TEST_PORTS": ports, "TEST_LSOF_STATUS": str(lsof_status),
             "TEST_FOREIGN": str(int(foreign)), "TEST_STUCK": str(int(stuck))},
    )


@pytest.mark.parametrize("ports,lsof_status", [
    ("", 1),  # lsof's ordinary "no matching listener" result
    ("p12345\nn127.0.0.1:8777\n", 0),
    ("p12345\nn[::1]:8778\nn127.0.0.1:8777\n", 0),
])
def test_same_farm_with_our_port_or_no_listener_is_stopped(ports, lsof_status):
    result = run_stop_old(ports=ports, lsof_status=lsof_status)
    assert result.returncode == 0, result.stderr
    assert "SIGNAL 12345\n" in result.stdout
    assert "SIGNAL -9" not in result.stdout
    assert "START_REACHED" in result.stdout


@pytest.mark.parametrize("ports,foreign", [
    ("p12345\nn127.0.0.1:8778\n", False),
    ("p12345\nn127.0.0.1:8777\n", True),
    ("", True),
])
def test_other_port_or_other_project_is_never_signalled(ports, foreign):
    result = run_stop_old(ports=ports, foreign=foreign)
    assert result.returncode == 0, result.stderr
    assert "SIGNAL" not in result.stdout
    assert "START_REACHED" in result.stdout


def test_stuck_same_farm_retains_term_then_kill_escalation():
    result = run_stop_old(lsof_status=1, stuck=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith("SIGNAL 12345\n")
    assert result.stdout.count("SIGNAL -0 12345\n") == 25
    assert "SIGNAL -9 12345\nSTART_REACHED" in result.stdout


def test_unexpected_lsof_failure_does_not_authorize_killing_unknown_listener():
    result = run_stop_old(lsof_status=2)
    assert result.returncode != 0
    assert "SIGNAL" not in result.stdout
    assert "START_REACHED" not in result.stdout
