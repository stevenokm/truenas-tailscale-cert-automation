#!/usr/bin/env python3

import argparse
from pathlib import Path

from truenas_api_client import Client


def import_certificate(name, cert_file, key_file):
    """Import a PEM certificate chain into TrueNAS."""

    certificate = Path(cert_file).read_text(encoding="ascii")
    privatekey = Path(key_file).read_text(encoding="ascii")

    with Client() as client:
        # Preserve the original same-day certificate reuse behavior.
        existing = client.call(
            "certificate.query",
            [["name", "=", name]],
        )

        if existing:
            return existing[-1]["id"]

        # Wait for the certificate import job to complete.
        result = client.call(
            "certificate.create",
            {
                "name": name,
                "create_type": "CERTIFICATE_CREATE_IMPORTED",
                "certificate": certificate,
                "privatekey": privatekey,
            },
            job=True,
        )

        return result["id"]


def main():
    parser = argparse.ArgumentParser(
        description="Import a PEM certificate into TrueNAS."
    )

    parser.add_argument("name", help="TrueNAS certificate name")
    parser.add_argument("certificate", help="PEM certificate file")
    parser.add_argument("privatekey", help="PEM private key file")

    args = parser.parse_args()

    cert_id = import_certificate(
        args.name,
        args.certificate,
        args.privatekey,
    )

    # stdout is consumed by the calling Bash script.
    print(cert_id)


if __name__ == "__main__":
    main()
