import unittest
from modules.utils import safe_quote_shell, validate_file_path

class TestUtils(unittest.TestCase):
    def test_safe_quote_shell(self):
        self.assertEqual(safe_quote_shell(['echo', 'hello world']), "echo 'hello world'")
        self.assertEqual(safe_quote_shell(['cmd', 'arg;evil']), "cmd 'arg;evil'")

    def test_validate_file_path_safe(self):
        self.assertTrue(validate_file_path('./valid.txt', '/tmp/test'))

    def test_validate_file_path_unsafe(self):
        # Assuming /etc is blacklisted
        self.assertFalse(validate_file_path('/etc/passwd', '/tmp/test'))

if __name__ == '__main__':
    unittest.main()
