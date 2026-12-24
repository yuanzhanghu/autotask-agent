import unittest
from unittest.mock import Mock, patch, MagicMock
from modules.task_orchestrator import TaskOrchestrator
from modules.ai_handler import AIHandler
from modules.tool_executor import ToolExecutor
from modules.state_manager import StateManager


class TestTaskOrchestrator(unittest.TestCase):
    def setUp(self):
        self.orchestrator = TaskOrchestrator(api_key='test_key', model='test_model', base_url='http://test', workdir='.', agent='software_developer')

    def test_init(self):
        self.assertIsInstance(self.orchestrator.ai_handler, AIHandler)
        self.assertIsInstance(self.orchestrator.tool_executor, ToolExecutor)
        self.assertIsInstance(self.orchestrator.state_manager, StateManager)

    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_agent_config_default_creation(self, mock_state_cls, mock_tool_loader_cls):
        # Mock state manager
        mock_state = Mock()
        mock_state.init_db = Mock()
        mock_state.get_config = Mock(return_value={})  # no agents config
        mock_state.upsert_config = Mock()
        mock_state_cls.return_value = mock_state
        # Mock tool loader
        mock_tool_loader = Mock()
        mock_tool_loader.load_all_tools = Mock()
        mock_tool_loader.get_tool_schemas = Mock(return_value=[])
        mock_tool_loader_cls.return_value = mock_tool_loader

        # Create orchestrator (will create default agent)
        orch = TaskOrchestrator(api_key='key', model='model', base_url='http://test', workdir='.', agent='software_developer')

        # Verify that upsert_config was called to create software_developer agent
        mock_state.upsert_config.assert_called()
        call_args = mock_state.upsert_config.call_args
        self.assertEqual(call_args[0][0], 'agents')
        agents_config = call_args[0][1]
        self.assertIn('software_developer', agents_config)
        self.assertEqual(agents_config['software_developer']['enabled_tools'], ['shell', 'write_file', 'read_file', 'plan', 'view_image'])
        # Verify AIHandler was created with empty tool schemas (since enabled tools list empty? Actually we mocked get_tool_schemas to return [] )

    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_agent_config_enabled_tools(self, mock_state_cls, mock_tool_loader_cls):
        # Mock config with custom enabled tools
        config = {
            'agents': {
                'software_developer': {
                    'system_prompt': 'custom prompt',
                    'enabled_tools': ['shell', 'read_file']
                }
            }
        }
        mock_state = Mock()
        mock_state.init_db = Mock()
        # get_config should return the config dict when called with 'agents'
        mock_state.get_config = Mock(side_effect=lambda key: config.get(key, {}))
        mock_state.upsert_config = Mock()
        mock_state_cls.return_value = mock_state

        mock_tool_loader = Mock()
        mock_tool_loader.load_all_tools = Mock()
        # Capture the call to get_tool_schemas
        tool_schemas_calls = []
        def record_call(*args, **kwargs):
            tool_schemas_calls.append((args, kwargs))
            return []
        mock_tool_loader.get_tool_schemas = Mock(side_effect=record_call)
        mock_tool_loader_cls.return_value = mock_tool_loader

        orch = TaskOrchestrator(api_key='key', model='model', base_url='http://test', workdir='.', agent='software_developer')

        # Verify get_tool_schemas called with enabled_tools
        self.assertEqual(len(tool_schemas_calls), 1)
        args, kwargs = tool_schemas_calls[0]
        self.assertEqual(args[0], ['shell', 'read_file'])

    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_agent_config_system_prompt(self, mock_state_cls, mock_tool_loader_cls):
        # Mock config with custom system prompt
        config = {
            'agents': {
                'software_developer': {
                    'system_prompt': 'custom prompt',
                    'enabled_tools': []
                }
            }
        }
        mock_state = Mock()
        mock_state.init_db = Mock()
        mock_state.get_config = Mock(side_effect=lambda key: config.get(key, {}))
        mock_state.upsert_config = Mock()
        mock_state_cls.return_value = mock_state

        mock_tool_loader = Mock()
        mock_tool_loader.load_all_tools = Mock()
        mock_tool_loader.get_tool_schemas = Mock(return_value=[])
        mock_tool_loader_cls.return_value = mock_tool_loader

        # Need to mock AIHandler constructor to capture system_message
        with patch('modules.task_orchestrator.AIHandler') as mock_ai_cls:
            orch = TaskOrchestrator(api_key='key', model='model', base_url='http://test', workdir='.', agent='software_developer')
            # Verify AIHandler instantiated with custom system prompt
            mock_ai_cls.assert_called_once()
            call_kwargs = mock_ai_cls.call_args[1]
            self.assertEqual(call_kwargs.get('system_message'), 'custom prompt')


if __name__ == '__main__':
    unittest.main()