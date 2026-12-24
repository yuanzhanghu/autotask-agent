"""Extra tests for modules/task_orchestrator.py: readline history exception path."""
import sys
import unittest
from unittest.mock import Mock, patch

from modules.task_orchestrator import TaskOrchestrator


class TestEnterInteractiveHistoryException(unittest.TestCase):
    """Lines 239-240: readline history handling raises -> swallowed."""

    def test_history_exception_is_swallowed(self):
        with patch('modules.task_orchestrator.ToolLoader') as mock_tl_cls, \
             patch('modules.task_orchestrator.StateManager') as mock_sm_cls:
            mock_state = Mock()
            mock_state.init_db = Mock()
            mock_state.get_config = Mock(return_value={})
            mock_state.upsert_config = Mock()
            mock_sm_cls.return_value = mock_state
            mock_tl = Mock()
            mock_tl.load_all_tools = Mock()
            mock_tl.get_tool_schemas = Mock(return_value=[])
            mock_tl_cls.return_value = mock_tl
            orch = TaskOrchestrator(
                api_key='k', model='m', base_url='http://x',
                workdir='.', agent='software_developer',
            )

        # Patch readline.get_current_history_length to raise -> the except
        # block at lines 239-240 catches it.
        with patch('sys.stdin.isatty', return_value=False), \
             patch('builtins.input', side_effect=['hello', EOFError]), \
             patch('modules.task_orchestrator.readline') as mock_readline:
            mock_readline.get_current_history_length = Mock(
                side_effect=OSError('history broken'))
            with self.assertRaises(SystemExit):
                orch.enter_interactive()


if __name__ == '__main__':
    unittest.main()
