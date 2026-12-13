#!/bin/bash

# =========================
# USER CONFIG (REQUIRED)
# =========================

# 1) Docker container name that runs tailscaled
CONTAINER_NAME="__TAILSCALE_CONTAINER_NAME__"

# 2) The Tailscale HTTPS hostname you want a cert for (your device's *.ts.net name)
TS_HOSTNAME="__TAILSCALE_DNS_NAME__"

# 3) Host directory (on TrueNAS) that is bind-mounted into the container at /certs
#    The container must have:  <HOST_CERT_DIR>  ->  /certs
HOST_CERT_DIR="__HOST_CERT_DIR__"

# 4) Where to write logs (should be writable by root)
LOG_FILE="__LOG_FILE__"

# Certificate validation settings
CA_FILE="/etc/ssl/certs/ca-certificates.crt"
MIN_VALIDITY_DAYS=14

# Request renewal when the remaining validity is insufficient.
RENEW_BEFORE_DAYS=21

# Web UI certificate deployment safety
VERIFY_ADDRESS="127.0.0.1"
VERIFY_TIMEOUT=60
ROLLBACK_TIMEOUT=180

# Keep older entries during testing and until a distinct-leaf rotation is verified.
CERT_CLEANUP_ENABLED=0

# =========================
# END USER CONFIG
# =========================
