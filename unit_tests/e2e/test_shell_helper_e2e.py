"""
End-to-end tests for the standalone shell helper feature (shell_helper_solution2.md).
These tests mock AI responses and shell execution to verify the integration flow.
"""

import pytest
import sys
import io
from unittest.mock import Mock, patch, MagicMock


def test_shell_helper_e2e_flow():

    """
    End-to-end test of the shell helper with mocked AI responses.
    
    This test simulates:
    1. Starting the shell helper in interactive mode
    2. Switching to helper mode via CTRL+]
    3. Sending a user request ("list files")
    4. Mocking the AI response with a shell_helper_cmd tool call for `ls -la`
    5. Confirming the command (read-only, no confirmation required)
    6. Executing the command via mocked ShellHelperCmd tool
    7. Returning output and switching back to interactive mode
    
    The test is skipped if the shell_helper_core module is not available.
    """
    # Skip if shell_helper_core is not implemented yet
    shell_helper_core = pytest.importorskip("shell_helper_core")
    from modules.ai_handler import AIHandler

    # Mock AIHandler to return a shell_helper_cmd tool call for "ls -la"
    mock_ai = Mock(spec=AIHandler)
    mock_ai.input_history = []
    mock_ai.previous_response_id = None
    mock_ai.last_response_id = None
    mock_ai.response_ids = []
    mock_ai.get_context_tokens = Mock(return_value=0)
    mock_ai.get_last_assistant_text = Mock(return_value='')
    mock_ai.send_initial_context = Mock()
    mock_ai.clear_history = Mock()
    mock_ai.submit_tool_outputs = Mock()
    mock_ai.logger_instance = None
    # Simulate AI response with a shell_helper_cmd tool call
    class MockToolCall:
        def __init__(self):
            self.type = 'shell_helper_cmd'
            self.args = {'command': 'ls -la', 'workdir': '/tmp/test'}

    mock_tool_call = MockToolCall()
    # Return tool calls on first call, empty list on second to exit loop
    mock_ai.send_message_and_run.side_effect = [[mock_tool_call], []]
    with patch('shell_helper_core.pexpect.spawn') as mock_spawn, \
         patch('shell_helper_core.ToolLoader') as mock_tool_loader_cls, \
         patch('shell_helper_core.AIHandler', return_value=mock_ai), \
         patch('shell_helper_core.StateManager') as mock_state_cls, \
         patch('shell_helper_core.OrchestratorLogger') as mock_logger_cls, \
         patch('shell_helper_core.PexpectSessionManager.execute_command') as mock_execute:
        
        mock_logger_cls.return_value = Mock()
        
        # Mock ToolLoader instance
        mock_tool_loader = Mock()
        mock_tool_loader.load_all_tools = Mock()
        mock_tool_loader.get_tool_schemas = Mock(return_value=[{'type':'function','function':{'name':'shell_helper_cmd'}}])
        mock_tool_loader.execute_tool = Mock(side_effect=lambda name, args, context: mock_execute(args['command']))
        mock_tool_loader_cls.return_value = mock_tool_loader
        
        mock_process = Mock()
        mock_process.isalive.return_value = True
        mock_process.pid = 12345
        mock_process.before = ''
        mock_process.read_nonblocking.return_value = ''
        mock_process.expect = Mock(return_value=0)
        mock_spawn.return_value = mock_process

        # Mock execute_command to return success
        mock_execute.return_value = {
            'status': 'success',
            'output': 'total 0\\n-rw-r--r-- 1 user group 0 Feb 20 10:00 test.txt',
            'error': '',
            'returncode': 0
        }

        mock_state = Mock()
        mock_state.init_db = Mock()
        mock_state_cls.return_value = mock_state

        # Initialize core with mocked dependencies
        core = shell_helper_core.ShellHelperCore(
            api_key='fake_key',
            model='fake_model',
            base_url='https://openrouter.ai/api/v1',
            provider=None,
            workdir='/tmp/test',
            shell_path='/bin/bash',
            config_db=':memory:',
            log_file='/tmp/test.log'
        )
        # Set up shell_state
        core.shell_mgr.shell_state = Mock()
        core.shell_mgr.shell_state.cwd = '/tmp/test'
        core.shell_mgr.shell_state.env_vars = {}
        core.shell_mgr.shell_state.command_history = []
        core.shell_mgr.shell_state.output_buffer = []
        core.shell_mgr.shell_state.pid = 12345
        # Ensure shell manager is in interactive mode
        core.shell_mgr.current_mode = shell_helper_core.PexpectSessionManager.MODE_INTERACTIVE

        # Instead of calling start() which would loop forever,
        # we directly simulate the flow:

        # 1. Simulate switching to helper mode (as if CTRL+] detected)
        core.shell_mgr.switch_to_helper_mode()
        assert core.shell_mgr.current_mode == shell_helper_core.PexpectSessionManager.MODE_HELPER

        # 2. Simulate user input "list files" in helper mode
        with patch('builtins.input', return_value='list files'):
            with patch('sys.stdout', new_callable=io.StringIO) as mock_stdout:
                # Process the request (this will call AI and execute command)
                results = core.helper.process_user_request('list files')
                
                # Verify AI was called with the request (first call with request, second with empty string)
                assert mock_ai.send_message_and_run.call_count == 2
                mock_ai.send_message_and_run.assert_any_call('list files')
                mock_ai.send_message_and_run.assert_any_call('')
                # The result should be a dict with type 'shell' (controller may convert shell_helper_cmd to shell)
                assert len(results) == 1
                assert results[0]['type'] == 'shell'
                # The command should have been recorded
                assert core.shell_mgr.shell_state.command_history[-1] == 'ls -la'
        
        # 3. Simulate switching back to interactive
        core.shell_mgr.switch_to_interactive_mode()
        assert core.shell_mgr.current_mode == shell_helper_core.PexpectSessionManager.MODE_INTERACTIVE

        # Cleanup
        core.cleanup()

def test_command_confirmation_flow():
    """
    Test the confirmation flow for dangerous commands.
    
    This test verifies that dangerous commands trigger user confirmation,
    and that rejection works correctly (no feedback).
    """
    # Skip if shell_helper_core is not implemented yet
    shell_helper_core = pytest.importorskip("shell_helper_core")
    from modules.ai_handler import AIHandler

    # Mock AI to propose a dangerous command
    mock_ai = Mock(spec=AIHandler)
    mock_ai.input_history = []
    mock_ai.previous_response_id = None
    mock_ai.last_response_id = None
    mock_ai.response_ids = []
    mock_ai.get_context_tokens = Mock(return_value=0)
    mock_ai.get_last_assistant_text = Mock(return_value='')
    mock_ai.send_initial_context = Mock()
    mock_ai.clear_history = Mock()
    mock_ai.submit_tool_outputs = Mock()
    mock_ai.logger_instance = None
    mock_ai.send_message_and_run.return_value = [
        Mock(type='shell_helper_cmd', args={'command': 'rm -rf test_dir', 'workdir': '/tmp'}, id='tool_call_123')
    ]

    # Mock user input sequence: 'n' (reject) without feedback
    with patch('builtins.input', side_effect=['n']):
        with patch('shell_helper_core.CommandClassifier.requires_confirmation', return_value=True):
            # Initialize helper controller with mocked AI and shell manager
            shell_mgr = Mock(spec=shell_helper_core.PexpectSessionManager)
            # Provide proper shell_state mock with required attributes
            shell_mgr.shell_state = Mock()
            shell_mgr.shell_state.cwd = '/tmp'
            shell_mgr.shell_state.env_vars = {}
            shell_mgr.shell_state.command_history = []
            shell_mgr.shell_state.output_buffer = []  # list, not Mock
            shell_mgr.shell_state.pid = 123
            shell_mgr.workdir = '/tmp'
            shell_mgr.record_command = Mock()
            
            controller = shell_helper_core.HelperModeController(mock_ai, shell_mgr)
            
            # Process request
            # Process request
            results = controller.process_user_request('delete test files')
            
            # Verify tool outputs were submitted for the rejected command
            assert mock_ai.submit_tool_outputs.called
            
            # Verify command was rejected
            assert results[0]['type'] == 'shell'
            assert results[0]['result'] == 'rejected'
            # Verify no feedback recorded
            assert controller.last_user_feedback == ''


if __name__ == '__main__':
    pytest.main([__file__, '-v'])