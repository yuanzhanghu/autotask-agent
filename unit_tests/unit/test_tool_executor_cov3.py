"""Extra tests for tool_executor.py: end_line=-1 and new_lines string coercion."""
import os
import shutil
import tempfile
import unittest

from modules.ai_handler import ToolCall
from modules.logger import OrchestratorLogger
from modules.tool_executor import ToolExecutor
from modules.tool_loader import ToolLoader


class TestMergeWithEndLineMinusOneAndStringCoercion(unittest.TestCase):
    """Lines 102, 114: end_line=-1 means EOF; new_lines items coerced to str."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.logger = OrchestratorLogger(name='test_te_cov3')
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

    def test_end_line_minus_one_and_string_lines(self):
        # File with 3 lines; first call uses end_line=-1 (EOF) and new_lines
        # containing non-string items -> both code paths must be hit.
        f = os.path.join(self.tmp, 'e.txt')
        with open(f, 'w') as fh:
            fh.write('l1\nl2\nl3\n')
        self.te.read_files.add(os.path.realpath(f))
        call1 = ToolCall(id='c1', type='write_file', args={
            'file_path': 'e.txt', 'workdir': self.tmp,
            'start_line': 1, 'end_line': -1,
            'new_lines': [42, 'hello', 3.14],  # non-strings -> coerced
        })
        call2 = ToolCall(id='c2', type='write_file', args={
            'file_path': 'e.txt', 'workdir': self.tmp,
            'start_line': 2, 'end_line': 2,
            'new_content': 'appended\n',
        })
        merged, _ = self.te._merge_write_file_calls([call1, call2])
        self.assertEqual(len(merged), 1)
