"""Extra tests for modules/state_manager.py covering env vars, migrate, ensure_open recovery."""
import json
import os
import sqlite3
import tempfile
import shutil
import unittest
from unittest.mock import patch

from modules.state_manager import StateManager


class TestStateManagerExtra(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dbpath = os.path.join(self.tmp, 'test.db')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_env_var_default(self):
        env_db = os.path.join(self.tmp, 'envvar.db')
        with patch.dict(os.environ, {'AUTOTASK_DB_PATH': env_db}, clear=False):
            sm = StateManager()
            self.assertEqual(sm.db_path, env_db)

    def test_tilde_expansion(self):
        sm = StateManager('~/file.db')
        self.assertNotIn('~', sm.db_path)
        self.assertTrue(sm.db_path.endswith('/file.db'))

    def test_init_and_basic_ops(self):
        sm = StateManager(self.dbpath)
        sm.init_db()
        sm.upsert_config('k', {'a': 1})
        self.assertEqual(sm.get_config('k'), {'a': 1})
        sm.close()

    def test_get_config_missing(self):
        sm = StateManager(self.dbpath)
        sm.init_db()
        self.assertIsNone(sm.get_config('nope'))
        sm.close()

    def test_last_response_id_roundtrip(self):
        sm = StateManager(self.dbpath)
        sm.init_db()
        self.assertIsNone(sm.get_last_response_id())
        sm.set_last_response_id('resp-42')
        self.assertEqual(sm.get_last_response_id(), 'resp-42')
        sm.close()

    def test_close_idempotent(self):
        sm = StateManager(self.dbpath)
        sm.init_db()
        sm.close()
        sm.close()  # no error

    def test_ensure_open_reopens_after_close(self):
        sm = StateManager(self.dbpath)
        sm.init_db()
        sm.close()
        # New op should reopen the connection
        sm.upsert_config('reopened', {'ok': True})
        self.assertEqual(sm.get_config('reopened'), {'ok': True})
        sm.close()

    def test_ensure_open_recovers_from_broken_conn(self):
        sm = StateManager(self.dbpath)
        sm.init_db()
        # Force a broken connection: close the underlying conn manually
        sm.conn.close()
        # ensure_open should detect failure and reopen
        sm.ensure_open()
        # Sanity: usable
        sm.upsert_config('after', {'ok': True})
        self.assertEqual(sm.get_config('after'), {'ok': True})
        sm.close()

    def test_migrate_from_json(self):
        sm = StateManager(self.dbpath)
        sm.init_db()
        json_path = os.path.join(self.tmp, 'cfg.json')
        with open(json_path, 'w') as f:
            json.dump({'agents': {'a1': {'x': 1}}, 'high_level_experience': {'plan': 'p'}}, f)
        sm.migrate_from_json(json_path)
        self.assertEqual(sm.get_config('agents'), {'a1': {'x': 1}})
        self.assertEqual(sm.get_config('high_level_experience'), {'plan': 'p'})
        sm.close()


if __name__ == '__main__':
    unittest.main()
