"""Extra tests for modules/task_orchestrator.py: memory index success, readline paths."""
import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from modules.task_orchestrator import TaskOrchestrator


class TestLoadConfigsMemoryIndexSuccess(unittest.TestCase):
    """Line 139: memory index is non-empty -> stored in configs."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_memory_index_included_when_nonempty(self, mock_state_cls, mock_tool_loader_cls):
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
            mock_ml.load = Mock()
            mock_ml.get_index_block = Mock(return_value='Memory (read body to use):\n- foo')
            mock_ml_cls.return_value = mock_ml
            orch = TaskOrchestrator(
                api_key='k', model='m', base_url='http://x',
                workdir=self.tmp, agent='software_developer',
            )
            configs = orch.load_configs()
            self.assertIn('memory_index', configs)
            self.assertIn('foo', configs['memory_index'])


class TestEnterInteractiveReadlineError(unittest.TestCase):
    """Lines 239-240: readline history file error is caught and warned."""

    @patch('modules.task_orchestrator.ToolLoader')
    @patch('modules.task_orchestrator.StateManager')
    def test_readline_history_error_warns(self, mock_state_cls, mock_tool_loader_cls):
        mock_state = Mock()
        mock_state.init_db = Mock()
        mock_state.get_config = Mock(return_value={})
        mock_state.upsert_config = Mock()
        mock_state_cls.return_value = mock_state
        mock_tool_loader = Mock()
        mock_tool_loader.load_all_tools = Mock()
        mock_tool_loader.get_tool_schemas = Mock(return_value=[])
        mock_tool_loader_cls.return_value = mock_tool_loader

        logger = Mock()
        orch = TaskOrchestrator(
            api_key='k', model='m', base_url='http://x',
            workdir='.', agent='software_developer',
            logger_instance=logger,
        )
        # Patch os.path.exists to return True so read_history_file is called,
        # and patch readline to raise.
        with patch('os.path.exists', return_value=True):
            with patch('modules.task_orchestrator.readline') as mock_readline:
                mock_readline.read_history_file = Mock(
                    side_effect=OSError('history broken'))
                # The function loops on True; we break out via input EOF.
                with patch('sys.stdin.isatty', return_value=False):
                    with patch('builtins.input', side_effect=EOFError):
                        import pytest
                        with pytest.raises(SystemExit):
                            orch.enter_interactive()
                logger.warning.assert_called()


if __name__ == '__main__':
    unittest.main()
