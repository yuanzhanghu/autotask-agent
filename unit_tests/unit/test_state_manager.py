import unittest
import tempfile
import os
import json
import sqlite3
from modules.state_manager import StateManager

class TestStateManager(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, 'test_autotask.db')
        self.sm = StateManager(db_path=self.db_path)
        self.sm.init_db()

    def tearDown(self):
        self.sm.close()
        if os.path.exists(self.db_path):
            os.remove(self.db_path)
        os.rmdir(self.temp_dir)

    def test_init_db_creates_tables(self):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name = 'configs';")
        tables = cursor.fetchall()
        self.assertEqual(len(tables), 1)
        conn.close()

    def test_upsert_config(self):
        data = {'agent1': 'prompt'}
        self.sm.upsert_config('agents', data)
        retrieved = self.sm.get_config('agents')
        self.assertEqual(retrieved, data)

    def test_get_config_nonexistent(self):
        result = self.sm.get_config('nonexistent')
        self.assertIsNone(result)

    def test_set_last_response_id(self):
        response_id = 'resp123'
        self.sm.set_last_response_id(response_id)
        retrieved = self.sm.get_last_response_id()
        self.assertEqual(retrieved, response_id)

    def test_get_last_response_id_nonexistent(self):
        result = self.sm.get_last_response_id()
        self.assertIsNone(result)

if __name__ == '__main__':
    unittest.main()
