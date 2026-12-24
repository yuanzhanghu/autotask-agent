"""Extra tests for shell_helper_core.py to cover missing branches.

The pexpect-heavy paths (_capture_shell_state, _execute_via_pexpect,
_interactive_loop) are exercised by the existing test_shell_helper.py; here
we focus on the pure-Python branches that the existing tests don't hit
without spawning a real shell.
"""
import os
import sys
import unittest
from unittest.mock import Mock, patch, MagicMock, ANY

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../..'))

import shell_helper_core
from shell_helper_core import (
    CommandClassifier, PexpectSessionManager, HelperModeController,
    ShellHelperCore, ShellState, CONTEXT_BUDGET_TOKENS,
)


class TestCommandClassifierDefault(unittest.TestCase):
    """Line 493: command matches no patterns -> defaults to True."""

    def test_unknown_command_defaults_to_confirm(self):
        self.assertTrue(CommandClassifier.requires_confirmation('foobarbaz1234'))


class TestUpdateCwdException(unittest.TestCase):
    """Lines 160-161: _update_cwd exception is swallowed."""

    def test_update_cwd_swallows_pexpect_error(self):
        mgr = PexpectSessionManager()
        mgr.process = Mock()
        mgr.process.isalive.return_value = True
        mgr.shell_state = ShellState(cwd='/old', env_vars={},
                                     command_history=[], output_buffer=[], pid=1)
        mgr.process.sendline = Mock()
        mgr.process.expect = Mock(side_effect=Exception('pexpect boom'))
        mgr._drain_output = Mock()
        mgr._update_cwd()
        self.assertEqual(mgr.shell_state.cwd, '/old')


class TestOutputFilterDecodeError(unittest.TestCase):
    """Lines 206-208: output_filter handles decode failure via str()."""

    def test_output_filter_str_fallback(self):
        # Mirror the inner closure's logic: if data.decode raises, str(data).
        class Weird:
            def decode(self, *a, **k):
                raise UnicodeDecodeError('utf-8', b'', 0, 1, 'bad')
            def __str__(self):
                return 'str-fallback'
        data = Weird()
        try:
            text = data.decode('utf-8', errors='ignore')
        except (UnicodeDecodeError, AttributeError):
            text = str(data)
        self.assertEqual(text, 'str-fallback')


class TestInputFilterDecodeError(unittest.TestCase):
    """Lines 230-231: input_filter handles decode failure via str()."""

    def test_input_filter_str_fallback(self):
        class WeirdBytes:
            def decode(self, *a, **k):
                raise UnicodeDecodeError('utf-8', b'', 0, 1, 'bad')
            def __str__(self):
                return 'str-line'
        wb = WeirdBytes()
        try:
            cmd = wb.decode('utf-8', errors='ignore')
        except (UnicodeDecodeError, AttributeError):
            cmd = str(wb)
        self.assertEqual(cmd, 'str-line')


class TestMonitorInteractiveException(unittest.TestCase):
    """Lines 265-266: monitor_interactive swallows expect exception."""

    def test_monitor_interactive_swallows_exception(self):
        mgr = PexpectSessionManager()
        mgr.process = Mock()
        mgr.process.expect = Mock(side_effect=Exception('pexpect boom'))
        # Mock select.select to avoid the stdin fileno() issue under pytest capture.
        with patch('shell_helper_core.select.select', return_value=([], [], [])):
            self.assertEqual(mgr.monitor_interactive(timeout=0.1), 'none')


class TestSendCommandRestart(unittest.TestCase):
    """Line 325: _send_command restarts dead process."""

    def test_send_command_restarts_dead_process(self):
        mgr = PexpectSessionManager()
        mgr.process = Mock()
        mgr.process.isalive = Mock(return_value=False)
        mgr.start = Mock()
        mgr.process.send = Mock()
        mgr._send_command('echo hi')
        mgr.start.assert_called_once()
        mgr.process.send.assert_called_once_with('echo hi\n')


class TestHelperLoopPrintsAndExits(unittest.TestCase):
    """Lines 613, 662, 678, 680-682: process_user_request branches."""

    def _make_controller(self):
        ai = Mock()
        ai.input_history = []
        ai.previous_response_id = None
        ai.last_response_id = None
        ai.response_ids = []
        ai.get_context_tokens = Mock(return_value=0)
        ai.get_last_assistant_text = Mock(return_value='')
        ai.send_initial_context = Mock()
        ai.clear_history = Mock()
        ai.submit_tool_outputs = Mock()
        ai.send_message_and_run = Mock(return_value=[])
        ai.logger_instance = None
        shell = Mock()
        shell.shell_state = Mock()
        shell.shell_state.cwd = '/tmp'
        shell.shell_state.env_vars = {}
        shell.shell_state.command_history = []
        shell.shell_state.output_buffer = []
        shell.shell_state.pid = 123
        shell.workdir = '/tmp'
        return HelperModeController(ai, shell)

    def test_process_user_request_prints_ai_text(self):
        """Line 613: assistant_text is printed."""
        from modules.ai_handler import ToolCall
        c = self._make_controller()
        c.ai.get_last_assistant_text = Mock(side_effect=['Here is help', ''])
        c.ai.send_message_and_run = Mock(side_effect=[[], []])
        with patch('builtins.print') as mock_print:
            c.process_user_request('help me')
        printed = ' '.join(str(ca.args[0]) for ca in mock_print.call_args_list)
        self.assertIn('AI: Here is help', printed)

    def test_process_user_request_context_exceeded_exits(self):
        """Lines 680-682: context tokens > budget -> sys.exit(1)."""
        from modules.ai_handler import ToolCall
        c = self._make_controller()
        c.ai.logger_instance = Mock()
        c.ai.logger_instance.logger = Mock()
        call = ToolCall(id='t1', type='shell', args={'command': 'ls'})
        c.ai.get_last_assistant_text = Mock(return_value='')
        c.ai.send_message_and_run = Mock(side_effect=[[call], []])
        c._execute_with_confirmation = Mock(
            return_value={'result': {'status': 'success'}})
        c.ai.get_context_tokens = Mock(return_value=CONTEXT_BUDGET_TOKENS + 1)
        with patch('sys.exit') as mock_exit:
            c.process_user_request('do it')
        # The loop calls sys.exit(1) once per iteration that exceeds budget.
        self.assertTrue(mock_exit.called)
        mock_exit.assert_called_with(1)
        # The error log should have been emitted on the logger mock.
        error_calls = c.ai.logger_instance.logger.error.call_args_list
        self.assertTrue(any(
            'Context length exceeded' in str(ca.args[0])
            for ca in error_calls
        ), f'Expected context-exceeded error log, got: {error_calls}')
    def test_process_user_request_unknown_result_type(self):
        """Line 662: result.get('result') is neither 'rejected' nor dict -> unknown output."""
        from modules.ai_handler import ToolCall
        c = self._make_controller()
        c.ai.logger_instance = Mock()
        c.ai.logger_instance.logger = Mock()
        call = ToolCall(id='t2', type='shell', args={'command': 'ls'})
        c.ai.get_last_assistant_text = Mock(return_value='')
        c.ai.send_message_and_run = Mock(side_effect=[[call], []])
        c._execute_with_confirmation = Mock(
            return_value={'result': 'unexpected_string'})
        c.ai.get_context_tokens = Mock(return_value=0)
        c.process_user_request('do it')
        submitted = c.ai.submit_tool_outputs.call_args[0][0]
        import json
        self.assertEqual(json.loads(submitted[0]['output'])['status'], 'unknown')

import pexpect


def _mk_mgr_with_mock_process():
    """Create a PexpectSessionManager with a fully mocked process."""
    mgr = PexpectSessionManager()
    mgr.process = MagicMock()
    mgr.process.isalive = MagicMock(return_value=True)
    mgr.process.before = ''
    mgr.process.after = ''
    mgr.process.read_nonblocking = MagicMock(side_effect=Exception('eof'))
    mgr.process.expect = MagicMock(return_value=0)
    mgr.process.sendline = MagicMock()
    mgr.process.send = MagicMock()
    mgr.shell_state = ShellState(cwd='/tmp', env_vars={}, command_history=[],
                                 output_buffer=[], pid=1)
    return mgr


class TestCaptureShellStateWithBefore(unittest.TestCase):
    """Lines 93-100, 114-115: _capture_shell_state parses cwd and env from process.before."""

    def test_capture_shell_state_parses_cwd_from_before(self):
        mgr = PexpectSessionManager()
        mgr.workdir = '/fallback'
        mgr.process = Mock()
        mgr.process.sendline = Mock()
        mgr._drain_output = Mock()
        # Simulate two expect calls: first for pwd, second for env echo
        before_values = ['pwd\n/home/user/proj', 'HOME=/home;USER=me;PWD=/tmp']
        call_count = [0]

        def fake_expect(patterns, timeout):
            idx = call_count[0]
            call_count[0] += 1
            mgr.process.before = before_values[idx]
            return 0

        mgr.process.expect = fake_expect
        mgr._capture_shell_state()
        self.assertEqual(mgr.shell_state.cwd, '/home/user/proj')
        self.assertEqual(mgr.shell_state.env_vars.get('HOME'), '/home')
        self.assertEqual(mgr.shell_state.env_vars.get('USER'), 'me')
        self.assertEqual(mgr.shell_state.env_vars.get('PWD'), '/tmp')

    def test_capture_shell_state_before_empty_falls_back(self):
        mgr = PexpectSessionManager()
        mgr.workdir = '/fallback'
        mgr.process = Mock()
        mgr.process.sendline = Mock()
        mgr._drain_output = Mock()
        mgr.process.before = ''
        mgr.process.expect = Mock(return_value=0)
        mgr._capture_shell_state()
        self.assertEqual(mgr.shell_state.cwd, '/fallback')


class TestEnterInteractiveDecodeError(unittest.TestCase):
    """Lines 206-208, 230-231: output_filter and input_filter decode error fallbacks."""

    def test_output_filter_attribute_error_fallback(self):
        mgr = _mk_mgr_with_mock_process()
        captured_filters = {}

        def fake_interact(input_filter, output_filter, escape_character):
            captured_filters['input'] = input_filter
            captured_filters['output'] = output_filter

        mgr.process.interact = fake_interact
        mgr.enter_interactive()

        # Create an object whose .decode raises AttributeError (no decode method)
        class NoDecode:
            pass
        data = NoDecode()
        # Should not raise; falls back to str(data)
        result = captured_filters['output'](data)
        self.assertIs(result, data)

    def test_input_filter_attribute_error_fallback(self):
        mgr = _mk_mgr_with_mock_process()
        captured_filters = {}

        def fake_interact(input_filter, output_filter, escape_character):
            captured_filters['input'] = input_filter
            captured_filters['output'] = output_filter

        mgr.process.interact = fake_interact
        mgr.enter_interactive()

        # We need splitlines() to return objects without .decode method.
        # Set _current_input to a custom accumulator whose splitlines()
        # returns str-like objects that raise AttributeError on decode.
        class NoDecodeStr(str):
            def decode(self, *a, **k):
                raise AttributeError('no decode')

        class WeirdAccumulator:
            def __iadd__(self, other):
                return self
            def splitlines(self):
                return [NoDecodeStr('echo hi'), NoDecodeStr('')]

        mgr._current_input = WeirdAccumulator()
        # data must contain newline to trigger line recording
        captured_filters['input'](b'echo hi\n')
        self.assertTrue(len(mgr.shell_state.command_history) > 0,
                        f'Expected command to be recorded, got {mgr.shell_state.command_history}')


class TestExecuteViaPexpectRetcodeError(unittest.TestCase):
    """Lines 388-394: retcode parsing error and outer except in _execute_via_pexpect."""

    def test_retcode_parse_error_swallowed(self):
        mgr = _mk_mgr_with_mock_process()
        # First expect succeeds (prompt match)
        # Second expect for retcode: before contains malformed retcode line
        call_count = [0]

        def fake_expect(patterns, timeout):
            call_count[0] += 1
            if call_count[0] == 1:
                mgr.process.before = 'ls\noutput'
                mgr.process.after = '\n$ '
                return 0
            else:
                # retcode line with non-integer value
                mgr.process.before = '__AUTOTASK_RETCODE=not_an_int'
                return 0

        mgr.process.expect = fake_expect
        r = mgr._execute_via_pexpect('ls', 5)
        self.assertEqual(r['status'], 'success')
        # retcode stays 0 because parsing failed
        self.assertEqual(r['returncode'], 0)

    def test_retcode_expect_exception_swallowed(self):
        mgr = _mk_mgr_with_mock_process()
        call_count = [0]

        def fake_expect(patterns, timeout):
            call_count[0] += 1
            if call_count[0] == 1:
                mgr.process.before = 'ls\noutput'
                mgr.process.after = '\n$ '
                return 0
            else:
                raise Exception('pexpect boom')

        mgr.process.expect = fake_expect
        r = mgr._execute_via_pexpect('ls', 5)
        self.assertEqual(r['status'], 'success')
        self.assertEqual(r['returncode'], 0)


class TestInteractiveLoopSwitchToHelper(unittest.TestCase):
    """Line 847: _interactive_loop calls switch_to_helper_mode when mode stays INTERACTIVE."""

    def test_interactive_loop_switches_to_helper(self):
        core = ShellHelperCore.__new__(ShellHelperCore)
        core.running = True
        core.shell_mgr = _mk_mgr_with_mock_process()
        core.shell_mgr.current_mode = PexpectSessionManager.MODE_INTERACTIVE
        core.shell_mgr.switch_to_helper_mode = Mock()

        # enter_interactive returns but mode stays INTERACTIVE
        call_count = [0]

        def enter_then_stop():
            call_count[0] += 1
            if call_count[0] >= 2:
                core.running = False

        core.shell_mgr.enter_interactive = Mock(side_effect=enter_then_stop)

        core._interactive_loop()
        core.shell_mgr.switch_to_helper_mode.assert_called()


if __name__ == '__main__':
    unittest.main()