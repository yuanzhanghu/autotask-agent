"""Extra coverage for tools/sub_agent.py — env validation, exit handling."""
import os
import unittest
from unittest.mock import Mock, MagicMock, patch

from tools.sub_agent import execute


class TestEnvValidation(unittest.TestCase):
    def test_missing_api_key(self):
        with patch.dict(os.environ, {'AI_MODEL_NAME': 'm'}, clear=True):
            r = execute({'task': 't', 'agent_name': 'a', 'workdir': '/tmp'}, {'logger': Mock()})
        self.assertEqual(r['status'], 'error')
        self.assertIn('AI_API_KEY', r['message'])

    def test_missing_model(self):
        with patch.dict(os.environ, {'AI_API_KEY': 'k'}, clear=True):
            r = execute({'task': 't', 'agent_name': 'a', 'workdir': '/tmp'}, {'logger': Mock()})
        self.assertEqual(r['status'], 'error')
        self.assertIn('AI_MODEL_NAME', r['message'])

    def test_no_logger_silent(self):
        with patch.dict(os.environ, {}, clear=True):
            r = execute({'task': 't', 'agent_name': 'a', 'workdir': '/tmp'}, {})
        self.assertEqual(r['status'], 'error')


class TestExitHandling(unittest.TestCase):
    @patch('tools.sub_agent.TaskOrchestrator')
    def test_system_exit_handled(self, MockOrch):
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        inst = MagicMock()
        inst.run_task.side_effect = SystemExit(2)
        MockOrch.return_value = inst
        with patch.dict(os.environ, env, clear=True):
            r = execute({'task': 't', 'agent_name': 'a', 'workdir': '/tmp'}, {'logger': Mock()})
        self.assertEqual(r['status'], 'error')
        self.assertIn('context limit', r['message'])
        inst._cleanup.assert_called()

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_keyboard_interrupt_handled(self, MockOrch):
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        inst = MagicMock()
        inst.run_task.side_effect = KeyboardInterrupt()
        MockOrch.return_value = inst
        with patch.dict(os.environ, env, clear=True):
            r = execute({'task': 't', 'agent_name': 'a', 'workdir': '/tmp'}, {'logger': Mock()})
        self.assertEqual(r['status'], 'error')
        self.assertIn('interrupted', r['message'].lower())
        inst._cleanup.assert_called()

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_orchestrator_logger_passthrough(self, MockOrch):
        from modules.logger import OrchestratorLogger
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        inst = MagicMock()
        inst.ai_handler.get_last_assistant_text.return_value = 'done'
        MockOrch.return_value = inst
        ol = OrchestratorLogger(name='parent_for_sub', console_output=False)
        with patch.dict(os.environ, env, clear=True):
            r = execute({'task': 't', 'agent_name': 'subby', 'workdir': '/tmp'}, {'logger': ol})
        self.assertEqual(r['status'], 'success')

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_provider_env_split(self, MockOrch):
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm', 'AI_PROVIDER': 'a,b,c'}
        inst = MagicMock()
        inst.ai_handler.get_last_assistant_text.return_value = 'ok'
        MockOrch.return_value = inst
        with patch.dict(os.environ, env, clear=True):
            execute({'task': 't', 'agent_name': 'a', 'workdir': '/tmp'}, {'logger': Mock()})
        kwargs = MockOrch.call_args[1]
        self.assertEqual(kwargs['provider'], ['a', 'b', 'c'])


if __name__ == '__main__':
    unittest.main()
