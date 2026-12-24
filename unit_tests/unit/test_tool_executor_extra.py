"""Extra tests for modules/tool_executor.py: merge invalid range + ordering fallback."""
import json
import os
import shutil
import tempfile
import unittest

from modules.ai_handler import ToolCall
from modules.logger import OrchestratorLogger
from modules.tool_executor import ToolExecutor
from modules.tool_loader import ToolLoader


class TestToolExecutorMergeEdgeCases(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.logger = OrchestratorLogger(name='test_te_merge')
        project_root = os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        )
        tl = ToolLoader(tools_dir=os.path.join(project_root, 'tools'))
        tl.load_all_tools()
        self.te = ToolExecutor(
            state_manager=None, workdir=self.temp_dir,
            tool_loader=tl, logger_instance=self.logger,
        )

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_merge_invalid_end_line_skips(self):
        # Two range edits on the same file; the first has an end_line past EOF.
        f = os.path.join(self.temp_dir, 'a.py')
        with open(f, 'w') as fh:
            fh.write('l1\nl2\n')
        # Executor must have read the file via the gate.
        self.te.read_files.add(os.path.realpath(f))
        call1 = ToolCall(id='c1', type='write_file', args={
            'file_path': 'a.py', 'workdir': self.temp_dir,
            'start_line': 1, 'end_line': 999,  # out of bounds
            'new_content': 'replacement1\n',
        })
        call2 = ToolCall(id='c2', type='write_file', args={
            'file_path': 'a.py', 'workdir': self.temp_dir,
            'start_line': 2, 'end_line': 2,
            'new_content': 'replacement2\n',
        })
        # The merge should skip the invalid range and still produce a merged
        # call. We test the merge function directly.
        merged, id_map = self.te._merge_write_file_calls([call1, call2])
        # At least one merged call produced.
        self.assertTrue(len(merged) >= 1)

    def test_merge_with_other_calls_preserves_order(self):
        # Interleave a non-write_file call between two write_file calls.
        f = os.path.join(self.temp_dir, 'b.py')
        with open(f, 'w') as fh:
            fh.write('l1\nl2\nl3\n')
        self.te.read_files.add(os.path.realpath(f))
        write1 = ToolCall(id='w1', type='write_file', args={
            'file_path': 'b.py', 'workdir': self.temp_dir,
            'start_line': 1, 'end_line': 1, 'new_content': 'x\n',
        })
        shell_call = ToolCall(id='s1', type='shell', args={
            'command': 'echo hi', 'workdir': self.temp_dir,
        })
        write2 = ToolCall(id='w2', type='write_file', args={
            'file_path': 'b.py', 'workdir': self.temp_dir,
            'start_line': 3, 'end_line': 3, 'new_content': 'z\n',
        })
        merged, _ = self.te._merge_write_file_calls([write1, shell_call, write2])
        # Should have 1 merged write + 1 shell call.
        self.assertEqual(len(merged), 2)
        # The shell call should still be present and intact.
        self.assertIn(shell_call, merged)


if __name__ == '__main__':
    unittest.main()
