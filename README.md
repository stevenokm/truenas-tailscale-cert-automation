# TrueNAS Tailscale Web UI Certificate Automation

This fork of [chrislongros/truenas-tailscale-cert-automation](https://github.com/chrislongros/truenas-tailscale-cert-automation) automates deployment of a Tailscale HTTPS certificate bundle to TrueNAS SCALE. The implementation covers migration Stages 1–6, all accepted by the maintainer on TrueNAS SCALE 25.10. Stage 6 adds live TLS verification, automatic rollback and safe certificate cleanup. On 2026-12-13 the maintainer confirmed all 34 regression tests and completed the production acceptance checklist.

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
- Retain the previous active certificate; synchronously delete only older managed entries without force.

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
| test_verify_ui_certificate.py | Four real loopback TLS tests |
| test_bash_regression.py | 24 isolated Bash workflow regression tests |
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

The full suite contains 34 tests: six mocked importer tests, four real loopback TLS tests with generated certificates, and 24 Bash workflow tests. The corrected Bash harness uses explicit interpreter-based mocks, an allowlisted PATH, temporary configuration and lock/state, real jq/OpenSSL/flock/timeout, and mock trace diagnostics. It cannot reach the real Docker or middleware commands and uses no production certificates. The maintainer confirmed all 34 pass on TrueNAS. Run each suite separately with `python3 -m unittest -v test_import_certificate`, `python3 -m unittest -v test_verify_ui_certificate` or `python3 -m unittest -v test_bash_regression`.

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
- If verification or confirmation fails, no cleanup occurs. Inspect system.general.checkin_waiting and the configured ID from an independent SSH/console session. Do not run the Stage 5 script while a rollback is pending.
- Restore backed-up scripts and configuration if necessary; restoring scripts does not restore deleted certificate entries. Restore the previous cron schedule only if reverting the scheduling migration.

## Stage 6 production acceptance and recovery

Disable the existing cron job temporarily, back up the working scripts and host-specific config in a root-only directory, and keep independent SSH or physical console access. Never overwrite your configured local config.sh with the repository template. Review older managed certificates before testing activation; successful activation may delete older unused entries.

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

### Actual rollback and confirmed activation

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

For successful activation, apply the temporary certificate again with a 180-second rollback window, verify live TLS and the configured test ID, and manually confirm only while sufficient time remains. Then run the normal production script to restore the fingerprint-named certificate; it must verify and confirm its own change. Verify the previous test entry is retained, no rollback remains, and the live TLS endpoint is correct. This uses two entries containing the same valid certificate; the next actual renewal exercises a different leaf.

### Cleanup and final cron

Only after successful confirmation, the current and immediately previous IDs are retained; older date-based or 64-hex managed names are eligible for synchronous, non-forced deletion. Failed deletion is a warning. Unrelated names are retained and unchanged runs do not clean up.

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

## Migration history and credits

See [AGENTS.md](AGENTS.md) for all six incremental stages, acceptance tests, and maintenance constraints. The import fix is inspired by [upstream PR #3](https://github.com/chrislongros/truenas-tailscale-cert-automation/pull/3). The original BSD 3-Clause license is preserved in [LICENSE](LICENSE).
