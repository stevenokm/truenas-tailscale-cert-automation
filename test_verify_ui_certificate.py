"""Real loopback TLS handshakes with disposable test certificates."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from verify_ui_certificate import verify_certificate


class TestTLSVerifier(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(); cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        for name in ('server','other'):
            subprocess.run(['openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256',
                            '-nodes','-days','2','-subj','/CN=nas.example.test','-addext',
                            'subjectAltName=DNS:nas.example.test','-keyout',str(cls.root/(name+'.key')),
                            '-out',str(cls.root/(name+'.crt'))],check=True,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

    def setUp(self):
        self.trust_both = self.root/'both.pem'
        self.trust_both.write_bytes((self.root/'server.crt').read_bytes() +
                                    (self.root/'other.crt').read_bytes())

    def start_server(self, served='server'):
        self.server = socket.socket(); self.server.bind(('127.0.0.1',0)); self.server.listen(1)
        self.server.settimeout(8); self.addCleanup(self.server.close)
        self.port = self.server.getsockname()[1]
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.root/(served+'.crt'),self.root/(served+'.key'))
        def serve():
            try:
                raw,_ = self.server.accept()
                with raw:
                    raw.settimeout(5)
                    with context.wrap_socket(raw,server_side=True): pass
            except OSError: pass
        thread=threading.Thread(target=serve,daemon=True); thread.start(); self.addCleanup(thread.join,8)

    def verify(self, expected='server', hostname='nas.example.test', ca='server', served='server'):
        self.start_server(served)
        trust = self.trust_both if ca == 'both' else self.root/(ca+'.crt')
        verify_certificate(self.root/(expected+'.crt'),'127.0.0.1',self.port,hostname,trust)

    def test_valid_tls(self):
        with redirect_stdout(io.StringIO()) as output: self.verify()
        self.assertIn('Verified live TLS certificate SHA256:',output.getvalue())

    def test_wrong_leaf(self):
        with self.assertRaisesRegex(ValueError,'differs'):
            self.verify(expected='other', ca='both')

    def test_distinct_new_leaf_is_accepted(self):
        with redirect_stdout(io.StringIO()) as output:
            self.verify(expected='other', ca='both', served='other')
        self.assertIn('Verified live TLS certificate SHA256:', output.getvalue())

    def test_wrong_hostname(self):
        with self.assertRaises(ssl.SSLCertVerificationError): self.verify(hostname='wrong.example.test')

    def test_wrong_ca(self):
        with self.assertRaises(ssl.SSLCertVerificationError): self.verify(ca='other')


if __name__ == '__main__': unittest.main()
