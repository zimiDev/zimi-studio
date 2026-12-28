"""Static deployment checks and the start.sh exposure gate. Docker runtime is NOT exercised."""
import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('security_check', ROOT / 'scripts/security_check.py')
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def read(name):
    return (ROOT / name).read_text(encoding='utf-8')


class Static(unittest.TestCase):
    def test_repository_passes(self):
        self.assertEqual(check.run_all(ROOT), [])

    def test_compose_violations_are_detected(self):
        good = read('compose.yaml')
        for old, new, expected in (
                ('"127.0.0.1:8765:8765"', '"8765:8765"', 'loopback'),
                ('- ./input:/app/input\n', '- /var/run/docker.sock:/var/run/docker.sock\n', 'socket'),
                ('- ./library:/app/library\n', '- ~/.claude:/app/claude\n', 'unexpected volume'),
                ('cap_drop: [ALL]', 'cap_drop: []', 'cap_drop'),
                ('read_only: true', 'read_only: false', 'read_only'),
                ('enable_ip_masquerade: "false"', 'enable_ip_masquerade: "true"', 'outbound NAT'),
                ('user: "1000:1000"', 'user: "0:0"', 'non-root')):
            with self.subTest(new=new):
                self.assertIn(old, good)
                self.assertTrue(any(expected in p for p in check.check_compose(good.replace(old, new))))

    def test_compose_shape(self):
        text = read('compose.yaml')
        self.assertIn('network_mode: none', text)
        self.assertNotRegex(check._strip_comments(text), r'internal:\s*true')
        self.assertNotIn('0.0.0.0', text)

    def test_dockerfile(self):
        text = read('Dockerfile')
        self.assertEqual(check.check_dockerfile(text), [])
        self.assertIn('/api/health', text)
        self.assertTrue(check.check_dockerfile(text.replace('USER 1000:1000', 'USER root')))
        self.assertTrue(check.check_dockerfile(text + '\nCOPY .claude .claude\n'))

    def test_secret_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'a.txt').write_text('sk-' + 'ant-' + 'x' * 30)
            (root / 'b.pem').write_text('-----BEGIN ' + 'PRIVATE KEY-----')
            (root / 'tests/fixtures').mkdir(parents=True)
            (root / 'tests/fixtures/c').write_text('AKIA' + 'A' * 16)
            found = check.scan_secrets(root)
        self.assertEqual(len(found), 2, found)


class StartScript(unittest.TestCase):
    def start(self, *args, **env):
        base = {k: v for k, v in os.environ.items() if not k.startswith('ZIMI_')}
        return subprocess.run(['sh', str(ROOT / 'start.sh'), '--dry-run', *args], capture_output=True, text=True,
                              env={**base, **env}, timeout=20)

    def test_default_is_loopback_even_with_container_env(self):
        r = self.start(ZIMI_CONTAINER='1', ZIMI_ALLOW_LAN='1')
        self.assertEqual((r.returncode, r.stdout.strip()), (0, 'bind=127.0.0.1 port=8765'))

    def test_non_loopback_needs_both_opt_ins(self):
        for args, env in ((('--expose',), {}), (('--host', '0.0.0.0'), {'ZIMI_ALLOW_LAN': '1'}),
                          (('--host', '192.168.1.5', '--expose'), {'ZIMI_ALLOW_LAN': '0'}),
                          (('--host', '127.0.0.1.example'), {})):
            with self.subTest(args=args, env=env):
                r = self.start(*args, **env)
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertNotIn('bind=', r.stdout)
        r = self.start('--expose', ZIMI_ALLOW_LAN='1')
        self.assertEqual(r.stdout.strip(), 'bind=0.0.0.0 port=8765')
        self.assertIn('WARNING', r.stderr)

    def test_bad_arguments(self):
        for args in (('--port', 'x'), ('--port', '70000'), ('--nope',)):
            self.assertEqual(self.start(*args).returncode, 2)


if __name__ == '__main__':
    unittest.main()
