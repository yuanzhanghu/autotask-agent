import sqlite3
import json
import os
from typing import Optional, Dict, Any

class StateManager:
    def __init__(self, db_path: Optional[str] = None):
        # Get db_path from environment variable if not provided
        if db_path is None:
            db_path = os.getenv('AUTOTASK_DB_PATH', 'autotask.db')
        self.db_path = os.path.expanduser(db_path)
        self.conn = None

    def init_db(self):
        self._execute("""CREATE TABLE IF NOT EXISTS configs (key TEXT PRIMARY KEY, value_json TEXT NOT NULL); """)

    def _execute(self, query: str, params: tuple = ()):
        self.ensure_open()
        cursor = self.conn.cursor()
        cursor.execute(query, params)
        self.conn.commit()
        return cursor

    def upsert_config(self, key: str, value: Dict[str, Any]):
        json_value = json.dumps(value)
        self._execute('INSERT OR REPLACE INTO configs (key, value_json) VALUES (?, ?)', (key, json_value))

    def get_config(self, key: str) -> Optional[Dict[str, Any]]:
        cursor = self._execute('SELECT value_json FROM configs WHERE key = ?', (key,))
        row = cursor.fetchone()
        if row:
            return json.loads(row[0])
        return None

    def get_last_response_id(self) -> Optional[str]:
        config = self.get_config('last_response_id')
        return config['id'] if config else None

    def set_last_response_id(self, response_id: str):
        self.upsert_config('last_response_id', {'id': response_id})

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None

    def ensure_open(self):
        """Ensure the database connection is open."""
        if self.conn is None:
            self.conn = sqlite3.connect(self.db_path)
        try:
            test_cursor = self.conn.cursor()
            test_cursor.execute('SELECT 1')
            self.conn.commit()
        except sqlite3.Error:
            if self.conn:
                self.conn.close()
            self.conn = sqlite3.connect(self.db_path)

    def migrate_from_json(self, json_path):
        import json
        with open(json_path, 'r') as f:
            config = json.load(f)
        self.upsert_config('agents', config.get('agents', {}))
        self.upsert_config('high_level_experience', config.get('high_level_experience', {}))


# Example usage
if __name__ == '__main__':
    from modules.logger import OrchestratorLogger
    test_logger = OrchestratorLogger(name='test')
    sm = StateManager('test.db')
    sm.init_db()
    sm.upsert_config('agents', {'a': 1})
    test_logger.info(f"Test config: {sm.get_config('agents')}")
    sm.set_last_response_id('resp1')
    test_logger.info(f"Test last id: {sm.get_last_response_id()}")
    sm.close()
    os.remove('test.db')