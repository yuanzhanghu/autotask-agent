"""Extra tests for modules/task_orchestrator.py: skill/memory loader exception paths."""
import os
import tempfile
import unittest
from unittest.mock import Mock, patch, MagicMock

from modules.task_orchestrator import TaskOrchestrator


class TestLoadConfigsExceptionPaths(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_skill_loader_exception_warns(self, mock_state_cls, mock_tool_loader_cls):
        """Lines 130-131: SkillLoader.load() raises -> orchestrator warns and continues."""
        mock_state = Mock()
        mock_state.init_db = Mock()
        mock_state.get_config = Mock(return_value={})
        mock_state.upsert_config = Mock()
        mock_state_cls.return_value = mock_state
        mock_tool_loader = Mock()
        mock_tool_loader.load_all_tools = Mock()
        mock_tool_loader.get_tool_schemas = Mock(return_value=[])
        mock_tool_loader_cls.return_value = mock_tool_loader

        with patch('modules.task_orchestrator.SkillLoader') as mock_sl_cls:
            mock_sl = Mock()
            mock_sl.load = Mock(side_effect=RuntimeError('skills broken'))
            mock_sl_cls.return_value = mock_sl
            logger = Mock()
            orch = TaskOrchestrator(
                api_key='k', model='m', base_url='http://x',
                workdir=self.tmp, agent='software_developer',
                logger_instance=logger,
            )
            configs = orch.load_configs()
            # configs should still be returned, with no skills_index.
            self.assertNotIn('skills_index', configs)
            logger.warning.assert_called()

    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_memory_loader_exception_warns(self, mock_state_cls, mock_tool_loader_cls):
        """Lines 139-141: MemoryLoader.load() raises -> orchestrator warns and continues."""
        mock_state = Mock()
        mock_state.init_db = Mock()
        mock_state.get_config = Mock(return_value={})
        mock_state.upsert_config = Mock()
        mock_state_cls.return_value = mock_state
        mock_tool_loader = Mock()
        mock_tool_loader.load_all_tools = Mock()
        mock_tool_loader.get_tool_schemas = Mock(return_value=[])
        mock_tool_loader_cls.return_value = mock_tool_loader

        with patch('modules.task_orchestrator.MemoryLoader') as mock_ml_cls:
            mock_ml = Mock()
            mock_ml.load = Mock(side_effect=RuntimeError('mem broken'))
            mock_ml.get_index_block = Mock(return_value='')
            mock_ml_cls.return_value = mock_ml
            logger = Mock()
            orch = TaskOrchestrator(
                api_key='k', model='m', base_url='http://x',
                workdir=self.tmp, agent='software_developer',
                logger_instance=logger,
            )
            configs = orch.load_configs()
            self.assertNotIn('memory_index', configs)
            logger.warning.assert_called()


class TestReadInteractiveInput(unittest.TestCase):
    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_read_interactive_input_eof(self, mock_state_cls, mock_tool_loader_cls):
        """Lines 282-290: EOFError on input -> sys.exit(0)."""
        mock_state = Mock()
        mock_state.init_db = Mock()
        mock_state.get_config = Mock(return_value={})
        mock_state.upsert_config = Mock()
        mock_state_cls.return_value = mock_state
        mock_tool_loader = Mock()
        mock_tool_loader.load_all_tools = Mock()
        mock_tool_loader.get_tool_schemas = Mock(return_value=[])
        mock_tool_loader_cls.return_value = mock_tool_loader

        with patch('sys.stdin.isatty', return_value=False):
            with patch('builtins.input', side_effect=EOFError):
                orch = TaskOrchestrator(
                    api_key='k', model='m', base_url='http://x',
                    workdir='.', agent='software_developer',
                )
                with self.assertRaises(SystemExit):
                    orch._read_interactive_input('> ')

    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_read_interactive_input_keyboard_interrupt(self, mock_state_cls, mock_tool_loader_cls):
        """Lines 282-290: KeyboardInterrupt on input -> returns None."""
        mock_state = Mock()
        mock_state.init_db = Mock()
        mock_state.get_config = Mock(return_value={})
        mock_state.upsert_config = Mock()
        mock_state_cls.return_value = mock_state
        mock_tool_loader = Mock()
        mock_tool_loader.load_all_tools = Mock()
        mock_tool_loader.get_tool_schemas = Mock(return_value=[])
        mock_tool_loader_cls.return_value = mock_tool_loader

        with patch('sys.stdin.isatty', return_value=False):
            with patch('builtins.input', side_effect=KeyboardInterrupt):
                orch = TaskOrchestrator(
                    api_key='k', model='m', base_url='http://x',
                    workdir='.', agent='software_developer',
                )
                self.assertIsNone(orch._read_interactive_input('> '))

    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_read_interactive_input_esc_returns_none(self, mock_state_cls, mock_tool_loader_cls):
        """ESC key (\\x1b) on input -> returns None."""
        mock_state = Mock()
        mock_state.init_db = Mock()
        mock_state.get_config = Mock(return_value={})
        mock_state.upsert_config = Mock()
        mock_state_cls.return_value = mock_state
        mock_tool_loader = Mock()
        mock_tool_loader.load_all_tools = Mock()
        mock_tool_loader.get_tool_schemas = Mock(return_value=[])
        mock_tool_loader_cls.return_value = mock_tool_loader

        with patch('sys.stdin.isatty', return_value=False):
            with patch('builtins.input', return_value='\x1b'):
                orch = TaskOrchestrator(
                    api_key='k', model='m', base_url='http://x',
                    workdir='.', agent='software_developer',
                )
                self.assertIsNone(orch._read_interactive_input('> '))


if __name__ == '__main__':
    unittest.main()
