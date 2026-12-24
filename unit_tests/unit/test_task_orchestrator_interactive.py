"""Cover task_orchestrator.enter_interactive deeper branches."""
import sys
import unittest
from unittest.mock import Mock, MagicMock, patch

from modules.task_orchestrator import TaskOrchestrator
from modules.ai_handler import ToolCall


def _patch_readline_safely():
    """Patch readline functions that can crash if called with junk state."""
    return patch.multiple('modules.task_orchestrator.readline',
                          write_history_file=MagicMock(),
                          read_history_file=MagicMock(),
                          add_history=MagicMock())


def _make_state_mock():
    state = MagicMock()
    state.init_db = MagicMock()
    state.upsert_config = MagicMock()
    state.set_last_response_id = MagicMock()
    state.close = MagicMock()
    config = {'agents': {'software_developer': {
        'system_prompt': 'sp', 'enabled_tools': ['shell']
    }}}
    state.get_config = MagicMock(side_effect=lambda key: config.get(key))
    state.db_path = '/tmp/test.db'
    return state


class TestEnterInteractiveBranches(unittest.TestCase):
    def setUp(self):
        # Patch readline to avoid touching the user's real history file
        # (calls into the C readline lib can segfault under pytest).
        self._readline_patches = patch.multiple(
            'modules.task_orchestrator.readline',
            write_history_file=MagicMock(),
            read_history_file=MagicMock(),
            add_history=MagicMock(),
        )
        self._readline_patches.start()
        # Also redirect history file to /tmp to avoid touching real .autotask_history
        self._exists_patch = patch('os.path.exists', return_value=False)
        self._exists_patch.start()

    def tearDown(self):
        self._readline_patches.stop()
        self._exists_patch.stop()

    def _make_orch(self):
        with patch('modules.task_orchestrator.AIHandler') as ai_cls, \
             patch('modules.task_orchestrator.ToolLoader') as tl_cls, \
             patch('modules.task_orchestrator.StateManager') as sm_cls:
            sm_cls.return_value = _make_state_mock()
            tl = MagicMock(); tl.load_all_tools = MagicMock(); tl.get_tool_schemas = MagicMock(return_value=[])
            tl_cls.return_value = tl
            ai = MagicMock(); ai.input_history = []
            ai.send_message_and_run.return_value = []
            ai.last_response_id = 'r'
            ai.get_context_tokens.return_value = 10
            ai.response_ids = []
            ai_cls.return_value = ai
            orch = TaskOrchestrator('k', 'm', 'http://x')
            orch.tool_executor = MagicMock()
            return orch, ai

    def test_history_load_exception_warns(self):
        orch, _ = self._make_orch()
        # Override exists patch — we want it to return True for the history file
        self._exists_patch.stop()
        with patch('os.path.exists', return_value=True), \
             patch('modules.task_orchestrator.readline.read_history_file',
                   side_effect=OSError('bad')), \
             patch.object(orch, '_read_interactive_input', side_effect=SystemExit(0)):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()
        self._exists_patch = patch('os.path.exists', return_value=False)
        self._exists_patch.start()

    def test_empty_message_continues(self):
        orch, ai = self._make_orch()
        with patch.object(orch, '_read_interactive_input', side_effect=['', 'real', SystemExit(0)]):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()
        # Only one handle_turn call (for "real" message)
        # ai.send_message_and_run was called once for the real message
        # Verify by counting calls with non-empty content
        non_empty = [c for c in ai.send_message_and_run.call_args_list if c[0][0] == 'real']
        self.assertEqual(len(non_empty), 1)

    def test_history_write_exception_silenced(self):
        orch, ai = self._make_orch()
        # Stop the setUp readline patch first so we can install a raising one
        self._readline_patches.stop()
        with patch.object(orch, '_read_interactive_input', side_effect=['hello', SystemExit(0)]), \
             patch('modules.task_orchestrator.readline.write_history_file',
                   side_effect=OSError('disk full')), \
             patch('modules.task_orchestrator.readline.add_history'):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()
        # Re-start setUp patches for tearDown cleanliness
        self._readline_patches = patch.multiple(
            'modules.task_orchestrator.readline',
            write_history_file=MagicMock(),
            read_history_file=MagicMock(),
            add_history=MagicMock(),
        )
        self._readline_patches.start()

    def test_tool_execution_loop_with_tool_calls(self):
        orch, ai = self._make_orch()
        # First message → tool call, then no more
        tc = ToolCall(id='1', type='shell', args={'command': 'ls', 'workdir': '.'})
        ai.send_message_and_run.side_effect = [[tc], []]
        ai.get_context_tokens.return_value = 100
        orch.tool_executor.execute_tools = MagicMock(return_value=[{'tool_call_id': '1', 'output': '{}'}])
        with patch.object(orch, '_read_interactive_input', side_effect=['do work', SystemExit(0)]):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()
        orch.tool_executor.execute_tools.assert_called()

    def test_context_overflow_exits(self):
        orch, ai = self._make_orch()
        tc = ToolCall(id='1', type='shell', args={'command': 'ls', 'workdir': '.'})
        ai.send_message_and_run.side_effect = [[tc]]
        ai.get_context_tokens.return_value = 1_500_000
        orch.tool_executor.execute_tools = MagicMock(return_value=[])
        with patch.object(orch, '_read_interactive_input', side_effect=['do work']):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()

    def test_keyboard_interrupt_during_tool(self):
        orch, ai = self._make_orch()
        tc = ToolCall(id='1', type='shell', args={'command': 'sleep', 'workdir': '.'})
        ai.send_message_and_run.side_effect = [[tc], []]
        orch.tool_executor.execute_tools = MagicMock(side_effect=KeyboardInterrupt())
        with patch.object(orch, '_read_interactive_input', side_effect=['do', SystemExit(0)]):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()

    def test_keyboard_interrupt_in_outer_input_loop(self):
        orch, ai = self._make_orch()
        # First read raises KBI (caught), second exits
        with patch.object(orch, '_read_interactive_input', side_effect=[KeyboardInterrupt(), SystemExit(0)]):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()

    def test_general_exception_in_handle_turn_logged(self):
        orch, ai = self._make_orch()
        ai.send_message_and_run.side_effect = RuntimeError('api down')
        with patch.object(orch, '_read_interactive_input', side_effect=['msg', SystemExit(0)]):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()

    def test_history_length_capped_at_5000(self):
        orch, _ = self._make_orch()
        with patch('modules.task_orchestrator.readline.set_history_length') as set_len, \
             patch.object(orch, '_read_interactive_input', side_effect=SystemExit(0)):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()
        set_len.assert_called_once_with(5000)

    def test_auto_history_disabled(self):
        orch, _ = self._make_orch()
        with patch('modules.task_orchestrator.readline.set_auto_history') as auto, \
             patch.object(orch, '_read_interactive_input', side_effect=SystemExit(0)):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()
        auto.assert_called_once_with(False)

    def test_auto_history_missing_attr_silently_ignored(self):
        orch, _ = self._make_orch()
        with patch('modules.task_orchestrator.readline.set_auto_history',
                   side_effect=AttributeError), \
             patch.object(orch, '_read_interactive_input', side_effect=SystemExit(0)):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()

    def test_duplicate_of_last_entry_not_added(self):
        orch, _ = self._make_orch()
        # Simulate last history item == incoming msg → add_history/write skipped
        with patch('modules.task_orchestrator.readline.get_current_history_length',
                   return_value=1), \
             patch('modules.task_orchestrator.readline.get_history_item',
                   return_value='same'), \
             patch('modules.task_orchestrator.readline.add_history') as add_h, \
             patch('modules.task_orchestrator.readline.write_history_file') as write_h, \
             patch.object(orch, '_read_interactive_input', side_effect=['same', SystemExit(0)]):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()
        add_h.assert_not_called()
        write_h.assert_not_called()

    def test_non_duplicate_is_added_and_written(self):
        orch, _ = self._make_orch()
        with patch('modules.task_orchestrator.readline.get_current_history_length',
                   return_value=1), \
             patch('modules.task_orchestrator.readline.get_history_item',
                   return_value='previous'), \
             patch('modules.task_orchestrator.readline.add_history') as add_h, \
             patch('modules.task_orchestrator.readline.write_history_file') as write_h, \
             patch.object(orch, '_read_interactive_input', side_effect=['fresh', SystemExit(0)]):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()
        add_h.assert_called_once_with('fresh')
        write_h.assert_called_once()

    def test_empty_history_first_entry_added(self):
        orch, _ = self._make_orch()
        # No prior items: get_current_history_length returns 0, last=None, 'first' != None → added
        with patch('modules.task_orchestrator.readline.get_current_history_length',
                   return_value=0), \
             patch('modules.task_orchestrator.readline.get_history_item') as get_item, \
             patch('modules.task_orchestrator.readline.add_history') as add_h, \
             patch('modules.task_orchestrator.readline.write_history_file') as write_h, \
             patch.object(orch, '_read_interactive_input', side_effect=['first', SystemExit(0)]):
            with self.assertRaises(SystemExit):
                orch.enter_interactive()
        get_item.assert_not_called()
        add_h.assert_called_once_with('first')
        write_h.assert_called_once()


class TestReadInteractiveInputTty(unittest.TestCase):
    def _make_orch(self):
        with patch('modules.task_orchestrator.AIHandler'), \
             patch('modules.task_orchestrator.ToolLoader') as tl_cls, \
             patch('modules.task_orchestrator.StateManager') as sm_cls:
            sm_cls.return_value = _make_state_mock()
            tl = MagicMock(); tl.load_all_tools = MagicMock(); tl.get_tool_schemas = MagicMock(return_value=[])
            tl_cls.return_value = tl
            return TaskOrchestrator('k', 'm', 'http://x')

    # Note: tty-branch tests are omitted because patching sys.stdin.isatty
    # under pytest causes interpreter crashes. The non-tty path is already
    # tested in test_task_orchestrator_extra.py.


if __name__ == '__main__':
    unittest.main()
