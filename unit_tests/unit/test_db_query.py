"""Tests for db_query.py: non-configs table branch."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest


class TestDBQuery(unittest.TestCase):
    def test_non_configs_table_prints_rows(self):
        # Build a tiny sqlite DB with a non-configs table, then run db_query.py
        # as a subprocess and assert it prints the rows without raising.
        with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as f:
            db_path = f.name
        try:
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE events (id INTEGER, msg TEXT)")
            conn.execute("INSERT INTO events VALUES (1, 'hello')")
            conn.execute("INSERT INTO events VALUES (2, 'world')")
            conn.commit()
            conn.close()
            result = subprocess.run(
                [sys.executable, 'db_query.py', db_path],
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            # The events table rows should appear in stdout.
            self.assertIn('(1, \'hello\')', result.stdout)
            self.assertIn('(2, \'world\')', result.stdout)
        finally:
            os.unlink(db_path)


if __name__ == '__main__':
    unittest.main()
