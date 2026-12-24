"""Hit the OrchestratorLogger handler-setup branches (lines 26-35)."""
import logging
import os
import tempfile
import shutil
import unittest

from modules.logger import OrchestratorLogger


class TestLoggerHandlerSetup(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        # Wipe handlers on root, autotask parent, and any 'autotask.*' sub-loggers
        # so that hasHandlers() on a freshly-named child returns False.
        self._saved = {}
        for name in ['', 'autotask']:
            lg = logging.getLogger(name)
            self._saved[name] = (list(lg.handlers), lg.propagate)
            lg.handlers = []

    def tearDown(self):
        for name, (handlers, propagate) in self._saved.items():
            lg = logging.getLogger(name)
            lg.handlers = handlers
            lg.propagate = propagate
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_init_with_console_actually_adds_handler(self):
        # Use a unique name and clear that specific logger too
        name = 'console_branch_' + os.urandom(4).hex()
        child = logging.getLogger(f'autotask.{name}')
        child.handlers = []
        ol = OrchestratorLogger(name=name, console_output=True)
        # Should have added a stream handler
        types = [type(h) for h in ol.logger.handlers]
        self.assertIn(logging.StreamHandler, types)

    def test_init_with_file_actually_adds_handler(self):
        name = 'file_branch_' + os.urandom(4).hex()
        child = logging.getLogger(f'autotask.{name}')
        child.handlers = []
        log_path = os.path.join(self.tmpdir, 'x.log')
        ol = OrchestratorLogger(name=name, console_output=False, log_file=log_path, file_level='INFO')
        ol.info('hi')
        for h in ol.logger.handlers:
            h.flush(); h.close()
        self.assertTrue(os.path.exists(log_path))


if __name__ == '__main__':
    unittest.main()
