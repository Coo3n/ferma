"""Bounded offline plumbing benchmark; no real model, device or user benefit.

Run as a fresh Python process. All FARM_* settings and scratch paths are isolated
before importing farm; audit guards forbid network, subprocess and external
writes. JSON goes to stdout; redirect it to the desired result file in the shell.
"""
import hashlib
import json
import os
import statistics
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


@contextmanager
def isolated_environment():
    if any(name == 'farm' or name.startswith('farm.') for name in sys.modules):
        raise RuntimeError('Run the benchmark in a fresh process, before importing farm')
    # Do not let an inherited temp directory or FARM_* setting target real data.
    with tempfile.TemporaryDirectory(prefix='farm-benefit-', dir='/tmp') as directory:
        root = Path(directory).resolve()
        scratch = root / 'tmp'
        scratch.mkdir()
        environment = {k: v for k, v in os.environ.items() if not k.startswith('FARM_')}
        environment.update({
            'FARM_DATA_DIR': str(root / 'data'),
            'FARM_SCENARIOS_DIR': str(root / 'scenarios'),
            'FARM_GALLERY_DIR': str(root / 'gallery'),
            'FARM_ARTIFACTS_DIR': str(root / 'artifacts'),
            'FARM_GUARDS_DIR': str(root / 'guards'),
            'FARM_FRONTEND_DIR': str(root / 'frontend'),
            'FARM_VLM': '0', 'FARM_VLM_URL': '', 'FARM_VLM_KEY': '',
            'FARM_NETWORK_DEVICES': '', 'TMPDIR': str(scratch),
        })
        active, violations = [True], []

        def check_path(value):
            # An already-open descriptor is not a new destination. Writes in
            # this benchmark open their paths while the guard is active.
            if isinstance(value, int) or value is None:
                return
            path = Path(os.fsdecode(value)).resolve()
            if not path.is_relative_to(root):
                raise RuntimeError('Benchmark blocked a write outside its temporary directory')

        def audit(event, args):
            if not active[0]:
                return
            try:
                if event.startswith('socket.') or event in {
                    'subprocess.Popen', 'os.system', 'os.posix_spawn', 'os.exec', 'os.fork', 'os.forkpty',
                }:
                    raise RuntimeError('Benchmark blocked network or process execution')
                if event == 'open':
                    path, mode, flags = args
                    if (mode and any(c in mode for c in 'wax+')) or flags & (
                        os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
                    ):
                        check_path(path)
                elif event in {'os.mkdir', 'os.remove', 'os.rmdir', 'os.chmod', 'os.chown',
                               'os.truncate', 'os.utime', 'sqlite3.connect'}:
                    check_path(args[0])
                elif event in {'os.rename', 'os.link', 'os.symlink'}:
                    check_path(args[0]); check_path(args[1])
            except RuntimeError:
                violations.append(event)
                raise

        sys.addaudithook(audit)
        try:
            with patch.dict(os.environ, environment, clear=True), patch.object(tempfile, 'tempdir', str(scratch)):
                yield root, violations
        finally:
            # Only stdlib TemporaryDirectory cleanup follows; no farm work.
            active[0] = False


def measure(root):
    from farm import config
    expected_backend = Path(__file__).resolve().parents[1] / 'backend' / 'farm'
    if Path(config.__file__).resolve().parent != expected_backend:
        raise RuntimeError('PYTHONPATH must select this repository backend')
    from farm import ai_blocks, execution, scenarios
    from farm.recorder import codegen, save, steps
    from farm.vlm import client

    for name in ('DATA_DIR', 'SCENARIOS_DIR', 'GALLERY_DIR', 'ARTIFACTS_DIR', 'GUARDS_DIR',
                 'FRONTEND_DIR', 'NETWORK_FILE', 'VLM_FILE', 'VLM_USAGE_FILE',
                 'VLM_LEARNED_FILE', 'NOTIFY_WATCH_FILE', 'PHRASES_FILE'):
        if not Path(getattr(config, name)).resolve().is_relative_to(root):
            raise RuntimeError('Unisolated farm path: ' + name)
    results = []
    scenarios._cache.clear()
    jobs, selected = [], []
    recipe = steps.normalize_steps([{"kind": "key", "args": {"name": "BACK"}}] * 10)
    for number in range(12):
        key = f"fixture_{number}"
        save.save(key, {"name": f"Fixture {number}", "watch_popups": False}, {}, recipe)
        revision = execution.bundle_info(scenarios.get(key))["revision"]
        selected.append({"key": key, "bundle_revision": revision})
        jobs.append({"id": f"synthetic_{number}", "scenario_key": key, "status": "passed",
                     "finished_at": 1, "execution_bundle_revision": revision,
                     "operator_actions": [], "review_flags": [], "degraded": False,
                     "start_step": 0, "stop_step": None, "step_total": 10,
                     "timeline": [{"i": i, "status": "ok"} for i in range(10)]})
    for count in (1, 6, 12):
        calls, elapsed = [], []
        response = {"blocks": [{"key": item["key"], "params": {}} for item in selected[:count]]}

        def model(messages, **kwargs):
            calls.append(messages)
            return json.dumps(response)

        with patch.object(client, "chat", model):
            ai_blocks.draft("Compose fixture blocks", [], selected[:count], jobs)  # warmup
            calls.clear()
            for _ in range(5):
                start = time.perf_counter()
                draft = ai_blocks.draft("Compose fixture blocks", [], selected[:count], jobs)
                elapsed.append((time.perf_counter() - start) * 1000)
            assert len(calls) == 5 and len(draft["steps"]) == count * 10
            assert draft["composition"]["verification"] == "unverified"
            source = codegen.render({"name": "Fixture composition", "watch_popups": False}, {}, draft["steps"])
            namespace = {}
            exec(source, namespace)
            invocations = []
            before = len(calls)
            for _ in range(20):
                namespace["run"](SimpleNamespace(key=invocations.append))
            assert len(invocations) == count * 10 * 20 and len(calls) == before
            results.append({"selected_blocks": count, "expanded_steps": len(draft["steps"]),
                            "fixture_library_blocks": 12, "samples": 5,
                            "local_draft_samples_ms": [round(n, 3) for n in elapsed],
                            "planner_calls_per_draft": len(calls) / 5,
                            "prompt_utf8_bytes": len(calls[0][0]["content"].encode()),
                            "local_draft_median_ms": round(statistics.median(elapsed), 3),
                            "local_draft_min_ms": round(min(elapsed), 3),
                            "local_draft_max_ms": round(max(elapsed), 3),
                            "stub_replays": 20, "stub_key_invocations": len(invocations),
                            "additional_planner_calls_during_stub_replay": len(calls) - before})
    scenarios._cache.clear()
    return results


def main():
    sys.dont_write_bytecode = True
    with isolated_environment() as (root, violations):
        results = measure(root)
        if violations:
            raise RuntimeError('Benchmark attempted a prohibited operation: ' + ', '.join(violations))
        backend = Path(__file__).resolve().parents[1] / 'backend' / 'farm'
        modules = ('ai_blocks.py', 'recorder/codegen.py', 'block_catalog.py', 'execution.py',
                   'recorder/save.py', 'recorder/steps.py', 'config.py', 'block_verification.py')
        output = {
            'schema': 1,
            'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'scope': 'offline composition plumbing only; synthetic evidence/model/device sink',
            'not_measured': ['model quality', 'HTTP attempts', 'tokens', 'operator time',
                             'device latency', 'external outcome'],
            'isolation': {'farm_environment_before_import': True, 'temporary_fixture_storage': True,
                          'network_and_process_execution': 'blocked', 'writes_outside_temp': 'blocked',
                          'prohibited_attempts': len(violations)},
            'host': {'python': sys.version.split()[0], 'platform': sys.platform, 'machine': os.uname().machine},
            'script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'source_sha256': {name: hashlib.sha256((backend / name).read_bytes()).hexdigest() for name in modules},
            'results': results,
        }
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
