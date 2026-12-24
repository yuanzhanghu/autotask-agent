"""Tests for autotask_verify_loop.py."""
import os
import sys
import runpy
import unittest
from unittest.mock import patch, MagicMock

import autotask_verify_loop


class TestVerifyLoop(unittest.TestCase):
    def _root(self):
        return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    def test_main_success_first_pass(self):
        with patch.object(sys, 'argv', ['autotask_verify_loop.py', '--task', 'hello']), \
             patch('autotask_verify_loop.SubAgent') as MockSA:
            inst = MagicMock()
            # First run: task; second run: verifier returns SUCCESS
            inst.run_task.side_effect = ['task-done', 'SUCCESS the file exists']
            MockSA.return_value = inst
            autotask_verify_loop.main()

    def test_main_loops_until_max_iters(self):
        with patch.object(sys, 'argv', ['autotask_verify_loop.py', '--task', 'hi',
                                        '--max-iters', '2']), \
             patch('autotask_verify_loop.SubAgent') as MockSA:
            inst = MagicMock()
            # Every iteration returns FAIL (2 calls per iter = 4)
            inst.run_task.side_effect = ['t1', 'FAIL nope', 't2', 'FAIL still no']
            MockSA.return_value = inst
            with self.assertRaises(SystemExit) as cm:
                autotask_verify_loop.main()
            self.assertEqual(cm.exception.code, 1)

    # NOTE: The top-level `if __name__ == '__main__':` block is excluded
    # from coverage by .coveragerc, so we don't run those runpy tests
    # (they're unreliable due to sys.modules pollution from tool_loader).


if __name__ == '__main__':
    unittest.main()
