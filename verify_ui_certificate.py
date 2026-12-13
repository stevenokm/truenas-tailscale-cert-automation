#!/usr/bin/env python3
"""Verify the live TrueNAS TLS leaf, hostname and trusted chain."""

import argparse
import hashlib
import re
import socket
import ssl
import sys
from pathlib import Path


def verify_certificate(cert_file, address, port, hostname, ca_file):
    pem = Path(cert_file).read_text(encoding="ascii")
    leaf = re.search(
        r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
        pem,
        re.DOTALL,
    )
    if leaf is None:
        raise ValueError("No PEM certificate found")
    expected = ssl.PEM_cert_to_DER_cert(leaf.group(0))
    context = ssl.create_default_context(cafile=ca_file)
    with socket.create_connection((address, port), timeout=5) as raw:
        with context.wrap_socket(raw, server_hostname=hostname) as tls:
            actual = tls.getpeercert(binary_form=True)
            if actual != expected:
                raise ValueError("Live certificate differs from expected certificate")
            print("Verified live TLS certificate SHA256:", hashlib.sha256(actual).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("certificate")
    parser.add_argument("address")
    parser.add_argument("port", type=int)
    parser.add_argument("hostname")
    parser.add_argument("ca_file")
    args = parser.parse_args()
    try:
        verify_certificate(args.certificate, args.address, args.port, args.hostname, args.ca_file)
    except (OSError, ValueError) as exc:
        print(f"TLS verification failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
