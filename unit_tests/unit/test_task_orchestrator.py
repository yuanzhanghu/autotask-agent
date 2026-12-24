import unittest
from unittest.mock import patch
from modules.task_orchestrator import TaskOrchestrator
from modules.ai_handler import AIHandler
from modules.tool_executor import ToolExecutor


class TestTaskOrchestrator(unittest.TestCase):
    def setUp(self):
        self.orchestrator = TaskOrchestrator(api_key='test_key', model='test_model', base_url='http://test', workdir='.', agent='software_developer')

    def test_init(self):
        self.assertIsInstance(self.orchestrator.ai_handler, AIHandler)
        self.assertIsInstance(self.orchestrator.tool_executor, ToolExecutor)

    @patch('modules.task_orchestrator.AIHandler')
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.load_agent')
    def test_agent_definition_is_used(self, load, tool_loader_cls, ai_cls):
        load.return_value = {'system_prompt': 'custom prompt', 'enabled_tools': ['shell', 'read_file'], 'path': 'x.md'}
        TaskOrchestrator(api_key='key', model='model', base_url='http://test', workdir='/w', agent='custom')
        load.assert_called_once_with('custom', '/w')
        tool_loader_cls.return_value.get_tool_schemas.assert_called_once_with(['shell', 'read_file'])
        self.assertEqual(ai_cls.call_args[1]['system_message'], 'custom prompt')

    @patch('modules.task_orchestrator.load_agent', return_value=None)
    def test_missing_fallback_agent_raises(self, load):
        with self.assertRaises(FileNotFoundError):
            TaskOrchestrator(api_key='key', model='model', base_url='http://test', agent='custom')


if __name__ == '__main__':
    unittest.main()