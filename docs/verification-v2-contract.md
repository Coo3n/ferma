# Session verification contract

Defensive diagnostics only. No human/bot certainty. User requests implementation without more design gates. No Cloud app/project or external HTTPS domain yet; implement paths and setup status honestly.

Freshness: backend issues random id + 32-byte base64url challenge + SHA256 request_hash; per-device SQLite sessions, 5 minute TTL, atomic one-use claim at validation. No session secret on CLI except public challenge and short-lived probe token. Root coordinates session store/API/UI.

APK report envelope v2:
```
{"schema_version":2,"session_id":"...","challenge":"base64url", "payload":"EXACT JSON STRING", "signature":"base64 DER ECDSA", "certificate_chain":["base64 DER leaf", "..."]}
```
Payload: same v1 evidence (touches<=240, sensor_samples<=600, environment, network, location) plus `integrity_token` if configured, `network.probe_receipt` (signed token from probe). Add `session_id`, `challenge`, `request_hash` to payload too. Bound max envelope512KiB. Signature: SHA256withECDSA over UTF8 `session_id + "\n" + challenge + "\n" + SHA256(payload UTF8).hexdigest()` (lowercase hex). Key generation uses decoded server challenge. Save signed payload, never secret key. Root parser removes tokens, certs, raw location and event arrays from persistent result.

Start app: fixed ADB `am start -W -n dev.farmlab.probe/.MainActivity -a dev.farmlab.probe.SESSION --es session_id ID --es challenge CHALLENGE --es request_hash HASH`; optional `--es cloud_project NUMBER`, `--es network_url HTTPS_URL`, `--es network_token TOKEN`. These are generated or server config and shell-quoted by root. Current screen switches explicitly by user Start. Normal install/read controls retained.

Analysis result row convention: `{id,title,status,value,detail,method}`; status `observed|attention|unknown|setup_required`; no boolean pass for unknown.

Keystore adapter signature: `verify_keystore(envelope:dict, expected_challenge:str, expected_package:str, expected_digest:str) -> dict` returns `{status:'verified'|'rejected'|'unavailable'|'setup_required', reason:CODE, checks:[rows]}`. Must verify full cert chain via official Android Kotlin library, trust/revocation/time/challenge/package signing digest and envelope proof signature. Cannot call verified for software/unverified boot/unlocked device. Unknown trust service fails unavailable.

Google adapter: `verify_play_integrity(token:str|None, request_hash:str, issued_at_ms:int, now_ms:int) -> dict` same result status convention, optional verdict rows (missing ->unknown), config server env `FARM_INTEGRITY_PACKAGE`, `FARM_INTEGRITY_CERT_SHA256` hex (same digest may default packaged APK), `FARM_INTEGRITY_CLOUD_PROJECT`, GOOGLE_APPLICATION_CREDENTIALS. Only server response via authenticated Google decode, no decoded JSON upload accepted. Check requestPackageName/hash/time and app signing digest, app license/recognition/device integrity separately. Strong/optional not silently required by generic policy. Never return token/credentials/raw payload.

Root owns Python verification session, behavior/sensor analysis, network probe, API, frontend. Attestation agent owns farm/attestation_verifier.py + farm/play_integrity_verifier.py + backend/attestation-verifier/** + tests/test_attestation_verifier.py/test_play_integrity_verifier.py + optional requirements-verification.txt. Android agent owns backend/assets/device-lab/** and new APK only. Do not edit diagnostic_lab.py hash (root integrates). Build existing same key located original cwd work/apk-build/debug.keystore; don't copy private key into repo. Root handles user notifications.
