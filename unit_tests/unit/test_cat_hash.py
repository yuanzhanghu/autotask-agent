"""Tests for cat_hash.py: IOError/OSError and generic Exception paths."""
import os
import tempfile
import unittest

from cat_hash import get_hash_line_list


class TestGetHashLineListErrors(unittest.TestCase):
    def test_nonexistent_file_returns_none(self):
        # open() raises FileNotFoundError (subclass of OSError) -> None.
        result = get_hash_line_list('/no/such/file.txt')
        self.assertIsNone(result)

    def test_empty_file(self):
        # An empty file is valid input; returns empty lists.
        with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.txt') as f:
            f.write('')
            path = f.name
        try:
            result = get_hash_line_list(path)
            self.assertEqual(result, ([], []))
        finally:
            os.unlink(path)

    def test_simple_file(self):
        with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.txt') as f:
            f.write('a\nb\nc\n')
            path = f.name
        try:
            result = get_hash_line_list(path)
            self.assertIsNotNone(result)
            hashes, lines = result
            self.assertEqual(len(hashes), 3)
            self.assertEqual(lines, ['a', 'b', 'c'])
            # Each hash is 6 hex chars.
            for h in hashes:
                self.assertEqual(len(h), 6)
        finally:
            os.unlink(path)

    def test_directory_raises(self):
        # Opening a directory raises IsADirectoryError (OSError subclass) -> None.
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(get_hash_line_list(d))


if __name__ == '__main__':
    unittest.main()
