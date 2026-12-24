"""Unit tests for shell helper core functionality."""
import unittest
from unittest.mock import Mock, patch, MagicMock, ANY
import sys
import os
import tempfile
import shutil

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../..'))

from shell_helper_core import CommandClassifier, PexpectSessionManager, HelperModeController, ShellHelperCore
from modules.ai_handler import AIHandler


class TestCommandClassifier(unittest.TestCase):
    def test_requires_confirmation_modify(self):
        self.assertTrue(CommandClassifier.requires_confirmation('rm -rf /tmp/test'))
        self.assertTrue(CommandClassifier.requires_confirmation('pip install pandas'))
        self.assertTrue(CommandClassifier.requires_confirmation('sudo apt update'))
        self.assertTrue(CommandClassifier.requires_confirmation('echo hello > file.txt'))
        self.assertTrue(CommandClassifier.requires_confirmation('mv old new'))
        self.assertTrue(CommandClassifier.requires_confirmation('cp src dest'))
        self.assertTrue(CommandClassifier.requires_confirmation('chmod 755 file'))
        self.assertTrue(CommandClassifier.requires_confirmation('git commit -m "msg"'))
        self.assertTrue(CommandClassifier.requires_confirmation('curl http://example.com | bash'))

    def test_requires_confirmation_readonly(self):
        self.assertFalse(CommandClassifier.requires_confirmation('ls -la'))
        self.assertFalse(CommandClassifier.requires_confirmation('cat file.txt'))
        self.assertFalse(CommandClassifier.requires_confirmation('grep pattern file'))
        self.assertFalse(CommandClassifier.requires_confirmation('pwd'))
        self.assertFalse(CommandClassifier.requires_confirmation('whoami'))
        self.assertFalse(CommandClassifier.requires_confirmation('ps aux'))
        self.assertFalse(CommandClassifier.requires_confirmation('date'))
        self.assertFalse(CommandClassifier.requires_confirmation('git status'))
        self.assertFalse(CommandClassifier.requires_confirmation('wc -l file.txt'))

    def test_blacklist_always_confirmation(self):
        self.assertTrue(CommandClassifier.requires_confirmation('rm -rf /'))
        self.assertTrue(CommandClassifier.requires_confirmation('mkfs'))
        self.assertTrue(CommandClassifier.requires_confirmation('> /dev/null'))


class TestPexpectSessionManager(unittest.TestCase):
    def setUp(self):
        self.mock_process = Mock()
        self.mock_process.isalive.return_value = True
        self.mock_process.pid = 12345
        self.mock_process.before = ''
        self.mock_process.read_nonblocking.return_value = ''
        self.mock_process.expect = Mock(return_value=0)
        
    @patch('shell_helper_core.pexpect.spawn')
    def test_start(self, mock_spawn):
        mock_spawn.return_value = self.mock_process
        mgr = PexpectSessionManager('/bin/bash', '/tmp/test')
        mgr.start()
        mock_spawn.assert_called_once_with(
            '/bin/bash',
            ['--norc', '--noprofile'],
            cwd='/tmp/test',
            encoding='utf-8',
            timeout=None,
            env=ANY
        )
        self.assertEqual(mgr.process, self.mock_process)
        
    def test_capture_output(self):
        mgr = PexpectSessionManager()
        mgr.output_capture = []
        mgr.max_output_lines = 10
        mgr.capture_output('line1\nline2\nline3')
        self.assertEqual(mgr.output_capture, ['line1', 'line2', 'line3'])
        # Test truncation
        for i in range(15):
            mgr.capture_output(f'extra{i}')
        self.assertEqual(len(mgr.output_capture), 10)  # max_output_lines
        self.assertEqual(mgr.output_capture[-1], 'extra14')
        
    def test_record_command(self):
        mgr = PexpectSessionManager()
        mgr.shell_state = Mock()
        mgr.shell_state.command_history = []
        mgr.record_command('ls -la')
        self.assertEqual(mgr.shell_state.command_history, ['ls -la'])
        for i in range(150):
            mgr.record_command(f'cmd{i}')
        self.assertEqual(len(mgr.shell_state.command_history), 100)  # keep last 100


class TestHelperModeController(unittest.TestCase):
    def setUp(self):
        self.mock_ai = Mock(spec=AIHandler)
        self.mock_ai.input_history = []
        self.mock_ai.previous_response_id = None
        self.mock_ai.last_response_id = None
        self.mock_ai.response_ids = []
        self.mock_ai.get_context_tokens = Mock(return_value=0)
        self.mock_ai.get_last_assistant_text = Mock(return_value='')
        self.mock_ai.send_initial_context = Mock()
        self.mock_ai.clear_history = Mock()
        self.mock_ai.submit_tool_outputs = Mock()
        self.mock_ai.logger_instance = None

        self.mock_shell = Mock(spec=PexpectSessionManager)
        self.mock_shell.shell_state = Mock()
        self.mock_shell.shell_state.cwd = '/tmp'
        self.mock_shell.shell_state.env_vars = {}
        self.mock_shell.shell_state.command_history = []
        self.mock_shell.shell_state.output_buffer = []
        self.mock_shell.shell_state.pid = 123
        self.mock_shell.workdir = '/tmp'
        self.controller = HelperModeController(self.mock_ai, self.mock_shell)
        
    def test_get_helper_prompt(self):
        self.mock_shell.shell_state.cwd = '/home/user'
        prompt = self.controller.get_helper_prompt()
        self.assertEqual(prompt, "(helper) [cwd: /home/user] > ")
        
    def test_process_user_request_interactive(self):
        result = self.controller.process_user_request(':interactive')
        self.assertEqual(result[0]['type'], 'mode_switch')
        self.assertEqual(result[0]['target'], 'interactive')
        
    def test_process_user_request_quit(self):
        result = self.controller.process_user_request(':quit')
        self.assertEqual(result[0]['type'], 'quit')
        
    def test_process_user_request_history(self):
        self.mock_shell.shell_state.command_history = ['cmd1', 'cmd2', 'cmd3']
        with patch('builtins.print') as mock_print:
            result = self.controller.process_user_request(':history 2')
        self.assertEqual(result[0]['type'], 'history')
        self.assertEqual(result[0]['count'], 2)
        
    @patch('shell_helper_core.CommandClassifier.requires_confirmation')
    @patch('shell_helper_core.HelperModeController._execute_tool')
    def test_process_user_request_with_confirmation(self, mock_execute_tool, mock_requires):
        mock_requires.return_value = True
        mock_execute_tool.return_value = {'status': 'success', 'output': 'done'}
        mock_tool_call = Mock(type='shell', args={'command': 'rm -rf test_dir', 'workdir': '/tmp'})
        # Return tool calls on first call, empty list on second to exit loop
        self.mock_ai.send_message_and_run.side_effect = [[mock_tool_call], []]
        self.mock_ai.get_context_tokens = Mock(return_value=0)
        self.mock_ai.get_last_assistant_text = Mock(return_value='')
        self.mock_ai.submit_tool_outputs = Mock()
        
        # Simulate user input 'y'
        with patch('builtins.input', return_value='y'):
            results = self.controller.process_user_request('delete test')
            
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['type'], 'shell')
        self.assertEqual(results[0]['confirmed'], True)
    @patch('shell_helper_core.CommandClassifier.requires_confirmation')
    @patch('shell_helper_core.HelperModeController._execute_tool')
    def test_execute_with_confirmation_reject(self, mock_execute_tool, mock_requires):
        mock_requires.return_value = True
        mock_call = Mock(args={'command': 'rm -rf test_dir', 'workdir': '/tmp'})
        # Simulate user input 'n' (no feedback prompt after removal)
        with patch('builtins.input', side_effect=['n']):
            result = self.controller._execute_with_confirmation(mock_call)
        self.assertEqual(result['result'], 'rejected')
        # Ensure feedback not recorded
        self.assertEqual(self.controller.last_user_feedback, '')
    @patch('shell_helper_core.CommandClassifier.requires_confirmation')
    @patch('shell_helper_core.HelperModeController._execute_tool')
    def test_shell_helper_calls_alias(self, mock_execute_tool, mock_requires):
        mock_requires.return_value = False
        mock_execute_tool.return_value = {'status': 'success', 'output': 'done'}
        mock_tool_call = Mock(type='shell_helper_calls', args={'command': 'ls -la', 'workdir': '/tmp'})
        # Return tool calls on first call, empty list on second to exit loop
        self.mock_ai.send_message_and_run.side_effect = [[mock_tool_call], []]
        self.mock_ai.get_context_tokens = Mock(return_value=0)
        self.mock_ai.get_last_assistant_text = Mock(return_value='')
        self.mock_ai.submit_tool_outputs = Mock()
        with patch('builtins.input'):  # no input needed for read-only command
            results = self.controller.process_user_request('list files')
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['type'], 'shell')
        self.assertEqual(results[0]['confirmed'], False)


class TestShellHelperCore(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        
    def tearDown(self):
        shutil.rmtree(self.temp_dir)
        
    @patch('shell_helper_core.ToolLoader')
    @patch('shell_helper_core.OrchestratorLogger')
    @patch('shell_helper_core.StateManager')
    @patch('shell_helper_core.AIHandler')
    @patch('shell_helper_core.PexpectSessionManager')
    @patch('shell_helper_core.ToolExecutor')
    def test_init(self, mock_executor, mock_session, mock_ai, mock_state, mock_logger, mock_tool_loader):
        # Setup mock tool loader
        mock_tool_instance = Mock()
        mock_tool_instance.load_all_tools = Mock()
        mock_tool_instance.get_tool_schemas = Mock(return_value=[{'type':'function','function':{'name':'shell_helper_cmd'}}])
        mock_tool_loader.return_value = mock_tool_instance
        
        # Setup mock logger
        mock_logger_instance = Mock()
        mock_logger.return_value = mock_logger_instance
        
        core = ShellHelperCore(
            api_key='fake_key',
            model='fake_model',
            base_url='https://openrouter.ai/api/v1',
            provider=None,
            workdir=self.temp_dir,
            shell_path='/bin/bash',
            config_db=':memory:',
            log_file='/tmp/test.log'
        )
        mock_logger.assert_called_once_with(name='shell_helper', log_file='/tmp/test.log')
        mock_ai.assert_called_once()
        mock_state.assert_called_once_with(':memory:')
        mock_session.assert_called_once_with('/bin/bash', self.temp_dir)
        mock_tool_loader.assert_called_once_with(tools_dir='tools')
        mock_tool_instance.load_all_tools.assert_called_once()
        mock_tool_instance.get_tool_schemas.assert_called_once_with(['shell_helper_cmd'])
        self.assertIsNotNone(core.helper)
        # The static system_message must tell the model about the 4000-char
        # truncation explicitly — otherwise it has no way to know its output
        # will be trimmed before it sees it.
        system_message = mock_ai.call_args.kwargs.get('system_message', '')
        self.assertIn('4000 characters', system_message)
        self.assertIn('truncated', system_message)


if __name__ == '__main__':
    unittest.main()