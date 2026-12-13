# AGENTS.md

## Project and scope

This is the maintainer's fork of chrislongros/truenas-tailscale-cert-automation, targeting TrueNAS SCALE 25.10 with Tailscale running in Docker. Preserve the original entry point, local configuration contract, and incremental migration style. Do not replace the working scripts with a wholesale redesign. The discussion originally began with five PEM certificate blocks and a failure of midclt call certificate.create, not a need to select a stronger key algorithm.

The maintainer confirmed Stages 1–5 on-device by checking off each stage's acceptance checklist. This repository reconstructs those patches from the discussion; the exact deployed NAS files were not retrieved. Stage 6 was proposed but not confirmed complete and must remain unimplemented in these commits.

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
python3 -m unittest -v test_import_certificate
```

Use standalone validation first, then run real production integration only with the maintainer's authorization and independent SSH/console access. The tests must never connect to live middleware. Never log or commit private keys. Preserve the original LICENSE (BSD 3-Clause); do not copy the upstream README's inconsistent MIT label.

## Stage 6 — Planned, not implemented

The last discussion proposed a separate verify_ui_certificate.py standard-library TLS helper, VERIFY_ADDRESS/VERIFY_TIMEOUT/ROLLBACK_TIMEOUT settings, flock serialization, pending rollback detection, live TLS leaf/hostname/trust verification (including unchanged-ID runs), system.general.update with rollback_timeout, confirmation via system.general.checkin only after verification, removal of redundant explicit UI restart, retention of the previous active certificate, restrictive managed-name cleanup and synchronous non-forced deletion. Verify the actual SCALE 25.10 API and integration before adoption. Do not imply that Stage 5 already offers these protections. A local TLS check cannot prove remote Tailscale reachability. Avoid concurrent manual UI configuration changes.

## Maintenance rules

Keep each change narrowly scoped and separately reviewable. Back up the working deployment before each migration, retain existing regression tests, document tests actually run versus user-reported acceptance, and never invent live integration results. No forced certificate deletion, new dependencies or breaking configuration changes without explicit discussion. Stage 5 still has the original asynchronous cleanup policy and potential duplicate restart; address these in Stage 6, not retroactively.
