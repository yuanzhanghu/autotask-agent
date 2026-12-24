"""Extra tests for modules/task_orchestrator.py covering load_configs, run_task, handlers, interactive."""
import json
import os
import sys
import signal
import tempfile
import shutil
import unittest
from unittest.mock import Mock, MagicMock, patch

from modules.task_orchestrator import TaskOrchestrator
from modules.ai_handler import ToolCall


def _make_state_mock(agents_config=None):
    state = MagicMock()
    state.init_db = MagicMock()
    state.upsert_config = MagicMock()
    state.set_last_response_id = MagicMock()
    state.close = MagicMock()
    config = {'agents': agents_config or {'software_developer': {
        'system_prompt': 'sp', 'enabled_tools': ['shell']
    }}}
    state.get_config = MagicMock(side_effect=lambda key: config.get(key))
    state.db_path = '/tmp/test.db'
    return state


class TestLoadConfigs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_load_configs_with_autotask_md(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        autotask_md = os.path.join(self.tmp, 'AUTOTASK.md')
        with open(autotask_md, 'w') as f:
            f.write('# Rules\nuse this')
        orch = TaskOrchestrator('k', 'm', 'http://x', workdir=self.tmp)
        configs = orch.load_configs()
        self.assertEqual(configs['workdir'], self.tmp)
        self.assertIn('autotask_md', configs)
        self.assertIn('use this', configs['autotask_md'])

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_load_configs_without_autotask_md(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        orch = TaskOrchestrator('k', 'm', 'http://x', workdir=self.tmp)
        configs = orch.load_configs()
        self.assertNotIn('autotask_md', configs)

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_load_configs_handles_unreadable_md(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        path = os.path.join(self.tmp, 'AUTOTASK.md')
        with open(path, 'w') as f:
            f.write('content')
        orch = TaskOrchestrator('k', 'm', 'http://x', workdir=self.tmp)
        # Make open() raise to exercise the except branch
        with patch('builtins.open', side_effect=IOError('denied')):
            configs = orch.load_configs()
        self.assertNotIn('autotask_md', configs)


class TestAgentFallback(unittest.TestCase):
    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_unknown_agent_falls_back(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        orch = TaskOrchestrator('k', 'm', 'http://x', workdir='.', agent='nonexistent_agent')
        self.assertEqual(orch.agent_name, 'software_developer')

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_tool_loader_failure_logged(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock()
        tl.load_all_tools = Mock(side_effect=RuntimeError('no tools dir'))
        tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        # Should not raise
        orch = TaskOrchestrator('k', 'm', 'http://x')
        self.assertIsNotNone(orch)


class TestHandleTurn(unittest.TestCase):
    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_handle_turn_returns_tool_calls(self, sm_cls, tl_cls, ai_cls):
        sm = _make_state_mock(); sm_cls.return_value = sm
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        ai = MagicMock()
        ai.send_message_and_run.return_value = [ToolCall(id='1', type='shell', args={'command': 'ls', 'workdir': '.'})]
        ai.last_response_id = 'resp1'
        ai.get_context_tokens.return_value = 100
        ai.response_ids = []
        ai_cls.return_value = ai

        orch = TaskOrchestrator('k', 'm', 'http://x')
        result = orch.handle_turn('hi')
        self.assertEqual(len(result), 1)
        # set_last_response_id is no longer called on each turn — the response
        # id is dead state in the Chat-Completions code path.
        sm.set_last_response_id.assert_not_called()
        self.assertIn('resp1', ai.response_ids)

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_handle_turn_no_tool_calls(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        ai = MagicMock()
        ai.send_message_and_run.return_value = []
        ai.last_response_id = None
        ai.get_context_tokens.return_value = 0
        ai.response_ids = []
        ai_cls.return_value = ai
        orch = TaskOrchestrator('k', 'm', 'http://x')
        self.assertEqual(orch.handle_turn('x'), [])


class TestSignalAndCleanup(unittest.TestCase):
    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_signal_handler_sets_interrupted(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        orch = TaskOrchestrator('k', 'm', 'http://x')
        with self.assertRaises(KeyboardInterrupt):
            orch._signal_handler(signal.SIGINT, None)
        self.assertTrue(orch.interrupted)

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_cleanup_writes_last_id_and_exports(self, sm_cls, tl_cls, ai_cls):
        sm = _make_state_mock(); sm_cls.return_value = sm
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        ai = MagicMock(); ai.last_response_id = 'final-id'
        ai_cls.return_value = ai
        orch = TaskOrchestrator('k', 'm', 'http://x')
        orch._cleanup(success=True)
        # last_response_id is no longer persisted on cleanup — dead write.
        sm.set_last_response_id.assert_not_called()
        sm.close.assert_called()
        ai.export_thread_to_report.assert_called()

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_cleanup_no_response_id_skips_set(self, sm_cls, tl_cls, ai_cls):
        sm = _make_state_mock(); sm_cls.return_value = sm
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        ai = MagicMock(); ai.last_response_id = None
        ai_cls.return_value = ai
        orch = TaskOrchestrator('k', 'm', 'http://x')
        # reset set_last_response_id mock since constructor may have triggered other calls
        sm.set_last_response_id.reset_mock()
        orch._cleanup(success=False)
        sm.set_last_response_id.assert_not_called()


class TestRunTask(unittest.TestCase):
    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_run_task_normal_completion(self, sm_cls, tl_cls, ai_cls):
        sm = _make_state_mock(); sm_cls.return_value = sm
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        ai = MagicMock()
        ai.send_message_and_run.return_value = []  # no tool calls
        ai.last_response_id = 'rid'
        ai.get_context_tokens.return_value = 10
        ai.input_history = []
        ai.response_ids = []
        ai_cls.return_value = ai

        orch = TaskOrchestrator('k', 'm', 'http://x')
        orch.run_task('do this')
        # Cleanup invoked
        sm.close.assert_called()

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_run_task_with_tool_call_then_done(self, sm_cls, tl_cls, ai_cls):
        sm = _make_state_mock(); sm_cls.return_value = sm
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        ai = MagicMock()
        # First call: one tool, second call: none
        first_calls = [ToolCall(id='1', type='shell', args={'command': 'ls', 'workdir': '.'})]
        ai.send_message_and_run.side_effect = [first_calls, []]
        ai.last_response_id = 'rid'
        ai.get_context_tokens.side_effect = [50, 80, 100]
        ai.input_history = []
        ai.response_ids = []
        ai_cls.return_value = ai

        orch = TaskOrchestrator('k', 'm', 'http://x')
        orch.tool_executor = MagicMock()
        orch.tool_executor.execute_tools = MagicMock(return_value=[{'tool_call_id': '1', 'output': '{}'}])
        orch.run_task('go')
        orch.tool_executor.execute_tools.assert_called()

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_run_task_context_overflow_exits(self, sm_cls, tl_cls, ai_cls):
        sm = _make_state_mock(); sm_cls.return_value = sm
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        ai = MagicMock()
        ai.send_message_and_run.return_value = [ToolCall(id='1', type='shell', args={'command': 'ls', 'workdir': '.'})]
        ai.last_response_id = 'rid'
        ai.get_context_tokens.return_value = 1200000  # over the budget
        ai.input_history = []
        ai.response_ids = []
        ai_cls.return_value = ai
        orch = TaskOrchestrator('k', 'm', 'http://x')
        orch.tool_executor = MagicMock()
        orch.tool_executor.execute_tools = MagicMock(return_value=[])
        with self.assertRaises(SystemExit):
            orch.run_task('go')

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_run_task_exception_logged(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        ai = MagicMock()
        ai.send_message_and_run.side_effect = RuntimeError('api down')
        ai.input_history = []
        ai.response_ids = []
        ai.last_response_id = None
        ai_cls.return_value = ai
        orch = TaskOrchestrator('k', 'm', 'http://x')
        # Should swallow exception and just log
        orch.run_task('q')


class TestReadInteractiveInput(unittest.TestCase):
    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_input_eof_exits(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        orch = TaskOrchestrator('k', 'm', 'http://x')
        with patch('builtins.input', side_effect=EOFError()), \
             patch.object(sys.stdin, 'isatty', return_value=False):
            with self.assertRaises(SystemExit):
                orch._read_interactive_input('> ')

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_input_keyboardinterrupt_returns_none(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        orch = TaskOrchestrator('k', 'm', 'http://x')
        with patch('builtins.input', side_effect=KeyboardInterrupt()), \
             patch.object(sys.stdin, 'isatty', return_value=False):
            self.assertIsNone(orch._read_interactive_input('> '))

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_input_esc_returns_none(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        orch = TaskOrchestrator('k', 'm', 'http://x')
        with patch('builtins.input', return_value='\x1b'), \
             patch.object(sys.stdin, 'isatty', return_value=False):
            self.assertIsNone(orch._read_interactive_input('> '))

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_input_returns_text(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        orch = TaskOrchestrator('k', 'm', 'http://x')
        with patch('builtins.input', return_value='hi'), \
             patch.object(sys.stdin, 'isatty', return_value=False):
            self.assertEqual(orch._read_interactive_input('> '), 'hi')


class TestResetConversation(unittest.TestCase):
    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_reset_clears_state(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        ai = MagicMock(); ai.input_history = [{'role': 'user', 'content': 'old'}]
        ai_cls.return_value = ai
        orch = TaskOrchestrator('k', 'm', 'http://x')
        orch._reset_conversation()
        self.assertEqual(ai.previous_response_id, None)
        self.assertEqual(ai.last_response_id, None)
        ai.send_initial_context.assert_called()


class TestEnterInteractiveBasic(unittest.TestCase):
    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_enter_interactive_handles_none_input(self, sm_cls, tl_cls, ai_cls):
        """If _read_interactive_input returns None, _reset_conversation is called and loop continues.
        We feed None then trigger SystemExit via EOFError to break."""
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        ai = MagicMock(); ai.input_history = []
        ai_cls.return_value = ai

        orch = TaskOrchestrator('k', 'm', 'http://x')
        orch.tool_executor = MagicMock()
        # First read returns None (-> reset), second raises EOFError (-> sys.exit(0))
        with patch.object(orch, '_read_interactive_input',
                          side_effect=[None, SystemExit(0)]), \
             patch.object(orch, '_reset_conversation') as reset_mock:
            with self.assertRaises(SystemExit):
                orch.enter_interactive()
        reset_mock.assert_called()

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_enter_interactive_runs_a_turn(self, sm_cls, tl_cls, ai_cls):
        sm_cls.return_value = _make_state_mock()
        tl = Mock(); tl.load_all_tools = Mock(); tl.get_tool_schemas = Mock(return_value=[])
        tl_cls.return_value = tl
        ai = MagicMock(); ai.input_history = []
        ai.send_message_and_run.return_value = []
        ai.last_response_id = 'r'
        ai.get_context_tokens.return_value = 10
        ai.response_ids = []
        ai_cls.return_value = ai

        orch = TaskOrchestrator('k', 'm', 'http://x')
        orch.tool_executor = MagicMock()
        with patch.object(orch, '_read_interactive_input',
                          side_effect=['hello', SystemExit(0)]):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()


if __name__ == '__main__':
    unittest.main()
