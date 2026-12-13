#!/bin/bash

# =========================
# USER CONFIG (REQUIRED)
# Fill these in with YOUR values.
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

# =========================
# END USER CONFIG
# =========================
