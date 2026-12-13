# AGENTS.md

## Project and scope

This is the maintainer's fork of chrislongros/truenas-tailscale-cert-automation, targeting TrueNAS SCALE 25.10 with Tailscale running in Docker. Preserve the original entry point, local configuration contract, and incremental migration style. Do not replace the working scripts with a wholesale redesign. The discussion originally began with five PEM certificate blocks and a failure of midclt call certificate.create, not a need to select a stronger key algorithm.

The maintainer confirmed Stages 1–5 on-device by checking off each stage's acceptance checklist. This repository reconstructs those patches from the discussion; the exact deployed NAS files were not retrieved. Stage 6 was implemented, reviewed and accepted on the maintainer's TrueNAS SCALE 25.10 instance on 2026-12-13. The maintainer confirmed all 34 regression tests and all 23 production acceptance checklist items, including approval to commit. The final Stage 6 commit consolidates the reformat/partial implementation (a46f9d55bb54f242d814237e6bdca7b2856d6ff4), configuration placeholder update (c5a60695cfb23785e8abbd5927ebcaa4a06ab906), and the accepted Stage 6 code and corrected regression harness. Its parent is the original Stage 5 commit.

## Implementation history

### Stage 1 — Standalone certificate importer (completed)

Based on upstream PR #3 (https://github.com/chrislongros/truenas-tailscale-cert-automation/pull/3). The original command passed the entire PEM bundle and key via argv, suppressed errors, and queried before the asynchronous job could finish. Use the stock truenas_api_client.Client local connection instead, with job=True. Read PEM files directly and print only the certificate ID to stdout. Preserve name-based same-day reuse and the existing renewal, UI and cleanup behavior. No embedded Python heredoc.

### Stage 2 — Configuration and regression tests (completed)

Move CONTAINER_NAME, TS_HOSTNAME, HOST_CERT_DIR and LOG_FILE to config.sh; source it relative to BASH_SOURCE so cron does not depend on cwd. Add six unittest tests covering full five-block payload and job waiting, reuse, middleware failure propagation, missing certificate, missing key and CLI ID output. Tests mock middleware; synthetic PEM is intentionally not cryptographically valid.

### Stage 3 — Logging (completed)

Add ISO 8601 timestamps, INFO/WARN/ERROR, multiline command logging, ERR and EXIT traps, line number, return code and duration. Keep pipefail, preserve Python stdout for ID capture, suppress successful system.general.update response, and log deletion failures nonfatally. Do not enable shell tracing that could expose sensitive data. The user verified the invalid-container failure case and cron.

### Stage 4 — Certificate validation (completed)

Add separate validate_certificate.sh before import and CA_FILE/MIN_VALIDITY_DAYS settings. Use OpenSSL 3.x to parse all PEM blocks, compare DER public keys, enforce remaining lifetime and verify trusted chain, hostname and sslserver purpose. First PEM is the leaf; remaining blocks are untrusted chain candidates. Do not modify the source bundle or require an algorithm-specific modulus comparison. User verified valid certificate, bad hostname, bad key, insufficient validity, malformed bundle and unchanged UI ID on failure. No OCSP/CRL validation is implemented.

### Stage 5 — Renewal optimization (completed)

Add RENEW_BEFORE_DAYS=21, MIN_VALIDITY_DAYS=14 and require 0 <= minimum < renewal <= 60. Detect --min-validity support and use Go duration hours; fall back to the existing Tailscale policy otherwise. Use direct Docker argv rather than sh -lc. Name entries tailscale-ui- plus lowercase SHA-256 of PKCS#7 DER bundle (not the leaf-only fingerprint). Reuse by name, compare configured UI certificate ID, and exit early if unchanged. Keep the old cleanup block for changed IDs. The user verified fingerprint consistency, PEM whitespace independence, production migration, second-run ID/count reuse, skipped restart/cleanup, invalid threshold rejection, and daily cron configuration.

## Current operation

Entry point: import_tailscale_cert. Configuration: config.sh. Certificate files: HOST_CERT_DIR/ts.crt and ts.key, corresponding to /certs in the container. The existing cron runs daily as root; documentation uses 03:15 as an example. Keep all paths and hostnames as placeholders in version control.

Regression commands:

```bash
bash -n config.sh
bash -n import_tailscale_cert
bash -n validate_certificate.sh
python3 -m unittest discover -v -p 'test_*.py'
```

Use standalone validation first, then run real production integration only with the maintainer's authorization and independent SSH/console access. The tests must never connect to live middleware. Never log or commit private keys. Preserve the original LICENSE (BSD 3-Clause); do not copy the upstream README's inconsistent MIT label.

## Stage 6 — Safe UI activation and cleanup (completed)

Retain flock serialization and initial pending-rollback guard; bound local read/update/confirmation API calls, validate positive imported IDs, read ID and HTTPS port in one UI snapshot, and recheck before mutation. Add standalone verify_ui_certificate.py using the Python standard library. Connect to VERIFY_ADDRESS with TS_HOSTNAME as SNI and verify CA trust, hostname and exact DER leaf. Retry within VERIFY_TIMEOUT. Even unchanged-ID runs verify live TLS and never restart or clean up on failure.

For changed IDs, use system.general.update with ui_restart_delay=1 and rollback_timeout; no explicit second restart. Call system.general.checkin only after TLS verification, expected UI state and sufficient remaining time. On failure, do not confirm or clean up; leave any armed middleware rollback to operate. An update failure or client timeout can occur after settings are saved but before rollback is armed; do not assume a null countdown means rollback completed. Automatic cleanup is opt-in (see the rotation follow-up below). When enabled, recheck no pending rollback and expected ID/port before cleanup and each deletion. Retain the previous active ID and current ID. Restrict cleanup to date or 64-hex managed names and use synchronous non-forced deletion (midclt call -j certificate.delete ID false); deletion failures remain nonfatal.

### Regression and production acceptance

Six importer tests, four real loopback TLS tests and 24 Bash workflow tests passed on the maintainer's NAS (34 total). An initial Bash harness run had seven failures at the initial rollback query; the corrected harness uses an explicit interpreter and Bash mock functions, a strict allowlisted PATH, real GNU timeout, isolated lock/state and trace diagnostics. It never invokes production Docker or middleware. Negative tests assert the intended failure path. Preserve the corrected test_bash_regression.py; do not revert to executable Python stubs.

The maintainer also confirmed standalone validation and live TLS, hostname and leaf mismatch rejection, unchanged-ID execution, exclusive lock (exit 75), pending-rollback rejection (exit 2), actual rollback and restoration of live TLS, successful temporary activation, production checkin, prior ID retention, no pending rollback, inspection of managed cleanup, synchronous non-forced deletion, test-entry removal, final production run and daily cron. This is user-reported on-device acceptance, not independently observed hardware testing. Actual renewal to a different leaf and deletion of older managed entries depend on certificate lifecycle; the acceptance used a temporary entry with the same valid PEM/key and separately exercised synchronous deletion.

Keep the public config.sh template exactly host-neutral; configure actual values on the NAS and do not overwrite them when updating. The original six importer tests, importer, validator and LICENSE remain byte-identical to the reformatted baseline. No new runtime dependencies beyond stock Python, OpenSSL and standard Linux utilities.

## Stage 6 rotation safety follow-up (immediate acceptance completed)

Based on Dot's inspection of main at 7a578aafa4094aed15d58ab20a849c17bacef8b9 (2026-12-13). The original on-device smoke test remains accepted; it used the same leaf under two IDs, so it proved the ID/timer/checkin workflow but not a live transition to a distinct leaf. Do not force ACME issuance or repeat accepted same-leaf tests solely to demonstrate rotation.

Initialize CERT_CLEANUP_ENABLED=0 before sourcing config.sh; only explicit 0 or 1 is accepted, and an inherited environment value cannot enable cleanup if omitted from the config. Validate before middleware or Docker operations. After successful changed-ID confirmation, skip the cleanup query and all automatic deletions when disabled. The unchanged-ID path never deletes, including with opt-in. When enabled, the existing retention, strict naming filter and synchronous non-forced deletion rules remain unchanged. Restore tests must use cleanup off.

If system.general.update fails or times out, preserve its exit code, log the previous and requested IDs and possible state change, and do not retry, check in or clean up during that run. Inspect the configured ID and rollback countdown independently through SSH/console. If a rollback is pending, let it finish and verify the previous ID and live leaf. If null, investigate the actual configured ID and live TLS before further action; null is not proof of rollback. Pause cron on failure until the state is understood. TrueNAS 25.10.8 source reference: https://github.com/truenas/middleware/blob/TS-25.10.8/src/middlewared/middlewared/plugins/system_general/update.py#L186-L218 (as cited in Dot's inspection).

The expanded suite contains 39 tests (6 importer, 28 Bash, 5 loopback TLS). New cases cover default-off even with inherited environment opt-in, explicit-off restoration, invalid flag, failure after a mocked settings write, and acceptance of a trusted distinct leaf. Enabled cleanup tests continue checking retention, non-forced deletion and nonfatal failure. The actual verifier, importer, validator, renewal timing and cron schedule remain unchanged. The expanded suite passed off-device in 63.472 seconds, and the maintainer confirmed all 39 tests on TrueNAS and all 13 immediate acceptance items. The active ID and live leaf fingerprint have been recorded, cleanup is disabled, no unexpected deletion was observed, and daily cron was re-enabled and verified. The maintainer explicitly approved this separate follow-up commit. Preserve host-neutral placeholders in version control.

Keep cleanup off through the first normal distinct-leaf renewal. The following seven on-device checks remain pending: observe a normal renewal with a distinct leaf; verify the different live leaf SHA-256; match it to the renewed PEM; verify the intended configured ID; verify no pending rollback; verify the login page on a second Tailscale device; verify retention of the previous certificate. The bundle hash in the name is not the live leaf fingerprint. Do not overwrite the pre-rotation record. Enabling cleanup afterward is optional and takes effect only on a later confirmed changed-ID run. Do not claim real rotation acceptance before the maintainer confirms these checks.

## Maintenance rules

Keep each change narrowly scoped and separately reviewable. Back up the working deployment before each migration, retain existing regression tests, document tests actually run versus user-reported acceptance, and never invent live integration results. No forced certificate deletion, new dependencies or breaking configuration changes without explicit discussion. Stage 6 supersedes the Stage 5 asynchronous cleanup and redundant restart. The lock coordinates this automation, not other manual UI writers. Local TLS does not prove remote reachability or HTTP application health, compare every intermediate or check revocation. Previous certificates may expire; middleware must remain functional for rollback. No cleanup retry on unchanged runs. Keep console access and disable cron during future migration tests.
