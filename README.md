# TrueNAS Tailscale Web UI Certificate Automation

This fork of [chrislongros/truenas-tailscale-cert-automation](https://github.com/chrislongros/truenas-tailscale-cert-automation) automates deployment of a Tailscale HTTPS certificate bundle to TrueNAS SCALE. The current implementation covers migration Stages 1–5, which the maintainer reports completing successfully on TrueNAS SCALE 25.10. Stage 6 (safe activation and cleanup) is not implemented yet.

## Features

- Export the complete PEM certificate chain and matching private key from a Tailscale Docker container.
- Import using the stock TrueNAS Python API client over the local middleware socket, avoiding large command-line arguments. Wait for the certificate.create job to finish.
- Separate configuration, Python importer, and Bash validation helper.
- Timestamped logs with severity, command output, failure line, exit status, and elapsed time.
- Validate PEM structure, X.509 parsing, key matching, remaining validity, hostname, TLS server purpose, and CA trust.
- Request a minimum remaining lifetime when the installed Tailscale CLI supports it; otherwise use the default policy.
- Name certificates using the SHA-256 digest of the PKCS#7 DER certificate bundle and reuse matching names.
- Skip UI update, restart and cleanup if the desired certificate ID is already configured.

## Requirements

TrueNAS SCALE 25.10, root access, Docker with a running Tailscale container, MagicDNS and HTTPS certificates enabled in the tailnet, a read/write host directory mounted in the container at /certs, Bash, jq, midclt, Python 3 with truenas_api_client, OpenSSL 3.x, and the usual shell utilities (awk, cmp, mktemp, date, grep). The Python tests use only the standard library (Python 3.11+ for unittest.enterContext).

## Files

| File | Purpose |
|---|---|
| import_tailscale_cert | Main Bash entry point |
| config.sh | User configuration template; edit locally |
| import_certificate.py | Read PEM files, import or reuse a certificate, print its ID |
| test_import_certificate.py | Six mocked Python unit tests |
| validate_certificate.sh | Standalone OpenSSL validation helper |
| AGENTS.md | Migration history, constraints, and next steps |

## Installation

Use a persistent private dataset, not the operating system partition. Example commands as root on TrueNAS:

```bash
cd /mnt/tank/scripts
git clone https://github.com/stevenokm/truenas-tailscale-cert-automation.git
cd truenas-tailscale-cert-automation
chown root:root import_tailscale_cert config.sh import_certificate.py validate_certificate.sh test_import_certificate.py
chmod 700 import_tailscale_cert validate_certificate.sh
chmod 600 config.sh import_certificate.py test_import_certificate.py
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
```

| Variable | Meaning |
|---|---|
| CONTAINER_NAME | Running Tailscale Docker container |
| TS_HOSTNAME | Full Tailscale HTTPS DNS name |
| HOST_CERT_DIR | Host directory bind-mounted at /certs |
| LOG_FILE | Persistent append-only script log |
| CA_FILE | Trusted CA bundle |
| MIN_VALIDITY_DAYS | Minimum remaining validity accepted by validator (default 14) |
| RENEW_BEFORE_DAYS | Minimum validity requested from Tailscale when supported (default 21) |

The script requires 0 <= MIN_VALIDITY_DAYS < RENEW_BEFORE_DAYS <= 60. These are local policy limits, not guarantees about CA issuance. Older Tailscale versions fall back to their own renewal policy. The validator still enforces the minimum accepted validity.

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
python3 -m unittest -v test_import_certificate
```

The six tests use synthetic PEM payloads and mocked middleware; they do not contact TrueNAS or validate cryptographic certificates.

If certificate files already exist, run the validator without modifying TrueNAS:

```bash
source ./config.sh
bash ./validate_certificate.sh "$HOST_CERT_DIR/ts.crt" "$HOST_CERT_DIR/ts.key" "$TS_HOSTNAME" "$CA_FILE" "$MIN_VALIDITY_DAYS"
```

A wrong hostname, mismatched key, malformed PEM, or insufficient remaining lifetime must fail validation. The complete PEM bundle is passed unchanged to the importer.

Keep independent SSH or console access available before running the production command. Stage 5 still performs the original UI update, explicit restart, and broad old-certificate cleanup when changing IDs.

```bash
./import_tailscale_cert
source ./config.sh
tail -n 50 "$LOG_FILE"
midclt call system.general.config | jq '.ui_certificate | {id,name,fingerprint}'
midclt call certificate.query | jq '[.[] | select(.name | startswith("tailscale-ui-")) | {id,name,until}]'
```

The first migration from date-based naming may create a new entry even for an unchanged certificate. A subsequent run with the same certificate bundle should reuse its ID and log "skipping UI restart and cleanup". Check the certificate count and log to verify. The configured ID is not proof of the live TLS certificate.

To inspect the deterministic bundle digest:

```bash
set -o pipefail
openssl crl2pkcs7 -nocrl -certfile "$HOST_CERT_DIR/ts.crt" -outform DER |
  openssl dgst -sha256 -r
```

The bundle digest differs from the API's leaf fingerprint and ignores ordinary PEM whitespace changes.

## Cron job

In TrueNAS, go to System > Advanced Settings > Cron Jobs and edit the existing job (or add one if necessary).

| Setting | Value |
|---|---|
| Description | Tailscale certificate renewal |
| Command | /mnt/tank/scripts/truenas-tailscale-cert-automation/import_tailscale_cert |
| Run As User | root |
| Schedule | Daily at 03:15 (15 3 * * *) |
| Enabled | Yes |

Adjust the path for your deployment. Do not create separate jobs for the helpers. Disable any duplicate renewal job; Stage 5 has no concurrency lock. Run the cron job manually and inspect the log. Daily checks do not imply daily issuance or UI restarts.

## Troubleshooting and limitations

- If the Python API client cannot be imported, inspect the interpreter in the first line of midclt and use the system interpreter that has the client installed. Do not install packages into the TrueNAS OS unnecessarily.
- Check the container name, mount, permissions and CA bundle if acquisition or validation fails.
- Inspect ERROR and WARN lines and the final run status in the configured log. Errors occurring before log initialization appear on stderr.
- The importer reuses a name without comparing the stored content; the digest naming convention assumes names were generated by this automation.
- Stage 5 does not verify the live HTTPS listener, arm rollback, protect against concurrent runs, retain the previous certificate, or wait for deletion jobs. Cleanup still selects all other tailscale-ui-* entries after an activation. Do not use this prefix for unrelated certificates.
- Restore backed-up scripts and configuration if necessary; restoring scripts does not restore deleted certificate entries. Restore the previous cron schedule only if reverting the scheduling migration.

## Migration history and credits

See [AGENTS.md](AGENTS.md) for the five incremental stages, acceptance tests, and Stage 6 plan. The import fix is inspired by [upstream PR #3](https://github.com/chrislongros/truenas-tailscale-cert-automation/pull/3). The original BSD 3-Clause license is preserved in [LICENSE](LICENSE).
