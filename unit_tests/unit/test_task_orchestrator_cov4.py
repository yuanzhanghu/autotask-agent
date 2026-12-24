"""Extra tests for modules/task_orchestrator.py: readline ImportError fallback."""
import sys
import unittest
from unittest.mock import Mock, patch

from modules.task_orchestrator import TaskOrchestrator


class TestReadInteractiveInputReadlineImportError(unittest.TestCase):
    """Lines 289-290: readline import raises ImportError -> fallback to input()."""

    def test_readline_import_error_falls_back_to_input(self):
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

        with patch('sys.stdin.isatty', return_value=True), \
             patch.dict(sys.modules, {'readline': None}), \
             patch('builtins.input', return_value='fallback line'):
            result = orch._read_interactive_input('> ')
        self.assertEqual(result, 'fallback line')


if __name__ == '__main__':
    unittest.main()
