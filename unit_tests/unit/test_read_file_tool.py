"""Tests for tools/read_file.py."""
import os
import sys
import importlib.util
import tempfile
import shutil
import unittest
from unittest.mock import Mock


def _load_read_file_module():
    here = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(os.path.dirname(here))
    path = os.path.join(project_root, 'tools', 'read_file.py')
    spec = importlib.util.spec_from_file_location('read_file_tool_under_test', path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['read_file_tool_under_test'] = mod
    spec.loader.exec_module(mod)
    return mod


read_mod = _load_read_file_module()


class TestReadFileTool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.logger = Mock()
        self.ctx = {'logger': self.logger}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _exec(self, **kwargs):
        return read_mod.execute(kwargs, self.ctx)

    def _write(self, name, content):
        with open(os.path.join(self.tmp, name), 'w') as f:
            f.write(content)

    def test_read_full(self):
        self._write('a.txt', 'l1\nl2\nl3')
        r = self._exec(file_path='a.txt', workdir=self.tmp)
        self.assertEqual(r['status'], 'success')
        self.assertEqual(r['lines_read'], 3)
        self.assertIn('     1 l1', r['content'])
        self.assertIn('     3 l3', r['content'])

    def test_read_range(self):
        self._write('a.txt', 'l1\nl2\nl3\nl4')
        r = self._exec(file_path='a.txt', workdir=self.tmp, start_line=2, end_line=3)
        self.assertEqual(r['status'], 'success')
        self.assertEqual(r['lines_read'], 2)
        self.assertIn('     2 l2', r['content'])
        self.assertNotIn('l1', r['content'])

    def test_read_end_minus_one(self):
        self._write('a.txt', 'l1\nl2\nl3')
        r = self._exec(file_path='a.txt', workdir=self.tmp, start_line=2, end_line=-1)
        self.assertEqual(r['status'], 'success')
        self.assertEqual(r['lines_read'], 2)

    def test_read_missing_file(self):
        r = self._exec(file_path='nope.txt', workdir=self.tmp)
        self.assertEqual(r['status'], 'error')
        self.assertIn('does not exist', r['message'])

    def test_read_invalid_path(self):
        r = self._exec(file_path='/etc/passwd', workdir=self.tmp)
        self.assertEqual(r['status'], 'error')
        self.assertIn('Invalid path', r['message'])

    def test_read_too_large(self):
        # Write a file larger than 100KB
        big = 'x' * (101 * 1024)
        self._write('big.txt', big)
        r = self._exec(file_path='big.txt', workdir=self.tmp)
        self.assertEqual(r['status'], 'error')
        self.assertIn('exceeds 100KB', r['message'])

    def test_range_clamped_to_file_length(self):
        self._write('a.txt', 'l1\nl2')
        r = self._exec(file_path='a.txt', workdir=self.tmp, start_line=1, end_line=100)
        self.assertEqual(r['status'], 'success')
        self.assertEqual(r['lines_read'], 2)

    def test_range_start_above_end_returns_empty(self):
        self._write('a.txt', 'l1\nl2\nl3')
        r = self._exec(file_path='a.txt', workdir=self.tmp, start_line=10, end_line=5)
        self.assertEqual(r['status'], 'success')
        # start_idx > end_idx → empty
        self.assertEqual(r['lines_read'], 0)

    def test_negative_start_index_clamped(self):
        self._write('a.txt', 'a\nb')
        # start_line=0 → start_idx=-1, clamped to 0
        r = self._exec(file_path='a.txt', workdir=self.tmp, start_line=0)
        self.assertEqual(r['status'], 'success')
        self.assertEqual(r['lines_read'], 2)

    def test_unicode_decode_error_falls_to_error(self):
        # Write binary content that's not utf-8
        p = os.path.join(self.tmp, 'bin.txt')
        with open(p, 'wb') as f:
            f.write(b'\xff\xfe\x00\x01')
        r = self._exec(file_path='bin.txt', workdir=self.tmp)
        self.assertEqual(r['status'], 'error')

    def test_range_on_big_file_bypasses_whole_file_cap(self):
        # 500 lines of 'x'*200 → ~100KB total, well over the cap. A small
        # range slice must succeed despite the whole-file size.
        lines = [('x' * 200) for _ in range(2000)]
        self._write('big.txt', '\n'.join(lines))
        r = self._exec(file_path='big.txt', workdir=self.tmp,
                       start_line=100, end_line=110)
        self.assertEqual(r['status'], 'success')
        self.assertEqual(r['lines_read'], 11)
        # Line-number prefix should reflect the actual file line number.
        self.assertIn('   100 ', r['content'])
        self.assertIn('   110 ', r['content'])

    def test_slice_itself_exceeds_cap_errors(self):
        # Each line ~250 chars → 500 lines is ~125KB. A range that pulls in
        # too many lines must error at the slice level (not the file level).
        lines = [('y' * 250) for _ in range(1000)]
        self._write('big.txt', '\n'.join(lines))
        r = self._exec(file_path='big.txt', workdir=self.tmp,
                       start_line=1, end_line=-1)
        self.assertEqual(r['status'], 'error')
        self.assertIn('Slice exceeds 100KB cap', r['message'])
        # Error message should suggest the largest range that fits.
        self.assertIn('start_line=1, end_line=', r['message'])

    def test_streaming_does_not_load_full_file(self):
        # A 5MB file, but we only read 5 lines. The whole-file cap would have
        # rejected this in the old code; streaming should make it succeed.
        big_path = os.path.join(self.tmp, 'huge.txt')
        with open(big_path, 'w') as f:
            for i in range(50000):
                f.write(f'line-{i}\n')
        r = self._exec(file_path='huge.txt', workdir=self.tmp,
                       start_line=10000, end_line=10004)
        self.assertEqual(r['status'], 'success')
        self.assertEqual(r['lines_read'], 5)
        self.assertIn(' 10000 line-9999', r['content'])
        self.assertIn(' 10004 line-10003', r['content'])

    def test_whole_file_cap_message_mentions_range_hint(self):
        big = 'x' * (101 * 1024)
        self._write('big.txt', big)
        r = self._exec(file_path='big.txt', workdir=self.tmp)
        self.assertEqual(r['status'], 'error')
        self.assertIn('exceeds 100KB', r['message'])
        self.assertIn('start_line', r['message'])


if __name__ == '__main__':
    unittest.main()
