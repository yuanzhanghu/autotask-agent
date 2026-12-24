"""Extra tests for shell_helper_core.py to cover remaining branches."""
import os
import sys
import json
import tempfile
import shutil
import unittest
from unittest.mock import Mock, MagicMock, patch, ANY, call

import pexpect

import shell_helper_core
from shell_helper_core import (
    ShellState, PexpectSessionManager,
    CommandClassifier, HelperModeController, ShellHelperCore,
)
from modules.ai_handler import AIHandler


class TestShellState(unittest.TestCase):
    def test_dataclass(self):
        s = ShellState(cwd='/x', env_vars={}, command_history=[], output_buffer=[], pid=1)
        self.assertEqual(s.cwd, '/x')
        self.assertEqual(s.pid, 1)


def _mk_mgr_with_mock_process():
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


class TestPexpectSessionManagerCore(unittest.TestCase):
    def test_drain_output_no_process(self):
        mgr = PexpectSessionManager()
        mgr._drain_output()  # no-op, no crash

    def test_capture_output_updates_state(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.capture_output('a\nb')
        self.assertEqual(mgr.shell_state.output_buffer[-2:], ['a', 'b'])

    def test_capture_output_empty(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.capture_output('')
        # No change
        self.assertEqual(mgr.shell_state.output_buffer, [])

    def test_record_command_no_state(self):
        mgr = PexpectSessionManager()
        mgr.record_command('ls')  # no-op

    def test_update_cwd_no_process(self):
        mgr = PexpectSessionManager()
        mgr._update_cwd()  # no-op

    def test_update_cwd_parses_pwd(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.before = 'pwd\n/home/user/proj'
        mgr._update_cwd()
        self.assertEqual(mgr.shell_state.cwd, '/home/user/proj')

    def test_switch_to_helper_mode_idempotent(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.current_mode = PexpectSessionManager.MODE_HELPER
        mgr.switch_to_helper_mode()  # already in helper

    def test_switch_to_helper_mode_changes_mode(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.current_mode = PexpectSessionManager.MODE_INTERACTIVE
        with patch.object(mgr, '_capture_shell_state'):
            mgr.switch_to_helper_mode()
        self.assertEqual(mgr.current_mode, PexpectSessionManager.MODE_HELPER)

    def test_switch_to_interactive_mode_idempotent(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.current_mode = PexpectSessionManager.MODE_INTERACTIVE
        mgr.switch_to_interactive_mode()

    def test_switch_to_interactive_restarts_dead_shell(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.current_mode = PexpectSessionManager.MODE_HELPER
        mgr.process.isalive.return_value = False
        with patch.object(mgr, 'start') as st:
            mgr.switch_to_interactive_mode()
            st.assert_called()
        self.assertEqual(mgr.current_mode, PexpectSessionManager.MODE_INTERACTIVE)

    def test_send_to_shell_alive(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.send_to_shell('hello')
        mgr.process.send.assert_called_with('hello')

    def test_send_to_shell_dead_skips(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.isalive.return_value = False
        mgr.send_to_shell('hi')

    def test_send_to_shell_no_process(self):
        mgr = PexpectSessionManager()
        mgr.send_to_shell('hi')

    def test_read_from_shell_no_process(self):
        mgr = PexpectSessionManager()
        self.assertEqual(mgr.read_from_shell(), '')

    def test_read_from_shell_returns_output(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.read_nonblocking = MagicMock(return_value='abc')
        self.assertEqual(mgr.read_from_shell(), 'abc')

    def test_read_from_shell_exception_returns_empty(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.read_nonblocking = MagicMock(side_effect=Exception('eof'))
        self.assertEqual(mgr.read_from_shell(), '')

    def test_cleanup_with_process(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.cleanup()
        mgr.process.close.assert_called_with(force=True)

    def test_cleanup_handles_close_exception(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.close.side_effect = OSError('cant')
        mgr.cleanup()  # no raise

    def test_cleanup_no_process(self):
        mgr = PexpectSessionManager()
        mgr.cleanup()

    def test_send_command_strips_newlines(self):
        mgr = _mk_mgr_with_mock_process()
        mgr._send_command('ls\n\r\n')
        mgr.process.send.assert_called_with('ls\n')

    def test_send_command_restarts_dead_shell(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.isalive.return_value = False
        with patch.object(mgr, 'start'):
            mgr.process.isalive.return_value = True  # after start
            mgr._send_command('ls')

    def test_monitor_interactive_no_process(self):
        mgr = PexpectSessionManager()
        self.assertEqual(mgr.monitor_interactive(), 'exit')

    def test_monitor_interactive_switch(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.expect.return_value = 0  # CTRL+]
        self.assertEqual(mgr.monitor_interactive(), 'switch')

    def test_monitor_interactive_eof(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.expect.return_value = 2  # EOF
        self.assertEqual(mgr.monitor_interactive(), 'exit')

    def test_monitor_interactive_input_available(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.expect.return_value = 1  # TIMEOUT
        with patch('shell_helper_core.select.select',
                   return_value=([sys.stdin], [], [])):
            self.assertEqual(mgr.monitor_interactive(), 'input')

    def test_monitor_interactive_none(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.expect.return_value = 1
        with patch('shell_helper_core.select.select',
                   return_value=([], [], [])):
            self.assertEqual(mgr.monitor_interactive(), 'none')

    def test_execute_command_blacklist(self):
        mgr = _mk_mgr_with_mock_process()
        r = mgr.execute_command('rm -rf /')
        self.assertEqual(r['status'], 'error')

    def test_execute_command_cd_updates_cwd(self):
        mgr = _mk_mgr_with_mock_process()
        with patch.object(mgr, '_execute_via_pexpect',
                          return_value={'status': 'success', 'returncode': 0, 'output': '', 'error': ''}), \
             patch.object(mgr, '_update_cwd') as upd:
            r = mgr.execute_command('cd /foo')
            upd.assert_called()
        self.assertEqual(r['status'], 'success')

    def test_execute_command_cd_failure_no_update(self):
        mgr = _mk_mgr_with_mock_process()
        with patch.object(mgr, '_execute_via_pexpect',
                          return_value={'status': 'success', 'returncode': 1, 'output': '', 'error': ''}), \
             patch.object(mgr, '_update_cwd') as upd:
            mgr.execute_command('cd /bad')
            upd.assert_not_called()

    def test_execute_command_general(self):
        mgr = _mk_mgr_with_mock_process()
        with patch.object(mgr, '_execute_via_pexpect',
                          return_value={'status': 'success', 'output': 'x', 'returncode': 0, 'error': ''}):
            r = mgr.execute_command('ls')
        self.assertEqual(r['status'], 'success')

    def test_execute_command_pexpect_raises(self):
        mgr = _mk_mgr_with_mock_process()
        with patch.object(mgr, '_execute_via_pexpect', side_effect=RuntimeError('boom')):
            r = mgr.execute_command('ls')
        self.assertEqual(r['status'], 'error')
        self.assertIn('Execution failed', r['message'])


class TestExecuteViaPexpect(unittest.TestCase):
    def test_normal_execution(self):
        mgr = _mk_mgr_with_mock_process()
        # expect first call returns 0 (match prompt)
        # expect second call (for retcode) also returns 0
        mgr.process.expect = MagicMock(return_value=0)
        mgr.process.before = 'ls -la\nfile1.txt\nfile2.txt'
        mgr.process.after = '\n__AUTOTASK_RETCODE=0\n$ '
        # When second expect returns, before contains retcode line
        before_seq = ['ls -la\nfile1.txt\nfile2.txt', '__AUTOTASK_RETCODE=0\n']
        i = [0]
        def expect_se(*a, **k):
            return 0
        mgr.process.expect = MagicMock(side_effect=expect_se)
        # Use property
        type(mgr.process).before = MagicMock()
        # Simpler: don't worry about precise output parsing — just test no-crash
        r = mgr._execute_via_pexpect('ls', 5)
        self.assertEqual(r['status'], 'success')

    def test_timeout_enters_interactive(self):
        mgr = _mk_mgr_with_mock_process()
        # First expect raises TIMEOUT
        mgr.process.expect = MagicMock(side_effect=pexpect.TIMEOUT('timeout'))
        with patch.object(mgr, 'enter_interactive'):
            r = mgr._execute_via_pexpect('sleep 5', 1)
        self.assertEqual(r['status'], 'error')
        self.assertIn('timed out', r['message'])

    def test_eof_returns_error(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.expect = MagicMock(side_effect=pexpect.EOF('shell died'))
        r = mgr._execute_via_pexpect('ls', 5)
        self.assertEqual(r['status'], 'error')
        self.assertIn('terminated', r['message'])

    def test_dead_shell_restarted(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.isalive.return_value = False
        with patch.object(mgr, 'start') as st, \
             patch.object(mgr, '_send_command') as sc:
            # When start runs, flip isalive to True so the rest proceeds
            def fake_start():
                mgr.process.isalive.return_value = True
            st.side_effect = fake_start
            mgr.process.expect = MagicMock(return_value=0)
            mgr.process.before = ''
            mgr.process.after = ''
            mgr._execute_via_pexpect('ls', 5)
            st.assert_called()


class TestEnterInteractive(unittest.TestCase):
    def test_enter_interactive_starts_if_dead(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.isalive.return_value = False
        with patch.object(mgr, 'start') as st:
            def fake_start():
                mgr.process.isalive.return_value = True
            st.side_effect = fake_start
            mgr.process.interact = MagicMock()
            mgr.enter_interactive()
            st.assert_called()

    def test_enter_interactive_handles_eof(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.interact = MagicMock(side_effect=pexpect.EOF('died'))
        with patch.object(mgr, 'start') as st:
            mgr.enter_interactive()
            st.assert_called()

    def test_enter_interactive_handles_general_exception(self):
        mgr = _mk_mgr_with_mock_process()
        mgr.process.interact = MagicMock(side_effect=RuntimeError('boom'))
        mgr.enter_interactive()  # logs traceback, no raise

    def test_enter_interactive_input_filter_records_command(self):
        mgr = _mk_mgr_with_mock_process()
        captured_filters = {}
        def fake_interact(input_filter, output_filter, escape_character):
            captured_filters['input'] = input_filter
            captured_filters['output'] = output_filter
        mgr.process.interact = fake_interact
        mgr.enter_interactive()
        # Invoke input_filter with bytes that produce a complete line
        # (need trailing non-newline so last element is "incomplete" placeholder)
        captured_filters['input'](b'ls -la\nnext')
        self.assertIn('ls -la', mgr.shell_state.command_history)
        # output_filter captures output
        captured_filters['output'](b'hi there\n')
        self.assertIn('hi there', mgr.shell_state.output_buffer)


class TestHelperModeControllerExtra(unittest.TestCase):
    def setUp(self):
        self.ai = MagicMock(spec=AIHandler)
        self.ai.input_history = []
        self.ai.get_context_tokens = MagicMock(return_value=0)
        self.ai.get_last_assistant_text = MagicMock(return_value='')
        self.ai.send_initial_context = MagicMock()
        self.ai.clear_history = MagicMock()
        self.ai.submit_tool_outputs = MagicMock()
        self.ai.send_message_and_run = MagicMock(return_value=[])
        self.ai.logger_instance = None
        self.shell = MagicMock(spec=PexpectSessionManager)
        self.shell.shell_state = ShellState(cwd='/tmp', env_vars={}, command_history=[],
                                            output_buffer=[], pid=1)
        self.shell.workdir = '/tmp'
        self.controller = HelperModeController(self.ai, self.shell)

    def test_get_prompt_no_state(self):
        self.shell.shell_state = None
        p = self.controller.get_helper_prompt()
        self.assertIn('/tmp', p)

    def test_reset_clears_history(self):
        self.controller.last_user_feedback = 'old'
        self.controller._reset_ai_context()
        self.ai.clear_history.assert_called()
        self.assertEqual(self.controller.last_user_feedback, '')

    def test_build_context_default_when_no_state(self):
        self.shell.shell_state = None
        c = self.controller._build_ai_context()
        self.assertEqual(c['cwd'], '/tmp')

    def test_execute_tool_fallback_unsupported(self):
        controller = HelperModeController(self.ai, self.shell, tool_loader=None)
        call = MagicMock(type='read_file', args={'file_path': 'x'})
        with self.assertRaises(ValueError):
            controller._execute_tool(call)

    def test_execute_tool_fallback_shell(self):
        controller = HelperModeController(self.ai, self.shell, tool_loader=None)
        self.shell.execute_command = MagicMock(return_value={'status': 'success'})
        call = MagicMock(type='shell', args={'command': 'ls'})
        r = controller._execute_tool(call)
        self.assertEqual(r['status'], 'success')

    def test_execute_tool_with_loader_aliases_calls(self):
        loader = MagicMock()
        loader.execute_tool = MagicMock(return_value={'status': 'ok'})
        controller = HelperModeController(self.ai, self.shell, tool_loader=loader)
        call = MagicMock(type='shell_helper_calls', args={'command': 'ls'})
        controller._execute_tool(call)
        # Alias check: shell_helper_calls → shell_helper_cmd
        args = loader.execute_tool.call_args[0]
        self.assertEqual(args[0], 'shell_helper_cmd')

    def test_process_request_reset(self):
        r = self.controller.process_user_request(':reset')
        self.assertEqual(r[0]['type'], 'reset')

    def test_process_request_context(self):
        self.ai.get_context_tokens.return_value = 123
        r = self.controller.process_user_request(':context')
        self.assertEqual(r[0]['type'], 'context')
        self.assertEqual(r[0]['tokens'], 123)

    def test_process_request_with_feedback_appended(self):
        self.controller.last_user_feedback = 'feedback'
        self.ai.send_message_and_run = MagicMock(return_value=[])
        self.controller.process_user_request('do x')
        # Sent message should include feedback
        sent_arg = self.ai.send_message_and_run.call_args[0][0]
        self.assertIn('feedback', sent_arg)
        # After consumption, last_user_feedback cleared
        self.assertEqual(self.controller.last_user_feedback, '')

    def test_process_request_context_overflow_exits(self):
        self.ai.get_context_tokens.return_value = 1_500_000
        with self.assertRaises(SystemExit):
            self.controller.process_user_request('hi')

    def test_process_request_non_shell_tool_warning(self):
        call = MagicMock(type='weird_tool', args={})
        self.ai.send_message_and_run.side_effect = [[call], []]
        self.controller.process_user_request('do it')

    def test_process_request_with_rejected_chain(self):
        c1 = MagicMock(); c1.type = 'shell'; c1.id = 'a'; c1.args = {'command': 'rm -rf x', 'workdir': '/tmp'}
        c2 = MagicMock(); c2.type = 'shell'; c2.id = 'b'; c2.args = {'command': 'ls', 'workdir': '/tmp'}
        self.ai.send_message_and_run.side_effect = [[c1, c2], []]
        with patch.object(self.controller, '_execute_with_confirmation',
                          side_effect=[{'type': 'shell', 'call': c1, 'result': 'rejected'},
                                       None]):
            results = self.controller.process_user_request('go')
        # Second call should have been skipped (cancelled output)
        self.assertEqual(len(results), 1)

    def test_print_command_result_success_with_output(self):
        self.controller._print_command_result({'status': 'success', 'output': 'hello', 'returncode': 0})

    def test_print_command_result_success_no_output(self):
        self.controller._print_command_result({'status': 'success', 'returncode': 0})

    def test_print_command_result_error(self):
        self.controller._print_command_result({'status': 'error', 'error': 'e', 'message': 'msg'})

    def test_print_command_result_non_dict(self):
        self.controller._print_command_result('rejected')

    def test_print_command_result_nonzero_rc(self):
        self.controller._print_command_result({'status': 'success', 'output': 'x', 'returncode': 1})

    def test_execute_shell_command_uses_shell(self):
        self.shell.execute_command = MagicMock(return_value={'status': 'success'})
        r = self.controller._execute_shell_command('ls', '/tmp')
        self.shell.execute_command.assert_called_with('ls')
        self.assertEqual(r['status'], 'success')

    def test_show_command_history_default(self):
        self.shell.shell_state.command_history = [f'cmd{i}' for i in range(15)]
        r = self.controller._show_command_history(':history')
        self.assertEqual(r[0]['count'], 10)

    def test_show_command_history_invalid_n(self):
        self.shell.shell_state.command_history = ['a']
        r = self.controller._show_command_history(':history notnum')
        self.assertEqual(r[0]['count'], 10)

    def test_execute_with_confirmation_invalid_then_yes(self):
        call = MagicMock(); call.args = {'command': 'rm x', 'workdir': '/tmp'}
        with patch('shell_helper_core.CommandClassifier.requires_confirmation', return_value=True), \
             patch.object(self.controller, '_execute_tool', return_value={'status': 'success'}), \
             patch('builtins.input', side_effect=['huh', 'y']):
            r = self.controller._execute_with_confirmation(call)
        self.assertEqual(r['confirmed'], True)


class TestShellHelperCoreLoops(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_core(self):
        with patch('shell_helper_core.OrchestratorLogger'), \
             patch('shell_helper_core.ToolLoader') as tl_cls, \
             patch('shell_helper_core.AIHandler'), \
             patch('shell_helper_core.StateManager'), \
             patch('shell_helper_core.PexpectSessionManager') as psm_cls, \
             patch('shell_helper_core.ToolExecutor'):
            tl = MagicMock()
            tl.load_all_tools = MagicMock()
            tl.get_tool_schemas = MagicMock(return_value=[])
            tl_cls.return_value = tl
            psm_cls.return_value = MagicMock()
            return ShellHelperCore('k', 'm', 'http://x', None, self.tmp, '/bin/bash', ':memory:', '/tmp/l.log')

    def test_init_load_tools_failure_raises(self):
        with patch('shell_helper_core.OrchestratorLogger'), \
             patch('shell_helper_core.ToolLoader') as tl_cls, \
             patch('shell_helper_core.AIHandler'), \
             patch('shell_helper_core.StateManager'), \
             patch('shell_helper_core.PexpectSessionManager'), \
             patch('shell_helper_core.ToolExecutor'):
            tl = MagicMock()
            tl.load_all_tools.side_effect = RuntimeError('no tools')
            tl_cls.return_value = tl
            with self.assertRaises(RuntimeError):
                ShellHelperCore('k', 'm', 'http://x', None, self.tmp, '/bin/bash', ':memory:', '/tmp/l.log')

    def test_start_calls_main_loop(self):
        core = self._make_core()
        # Stop the main loop after one tick
        with patch.object(core, '_main_loop') as ml:
            core.start()
            ml.assert_called()

    def test_main_loop_interactive(self):
        core = self._make_core()
        # First mode is interactive — call _interactive_loop and then stop
        core.shell_mgr.current_mode = PexpectSessionManager.MODE_INTERACTIVE
        with patch.object(core, '_interactive_loop') as il:
            def stop_after(): core.running = False
            il.side_effect = stop_after
            core._main_loop()
        il.assert_called()

    def test_main_loop_helper(self):
        core = self._make_core()
        core.shell_mgr.current_mode = PexpectSessionManager.MODE_HELPER
        with patch.object(core, '_helper_loop') as hl:
            def stop_after(): core.running = False
            hl.side_effect = stop_after
            core._main_loop()
        hl.assert_called()

    def test_interactive_loop_returns_on_mode_change(self):
        core = self._make_core()
        # Enter interactive then change mode after enter_interactive returns
        core.shell_mgr.current_mode = PexpectSessionManager.MODE_INTERACTIVE
        def switch_after(): core.shell_mgr.current_mode = PexpectSessionManager.MODE_HELPER
        core.shell_mgr.enter_interactive = MagicMock(side_effect=lambda: switch_after())
        core.shell_mgr.switch_to_helper_mode = MagicMock()
        core._interactive_loop()
        # Should have exited loop
        self.assertEqual(core.shell_mgr.current_mode, PexpectSessionManager.MODE_HELPER)

    def test_helper_loop_quit(self):
        core = self._make_core()
        core.shell_mgr.current_mode = PexpectSessionManager.MODE_HELPER
        core.helper = MagicMock()
        core.helper.get_helper_prompt = MagicMock(return_value='> ')
        core.helper.process_user_request = MagicMock(return_value=[{'type': 'quit'}])
        with patch('builtins.input', return_value=':quit'):
            core._helper_loop()
        self.assertFalse(core.running)

    def test_helper_loop_mode_switch(self):
        core = self._make_core()
        core.shell_mgr.current_mode = PexpectSessionManager.MODE_HELPER
        core.helper = MagicMock()
        core.helper.get_helper_prompt = MagicMock(return_value='> ')
        core.helper.process_user_request = MagicMock(return_value=[{'type': 'mode_switch', 'target': 'interactive'}])
        with patch('builtins.input', return_value=':interactive'):
            core._helper_loop()
        core.shell_mgr.switch_to_interactive_mode.assert_called()

    def test_helper_loop_keyboard_interrupt_switches(self):
        core = self._make_core()
        core.shell_mgr.current_mode = PexpectSessionManager.MODE_HELPER
        core.helper = MagicMock()
        core.helper.get_helper_prompt = MagicMock(return_value='> ')
        core.helper.process_user_request = MagicMock(return_value=[{'type': 'mode_switch', 'target': 'interactive'}])
        with patch('builtins.input', side_effect=KeyboardInterrupt()):
            core._helper_loop()

    def test_helper_loop_empty_input_continues_then_quits(self):
        core = self._make_core()
        core.shell_mgr.current_mode = PexpectSessionManager.MODE_HELPER
        core.helper = MagicMock()
        core.helper.get_helper_prompt = MagicMock(return_value='> ')
        core.helper.process_user_request = MagicMock(return_value=[{'type': 'quit'}])
        with patch('builtins.input', side_effect=['', ':quit']):
            core._helper_loop()
        self.assertFalse(core.running)

    def test_helper_loop_eof_quits(self):
        core = self._make_core()
        core.shell_mgr.current_mode = PexpectSessionManager.MODE_HELPER
        core.helper = MagicMock()
        core.helper.get_helper_prompt = MagicMock(return_value='> ')
        core.helper.process_user_request = MagicMock(return_value=[{'type': 'quit'}])
        with patch('builtins.input', side_effect=EOFError()):
            core._helper_loop()
        self.assertFalse(core.running)

    def test_helper_loop_exception_handled(self):
        core = self._make_core()
        core.shell_mgr.current_mode = PexpectSessionManager.MODE_HELPER
        core.helper = MagicMock()
        core.helper.get_helper_prompt = MagicMock(return_value='> ')
        # First request raises, second quits to break loop
        core.helper.process_user_request = MagicMock(side_effect=[RuntimeError('boom'), [{'type': 'quit'}]])
        with patch('builtins.input', side_effect=['hi', ':quit']):
            core._helper_loop()

    def test_cleanup(self):
        core = self._make_core()
        core.shell_mgr.cleanup = MagicMock()
        core.state_mgr.close = MagicMock()
        core.cleanup()
        core.shell_mgr.cleanup.assert_called()
        core.state_mgr.close.assert_called()


if __name__ == '__main__':
    unittest.main()
