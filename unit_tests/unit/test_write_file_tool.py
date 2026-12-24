"""Tests for tools/write_file.py covering full/range writes, validation and errors."""
import os
import sys
import importlib.util
import tempfile
import shutil
import unittest
from unittest.mock import Mock


def _load_write_file_module():
    here = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(os.path.dirname(here))
    path = os.path.join(project_root, 'tools', 'write_file.py')
    spec = importlib.util.spec_from_file_location('write_file_tool_under_test', path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['write_file_tool_under_test'] = mod
    spec.loader.exec_module(mod)
    return mod


write_file_mod = _load_write_file_module()


class TestWriteFileTool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.logger = Mock()
        self.ctx = {'logger': self.logger}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _exec(self, **kwargs):
        return write_file_mod.execute(kwargs, self.ctx)

    def test_full_write_creates_file(self):
        r = self._exec(file_path='new.txt', new_content='a\nb\nc', workdir=self.tmp)
        self.assertEqual(r['status'], 'success')
        self.assertEqual(r['lines_written'], 3)
        with open(os.path.join(self.tmp, 'new.txt')) as f:
            self.assertEqual(f.read(), 'a\nb\nc')

    def test_full_write_empty_content(self):
        r = self._exec(file_path='empty.txt', new_content='', workdir=self.tmp)
        self.assertEqual(r['status'], 'success')
        self.assertEqual(r['lines_written'], 0)

    def test_full_write_overwrites(self):
        p = os.path.join(self.tmp, 'overwrite.txt')
        with open(p, 'w') as f:
            f.write('original')
        r = self._exec(file_path='overwrite.txt', new_content='replaced\n', workdir=self.tmp)
        self.assertEqual(r['status'], 'success')
        with open(p) as f:
            self.assertEqual(f.read(), 'replaced\n')

    def test_range_replace_existing_file(self):
        p = os.path.join(self.tmp, 'r.txt')
        with open(p, 'w') as f:
            f.write('a\nb\nc\nd\ne')
        r = self._exec(file_path='r.txt', new_content='X\nY', workdir=self.tmp, start_line=2, end_line=3)
        self.assertEqual(r['status'], 'success')
        with open(p) as f:
            self.assertEqual(f.read().splitlines(), ['a', 'X', 'Y', 'd', 'e'])

    def test_range_end_minus_one(self):
        p = os.path.join(self.tmp, 'r2.txt')
        with open(p, 'w') as f:
            f.write('a\nb\nc')
        r = self._exec(file_path='r2.txt', new_content='Z', workdir=self.tmp, start_line=2, end_line=-1)
        self.assertEqual(r['status'], 'success')
        with open(p) as f:
            self.assertEqual(f.read().splitlines(), ['a', 'Z'])

    def test_range_delete_lines(self):
        p = os.path.join(self.tmp, 'del.txt')
        with open(p, 'w') as f:
            f.write('a\nb\nc\nd')
        r = self._exec(file_path='del.txt', new_content='', workdir=self.tmp, start_line=2, end_line=3)
        self.assertEqual(r['status'], 'success')
        with open(p) as f:
            self.assertEqual(f.read().splitlines(), ['a', 'd'])

    def test_range_on_nonexistent_file_error(self):
        r = self._exec(file_path='nope.txt', new_content='X', workdir=self.tmp, start_line=1, end_line=1)
        self.assertEqual(r['status'], 'error')
        self.assertIn('does not exist', r['message'])

    def test_range_start_line_below_one(self):
        p = os.path.join(self.tmp, 'r3.txt')
        with open(p, 'w') as f:
            f.write('a\nb')
        r = self._exec(file_path='r3.txt', new_content='X', workdir=self.tmp, start_line=0, end_line=1)
        self.assertEqual(r['status'], 'error')
        self.assertIn('start_line must be >= 1', r['message'])

    def test_range_start_gt_end(self):
        p = os.path.join(self.tmp, 'r4.txt')
        with open(p, 'w') as f:
            f.write('a\nb\nc')
        r = self._exec(file_path='r4.txt', new_content='X', workdir=self.tmp, start_line=3, end_line=1)
        self.assertEqual(r['status'], 'error')
        self.assertIn('Invalid range', r['message'])

    def test_range_out_of_bounds(self):
        p = os.path.join(self.tmp, 'r5.txt')
        with open(p, 'w') as f:
            f.write('a\nb')
        r = self._exec(file_path='r5.txt', new_content='X', workdir=self.tmp, start_line=10, end_line=20)
        self.assertEqual(r['status'], 'error')
        self.assertIn('out of bounds', r['message'])

    def test_invalid_content_type(self):
        r = self._exec(file_path='x.txt', new_content=123, workdir=self.tmp)
        self.assertEqual(r['status'], 'error')
        self.assertIn('new_content must be a string', r['message'])

    def test_invalid_path_blacklisted(self):
        r = self._exec(file_path='/etc/passwd', new_content='hax', workdir=self.tmp)
        self.assertEqual(r['status'], 'error')
        self.assertIn('Invalid path', r['message'])

    def test_no_write_permission(self):
        p = os.path.join(self.tmp, 'sub')
        os.makedirs(p)
        os.chmod(p, 0o500)
        try:
            r = self._exec(file_path='sub/foo.txt', new_content='hi', workdir=self.tmp)
            # write may fail at open() or at os.access; both surface as status=error
            self.assertEqual(r['status'], 'error')
        finally:
            os.chmod(p, 0o700)

    def test_absolute_file_path_under_workdir(self):
        abs_path = os.path.join(self.tmp, 'abs.txt')
        r = self._exec(file_path=abs_path, new_content='ok', workdir=self.tmp)
        self.assertEqual(r['status'], 'success')
        with open(abs_path) as f:
            self.assertEqual(f.read(), 'ok')

    def test_logger_diff_triggered(self):
        # No logger
        ctx = {'logger': None}
        r = write_file_mod.execute({'file_path': 'nl.txt', 'new_content': 'a', 'workdir': self.tmp}, ctx)
        self.assertEqual(r['status'], 'success')

    def test_log_diff_truncates_large(self):
        big_before = '\n'.join(f'line {i}' for i in range(2000))
        big_after = '\n'.join(f'changed {i}' for i in range(2000))
        # Direct call to internal _log_diff
        logger = Mock()
        write_file_mod._log_diff(big_before.splitlines(), big_after.splitlines(), '/tmp/x.txt', logger)
        logger.info.assert_called()
        msg = logger.info.call_args[0][0]
        self.assertIn('[diff truncated]', msg)

    def test_log_diff_no_logger_noop(self):
        # Should not raise
        write_file_mod._log_diff(['a'], ['b'], '/x.txt', None)

    def test_range_only_end_line_provided(self):
        """end_line provided without start_line → defaults start_line=1."""
        p = os.path.join(self.tmp, 'a.txt')
        with open(p, 'w') as f:
            f.write('a\nb\nc\nd')
        r = self._exec(file_path='a.txt', new_content='X', workdir=self.tmp, end_line=2)
        self.assertEqual(r['status'], 'success')

    def test_range_only_start_line_provided(self):
        """start_line provided without end_line → defaults end_line=-1."""
        p = os.path.join(self.tmp, 'a.txt')
        with open(p, 'w') as f:
            f.write('a\nb\nc')
        r = self._exec(file_path='a.txt', new_content='X', workdir=self.tmp, start_line=2)
        self.assertEqual(r['status'], 'success')

    def test_validate_file_path_exception(self):
        """Exception inside validate_file_path is captured."""
        from unittest.mock import patch as mpatch
        with mpatch('tools.write_file.validate_file_path', side_effect=RuntimeError('weird')):
            # We're patching the canonical import; our shim module loaded a separate
            # `write_file_tool_under_test` so we patch that namespace directly.
            with mpatch.object(write_file_mod, 'validate_file_path', side_effect=RuntimeError('weird')):
                r = self._exec(file_path='x.txt', new_content='hi', workdir=self.tmp)
        self.assertEqual(r['status'], 'error')
        self.assertIn('weird', r['message'])

    def test_write_failure_logs_error(self):
        """If open() raises during write, the except block logs and returns error."""
        from unittest.mock import patch as mpatch, mock_open
        with mpatch.object(write_file_mod, 'open', side_effect=IOError('disk full'), create=True):
            r = self._exec(file_path='x.txt', new_content='hi', workdir=self.tmp)
        self.assertEqual(r['status'], 'error')
        self.assertIn('disk full', r['message'])
        self.logger.error.assert_called()


if __name__ == '__main__':
    unittest.main()
