import pytest
import sys
import os
from unittest.mock import Mock, patch, MagicMock

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from tools.sub_agent import execute, TOOL_SCHEMA


@pytest.fixture
def mock_context():
    """Create a mock context for tool execution."""
    return {
        'logger': Mock(),
        'workdir': '.',
        'state_manager': None,
        'tool_executor': None
    }


class TestSubAgentE2E:
    """End-to-end tests for sub_agent tool."""
    
    def test_tool_schema_valid(self):
        """Verify tool schema is valid and complete."""
        assert TOOL_SCHEMA['type'] == 'function'
        assert TOOL_SCHEMA['function']['name'] == 'sub_agent'
        assert 'task' in TOOL_SCHEMA['function']['parameters']['properties']
        assert 'agent_name' in TOOL_SCHEMA['function']['parameters']['properties']
        assert 'workdir' in TOOL_SCHEMA['function']['parameters']['properties']
        required = TOOL_SCHEMA['function']['parameters']['required']
        assert 'task' in required
        assert 'agent_name' in required
        assert 'workdir' in required

    def test_tool_schema_no_optional_params(self):
        """Verify tool schema has no optional parameters."""
        props = TOOL_SCHEMA['function']['parameters']['properties']
        assert len(props) == 3  # Only task, agent_name, workdir
        assert 'model' not in props
        assert 'base_url' not in props
        assert 'api_key' not in props
        assert 'provider' not in props
        assert 'custom_headers' not in props
        assert 'system_message' not in props

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_basic_sub_agent_call(self, mock_orchestrator_class, mock_context):
        """Test basic sub-agent invocation."""
        mock_orchestrator = Mock()
        mock_orchestrator_class.return_value = mock_orchestrator
        mock_orchestrator.ai_handler.get_last_assistant_text.return_value = "The analysis is complete."
        
        args = {
            'task': 'Analyze the codebase',
            'agent_name': 'analyzer',
            'workdir': '/tmp'
        }
        result = execute(args, mock_context)
        
        assert result['status'] == 'success'
        assert 'The analysis is complete.' in result['output']
        assert result['agent_name'] == 'analyzer'
        assert '.log' in result['output']  # Log file path included
        assert result['response_length'] > 0
        mock_orchestrator.run_task.assert_called_once_with('Analyze the codebase')

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_sub_agent_uses_env_defaults(self, mock_orchestrator_class, mock_context):
        """Test that sub-agent uses environment defaults."""
        mock_orchestrator = Mock()
        mock_orchestrator_class.return_value = mock_orchestrator
        mock_orchestrator.ai_handler.get_last_assistant_text.return_value = "Inherited config"
        
        # Set up environment
        with patch.dict(os.environ, {
            'AI_API_KEY': 'test_key_from_env',
            'AI_MODEL_NAME': 'gpt-4-turbo',
            'AI_BASE_URL': 'https://api.openai.com/v1'
        }, clear=False):
            args = {
                'task': 'Use env defaults',
                'agent_name': 'env_agent',
                'workdir': '/tmp'
            }
            result = execute(args, mock_context)
        
        assert result['status'] == 'success'
        # Verify TaskOrchestrator was called with env vars
        call_kwargs = mock_orchestrator_class.call_args[1]
        assert call_kwargs['api_key'] == 'test_key_from_env'
        assert call_kwargs['model'] == 'gpt-4-turbo'
        assert call_kwargs['base_url'] == 'https://api.openai.com/v1'

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_sub_agent_uses_shared_db_path(self, mock_orchestrator_class, mock_context):
        """Test that sub-agent uses shared db path from environment or default."""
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
                result = execute(args, mock_context)
        
        assert result['status'] == 'success'
        call_kwargs = mock_orchestrator_class.call_args[1]
        # Should use default ./autotask.db (relative to cwd)
        assert call_kwargs['db_path'] == 'autotask.db'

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
            result = execute(args, mock_context)
        
        call_kwargs = mock_orchestrator_class.call_args[1]
        assert call_kwargs['db_path'] == '/custom/path/db.db'

    def test_validation_missing_task(self, mock_context):
        """Test validation: task is required."""
        args = {'agent_name': 'test', 'workdir': '/tmp'}
        result = execute(args, mock_context)
        
        assert result['status'] == 'error'
        assert 'task' in result['message'].lower()

    def test_validation_missing_agent_name(self, mock_context):
        """Test validation: agent_name is required."""
        args = {'task': 'test', 'workdir': '/tmp'}
        result = execute(args, mock_context)
        
        assert result['status'] == 'error'
        assert 'agent_name' in result['message'].lower()

    def test_validation_missing_workdir(self, mock_context):
        """Test validation: workdir is required."""
        args = {'task': 'test', 'agent_name': 'test'}
        result = execute(args, mock_context)
        
        assert result['status'] == 'error'
        assert 'workdir' in result['message'].lower()

    def test_validation_nonexistent_workdir(self, mock_context):
        """Test validation: workdir must exist."""
        args = {
            'task': 'test',
            'agent_name': 'test',
            'workdir': '/nonexistent/path/abc123xyz'
        }
        result = execute(args, mock_context)
        
        assert result['status'] == 'error'
        assert 'does not exist' in result['message']

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_error_handling_api_failure(self, mock_orchestrator_class, mock_context):
        """Test error handling for API failures."""
        mock_orchestrator_class.side_effect = Exception("Connection timeout")
        
        args = {
            'task': 'Test task',
            'agent_name': 'test_agent',
            'workdir': '/tmp'
        }
        result = execute(args, mock_context)
        
        assert result['status'] == 'error'
        assert 'Sub-agent execution failed' in result['message']
        assert 'Connection timeout' in result['message']
    @patch('tools.sub_agent.TaskOrchestrator')
    def test_empty_assistant_response(self, mock_orchestrator_class, mock_context):
        """Test handling of empty assistant response."""
        mock_orchestrator = Mock()
        mock_orchestrator_class.return_value = mock_orchestrator
        mock_orchestrator.ai_handler.get_last_assistant_text.return_value = ""
        
        args = {
            'task': 'Test task',
            'agent_name': 'test_agent',
            'workdir': '/tmp'
        }
        result = execute(args, mock_context)
        
        assert result['status'] == 'success'
        assert '.log' in result['output']  # Log file path is still included
        assert result['response_length'] > 0  # Non-zero due to log file path

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_long_response(self, mock_orchestrator_class, mock_context):
        """Test handling of long assistant response."""
        mock_orchestrator = Mock()
        mock_orchestrator_class.return_value = mock_orchestrator
        long_response = "A" * 10000
        mock_orchestrator.ai_handler.get_last_assistant_text.return_value = long_response
        
        args = {
            'task': 'Generate long response',
            'agent_name': 'verbose_agent',
            'workdir': '/tmp'
        }
        result = execute(args, mock_context)
        
        assert result['status'] == 'success'
    @patch('tools.sub_agent.TaskOrchestrator')
    def test_long_response(self, mock_orchestrator_class, mock_context):
        """Test handling of long assistant response."""
        mock_orchestrator = Mock()
        mock_orchestrator_class.return_value = mock_orchestrator
        long_response = "A" * 10000
        mock_orchestrator.ai_handler.get_last_assistant_text.return_value = long_response
        
        args = {
            'task': 'Generate long response',
            'agent_name': 'verbose_agent',
            'workdir': '/tmp'
        }
        result = execute(args, mock_context)
        
        assert result['status'] == 'success'
        assert long_response in result['output']  # Response is included (with log prefix)
        assert result['response_length'] > 10000  # Includes log file prefix

    @patch('tools.sub_agent.TaskOrchestrator')
    def test_logging_on_error(self, mock_orchestrator_class, mock_context):
        """Test that error execution logs appropriately."""
        mock_orchestrator_class.side_effect = Exception("Test error")
        
        args = {
            'task': 'Test error logging',
            'agent_name': 'error_agent',
            'workdir': '/tmp'
        }
        result = execute(args, mock_context)
        
        assert result['status'] == 'error'
        mock_context['logger'].error.assert_called()


if __name__ == '__main__':
    pytest.main([__file__, '-v'])