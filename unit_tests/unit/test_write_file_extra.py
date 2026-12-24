"""Extra tests for tools/write_file.py: read_before_write gate (range edits)."""
import json
import os
import shutil
import tempfile
import unittest

from modules.tool_executor import ToolExecutor
from modules.tool_loader import ToolLoader
from modules.ai_handler import ToolCall
from modules.logger import OrchestratorLogger


class TestWriteFileReadBeforeWriteGate(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.logger = OrchestratorLogger(name='test_wf_gate')
        # __file__ = .../unit_tests/unit/test_write_file_extra.py
        # project_root = .../autotask
        project_root = os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        )
        tl = ToolLoader(tools_dir=os.path.join(project_root, 'tools'))
        tl.load_all_tools()
        self.te = ToolExecutor(
            state_manager=None, workdir=self.temp_dir,
            tool_loader=tl, logger_instance=self.logger,
        )
        # Create an existing file that the executor has NOT read yet.
        self.existing = os.path.join(self.temp_dir, 'a.py')
        with open(self.existing, 'w') as f:
            f.write('line1\nline2\nline3\n')

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_range_edit_without_prior_read_is_rejected(self):
        call = ToolCall(id='wf1', type='write_file', args={
            'file_path': 'a.py',
            'start_line': 1, 'end_line': 1,
            'new_content': 'replacement\n',
            'workdir': self.temp_dir,
        })
        outputs = self.te.execute_tools([call])
        self.assertEqual(len(outputs), 1)
        result = outputs[0]
        inner = json.loads(result.get('output', '{}'))
        self.assertEqual(inner.get('status'), 'error')
        self.assertIn('read_before_write', inner.get('message', ''))


if __name__ == '__main__':
    unittest.main()
