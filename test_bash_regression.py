"""Exercise Bash with isolated fake Docker, middleware and Python helpers.

Real OpenSSL, jq, flock and timeout are used. The copied Bash script
uses explicit interpreter-based mocks and an allowlisted PATH. No mock
needs executable temporary storage; real Docker/midclt cannot be reached.
"""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
MOCK = r'''
import json, os, sys
from pathlib import Path
p = Path(os.environ['MOCK_STATE'])
s = json.loads(p.read_text())
cmd, *a = sys.argv[1:]
if cmd == 'python3':
    cmd, a = Path(a[0]).name, a[1:]
with open(os.environ['MOCK_TRACE'], 'a') as f:
    f.write(json.dumps([cmd, *a]) + '\n')
def save(): p.write_text(json.dumps(s))
def out(v): print(json.dumps(v))
if cmd == 'docker':
    if a[0] == 'ps': print('mock-tailscale' if not s.get('container_down') else 'other')
    elif '--help' in a: print('-min-validity duration' if s.get('supports_min', True) else 'usage')
    elif 'tailscale' in a and s.get('acquire_fail'): sys.exit(9)
    sys.exit(0)
if cmd == 'import_certificate.py':
    if s.get('import_fail'): sys.exit(5)
    print(s.get('import_id', 43)); sys.exit(0)
if cmd == 'verify_ui_certificate.py':
    s['attempts'] = s.get('attempts', 0) + 1
    if s.get('change_after_verify'): s['active'] = 99
    if s.get('expire_after_verify'): s['pending'] = None
    save()
    if s.get('tls_fail') or s['attempts'] <= s.get('fail_first', 0): sys.exit(1)
    print('Verified live TLS certificate SHA256: mock'); sys.exit(0)
def unexpected():
    print(f'Unexpected mock invocation: {cmd} {a!r}', file=sys.stderr)
    sys.exit(99)
if cmd != 'midclt' or not a or a[0] != 'call': unexpected()
job = a[1] == '-j'
method, params = (a[2], a[3:]) if job else (a[1], a[2:])
if method == 'system.general.checkin_waiting':
    if s.get('pending_query_fail'): sys.exit(4)
    out(s.get('pending'))
elif method == 'system.general.config':
    out({'ui_certificate': None if s['active'] is None else {'id': s['active']}, 'ui_httpsport': s.get('port', 443)})
elif method == 'system.general.update':
    assert json.loads(params[0]) == {'ui_certificate': 43, 'ui_restart_delay': 1, 'rollback_timeout': 90}
    if s.get('update_fail'): sys.exit(4)
    s['active'] = 43
    if s.get('update_fail_after_save'):
        save()
        sys.exit(4)
    s['pending'] = s.get('confirmation_window', 80); save(); out({})
elif method == 'system.general.checkin':
    if s.get('checkin_fail'): sys.exit(4)
    s['pending'] = None; save(); out(None)
elif method == 'certificate.query': out(s['certs'])
elif method == 'certificate.delete':
    assert job and params[1] == 'false'
    if s.get('delete_fail'): out(False)
    else:
        s['certs'] = [c for c in s['certs'] if str(c['id']) != params[0]]; save(); out(True)
else: unexpected()
'''


class TestBashRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.certs = Path(tmp.name)
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt',
                        'ec_paramgen_curve:P-256', '-nodes', '-days', '90',
                        '-subj', '/CN=nas.example.test', '-addext',
                        'subjectAltName=DNS:nas.example.test',
                        '-keyout', str(cls.certs/'ts.key'), '-out', str(cls.certs/'ts.crt')],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.bin = self.work/'bin'; self.bin.mkdir()
        self.lock = self.work/'test.lock'
        self.state = self.work/'state.json'
        self.trace = self.work/'trace.jsonl'; self.trace.touch()
        self.log = self.work/'run.log'
        certdir = self.work/'certs'; shutil.copytree(self.certs, certdir)
        # Only these real utilities are reachable via PATH. In particular,
        # never leave the real Docker or midclt on the test's search path.
        for name in ('dirname', 'date', 'mkdir', 'touch', 'grep', 'chmod',
                     'ls', 'mktemp', 'rm', 'awk', 'cat', 'cmp', 'openssl',
                     'jq', 'flock', 'sleep'):
            path = shutil.which(name, path='/usr/local/bin:/usr/bin:/bin')
            self.assertIsNotNone(path, f'Missing required test utility: {name}')
            (self.bin/name).symlink_to(Path(path).resolve())
        real_timeout = shutil.which('timeout', path='/usr/local/bin:/usr/bin:/bin')
        self.assertIsNotNone(real_timeout, 'Missing GNU timeout')
        mock = self.work/'mock_dispatch.py'
        mock.write_text(MOCK)
        mock.chmod(0o600)  # Deliberately not executable: no shebang needed.
        script = (ROOT/'import_tailscale_cert').read_text()
        # Inject functions only into the temporary copy. The timeout wrapper
        # translates timed mock calls into explicit interpreter invocations,
        # while still exercising the real GNU timeout implementation.
        functions = r"""
mock_call() { "$TEST_PYTHON" -S "$TEST_MOCK" "$@"; }
docker() { mock_call docker "$@"; }
midclt() { mock_call midclt "$@"; }
python3() { mock_call python3 "$@"; }
timeout() {
  if [[ $# -lt 4 || "$1" != -k ]]; then
    printf 'Unexpected test timeout invocation\n' >&2
    return 99
  fi
  case "$4" in
    midclt|python3)
      "$TEST_TIMEOUT" "$1" "$2" "$3" "$TEST_PYTHON" -S "$TEST_MOCK" "${@:4}" ;;
    *) printf 'Unexpected timed command: %s\n' "$4" >&2; return 99 ;;
  esac
}
"""
        for old, new in {
            'export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"':
                'export PATH="$TEST_BIN"\n' + functions,
            'LOCK_FILE="/run/truenas-tailscale-cert.lock"': 'LOCK_FILE="$TEST_LOCK"',
        }.items():
            self.assertEqual(script.count(old), 1, 'Isolation anchor changed; refusing to run')
            script = script.replace(old, new)
        (self.work/'import_tailscale_cert').write_text(script)
        shutil.copy(ROOT/'validate_certificate.sh', self.work)
        (self.work/'config.sh').write_text(f'''CONTAINER_NAME="mock-tailscale"
TS_HOSTNAME="nas.example.test"
HOST_CERT_DIR="{certdir}"
LOG_FILE="{self.log}"
CA_FILE="{certdir/'ts.crt'}"
MIN_VALIDITY_DAYS=14
RENEW_BEFORE_DAYS=21
VERIFY_ADDRESS="127.0.0.1"
VERIFY_TIMEOUT=10
ROLLBACK_TIMEOUT=90
''')
        # No inherited Bash startup files, exported functions, or Python
        # environment variables. Explicit absolute interpreter and timeout.
        self.env = dict(
            PATH=str(self.bin), LC_ALL='C',
            TEST_BIN=str(self.bin), TEST_LOCK=str(self.lock),
            TEST_PYTHON=sys.executable, TEST_MOCK=str(mock),
            TEST_TIMEOUT=str(Path(real_timeout).resolve()),
            MOCK_STATE=str(self.state), MOCK_TRACE=str(self.trace),
        )
        self.scenario = {'active':42, 'pending':None, 'certs':[
            {'id':43,'name':'tailscale-ui-'+'a'*64}, {'id':42,'name':'tailscale-ui-'+'b'*64},
            {'id':41,'name':'tailscale-ui-2026-01-01'}, {'id':40,'name':'tailscale-ui-'+'c'*64},
            {'id':7,'name':'truenas_default'}, {'id':8,'name':'tailscale-ui-manual'}]}

    def set_cleanup(self, value):
        with (self.work/'config.sh').open('a') as f:
            f.write(f'CERT_CLEANUP_ENABLED="{value}"\n')

    def run_flow(self, *, expect_mock=True, **changes):
        self.scenario.update(changes); self.state.write_text(json.dumps(self.scenario))
        result = subprocess.run(['/bin/bash', str(self.work/'import_tailscale_cert')],
                                cwd='/', env=self.env, capture_output=True, text=True, timeout=90)
        self.calls = [json.loads(x) for x in self.trace.read_text().splitlines()]
        self.result_state = json.loads(self.state.read_text())
        self.logs = self.log.read_text() if self.log.exists() else ''
        self.logs += (f'\nProcess exit: {result.returncode}\n'
                      f'Process stderr: {result.stderr}\n'
                      f'Mock trace: {self.calls!r}\n'
                      f'Mock state: {self.result_state!r}\n')
        # Catch a broken harness rather than allowing a negative scenario
        # to pass just because the script aborted before reaching the mock.
        invalid_config = ('ROLLBACK_TIMEOUT=20' in (self.work/'config.sh').read_text()
                          or 'RENEW_BEFORE_DAYS=7' in (self.work/'config.sh').read_text())
        if expect_mock and result.returncode != 75 and not invalid_config:
            self.assertTrue(self.calls, 'No mocked command reached.\n' + self.logs)
            self.assertEqual(self.calls[0], ['midclt', 'call', 'system.general.checkin_waiting'], self.logs)
        return result.returncode

    def calls_for(self, method):
        return [c for c in self.calls if method in c]

    def assert_no_confirmation_or_cleanup(self):
        for m in ('system.general.checkin', 'certificate.delete', 'system.general.ui_restart'):
            self.assertFalse(self.calls_for(m), (m, self.calls))

    def assert_no_mutation(self):
        self.assert_no_confirmation_or_cleanup()
        self.assertFalse(self.calls_for('system.general.update'))

    def test_unchanged_verifies_without_mutation(self):
        rc = self.run_flow(active=43)
        self.assertEqual(rc, 0, self.logs)
        self.assert_no_mutation()
        self.assertTrue(self.calls_for('verify_ui_certificate.py'))
        self.assertIn('skipping UI restart and cleanup', self.logs)

    def test_successful_activation_and_retention(self):
        self.set_cleanup(1)
        rc = self.run_flow(); self.assertEqual(rc, 0, self.logs)
        self.assertEqual(len(self.calls_for('system.general.update')), 1)
        self.assertFalse(self.calls_for('system.general.ui_restart'))
        checkin = self.calls.index(self.calls_for('system.general.checkin')[0])
        verify = self.calls.index(self.calls_for('verify_ui_certificate.py')[0])
        deletes = self.calls_for('certificate.delete')
        self.assertLess(verify, checkin)
        self.assertEqual({c[-2] for c in deletes}, {'40','41'})
        self.assertTrue(all(c[-1]=='false' and '-j' in c and self.calls.index(c)>checkin for c in deletes))
        self.assertEqual({c['id'] for c in self.result_state['certs']}, {43,42,7,8})

    def test_default_activation_skips_cleanup(self):
        self.env['CERT_CLEANUP_ENABLED'] = '1'  # Only config.sh opts in.
        self.assertEqual(self.run_flow(), 0, self.logs)
        self.assertEqual(self.result_state['active'], 43)
        self.assertIsNone(self.result_state['pending'])
        self.assertEqual(len(self.calls_for('system.general.checkin')), 1, self.logs)
        self.assertFalse(self.calls_for('certificate.query'), self.logs)
        self.assertFalse(self.calls_for('certificate.delete'), self.logs)
        self.assertEqual(self.result_state['certs'], self.scenario['certs'])
        self.assertIn('cleanup disabled', self.logs)

    def test_restore_from_temporary_record_skips_cleanup(self):
        self.set_cleanup(0)
        certs = self.scenario['certs'] + [{'id':44,'name':'stage6-activation-test'}]
        self.assertEqual(self.run_flow(active=44, certs=certs), 0, self.logs)
        self.assertEqual(self.result_state['active'], 43)
        self.assertEqual(len(self.calls_for('system.general.checkin')), 1, self.logs)
        self.assertFalse(self.calls_for('certificate.query'), self.logs)
        self.assertFalse(self.calls_for('certificate.delete'), self.logs)
        self.assertEqual(self.result_state['certs'], certs)

    def test_invalid_cleanup_flag(self):
        self.set_cleanup('bad')
        self.assertEqual(self.run_flow(expect_mock=False), 2, self.logs)
        self.assertEqual(self.calls, [])
        self.assertIn('CERT_CLEANUP_ENABLED must be 0 or 1', self.logs)

    def test_pending_rollback(self):
        self.assertNotEqual(self.run_flow(pending=45), 0); self.assert_no_mutation()
        self.assertFalse(self.calls_for('docker'))

    def test_pending_query_failure(self):
        self.assertNotEqual(self.run_flow(pending_query_fail=True), 0); self.assert_no_mutation()
        self.assertFalse(self.calls_for('docker'))

    def test_lock_contention(self):
        with self.lock.open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertEqual(self.run_flow(), 75)
        self.assertEqual(self.calls, [])

    def test_invalid_timeout(self):
        with (self.work/'config.sh').open('a') as f: f.write('ROLLBACK_TIMEOUT=20\n')
        self.assertNotEqual(self.run_flow(), 0); self.assertEqual(self.calls, [])

    def test_invalid_renewal(self):
        with (self.work/'config.sh').open('a') as f: f.write('RENEW_BEFORE_DAYS=7\n')
        self.assertNotEqual(self.run_flow(), 0); self.assertEqual(self.calls, [])

    def test_old_cli_fallback(self):
        rc=self.run_flow(active=43,supports_min=False); self.assertEqual(rc,0,self.logs)
        self.assertFalse(self.calls_for('--min-validity')); self.assertIn('default renewal policy',self.logs)

    def test_min_validity_duration(self):
        rc=self.run_flow(active=43); self.assertEqual(rc,0,self.logs)
        self.assertTrue(self.calls_for('504h'))

    def test_container_down(self):
        self.assertNotEqual(self.run_flow(container_down=True),0); self.assert_no_mutation()
        self.assertTrue(self.calls_for('ps'), self.logs)
        self.assertIn('is not running', self.logs)
        self.assertFalse(self.calls_for('import_certificate.py'))

    def test_acquisition_failure(self):
        self.assertNotEqual(self.run_flow(acquire_fail=True),0); self.assert_no_mutation()
        self.assertTrue(self.calls_for('504h'), self.logs)
        self.assertIn('exit=9', self.logs)
        self.assertFalse(self.calls_for('import_certificate.py'))

    def test_validation_failure(self):
        with (self.work/'config.sh').open('a') as f: f.write('TS_HOSTNAME="wrong.example.test"\n')
        self.assertNotEqual(self.run_flow(),0); self.assert_no_mutation()
        self.assertIn('Certificate validation failed', self.logs)
        self.assertFalse(self.calls_for('import_certificate.py'))

    def test_import_failure(self):
        self.assertNotEqual(self.run_flow(import_fail=True),0); self.assert_no_mutation()
        self.assertTrue(self.calls_for('import_certificate.py'), self.logs)

    def test_invalid_import_id(self):
        self.assertNotEqual(self.run_flow(import_id=0),0); self.assert_no_mutation()
        self.assertIn('could not find imported certificate', self.logs)

    def test_invalid_ui_port(self):
        self.assertNotEqual(self.run_flow(port=0),0); self.assert_no_mutation()
        self.assertTrue(self.calls_for('system.general.config'), self.logs)

    def test_update_failure(self):
        self.assertNotEqual(self.run_flow(update_fail=True),0); self.assert_no_confirmation_or_cleanup()
        self.assertTrue(self.calls_for('system.general.update'), self.logs)

    def test_update_failure_after_save_never_retries_or_cleans_up(self):
        self.set_cleanup(1)
        self.assertEqual(self.run_flow(update_fail_after_save=True), 4, self.logs)
        self.assertEqual(self.result_state['active'], 43)
        self.assertIsNone(self.result_state['pending'])
        self.assertEqual(len(self.calls_for('system.general.update')), 1, self.logs)
        self.assert_no_confirmation_or_cleanup()
        self.assertFalse(self.calls_for('certificate.query'), self.logs)
        self.assertIn('state may have changed', self.logs)
        self.assertIn('configured ID and rollback countdown', self.logs)

    def test_retry_then_confirm(self):
        rc=self.run_flow(fail_first=1); self.assertEqual(rc,0,self.logs)
        self.assertGreaterEqual(len(self.calls_for('verify_ui_certificate.py')),2)
        self.assertEqual(len(self.calls_for('system.general.checkin')),1)

    def test_live_tls_failure_leaves_rollback_pending(self):
        self.assertNotEqual(self.run_flow(tls_fail=True),0); self.assert_no_confirmation_or_cleanup()
        self.assertIsNotNone(self.result_state['pending']); self.assertEqual(len(self.result_state['certs']),6)

    def test_unchanged_wrong_tls(self):
        self.assertNotEqual(self.run_flow(active=43,tls_fail=True),0); self.assert_no_mutation()
        self.assertTrue(self.calls_for('verify_ui_certificate.py'), self.logs)

    def test_ui_changes_during_verification(self):
        self.assertNotEqual(self.run_flow(change_after_verify=True),0); self.assert_no_confirmation_or_cleanup()
        self.assertIn('UI configuration changed unexpectedly', self.logs)

    def test_confirmation_window_too_short(self):
        self.assertNotEqual(self.run_flow(confirmation_window=10),0); self.assert_no_confirmation_or_cleanup()
        self.assertIn('No safe confirmation window remains', self.logs)

    def test_rollback_no_longer_pending(self):
        self.assertNotEqual(self.run_flow(expire_after_verify=True),0); self.assert_no_confirmation_or_cleanup()
        self.assertIn('No safe confirmation window remains', self.logs)

    def test_checkin_failure(self):
        self.assertNotEqual(self.run_flow(checkin_fail=True),0); self.assertFalse(self.calls_for('certificate.delete'))
        self.assertTrue(self.calls_for('system.general.checkin'), self.logs)

    def test_delete_failure_nonfatal(self):
        self.set_cleanup(1)
        rc=self.run_flow(delete_fail=True); self.assertEqual(rc,0,self.logs)
        self.assertEqual(len(self.result_state['certs']),6); self.assertIn('Failed to delete certificate',self.logs)


if __name__ == '__main__': unittest.main()
