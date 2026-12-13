import io
import sys
import tempfile
import unittest

from contextlib import redirect_stdout
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, call, patch


fake_api = ModuleType("truenas_api_client")
fake_api.Client = MagicMock()

with patch.dict(sys.modules, {"truenas_api_client": fake_api}):
    import import_certificate as importer


class TestImportCertificate(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.crt = Path(temp.name) / "ts.crt"
        self.key = Path(temp.name) / "ts.key"
        self.name = "tailscale-ui-test"
        self.chain = "".join(
            f"-----BEGIN CERTIFICATE-----\n"
            f"FAKE{i}\n"
            f"-----END CERTIFICATE-----\n"
            for i in range(5)
        )
        self.privatekey = "FAKE PRIVATE KEY\n"
        self.crt.write_text(self.chain, encoding="ascii")
        self.key.write_text(self.privatekey, encoding="ascii")
        self.Client = self.enterContext(patch.object(importer, "Client"))
        self.client = self.Client.return_value.__enter__.return_value

    def run_import(self):
        return importer.import_certificate(self.name, self.crt, self.key)

    def test_create_full_chain_and_wait_for_job(self):
        self.client.call.side_effect = [[], {"id": 42}]
        self.assertEqual(self.run_import(), 42)
        self.assertEqual(
            self.client.call.call_args_list,
            [
                call("certificate.query", [["name", "=", self.name]]),
                call(
                    "certificate.create",
                    {
                        "name": self.name,
                        "create_type": "CERTIFICATE_CREATE_IMPORTED",
                        "certificate": self.chain,
                        "privatekey": self.privatekey,
                    },
                    job=True,
                ),
            ],
        )

    def test_reuse_existing_certificate(self):
        self.client.call.return_value = [{"id": 7}]
        self.assertEqual(self.run_import(), 7)
        self.client.call.assert_called_once_with(
            "certificate.query", [["name", "=", self.name]]
        )

    def test_import_failure_propagates(self):
        self.client.call.side_effect = [[], RuntimeError("import failed")]
        with self.assertRaisesRegex(RuntimeError, "import failed"):
            self.run_import()

    def test_missing_certificate(self):
        self.crt.unlink()
        with self.assertRaises(FileNotFoundError):
            self.run_import()
        self.Client.assert_not_called()

    def test_missing_private_key(self):
        self.key.unlink()
        with self.assertRaises(FileNotFoundError):
            self.run_import()
        self.Client.assert_not_called()

    def test_cli_prints_only_id(self):
        self.client.call.side_effect = [[], {"id": 42}]
        output = io.StringIO()
        with patch.object(sys, "argv", [
            "import_certificate.py", self.name, str(self.crt), str(self.key)
        ]), redirect_stdout(output):
            importer.main()
        self.assertEqual(output.getvalue(), "42\n")


if __name__ == "__main__":
    unittest.main()
