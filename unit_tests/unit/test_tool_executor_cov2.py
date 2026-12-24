"""Extra tests for modules/tool_executor.py: ValueError on no logger, unknown tool, exception."""
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import Mock, patch

from modules.ai_handler import ToolCall
from modules.logger import OrchestratorLogger
from modules.tool_executor import ToolExecutor
from modules.tool_loader import ToolLoader


class TestToolExecutorInit(unittest.TestCase):
    """Line 19: ValueError if logger_instance is None."""

    def test_missing_logger_raises(self):
        with self.assertRaisesRegex(ValueError, 'logger_instance is required'):
            ToolExecutor(logger_instance=None)


class TestExecuteToolsUnknownTool(unittest.TestCase):
    """Line 201: unknown tool type raises ValueError -> error output."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.logger = OrchestratorLogger(name='test_te_unknown')
        project_root = os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        )
        tl = ToolLoader(tools_dir=os.path.join(project_root, 'tools'))
        tl.load_all_tools()
        self.te = ToolExecutor(
            state_manager=None, workdir=self.tmp,
            tool_loader=tl, logger_instance=self.logger,
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unknown_tool_type_returns_error(self):
        call = ToolCall(id='u1', type='nonexistent_tool', args={})
        outputs = self.te.execute_tools([call])
        self.assertEqual(len(outputs), 1)
        result = json.loads(outputs[0]['output'])
        self.assertEqual(result['status'], 'error')
        self.assertIn('Unknown tool type', result['message'])

    def test_tool_execution_exception_caught(self):
        """Lines 225-228: tool raises -> error output appended."""
        call = ToolCall(id='e1', type='shell', args={'command': 'ls'})
        # Patch get_tool to return a function that raises.
        def boom(args, ctx):
            raise RuntimeError('tool blew up')
        with patch.object(self.te.tool_loader, 'get_tool', return_value=boom):
            outputs = self.te.execute_tools([call])
        self.assertEqual(len(outputs), 1)
        result = json.loads(outputs[0]['output'])
        self.assertEqual(result['status'], 'error')
        self.assertIn('tool blew up', result['message'])


class TestMergeRangeEdgeCases(unittest.TestCase):
    """Lines 102, 108-114, 119, 123-124: range merge edge cases."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.logger = OrchestratorLogger(name='test_te_merge_edge')
        project_root = os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        )
        tl = ToolLoader(tools_dir=os.path.join(project_root, 'tools'))
        tl.load_all_tools()
        self.te = ToolExecutor(
            state_manager=None, workdir=self.tmp,
            tool_loader=tl, logger_instance=self.logger,
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_end_line_minus_one_means_eof(self):
        """Line 102: end_line == -1 means last line."""
        f = os.path.join(self.tmp, 'a.txt')
        with open(f, 'w') as fh:
            fh.write('l1\nl2\nl3\n')
        self.te.read_files.add(os.path.realpath(f))
        call = ToolCall(id='c1', type='write_file', args={
            'file_path': 'a.txt', 'workdir': self.tmp,
            'start_line': 2, 'end_line': -1,
            'new_content': 'replacement\n',
        })
        # Single call, no merge needed; just verify it runs.
        merged, _ = self.te._merge_write_file_calls([call])
        self.assertEqual(len(merged), 1)

    def test_new_lines_not_a_list_warns(self):
        """Lines 108-114: new_lines is not a list -> treated as empty."""
        f = os.path.join(self.tmp, 'b.txt')
        with open(f, 'w') as fh:
            fh.write('l1\nl2\n')
        self.te.read_files.add(os.path.realpath(f))
        call1 = ToolCall(id='c1', type='write_file', args={
            'file_path': 'b.txt', 'workdir': self.tmp,
            'start_line': 1, 'end_line': 1,
            'new_lines': 'not a list',  # wrong type
        })
        call2 = ToolCall(id='c2', type='write_file', args={
            'file_path': 'b.txt', 'workdir': self.tmp,
            'start_line': 2, 'end_line': 2,
            'new_content': 'replacement\n',
        })
        merged, _ = self.te._merge_write_file_calls([call1, call2])
        self.assertEqual(len(merged), 1)

    def test_new_content_not_a_string_warns(self):
        """Line 119: new_content is not a string -> treated as empty."""
        f = os.path.join(self.tmp, 'c.txt')
        with open(f, 'w') as fh:
            fh.write('l1\nl2\n')
        self.te.read_files.add(os.path.realpath(f))
        call1 = ToolCall(id='c1', type='write_file', args={
            'file_path': 'c.txt', 'workdir': self.tmp,
            'start_line': 1, 'end_line': 1,
            'new_content': 12345,  # not a string
        })
        call2 = ToolCall(id='c2', type='write_file', args={
            'file_path': 'c.txt', 'workdir': self.tmp,
            'start_line': 2, 'end_line': 2,
            'new_content': 'replacement\n',
        })
        merged, _ = self.te._merge_write_file_calls([call1, call2])
        self.assertEqual(len(merged), 1)

    def test_invalid_start_line_warns(self):
        """Lines 123-124: start_line out of bounds -> warn and skip."""
        f = os.path.join(self.tmp, 'd.txt')
        with open(f, 'w') as fh:
            fh.write('l1\n')
        self.te.read_files.add(os.path.realpath(f))
        call1 = ToolCall(id='c1', type='write_file', args={
            'file_path': 'd.txt', 'workdir': self.tmp,
            'start_line': 999,  # way out of bounds
            'end_line': 999,
            'new_content': 'x\n',
        })
        call2 = ToolCall(id='c2', type='write_file', args={
            'file_path': 'd.txt', 'workdir': self.tmp,
            'start_line': 1, 'end_line': 1,
            'new_content': 'y\n',
        })
        merged, _ = self.te._merge_write_file_calls([call1, call2])
        self.assertEqual(len(merged), 1)


if __name__ == '__main__':
    unittest.main()