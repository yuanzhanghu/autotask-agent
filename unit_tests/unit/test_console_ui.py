"""Interactive mode: compact output, commands and interrupt handling."""
import contextlib
import io
import json
import logging
import os
import signal
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

from modules.ai_handler import AIHandler, ToolCall
from modules.console_ui import ConsoleUI
from modules.logger import OrchestratorLogger
from modules.task_orchestrator import TaskOrchestrator
from tools import shell


def _call(name, **args):
    return ToolCall(id='1', type=name, args=args)


class TestConsoleUI(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.ui = ConsoleUI(self.dir.name)

    def show(self, *steps):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for step in steps:
                step()
        return out.getvalue()

    def tool(self, call, output):
        return self.show(lambda: self.ui.tool_start(call), lambda: self.ui.tool_end(call, output))

    def test_shell_shows_last_output_line(self):
        out = self.tool(_call('shell', command='pytest -q'), {'status': 'success', 'output': '..\n2 passed\n', 'returncode': 0})
        self.assertEqual(out, '  shell pytest -q  -> 2 passed\n')

    def test_shell_failure_shows_exit_code_and_error(self):
        out = self.tool(_call('shell', command='x'), {'status': 'success', 'output': '', 'error': 'not found', 'returncode': 127})
        self.assertIn('exit 127: not found', out)

    def test_tool_error(self):
        out = self.tool(_call('read_file', file_path='a.py', workdir=self.dir.name), {'status': 'error', 'message': 'missing'})
        self.assertEqual(out, '  read_file a.py  -> error: missing\n')

    def test_write_file_counts_changed_lines(self):
        path = os.path.join(self.dir.name, 'a.py')
        with open(path, 'w') as f:
            f.write('one\ntwo\n')
        call = _call('write_file', file_path='a.py', workdir=self.dir.name)

        def write():
            with open(path, 'w') as f:
                f.write('one\n-- 2\nthree\n')
        out = self.show(lambda: self.ui.tool_start(call), write,
                        lambda: self.ui.tool_end(call, {'status': 'success', 'lines_written': 3}))
        self.assertEqual(out, '  write_file a.py  -> +2 -1\n')

    def test_unparseable_arguments(self):
        out = self.tool(_call('shell', __error=True), {'status': 'error', 'message': 'bad'})
        self.assertIn('error: bad', out)

    def test_answer_streams_then_footer_starts_on_a_new_line(self):
        out = self.show(self.ui.thinking, lambda: self.ui.text('\n\n'), lambda: self.ui.text('Hel'),
                        lambda: self.ui.text('lo'), lambda: self.ui.turn_end(16.2, 9366))
        self.assertEqual(out, 'Hello\n[16s, 9.4k tokens]\n\n')


class TestQuietConsole(unittest.TestCase):
    def test_console_shows_only_warnings(self):
        # pytest adds root handlers, which would make the logger skip adding its own
        with patch('logging.Logger.hasHandlers', return_value=False):
            logger = OrchestratorLogger(name='quiet_console_test', quiet_console=True).logger
        handler = logger.handlers[0]
        self.assertEqual(handler.level, logging.WARNING)
        self.assertEqual(handler.format(logging.makeLogRecord({'levelname': 'ERROR', 'msg': 'x'})), '\rERROR: x')


class TestInterrupts(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_only_unanswered_tool_calls_are_closed(self, _):
        ai = AIHandler('k', 'm', 'http://x')
        ai.input_history = [
            {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'a'}, {'id': 'b'}]},
            {'role': 'tool', 'tool_call_id': 'a', 'content': '{}'},
        ]
        ai.close_open_tool_calls()
        ai.close_open_tool_calls()  # a second call must add nothing
        tools = [m for m in ai.input_history if m['role'] == 'tool']
        self.assertEqual(sorted(m['tool_call_id'] for m in tools), ['a', 'b'])
        self.assertIn('Interrupted', json.dumps(tools))

    def test_shell_kills_the_command(self):
        def interrupt(*_):
            raise KeyboardInterrupt()
        old = signal.signal(signal.SIGINT, interrupt)
        self.addCleanup(signal.signal, signal.SIGINT, old)
        threading.Timer(0.5, os.kill, (os.getpid(), signal.SIGINT)).start()
        with self.assertRaises(KeyboardInterrupt):
            shell.execute({'command': 'sleep 31.4159', 'workdir': '.'}, {})
        self.assertEqual(subprocess.run(['pgrep', '-fx', 'sleep 31.4159'], capture_output=True).stdout, b'')

    def test_ctrl_c_at_the_prompt_does_not_skip_the_next_turns_tools(self):
        with patch('modules.task_orchestrator.AIHandler') as ai_cls:
            ai = ai_cls.return_value
            ai.send_message_and_run.side_effect = [[_call('shell', command='ls')], []]
            ai.get_context_tokens.return_value = 10
            orch = TaskOrchestrator('k', 'm', 'http://x')
        orch.tool_executor = MagicMock()

        def ctrl_c_then_message():
            orch.interrupted = True  # what the SIGINT handler does
            yield ''
            yield 'go'
            yield 'exit'
        with patch.object(orch, '_read_interactive_input', side_effect=ctrl_c_then_message()), \
             patch.multiple('modules.task_orchestrator.readline', read_history_file=MagicMock(),
                            write_history_file=MagicMock(), add_history=MagicMock()), \
             contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            orch.enter_interactive()
        orch.tool_executor.execute_tools.assert_called_once()


class TestCommands(unittest.TestCase):
    def run_inputs(self, *inputs):
        with patch('modules.task_orchestrator.AIHandler') as ai_cls:
            ai = ai_cls.return_value
            ai.send_message_and_run.return_value = []
            ai.get_context_tokens.return_value = 10
            orch = TaskOrchestrator('k', 'm', 'http://x')
        out = io.StringIO()
        with patch.object(orch, '_read_interactive_input', side_effect=inputs), \
             patch.object(orch, '_reset_conversation') as reset, \
             patch.multiple('modules.task_orchestrator.readline', read_history_file=MagicMock(),
                            write_history_file=MagicMock(), add_history=MagicMock()), \
             contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            orch.enter_interactive()
        return [c[0][0] for c in ai.send_message_and_run.call_args_list], reset, out.getvalue()

    def test_commands_are_not_sent_to_the_model(self):
        sent, reset, out = self.run_inputs('/help', '/new', '/typo', '/exit')
        self.assertEqual(sent, [])
        reset.assert_called_once()
        self.assertIn('/new', out)
        self.assertIn('Unknown command: /typo', out)

    def test_plain_exit_quits(self):
        self.assertEqual(self.run_inputs('exit')[0], [])

    def test_message_starting_with_a_path_is_sent(self):
        self.assertEqual(self.run_inputs('/tmp/a.py has a bug', '/exit')[0], ['/tmp/a.py has a bug'])


if __name__ == '__main__':
    unittest.main()
