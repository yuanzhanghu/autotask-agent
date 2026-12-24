"""Extra tests for modules/task_orchestrator.py: readline tty path in _read_interactive_input."""
import sys
import unittest
from unittest.mock import Mock, patch

from modules.task_orchestrator import TaskOrchestrator


def _make_orchestrator():
    """Helper: build an orchestrator with mocked state/tool loaders."""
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
    return orch


class TestReadInteractiveInputReadline(unittest.TestCase):
    """Lines 282-290: readline tty path (sys.stdin.isatty() == True)."""

    def test_readline_tty_returns_line(self):
        orch = _make_orchestrator()
        # Patch sys.stdin.isatty AND the readline module in sys.modules so the
        # function-level `import readline` picks up our mock.
        fake_readline = Mock()
        fake_readline.readline = Mock(return_value='hello from readline\n')
        with patch('sys.stdin.isatty', return_value=True), \
             patch.dict(sys.modules, {'readline': fake_readline}):
            result = orch._read_interactive_input('> ')
        self.assertEqual(result, 'hello from readline\n')
        fake_readline.set_completer.assert_called_with(None)

    def test_readline_tty_esc_returns_none(self):
        orch = _make_orchestrator()
        fake_readline = Mock()
        fake_readline.readline = Mock(return_value='\x1b')
        with patch('sys.stdin.isatty', return_value=True), \
             patch.dict(sys.modules, {'readline': fake_readline}):
            self.assertIsNone(orch._read_interactive_input('> '))


if __name__ == '__main__':
    unittest.main()
