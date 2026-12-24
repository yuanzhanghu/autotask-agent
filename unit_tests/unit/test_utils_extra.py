"""Extra tests for modules/utils.py: non-dict args, write_file with start/end lines."""
import unittest

from modules.utils import summarize_tool_call


class TestSummarizeToolCallNonDict(unittest.TestCase):
    def test_non_dict_args_truncated(self):
        s = summarize_tool_call('shell', 'a' * 500)
        self.assertTrue(s.startswith('shell('))
        self.assertIn('...(+', s)

    def test_non_dict_args_short(self):
        s = summarize_tool_call('shell', 'short')
        self.assertEqual(s, "shell(short)")


class TestSummarizeWriteFileLines(unittest.TestCase):
    def test_write_file_with_start_and_end(self):
        s = summarize_tool_call('write_file', {
            'file_path': 'a.py',
            'start_line': 5,
            'end_line': 10,
            'new_content': 'hello world',
        })
        self.assertIn('lines 5-10', s)
        self.assertIn('11 chars', s)

    def test_write_file_with_only_start(self):
        s = summarize_tool_call('write_file', {
            'file_path': 'a.py',
            'start_line': 5,
            'new_content': 'hi',
        })
        self.assertIn('lines 5--1', s)

    def test_write_file_with_only_end(self):
        s = summarize_tool_call('write_file', {
            'file_path': 'a.py',
            'end_line': 7,
            'new_content': 'hi',
        })
        self.assertIn('lines 1-7', s)


if __name__ == '__main__':
    unittest.main()