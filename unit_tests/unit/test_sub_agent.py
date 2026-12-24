import unittest
from unittest.mock import Mock, patch, MagicMock
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from tools.sub_agent import execute, TOOL_SCHEMA


class TestSubAgentSchema(unittest.TestCase):
    def test_tool_schema_structure(self):
        """Test that TOOL_SCHEMA has correct structure."""
        self.assertIn('type', TOOL_SCHEMA)
        self.assertEqual(TOOL_SCHEMA['type'], 'function')
        self.assertIn('function', TOOL_SCHEMA)
        self.assertIn('name', TOOL_SCHEMA['function'])
        self.assertEqual(TOOL_SCHEMA['function']['name'], 'sub_agent')
        self.assertIn('description', TOOL_SCHEMA['function'])
        self.assertIn('parameters', TOOL_SCHEMA['function'])
        self.assertIn('properties', TOOL_SCHEMA['function']['parameters'])
        self.assertIn('required', TOOL_SCHEMA['function']['parameters'])
        required_params = TOOL_SCHEMA['function']['parameters']['required']
        self.assertIn('task', required_params)
        self.assertIn('agent_name', required_params)
        self.assertIn('workdir', required_params)

    def test_tool_schema_parameters(self):
        """Test that TOOL_SCHEMA has only required parameters."""
        props = TOOL_SCHEMA['function']['parameters']['properties']
        # Only required parameters should exist
        self.assertIn('task', props)
        self.assertIn('agent_name', props)
        self.assertIn('workdir', props)
        # No optional parameters
        self.assertNotIn('model', props)
        self.assertNotIn('base_url', props)
        self.assertNotIn('api_key', props)
        self.assertNotIn('provider', props)
        self.assertNotIn('custom_headers', props)
        self.assertNotIn('system_message', props)


class TestExecuteFunction(unittest.TestCase):
    def setUp(self):
        self.mock_context = {
            'logger': Mock(),
            'workdir': '.',
            'state_manager': None,
            'tool_executor': None
        }

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_execute_success(self, mock_orchestrator_class):
        """Test successful sub-agent execution."""
        # Setup mock orchestrator
        mock_orchestrator = Mock()
        mock_orchestrator_class.return_value = mock_orchestrator
        mock_orchestrator.ai_handler.get_last_assistant_text.return_value = "Task completed successfully"

        args = {
            'task': 'Analyze this code',
            'agent_name': 'code_analyzer',
            'workdir': '/tmp'
        }
        result = execute(args, self.mock_context)

        self.assertEqual(result['status'], 'success')
        self.assertIn('Task completed successfully', result['output'])
        self.assertEqual(result['agent_name'], 'code_analyzer')
        self.assertIn('.log', result['output'])  # Log file path included
        mock_orchestrator.run_task.assert_called_once_with('Analyze this code')
        # run_task handles its own _cleanup on success; sub_agent must not call it again.
        mock_orchestrator._cleanup.assert_not_called()

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_execute_uses_env_defaults(self, mock_orchestrator_class):
        """Test that sub-agent uses environment defaults."""
        # Setup mock orchestrator
        mock_orchestrator = Mock()
        mock_orchestrator_class.return_value = mock_orchestrator
        mock_orchestrator.ai_handler.get_last_assistant_text.return_value = "Default config response"

        # Set up environment (same as autotask_new.py)
        with patch.dict(os.environ, {
            'AI_API_KEY': 'env_api_key',
            'AI_MODEL_NAME': 'env_model',
            'AI_BASE_URL': 'https://env.api.com/v1',
            'AI_PROVIDER': 'test_provider'
        }, clear=False):
            args = {
                'task': 'Test task',
                'agent_name': 'test_agent',
                'workdir': '/tmp'
            }
            result = execute(args, self.mock_context)

        self.assertEqual(result['status'], 'success')
        mock_orchestrator_class.assert_called_once()
        call_args = mock_orchestrator_class.call_args
        self.assertEqual(call_args[1]['api_key'], 'env_api_key')
        self.assertEqual(call_args[1]['model'], 'env_model')
        self.assertEqual(call_args[1]['base_url'], 'https://env.api.com/v1')
        self.assertEqual(call_args[1]['provider'], ['test_provider'])
        self.assertEqual(call_args[1]['agent'], 'test_agent')

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_execute_uses_shared_db_path(self, mock_orchestrator_class):
        """Test that sub-agent uses shared db path from environment or default."""
        # Setup mock orchestrator
        mock_orchestrator = Mock()
        mock_orchestrator_class.return_value = mock_orchestrator
        mock_orchestrator.ai_handler.get_last_assistant_text.return_value = "DB path test"

        # Test with default db path (no AUTOTASK_DB_PATH set)
        with patch.dict(os.environ, {
            'AI_API_KEY': 'test_key',
            'AI_MODEL_NAME': 'test_model',
        }, clear=False):
            # Remove AUTOTASK_DB_PATH if it exists
            env_copy = os.environ.copy()
            if 'AUTOTASK_DB_PATH' in env_copy:
                del env_copy['AUTOTASK_DB_PATH']
            with patch.dict(os.environ, env_copy, clear=False):
                args = {
                    'task': 'Test task',
                    'agent_name': 'test_agent',
                    'workdir': '/tmp'
                }
                result = execute(args, self.mock_context)

        self.assertEqual(result['status'], 'success')
        call_args = mock_orchestrator_class.call_args
        # Should use default ./autotask.db (cwd-relative)
        self.assertEqual(call_args[1]['db_path'], 'autotask.db')

        # Test with custom AUTOTASK_DB_PATH
        mock_orchestrator_class.reset_mock()
        mock_orchestrator.ai_handler.get_last_assistant_text.return_value = "Custom DB path test"
        with patch.dict(os.environ, {
            'AI_API_KEY': 'test_key',
            'AI_MODEL_NAME': 'test_model',
            'AUTOTASK_DB_PATH': '/custom/path/db.db'
        }, clear=False):
            args = {
                'task': 'Test task',
                'agent_name': 'test_agent',
                'workdir': '/tmp'
            }
            result = execute(args, self.mock_context)

        call_args = mock_orchestrator_class.call_args
        self.assertEqual(call_args[1]['db_path'], '/custom/path/db.db')

    def test_execute_missing_task(self):
        """Test error when task is missing."""
        args = {
            'agent_name': 'test_agent',
            'workdir': '/tmp'
        }
        result = execute(args, self.mock_context)

        self.assertEqual(result['status'], 'error')
        self.assertIn("'task' parameter is required", result['message'])

    def test_execute_missing_agent_name(self):
        """Test error when agent_name is missing."""
        args = {
            'task': 'Test task',
            'workdir': '/tmp'
        }
        result = execute(args, self.mock_context)

        self.assertEqual(result['status'], 'error')
        self.assertIn("'agent_name' parameter is required", result['message'])

    def test_execute_missing_workdir(self):
        """Test error when workdir is missing."""
        args = {
            'task': 'Test task',
            'agent_name': 'test_agent'
        }
        result = execute(args, self.mock_context)

        self.assertEqual(result['status'], 'error')
        self.assertIn("'workdir' parameter is required", result['message'])

    def test_execute_invalid_workdir(self):
        """Test error when workdir does not exist."""
        args = {
            'task': 'Test task',
            'agent_name': 'test_agent',
            'workdir': '/nonexistent/path/xyz123'
        }
        result = execute(args, self.mock_context)

        self.assertEqual(result['status'], 'error')
        self.assertIn("does not exist", result['message'])

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_execute_orchestrator_exception(self, mock_orchestrator_class):
        """Test error handling when TaskOrchestrator raises exception."""
        mock_orchestrator_class.side_effect = Exception("API connection failed")

        args = {
            'task': 'Test task',
            'agent_name': 'test_agent',
            'workdir': '/tmp'
        }
        result = execute(args, self.mock_context)

        self.assertEqual(result['status'], 'error')
        self.assertIn("Sub-agent execution failed", result['message'])
        self.assertIn("API connection failed", result['message'])

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_execute_logging(self, mock_orchestrator_class):
        """Test that execute logs appropriately."""
        # Setup mock orchestrator
        mock_orchestrator = Mock()
        mock_orchestrator_class.return_value = mock_orchestrator
        mock_orchestrator.ai_handler.get_last_assistant_text.return_value = "Response"

        args = {
            'task': 'Test task',
            'agent_name': 'test_agent',
            'workdir': '/tmp'
        }
        result = execute(args, self.mock_context)

        # Check that logger.info was called
        self.mock_context['logger'].info.assert_called()

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_execute_empty_response(self, mock_orchestrator_class):
        """Test handling of empty assistant response."""
        # Setup mock orchestrator
        mock_orchestrator = Mock()
        mock_orchestrator_class.return_value = mock_orchestrator
        mock_orchestrator.ai_handler.get_last_assistant_text.return_value = ""

        args = {
            'task': 'Test task',
            'agent_name': 'test_agent',
            'workdir': '/tmp'
        }
        result = execute(args, self.mock_context)

        self.assertEqual(result['status'], 'success')
        self.assertIn('.log', result['output'])  # Log file path is still included
        self.assertTrue(len(result['output']) > 0)  # Non-zero due to log file path
        # run_task handles its own _cleanup on success; sub_agent must not call it again.
        mock_orchestrator._cleanup.assert_not_called()

if __name__ == '__main__':
    unittest.main()