"""Server-only bridge to the official Android Kotlin key attestation verifier.

Session expiry and atomic one-use consumption belong to the calling session store.
Never pass client-selected trust anchors, time sources or executable names here.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
from pathlib import Path
import re
import subprocess

_ADAPTER = Path(__file__).resolve().parents[1] / 'attestation-verifier' / 'runtime' / 'bin' / 'farm-attestation-verifier'


def _result(status: str, reason: str) -> dict:
    return {'status': status, 'reason': reason, 'checks': []}


def _run_adapter(request: dict) -> dict:
    executable = os.environ.get('FARM_ATTESTATION_VERIFIER') or str(_ADAPTER)
    if not Path(executable).is_file():
        return _result('setup_required', 'VERIFIER_NOT_INSTALLED')
    env = os.environ.copy()
    studio_jdk = Path("/Applications/Android Studio.app/Contents/jbr/Contents/Home")
    if not env.get("JAVA_HOME") and (studio_jdk / "bin" / "java").is_file():
        env["JAVA_HOME"] = str(studio_jdk)
    completed = subprocess.run([executable], input=json.dumps(request), text=True, env=env,
                               capture_output=True, timeout=30, check=False)
    if completed.returncode != 0 or len(completed.stdout) > 32768:
        return _result('unavailable', 'VERIFIER_PROCESS_FAILED')
    return json.loads(completed.stdout)


def verify_keystore(envelope: dict, expected_challenge: str,
                    expected_package: str, expected_digest: str) -> dict:
    """Verify challenge/app/chain/boot state and proof using an authenticated leaf key."""
    if not expected_package or not isinstance(expected_digest, str) or not re.fullmatch(r'[a-fA-F0-9]{64}', expected_digest):
        return _result('setup_required', 'ATTESTATION_APP_NOT_CONFIGURED')
    try:
        if not isinstance(envelope, dict) or envelope.get('schema_version') != 2:
            return _result('rejected', 'ENVELOPE_INVALID')
        if len(json.dumps(envelope).encode('utf-8')) > 512 * 1024:
            return _result('rejected', 'ENVELOPE_TOO_LARGE')
        if envelope.get('challenge') != expected_challenge:
            return _result('rejected', 'CHALLENGE_MISMATCH')
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', expected_challenge) or len(base64.urlsafe_b64decode(expected_challenge + '=')) != 32:
            return _result('rejected', 'CHALLENGE_INVALID')
        session_id = envelope.get('session_id')
        if not isinstance(session_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', session_id):
            return _result('rejected', 'SESSION_INVALID')
        payload = envelope['payload']
        if not isinstance(payload, str):
            return _result('rejected', 'PAYLOAD_INVALID')
        parsed = json.loads(payload)
        if not isinstance(parsed, dict) or parsed.get('session_id') != session_id or parsed.get('challenge') != expected_challenge:
            return _result('rejected', 'PAYLOAD_BINDING_MISMATCH')
        chain = envelope['certificate_chain']
        if not isinstance(chain, list) or not 3 <= len(chain) <= 8:
            return _result('rejected', 'CHAIN_INVALID')
        for cert in chain:
            if not isinstance(cert, str) or not 1 <= len(base64.b64decode(cert, validate=True)) <= 32768:
                return _result('rejected', 'CHAIN_INVALID')
        signature = base64.b64decode(envelope['signature'], validate=True)
        if not 1 <= len(signature) <= 144:
            return _result('rejected', 'PROOF_SIGNATURE_INVALID')
    except (ValueError, KeyError, TypeError, binascii.Error, UnicodeError):
        return _result('rejected', 'ENVELOPE_INVALID')
    try:
        result = _run_adapter({'envelope': envelope, 'expected_challenge': expected_challenge,
                               'expected_package': expected_package, 'expected_digest': expected_digest.lower()})
        if not isinstance(result, dict) or result.get('status') not in ('verified', 'rejected', 'unavailable', 'setup_required'):
            return _result('unavailable', 'VERIFIER_RESPONSE_INVALID')
        reason = result.get('reason')
        if not isinstance(reason, str) or not re.fullmatch(r'[A-Z_]{1,80}', reason):
            return _result('unavailable', 'VERIFIER_RESPONSE_INVALID')
        # Never return stdout, exceptions, full certificates or raw payloads.
        rows = []
        for row in result.get('checks', []):
            if isinstance(row, dict) and row.get('status') in ('observed', 'attention', 'unknown', 'setup_required'):
                rows.append({k: row[k] for k in ('id', 'title', 'status', 'value', 'detail', 'method') if k in row})
        return {'status': result['status'], 'reason': reason, 'checks': rows}
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return _result('unavailable', 'VERIFIER_UNAVAILABLE')
