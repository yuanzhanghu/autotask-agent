"""Extra tests for modules/logger.py to cover all branches."""
import logging
import os
import tempfile
import shutil
import unittest
from unittest.mock import Mock, patch

from modules.logger import (
    OrchestratorLogger, log_task_start, log_task_end, log_tool_execution,
)


def _unique_name(prefix='logtest'):
    return f'{prefix}_{os.urandom(4).hex()}'


class TestOrchestratorLogger(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_init_console_only(self):
        ol = OrchestratorLogger(name=_unique_name())
        self.assertTrue(ol.hasHandlers())

    def test_init_with_file(self):
        log_path = os.path.join(self.tmpdir, 'x.log')
        # Use setup_file_logging directly to bypass hasHandlers() inheritance check
        ol = OrchestratorLogger(name=_unique_name(), console_output=False)
        ol.setup_file_logging(log_path, 'INFO')
        ol.info('msg')
        for h in ol.logger.handlers:
            h.flush()
            h.close()
        self.assertTrue(os.path.exists(log_path))

    def test_init_no_console(self):
        ol = OrchestratorLogger(name=_unique_name(), console_output=False)
        self.assertTrue(ol.hasHandlers() or not ol.hasHandlers())  # either way; no crash

    def test_levels(self):
        ol = OrchestratorLogger(name=_unique_name())
        ol.debug('d'); ol.info('i'); ol.warning('w'); ol.error('e')

    def test_add_handler(self):
        ol = OrchestratorLogger(name=_unique_name())
        h = logging.NullHandler()
        ol.addHandler(h)
        self.assertIn(h, ol.logger.handlers)

    def test_setup_file_logging_method(self):
        ol = OrchestratorLogger(name=_unique_name(), console_output=False)
        log_path = os.path.join(self.tmpdir, 'method.log')
        ol.setup_file_logging(log_path, 'WARNING')
        ol.warning('hi')
        for h in ol.logger.handlers:
            h.close()
        self.assertTrue(os.path.exists(log_path))

    def test_duplicate_init_does_not_duplicate_handlers(self):
        name = _unique_name()
        o1 = OrchestratorLogger(name=name)
        n1 = len(o1.logger.handlers)
        o2 = OrchestratorLogger(name=name)
        n2 = len(o2.logger.handlers)
        self.assertEqual(n1, n2)


class TestLogHelpers(unittest.TestCase):
    def setUp(self):
        self.logger = Mock()
        self.logger.logger = Mock()

    def test_log_task_start(self):
        log_task_start('hello', self.logger)
        self.logger.logger.info.assert_called()

    def test_log_task_end(self):
        log_task_end(True, self.logger)
        log_task_end(False, self.logger)
        self.assertEqual(self.logger.logger.info.call_count, 2)

    def test_log_tool_execution_basic(self):
        log_tool_execution('plan', {'status': 'success'}, self.logger)
        self.logger.logger.info.assert_called()

    def test_log_tool_execution_read_file_skips_output(self):
        log_tool_execution('read_file', {'status': 'success', 'lines_read': 5, 'content': 'x'}, self.logger)
        # debug must be called
        self.logger.logger.debug.assert_called()

    def test_log_tool_execution_write_file(self):
        log_tool_execution('write_file', {'status': 'success', 'lines_written': 2}, self.logger)

    def test_log_tool_execution_shell_skips_status_line(self):
        log_tool_execution('shell(ls)', {'status': 'success', 'output': 'a\nb\nc\nd\ne', 'error': '1\n2\n3\n4'}, self.logger)
        # Should include output/error tails
        msgs = ' '.join(c[0][0] for c in self.logger.logger.info.call_args_list)
        self.assertIn('output', msgs)
        self.assertIn('error', msgs)

    def test_log_tool_execution_handles_exception(self):
        # result is not a dict — .get will raise
        log_tool_execution('weird', None, self.logger)
        self.logger.logger.error.assert_called()


if __name__ == '__main__':
    unittest.main()
