#!/bin/bash
set -euo pipefail
umask 077

# =========================
# ARGUMENT VALIDATION
# =========================

fail() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

if [[ $# -ne 5 ]]; then
  fail 'Usage: validate_certificate.sh CRT KEY HOSTNAME CA_FILE MIN_VALIDITY_DAYS'
fi

CRT="$1"
KEY="$2"
HOSTNAME="$3"
CA_FILE="$4"
MIN_VALIDITY_DAYS="$5"

[[ -s "$CRT" && -s "$KEY" && -r "$CA_FILE" ]] ||
  fail 'Missing certificate, key or CA bundle'

[[ -n "$HOSTNAME" ]] ||
  fail 'Empty hostname'

[[ "$MIN_VALIDITY_DAYS" =~ ^([0-9]|[1-9][0-9]|[1-3][0-9][0-9])$ ]] ||
  fail 'Invalid minimum validity (use 0-399 days)'

# =========================
# TEMPORARY WORKSPACE
# =========================

WORK_DIR="$(mktemp -d)"
trap 'rm -rf -- "$WORK_DIR"' EXIT

# =========================
# PEM BUNDLE VALIDATION
# =========================

# Split for verification only.
# Never modify the original PEM bundle.
awk -v dir="$WORK_DIR" '
  { sub(/\r$/, "") }

  /^-----BEGIN CERTIFICATE-----$/ {
    if (inside) exit 1

    inside=1
    n++
    file=dir "/cert-" n ".pem"
  }

  inside { print > file }

  /^-----END CERTIFICATE-----$/ {
    if (!inside) exit 1

    close(file)
    inside=0
    next
  }

  !inside && $0 !~ /^[[:space:]]*$/ {
    exit 1
  }

  END {
    if (inside || n == 0) exit 1
  }
' "$CRT" || fail 'Malformed PEM certificate bundle'

# The first certificate must be the server certificate.
LEAF="$WORK_DIR/cert-1.pem"
CHAIN="$WORK_DIR/chain.pem"

: >"$CHAIN"

for cert in "$WORK_DIR"/cert-*.pem; do
  openssl x509 -in "$cert" -noout ||
    fail 'Invalid X.509 certificate in PEM bundle'

  [[ "$cert" == "$LEAF" ]] ||
    cat "$cert" >>"$CHAIN"
done

# =========================
# PRIVATE KEY VALIDATION
# =========================

openssl x509 -in "$LEAF" -pubkey -noout |
  openssl pkey -pubin -outform DER \
    >"$WORK_DIR/cert.pub" ||
  fail 'Cannot extract certificate public key'

openssl pkey -in "$KEY" -passin pass: \
  -pubout -outform DER \
  >"$WORK_DIR/key.pub" ||
  fail 'Cannot read private key'

cmp -s "$WORK_DIR/cert.pub" "$WORK_DIR/key.pub" ||
  fail 'Certificate/private key mismatch'

# =========================
# EXPIRATION VALIDATION
# =========================

openssl x509 -in "$LEAF" \
  -checkend "$((MIN_VALIDITY_DAYS * 86400))" \
  -noout ||
  fail 'Certificate expires too soon'

# =========================
# CHAIN AND HOSTNAME VALIDATION
# =========================

verify_args=(
  -CAfile "$CA_FILE"
  -no-CApath
  -no-CAstore
  -purpose sslserver
  -verify_hostname "$HOSTNAME"
)

if [[ -s "$CHAIN" ]]; then
  verify_args+=(-untrusted "$CHAIN")
fi

openssl verify "${verify_args[@]}" "$LEAF" ||
  fail 'Certificate chain or hostname validation failed'

# =========================
# VALIDATION SUMMARY
# =========================

printf 'Certificate validation passed\n'

openssl x509 -in "$LEAF" \
  -noout \
  -subject \
  -issuer \
  -dates \
  -fingerprint \
  -sha256
