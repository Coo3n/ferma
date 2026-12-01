# Server-side Android Key Attestation adapter

The adapter uses the unmodified official Android library in `upstream/`, pinned to
`d23d7f575fcb4831fa096116c8fcc2bd9e342e35` from https://github.com/android/keyattestation.
The Apache 2.0 license is retained there. It does not implement ASN.1 itself.

## Build and run

Java 21+ and Gradle 9.7 are required for building (Java 21 toolchain is downloaded
by Gradle when unavailable). From this directory:

```sh
gradle test publishRuntime
```

Python defaults to `runtime/bin/farm-attestation-verifier`.
The packaged `runtime/` contains the launcher and JAR dependencies only.
Set `JAVA_HOME` to a JDK 21+ location when Java is not on PATH. The Python bridge
also detects the standard macOS Android Studio bundled JDK when JAVA_HOME is unset. An absolute alternate
launcher may be configured with server-only `FARM_ATTESTATION_VERIFIER`.
Input is one JSON request on stdin, output one safe result on stdout; tokens,
certificates, exceptions, payloads and private keys are never printed.

The Python bridge supplies `envelope`, `expected_challenge`, `expected_package`,
`expected_digest`. The latter values MUST come from server configuration/session
storage, not upload fields. Root ownership/session expiration and atomic one-use
consumption remain the Python caller's responsibility. The Kotlin adapter verifies:

- Google-trusted certificate path using the official Android-specific validator;
- current revocations, challenge bytes and strict package/signing SHA256 digest;
- hardware security level, locked device and VERIFIED boot;
- SHA256withECDSA proof of the exact payload digest using `Success.publicKey`.

Roots and revocations are fetched on every invocation over fixed Google HTTPS
endpoints. Root rotation (including 2026 roots) does not need a binary rebuild.
Cache-Control max-age, Date/Age and Expires are honored with a maximum 24-hour
trust-response lifetime. Redirects, stale responses, oversized bodies and network failures fail
closed as `unavailable`; an uploaded root is never trusted by itself. Timeout is
bounded by the Python subprocess deadline. There is deliberately no offline CRL
fallback. Certificate lifetime policy is the official library's policy (including
its distinction between factory-provisioned and remotely-provisioned chains), not
a generic `checkValidity` substitute that would reject legitimate legacy chains.

## Google Play Integrity

Install `../requirements-verification.txt` into the backend environment. Set:

- `FARM_INTEGRITY_PACKAGE` (e.g. `dev.farmlab.probe`)
- `FARM_INTEGRITY_CERT_SHA256` (64 hex SHA256 characters of the APK signing certificate)
- `FARM_INTEGRITY_CLOUD_PROJECT` (numeric Cloud project linked to the Android app)
- ADC: workload credentials, or `GOOGLE_APPLICATION_CREDENTIALS` pointing to an
  approved credential file outside the repository. Never place secrets in the APK.

Enable Play Integrity and authorize the service account/project in Google Play
Console as required for the chosen app distribution. Server decode requests use
only `https://www.googleapis.com/auth/playintegrity`, the fixed Google endpoint
and server-configured package. The app supplies only the opaque encrypted token.
No client-decoded JSON or debug trust bypass is accepted. No decode retry occurs
because Google standard-token replay protection clears verdicts on reuse.

`verified` means the request was bound, the app was Play-recognized with the
expected signing digest and MEETS_DEVICE_INTEGRITY was present. Licensing,
strong integrity and optional signals are reported independently. Missing optional
verdicts stay unknown; missing/cleared mandatory verdicts never become verified.
Neither path proves that a user is human or that a device is not automated.

## Validation limits

JVM tests generate synthetic chains with the official test factory and server-only
injected trust/time. Production main has no facility to load test roots from input
or configuration. The tests exercise actual chain and ECDSA verification.
Python tests use fixtures for Google server replies; they are not live Google
attestations. Live Google verification needs a configured Cloud project and ADC.
