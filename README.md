# TrueNAS Tailscale Web UI Certificate Automation

This fork of [chrislongros/truenas-tailscale-cert-automation](https://github.com/chrislongros/truenas-tailscale-cert-automation) automates deployment of a Tailscale HTTPS certificate bundle to TrueNAS SCALE. The implementation covers migration Stages 1–6, all accepted by the maintainer on TrueNAS SCALE 25.10. Stage 6 adds live TLS verification, automatic rollback and safe certificate cleanup. On 2026-12-13 the maintainer confirmed all 34 baseline regression tests and completed the original production acceptance checklist. The Stage 6 rotation safety follow-up (based on Dot's inspection of `7a578aa`) has also passed all 39 regression tests and all 13 immediate production acceptance items on the maintainer's TrueNAS. Actual distinct-leaf rotation remains pending; keep automatic cleanup disabled.

## Features

- Export the complete PEM certificate chain and matching private key from a Tailscale Docker container.
- Import using the stock TrueNAS Python API client over the local middleware socket, avoiding large command-line arguments. Wait for the certificate.create job to finish.
- Separate configuration, Python importer, and Bash validation helper.
- Timestamped logs with severity, command output, failure line, exit status, and elapsed time.
- Validate PEM structure, X.509 parsing, key matching, remaining validity, hostname, TLS server purpose, and CA trust.
- Request a minimum remaining lifetime when the installed Tailscale CLI supports it; otherwise use the default policy.
- Name certificates using the SHA-256 digest of the PKCS#7 DER certificate bundle and reuse matching names.
- Verify live TLS even when the configured ID is unchanged; skip UI update, restart and cleanup on that path.
- Serialize runs with flock and refuse to interfere with pending middleware rollback.
- Schedule one UI restart with automatic rollback; confirm only after live TLS verification and state checks.
- Keep automatic cleanup off by default. When enabled, retain the previous active certificate and synchronously delete only older unused managed entries without force.

## Requirements

TrueNAS SCALE 25.10, root access, Docker with a running Tailscale container, MagicDNS and HTTPS certificates enabled in the tailnet, a read/write host directory mounted in the container at /certs, Bash, jq, midclt, Python 3 with truenas_api_client, OpenSSL 3.x, and the usual shell utilities (awk, cmp, mktemp, date, grep, flock, GNU timeout). The Python tests use only the standard library (Python 3.11+ for unittest.enterContext).

## Files

| File                       | Purpose                                                     |
| -------------------------- | ----------------------------------------------------------- |
| import_tailscale_cert      | Main Bash entry point                                       |
| config.sh                  | User configuration template; edit locally                   |
| import_certificate.py      | Read PEM files, import or reuse a certificate, print its ID |
| test_import_certificate.py | Six mocked Python unit tests                                |
| validate_certificate.sh    | Standalone OpenSSL validation helper                        |
| verify_ui_certificate.py | Standard-library live TLS verifier |
| test_verify_ui_certificate.py | Five real loopback TLS tests |
| test_bash_regression.py | 28 isolated Bash workflow regression tests |
| AGENTS.md                  | Migration history, constraints, and next steps              |

## Installation

Use a persistent private dataset, not the operating system partition. Example commands as root on TrueNAS:

```bash
cd /mnt/tank/scripts
git clone https://github.com/stevenokm/truenas-tailscale-cert-automation.git
cd truenas-tailscale-cert-automation
chown root:root import_tailscale_cert config.sh import_certificate.py validate_certificate.sh verify_ui_certificate.py test_*.py
chmod 700 import_tailscale_cert validate_certificate.sh
chmod 600 config.sh import_certificate.py verify_ui_certificate.py test_*.py
```

Protect the script directory and its parents from modification by untrusted users: the main script sources config.sh as root. If upgrading an existing deployment, first disable the cron job, back up the scripts and configuration, and preserve your actual configuration values when migrating. Never commit private keys, generated certificates, logs, or personal deployment settings.

Configure the Tailscale app with a read/write host-path mount, for example /mnt/tank/certs -> /certs. Restrict that host directory to trusted users, and ensure the container can write there.

Find the container and its HTTPS hostname:

```bash
docker ps --format 'table {{.Names}}\t{{.Image}}'
docker exec ix-tailscale-tailscale-1 tailscale status --json |
  jq -r '.Self.DNSName | rtrimstr(".")'
```

## Configuration

Edit config.sh in the same directory as the entry point. Replace all placeholders with your local values.

```bash
CONTAINER_NAME="ix-tailscale-tailscale-1"
TS_HOSTNAME="mynas.example-tailnet.ts.net"
HOST_CERT_DIR="/mnt/tank/certs"
LOG_FILE="/mnt/tank/logs/cert-import.log"
CA_FILE="/etc/ssl/certs/ca-certificates.crt"
MIN_VALIDITY_DAYS=14
RENEW_BEFORE_DAYS=21
VERIFY_ADDRESS="127.0.0.1"
VERIFY_TIMEOUT=60
ROLLBACK_TIMEOUT=180
CERT_CLEANUP_ENABLED=0
```

| Variable          | Meaning                                                               |
| ----------------- | --------------------------------------------------------------------- |
| CONTAINER_NAME    | Running Tailscale Docker container                                    |
| TS_HOSTNAME       | Full Tailscale HTTPS DNS name                                         |
| HOST_CERT_DIR     | Host directory bind-mounted at /certs                                 |
| LOG_FILE          | Persistent append-only script log                                     |
| CA_FILE           | Trusted CA bundle                                                     |
| MIN_VALIDITY_DAYS | Minimum remaining validity accepted by validator (default 14)         |
| RENEW_BEFORE_DAYS | Minimum validity requested from Tailscale when supported (default 21) |
| VERIFY_ADDRESS | TrueNAS HTTPS listener address (loopback or LAN IP) |
| VERIFY_TIMEOUT | Live TLS retry window in seconds (60) |
| ROLLBACK_TIMEOUT | Middleware rollback timeout in seconds (180) |
| CERT_CLEANUP_ENABLED | 0 (default, including when omitted) or 1 to allow cleanup after confirmed activation |

The script requires 0 <= MIN_VALIDITY_DAYS < RENEW_BEFORE_DAYS <= 60. VERIFY_TIMEOUT must be at least 10 seconds and ROLLBACK_TIMEOUT at least VERIFY_TIMEOUT + 60; both are capped at 999 seconds. The HTTPS port is read from middleware; TLS SNI and hostname verification use TS_HOSTNAME, independently of the connection address. These are local policy limits, not guarantees about CA issuance. Older Tailscale versions fall back to their own renewal policy. The validator still enforces the minimum accepted validity.

Create the log securely before the first run:

```bash
source ./config.sh
mkdir -p "$(dirname "$LOG_FILE")"
touch "$LOG_FILE"
chown root:root "$LOG_FILE"
chmod 600 "$LOG_FILE"
```

## Tests and first run

Check dependencies and run syntax and regression tests:

```bash
python3 -c 'from truenas_api_client import Client; print("OK")'
openssl version
bash -n config.sh
bash -n import_tailscale_cert
bash -n validate_certificate.sh
python3 -m unittest discover -v -p 'test_*.py'
```

The suite contains 39 tests: six mocked importer tests, five loopback TLS tests with generated certificates, and 28 Bash workflow tests. The Bash harness uses explicit interpreter-based mocks, an allowlisted PATH, temporary configuration and lock/state, real jq/OpenSSL/flock/timeout, and mock trace diagnostics. It cannot reach the real Docker or middleware commands and uses no production certificates. The maintainer confirmed all 39 pass on TrueNAS after the rotation safety fix; the expanded suite also passed off-device in 63.472 seconds. Run each suite separately with `python3 -m unittest -v test_import_certificate`, `python3 -m unittest -v test_verify_ui_certificate` or `python3 -m unittest -v test_bash_regression`.

If certificate files already exist, run the validator without modifying TrueNAS:

```bash
source ./config.sh
bash ./validate_certificate.sh "$HOST_CERT_DIR/ts.crt" "$HOST_CERT_DIR/ts.key" "$TS_HOSTNAME" "$CA_FILE" "$MIN_VALIDITY_DAYS"
```

A wrong hostname, mismatched key, malformed PEM, or insufficient remaining lifetime must fail validation. The complete PEM bundle is passed unchanged to the importer.

Keep independent SSH or console access available before running the production command. Stage 6 verifies the live certificate, requests an automatic rollback for changed IDs, confirms only after verification, and retains the previous active certificate.

```bash
./import_tailscale_cert
source ./config.sh
tail -n 50 "$LOG_FILE"
midclt call system.general.config | jq '.ui_certificate | {id,name,fingerprint}'
midclt call certificate.query | jq '[.[] | select(.name | startswith("tailscale-ui-")) | {id,name,until}]'
```

The first migration from date-based naming may create a new entry even for an unchanged certificate. A subsequent run with the same certificate bundle should reuse its ID and log "skipping UI restart and cleanup". Check the certificate count and log to verify. The configured ID alone is not proof of the live TLS certificate; Stage 6 performs a trusted hostname and exact leaf check.

To inspect the deterministic bundle digest:

```bash
set -o pipefail
openssl crl2pkcs7 -nocrl -certfile "$HOST_CERT_DIR/ts.crt" -outform DER |
  openssl dgst -sha256 -r
```

The bundle digest differs from the API's leaf fingerprint and ignores ordinary PEM whitespace changes.

## Cron job

In TrueNAS, go to System > Advanced Settings > Cron Jobs and edit the existing job (or add one if necessary).

| Setting     | Value                                                                     |
| ----------- | ------------------------------------------------------------------------- |
| Description | Tailscale certificate renewal                                             |
| Command     | /mnt/tank/scripts/truenas-tailscale-cert-automation/import_tailscale_cert |
| Run As User | root                                                                      |
| Schedule    | Daily at 03:15 (15 3 * * *)                                               |
| Enabled     | Yes                                                                       |

Adjust the path for your deployment. Do not create separate jobs for the helpers. Disable any duplicate renewal job; Stage 6 serializes runs of this automation via /run/truenas-tailscale-cert.lock. Exit 75 indicates lock contention; do not remove the lock file. Run the cron job manually and inspect the log. Daily checks do not imply daily issuance or UI restarts.

## Troubleshooting and limitations

- If the Python API client cannot be imported, inspect the interpreter in the first line of midclt and use the system interpreter that has the client installed. Do not install packages into the TrueNAS OS unnecessarily.
- Check the container name, mount, permissions and CA bundle if acquisition or validation fails.
- Inspect ERROR and WARN lines and the final run status in the configured log. Errors occurring before log initialization appear on stderr.
- The importer reuses a name without comparing the stored content; the digest naming convention assumes names were generated by this automation.
- Stage 6 local TLS checks the exact leaf and a trusted path, not every served intermediate, remote Tailscale reachability, HTTP application health or revocation. The lock cannot serialize unrelated manual UI changes. Rollback requires working middleware. The retained previous certificate may expire. Cleanup is skipped on unchanged runs, and only exact date-based or 64-hex managed names are eligible after successful activation. Do not use those names for unrelated certificates.
- If update, verification or confirmation fails, no cleanup occurs. An update error or client timeout can leave the requested ID saved without a rollback timer. Use independent SSH or console access to inspect both the configured ID and system.general.checkin_waiting; a null countdown alone does not prove rollback. Do not retry, check in or run Stage 5 until the configured ID and the live TLS state are understood.
- Restore backed-up scripts and configuration if necessary; restoring scripts does not restore deleted certificate entries. Restore the previous cron schedule only if reverting the scheduling migration.

## Stage 6 production acceptance and recovery

Disable the existing cron job temporarily, back up the working scripts and host-specific config in a root-only directory, and keep independent SSH or physical console access. Never overwrite your configured local config.sh with the repository template. Set CERT_CLEANUP_ENABLED=0 in the deployed config and in every test copy before activation or restore. Keep it off through the first actual renewal to a different leaf.

### Standalone live TLS and unchanged run

```bash
source ./config.sh
midclt call system.general.config | jq '{ui_address,ui_v6address,ui_httpsport}'
UI_PORT="$(midclt call system.general.config | jq -er '.ui_httpsport')"
python3 verify_ui_certificate.py "$HOST_CERT_DIR/ts.crt" "$VERIFY_ADDRESS" "$UI_PORT" "$TS_HOSTNAME" "$CA_FILE"
midclt call system.general.checkin_waiting
./import_tailscale_cert
tail -n 50 "$LOG_FILE"
```

With unchanged certificate contents, the log should report successful live TLS verification and skipping UI restart and cleanup. An incorrect hostname, unrelated expected leaf or wrong CA must fail. Pending rollback should be null before testing.

### Lock contention

```bash
(
  flock -n 9 || exit 1
  if ./import_tailscale_cert; then exit 1; else rc=$?; fi
  test "$rc" -eq 75
) 9>>/run/truenas-tailscale-cert.lock
```

### Same-leaf rollback/checkin smoke test (already accepted)

Skip this test if you have already passed the original Stage 6 production checklist. Keep cleanup disabled throughout any repeat. This is not a distinct-leaf rotation test.

Import a temporary certificate entry using the existing validated PEM and key, not a new ACME request or an invalid certificate. Use a name outside tailscale-ui-.

```bash
source ./config.sh
BEFORE_ID="$(midclt call system.general.config | jq -er '.ui_certificate.id')"
TEST_ID="$(python3 import_certificate.py "stage6-rollback-test-$(date +%s)" "$HOST_CERT_DIR/ts.crt" "$HOST_CERT_DIR/ts.key")"
printf 'Previous=%s Test=%s\n' "$BEFORE_ID" "$TEST_ID"
```

Confirm positive distinct IDs, an unchanged original active ID, and null pending rollback before applying the temporary entry. Stop if a safety check fails.

```bash
(
  set -euo pipefail
  [[ "$BEFORE_ID" =~ ^[1-9][0-9]*$ && "$TEST_ID" =~ ^[1-9][0-9]*$ && "$BEFORE_ID" != "$TEST_ID" ]]
  [[ "$(midclt call system.general.checkin_waiting)" == "null" ]]
  [[ "$(midclt call system.general.config | jq -er '.ui_certificate.id')" == "$BEFORE_ID" ]]
  midclt call system.general.update "$(jq -n --argjson id "$TEST_ID" '{ui_certificate:$id,ui_restart_delay:1,rollback_timeout:90}')" >/dev/null
)
midclt call system.general.checkin_waiting
```

While the timer is pending, the production script must reject execution (exit 2). Do not call checkin for this rollback test. After the deadline, confirm the pending value is null, the original ID is restored, and standalone live TLS verification passes. If not, use console recovery and retain all certificates.

For successful activation, apply the temporary certificate again with a 180-second rollback window, verify live TLS and the configured test ID, and manually confirm only while sufficient time remains. Then run the normal production script to restore the fingerprint-named certificate; it must verify and confirm its own change. Verify the previous test entry is retained, no rollback remains, and the live TLS endpoint is correct. This only proves the certificate ID and rollback/checkin paths: the original listener can pass TLS while serving the same leaf. At the first normal renewal to a distinct leaf, use the existing verifier to confirm the expected imported leaf differs from the previously served leaf; separately open the TrueNAS login page from another Tailscale device before enabling cleanup. Keep independent SSH or console access.

### Distinct-leaf rotation (separate acceptance check, pending)

Keep `CERT_CLEANUP_ENABLED=0` before any production run. Do not request a new ACME certificate just to exercise this test. Record the live leaf fingerprint and configured ID now, before the next normal renewal, and keep the record in a private persistent directory. For example, from the deployed script directory:

```bash
(
  set -euo pipefail
  umask 077
  source ./config.sh
  [[ "${CERT_CLEANUP_ENABLED:-0}" == 0 ]]
  [[ "$(midclt call system.general.checkin_waiting)" == "null" ]]
  UI_PORT="$(midclt call system.general.config | jq -er '.ui_httpsport')"
  ID="$(midclt call system.general.config | jq -er '.ui_certificate.id')"
  TLS="$(python3 verify_ui_certificate.py "$HOST_CERT_DIR/ts.crt" "$VERIFY_ADDRESS" "$UI_PORT" "$TS_HOSTNAME" "$CA_FILE")"
  printf 'Active ID: %s\n%s\n' "$ID" "$TLS" | tee "$HOST_CERT_DIR/stage6-before-rotation.txt"
)
```

Do not overwrite this record after renewal. Allow the normal daily cron to run. After a renewal, compare the served leaf and configured ID:

```bash
(
  set -euo pipefail
  source ./config.sh
  [[ "${CERT_CLEANUP_ENABLED:-0}" == 0 ]]
  [[ "$(midclt call system.general.checkin_waiting)" == "null" ]]
  UI_PORT="$(midclt call system.general.config | jq -er '.ui_httpsport')"
  ID="$(midclt call system.general.config | jq -er '.ui_certificate.id')"
  TLS="$(python3 verify_ui_certificate.py "$HOST_CERT_DIR/ts.crt" "$VERIFY_ADDRESS" "$UI_PORT" "$TS_HOSTNAME" "$CA_FILE")"
  cat "$HOST_CERT_DIR/stage6-before-rotation.txt"
  printf 'Current ID: %s\n%s\n' "$ID" "$TLS"
  if grep -Fxq "$TLS" "$HOST_CERT_DIR/stage6-before-rotation.txt"; then
    echo 'Distinct-leaf rotation not observed yet; keep cleanup disabled.'
  else
    echo 'Different live leaf observed; confirm intended ID and remote login before acceptance.'
  fi
)
```

A different verified leaf SHA-256 is required; the PKCS#7 bundle digest in the certificate name is not the live leaf fingerprint. Compare the active ID/name with the successful activation log, confirm no rollback is pending, confirm that the previous certificate entry is retained, and open the normal TrueNAS login page in a fresh browser tab on another Tailscale device. Only after these checks is real rotation accepted. Keep cleanup disabled if any check fails or if renewal has not happened yet. There is no need to repeat the same-leaf smoke test or force ACME issuance. Leaving cleanup off permanently is supported.

### Failed update or client timeout

A failed `system.general.update` may save the new ID before SSL startup or arming the rollback timer (see [TrueNAS 25.10.8 middleware source](https://github.com/truenas/middleware/blob/TS-25.10.8/src/middlewared/middlewared/plugins/system_general/update.py#L186-L218), cited by Dot). The script preserves the update exit code and does not retry, confirm or clean up in the failing run. From independent SSH or console access, pause the cron job and inspect:

```bash
midclt call system.general.config | jq '{id: .ui_certificate.id, https_port: .ui_httpsport}'
midclt call system.general.checkin_waiting
```

If rollback is pending, let it finish, then verify the original ID and original live leaf. If the countdown is null, do not infer successful rollback: inspect the actual configured ID and live certificate before taking further action. Retain both entries. Do not blindly retry or check in, and do not run the Stage 5 script. Re-enable cron only once the state is understood and the UI is working.

### Cleanup and final cron

Leave CERT_CLEANUP_ENABLED=0 unless you want automatic cleanup after the distinct-leaf and remote login checks. If you set it to 1, only a later successful changed-ID activation can clean up. It retains the current and immediately previous IDs; only older date-based or 64-hex managed names are eligible for synchronous, non-forced deletion. Failed deletion is a warning. Unrelated names and unchanged runs are unaffected.

Remove the temporary entry only after checking that it is unused, not active and no rollback is pending:

```bash
(
  set -euo pipefail
  [[ "$TEST_ID" =~ ^[1-9][0-9]*$ ]]
  [[ "$(midclt call system.general.checkin_waiting)" == "null" ]]
  [[ "$(midclt call system.general.config | jq -er '.ui_certificate.id')" != "$TEST_ID" ]]
  midclt call -j certificate.delete "$TEST_ID" false | jq -e '. == true' >/dev/null
  midclt call certificate.query | jq -e --argjson id "$TEST_ID" 'all(.[]; .id != $id)' >/dev/null
)
```

Run the production script one final time, verify the active certificate and live TLS, re-enable the existing daily cron and inspect its log. The maintainer confirmed these acceptance steps, including actual automatic rollback, successful checkin, previous-certificate retention, synchronous deletion and cron execution on 2026-12-13. The regression suite also covers the older managed cleanup branch and nonfatal deletion failures.

See the TrueNAS 25.10 API references for [system.general.update](https://api.truenas.com/v25.10.0/api_methods_system.general.update.html), [system.general.checkin_waiting](https://api.truenas.com/v25.10.0/api_methods_system.general.checkin_waiting.html) and [certificate.delete](https://api.truenas.com/v25.10.0/api_methods_certificate.delete.html).

## Rotation safety follow-up acceptance status

The maintainer reported completion of all 13 immediate production acceptance items, including backup, temporary cron pause, review ZIP deployment, preservation of host-specific configuration, cleanup disabled, syntax checks, all 39 on-device regression tests, successful normal production execution, no unexpected deletion, recording the active ID and live leaf fingerprint, re-enabling and verifying the daily cron, and explicit approval for this commit.

The following checks remain pending until the next normal distinct-leaf renewal:

- [ ] Observe a normal renewal with a distinct leaf certificate.
- [ ] Verify the new live leaf SHA-256 differs from the recorded value.
- [ ] Verify the renewed certificate matches the expected PEM.
- [ ] Verify the intended active certificate ID.
- [ ] Verify no pending rollback.
- [ ] Verify the login page from another Tailscale device.
- [ ] Verify the previous certificate is retained.

Keep automatic cleanup disabled until all seven checks pass. The on-device acceptance is maintainer-reported; the commit does not claim a real distinct-leaf rotation has already occurred.

## Migration history and credits

See [AGENTS.md](AGENTS.md) for all six incremental stages, acceptance tests, and maintenance constraints. The import fix is inspired by [upstream PR #3](https://github.com/chrislongros/truenas-tailscale-cert-automation/pull/3). The original BSD 3-Clause license is preserved in [LICENSE](LICENSE).
