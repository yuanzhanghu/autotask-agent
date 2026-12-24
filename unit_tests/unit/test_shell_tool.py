"""Tests for tools/shell.py."""
import os
import re
import sys
import importlib.util
import tempfile
import shutil
import unittest
import subprocess
import signal
from unittest.mock import Mock, patch, MagicMock


def _load_shell_module():
    here = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(os.path.dirname(here))
    path = os.path.join(project_root, 'tools', 'shell.py')
    spec = importlib.util.spec_from_file_location('shell_tool_under_test', path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['shell_tool_under_test'] = mod
    spec.loader.exec_module(mod)
    return mod


shell_mod = _load_shell_module()


class TestShellTool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.logger = Mock()
        self.ctx = {'logger': self.logger}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_basic_command_success(self):
        r = shell_mod.execute({'command': 'echo hi', 'workdir': self.tmp}, self.ctx)
        self.assertEqual(r['status'], 'success')
        self.assertIn('hi', r['output'])
        self.assertEqual(r['returncode'], 0)

    def test_command_failure_nonzero_returncode(self):
        r = shell_mod.execute({'command': 'false', 'workdir': self.tmp}, self.ctx)
        self.assertEqual(r['status'], 'success')
        self.assertNotEqual(r['returncode'], 0)

    def test_blacklist_rm_rf_root(self):
        r = shell_mod.execute({'command': 'rm -rf /', 'workdir': self.tmp}, self.ctx)
        self.assertEqual(r['status'], 'error')
        self.assertIn('Blocked unsafe', r['message'])

    def test_blacklist_mkfs(self):
        r = shell_mod.execute({'command': 'mkfs.ext4 /dev/null', 'workdir': self.tmp}, self.ctx)
        self.assertEqual(r['status'], 'error')

    def test_blacklist_dev_redirect(self):
        r = shell_mod.execute({'command': 'echo x > /dev/sda', 'workdir': self.tmp}, self.ctx)
        self.assertEqual(r['status'], 'error')

    def test_blacklist_session_killers(self):
        # Commands that SIGKILL the systemd --user manager and tear down the
        # whole login session (presents to the user as a "reboot"). Each must
        # be blocked before execution.
        killers = [
            'kill -9 -1',
            'kill -1',
            'pkill -9 -u alice',
            'killall -9 python3',
            'sudo reboot',
            'shutdown -h now',
            'poweroff',
            'loginctl terminate-user alice',
            'systemctl --user exit',
            'systemctl stop user@1000.service',
        ]
        for cmd in killers:
            r = shell_mod.execute({'command': cmd, 'workdir': self.tmp}, self.ctx)
            self.assertEqual(r['status'], 'error', f'should block: {cmd}')
            self.assertIn('Blocked unsafe', r['message'], f'should block: {cmd}')

    def test_blacklist_allows_normal_kill(self):
        # A targeted kill of a single pid must NOT be blocked by the session-killer
        # rules (it should reach execution and fail/succeed normally).
        proc = MagicMock(returncode=0)
        proc.communicate.return_value = ('', '')
        with patch('subprocess.Popen', return_value=proc):
            for cmd in ['kill 12345', 'kill -9 12345', 'pkill -f myscript.py']:
                r = shell_mod.execute({'command': cmd, 'workdir': self.tmp}, self.ctx)
                self.assertNotIn('Blocked unsafe', r.get('message', ''), f'should NOT block: {cmd}')

    def test_nonexistent_workdir_is_an_error(self):
        r = shell_mod.execute({'command': 'pwd', 'workdir': '/nonexistent/path/xyz'}, self.ctx)
        self.assertEqual(r['status'], 'error')
        self.assertIn('does not exist', r['message'])

    def test_truncate_long_output(self):
        # The start and end stay visible; the full text is in the named file
        cmd = "python3 -c \"print('START' + 'a' * 20000 + 'END')\""
        with patch('tempfile.tempdir', self.tmp):
            r = shell_mod.execute({'command': cmd, 'workdir': self.tmp}, self.ctx)
        self.assertTrue(r['output'].startswith('START'))
        self.assertTrue(r['output'].endswith('END\n'))
        self.assertLess(len(r['output']), 10300)
        path = re.search(r'full output in (\S+)', r['output']).group(1)
        with open(path) as f:
            self.assertEqual(f.read(), 'START' + 'a' * 20000 + 'END\n')

    def test_unsaved_full_output_keeps_the_result(self):
        cmd = "python3 -c \"print('START' + 'a' * 20000 + 'END')\""
        with patch('tempfile.tempdir', os.path.join(self.tmp, 'missing')):
            r = shell_mod.execute({'command': cmd, 'workdir': self.tmp}, self.ctx)
        self.assertEqual((r['status'], r['returncode']), ('success', 0))
        self.assertTrue(r['output'].startswith('START'))
        self.assertIn('not saved', r['output'])

    def test_output_at_limit_is_unchanged(self):
        cmd = "python3 -c \"print('a' * 9999)\""
        r = shell_mod.execute({'command': cmd, 'workdir': self.tmp}, self.ctx)
        self.assertEqual(r['output'], 'a' * 9999 + '\n')

    def test_timeout(self):
        # NOTE: os.killpg / os.getpgid MUST be patched here. If left real, a
        # MagicMock proc.pid coerces to 1 via __index__, so the real code would
        # call os.killpg(1) == kill(-1) and SIGKILL every process of this user,
        # tearing down the whole login session mid-test.
        proc = MagicMock()
        proc.pid = 4242
        proc.communicate.side_effect = subprocess.TimeoutExpired(cmd='sleep', timeout=shell_mod.COMMAND_TIMEOUT)
        with patch('subprocess.Popen', return_value=proc), \
                patch('os.getpgid', return_value=4242), \
                patch('os.killpg') as mkillpg:
            r = shell_mod.execute({'command': 'sleep 999', 'workdir': self.tmp}, self.ctx)
            self.assertEqual(r['status'], 'error')
            self.assertIn('timed out', r['message'])
            # On timeout we kill the child's OWN process group (pid==pgid here).
            mkillpg.assert_called_once_with(4242, signal.SIGKILL)

    def test_timeout_never_broadcast_kills(self):
        # Regression guard for the session-wide kill bug: if getpgid resolves to
        # <=1, os.killpg must NOT be called (os.killpg(1) == kill(-1) would
        # SIGKILL the entire user session, incl. systemd --user -> re-login).
        proc = MagicMock()
        proc.pid = 0
        proc.communicate.side_effect = subprocess.TimeoutExpired(cmd='x', timeout=1)
        with patch('subprocess.Popen', return_value=proc), \
                patch('os.getpgid', return_value=1), \
                patch('os.killpg') as mkillpg:
            r = shell_mod.execute({'command': 'sleep 999', 'workdir': self.tmp}, self.ctx)
            self.assertEqual(r['status'], 'error')
            mkillpg.assert_not_called()

    def test_timeout_cleanup_errors_swallowed(self):
        # Both cleanup steps may fail (process/pgid already gone). Errors must be
        # swallowed and the timeout error still returned. Covers the except paths.
        proc = MagicMock()
        proc.pid = 4242
        proc.communicate.side_effect = subprocess.TimeoutExpired(cmd='x', timeout=1)
        proc.wait.side_effect = RuntimeError('already gone')
        with patch('subprocess.Popen', return_value=proc), \
                patch('os.getpgid', side_effect=ProcessLookupError('no pgid')), \
                patch('os.killpg') as mkillpg:
            r = shell_mod.execute({'command': 'sleep 999', 'workdir': self.tmp}, self.ctx)
        self.assertEqual(r['status'], 'error')
        self.assertIn('timed out', r['message'])
        mkillpg.assert_not_called()  # getpgid raised before killpg could run

    def test_generic_exception_handled(self):
        with patch('subprocess.Popen', side_effect=RuntimeError('boom')):
            r = shell_mod.execute({'command': 'true', 'workdir': self.tmp}, self.ctx)
            self.assertEqual(r['status'], 'error')
            self.assertIn('Execution failed', r['message'])

    def test_sudo_enabled_no_password(self):
        ctx = {'logger': self.logger, 'sudo_enabled': True, 'sudo_password': None}
        r = shell_mod.execute({'command': 'sudo ls', 'workdir': self.tmp}, ctx)
        self.assertEqual(r['status'], 'error')
        self.assertIn('no sudo password', r['message'])

    def test_sudo_enabled_user_rejects(self):
        ctx = {'logger': self.logger, 'sudo_enabled': True, 'sudo_password': 'pw'}
        with patch('builtins.input', return_value='n'):
            with self.assertRaises(shell_mod.SudoRejectedError):
                shell_mod.execute({'command': 'sudo ls', 'workdir': self.tmp}, ctx)
        self.logger.info.assert_called()

    def test_sudo_enabled_user_accepts_rewrites_command(self):
        ctx = {'logger': self.logger, 'sudo_enabled': True, 'sudo_password': 'pw'}
        captured = {}

        def fake_run(cmd, **kwargs):
            captured['cmd'] = cmd
            captured['env'] = kwargs.get('env')
            r = MagicMock()
            r.communicate.return_value = ('ok', '')
            r.returncode = 0
            return r

        with patch('builtins.input', return_value='y'), patch('subprocess.Popen', side_effect=fake_run):
            r = shell_mod.execute({'command': 'sudo -S apt update', 'workdir': self.tmp}, ctx)
        self.assertEqual(r['status'], 'success')
        self.assertIn('sudo -A', captured['cmd'])
        # SUDO_ASKPASS env should be set
        self.assertIn('SUDO_ASKPASS', captured['env'])
        # askpass file should be cleaned up
        self.assertFalse(os.path.exists(captured['env']['SUDO_ASKPASS']))

    def test_sudo_disabled_passes_through(self):
        # sudo not enabled — command runs as-is (will likely error without password, but we mock)
        ctx = {'logger': self.logger, 'sudo_enabled': False}
        with patch('subprocess.Popen') as mrun:
            proc = MagicMock(returncode=0)
            proc.communicate.return_value = ('', '')
            mrun.return_value = proc
            r = shell_mod.execute({'command': 'sudo ls', 'workdir': self.tmp}, ctx)
            cmd_actual = mrun.call_args[0][0]
            self.assertEqual(cmd_actual, 'sudo ls')  # unchanged
        self.assertEqual(r['status'], 'success')


class TestDevNull(unittest.TestCase):
    def test_dev_null_is_allowed(self):
        for command in ('ls /nonexistent 2>/dev/null; echo ok', 'echo x > /dev/null && echo ok', 'sh -c "echo x >/dev/null"; echo ok'):
            result = shell_mod.execute({'command': command, 'workdir': '.'}, {})
            self.assertEqual(result.get('output'), 'ok\n', command)

    def test_other_devices_stay_blocked(self):
        # Only the pattern is checked: these must never reach a shell
        for command in ('echo x > /dev/sda', 'echo x >/dev/nullx', 'echo x > /dev/null/../sda', 'a 2>/dev/null; b >/dev/sda'):
            self.assertTrue(any(p.search(command) for p in shell_mod.BLACKLIST_PATTERNS), command)


if __name__ == '__main__':
    unittest.main()
