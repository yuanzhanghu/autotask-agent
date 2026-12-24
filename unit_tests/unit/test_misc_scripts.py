"""Tests for top-level utility scripts: cat_hash, db_query, token_estimate, shell_helper, sub_agent."""
import hashlib
import os
import runpy
import sys
import tempfile
import shutil
import unittest
from unittest.mock import Mock, MagicMock, patch


# ----------------------------- cat_hash.py -----------------------------------

import cat_hash


class TestCatHash(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_append_log_ok(self):
        # Switch CWD so that log.txt lands in tmp
        cwd = os.getcwd()
        try:
            os.chdir(self.tmp)
            cat_hash.append_log('hello')
            with open('log.txt') as f:
                self.assertIn('hello', f.read())
        finally:
            os.chdir(cwd)

    def test_append_log_failure_silent(self):
        # Patch open to raise — should swallow
        with patch('builtins.open', side_effect=OSError('denied')):
            cat_hash.append_log('x')

    def test_get_line_hash(self):
        h = cat_hash.get_line_hash('/x', 0)
        expected = hashlib.md5(b'/x0').hexdigest()[:6]
        self.assertEqual(h, expected)

    def test_get_hash_line_list_existing(self):
        p = os.path.join(self.tmp, 'f.txt')
        with open(p, 'w') as f:
            f.write('a\nb\nc')
        hashes, lines = cat_hash.get_hash_line_list(p)
        self.assertEqual(lines, ['a', 'b', 'c'])
        self.assertEqual(len(hashes), 3)

    def test_get_hash_line_list_missing(self):
        self.assertIsNone(cat_hash.get_hash_line_list('/no/such/file.xyz'))

    def test_get_hash_line_list_oserror(self):
        with patch('builtins.open', side_effect=OSError('denied')):
            self.assertIsNone(cat_hash.get_hash_line_list('/x'))

    def test_get_hash_line_list_unexpected_exception(self):
        with patch('os.path.exists', side_effect=RuntimeError('weird')):
            self.assertIsNone(cat_hash.get_hash_line_list('/x'))

    def test_display_file_with_hashes(self):
        p = os.path.join(self.tmp, 'f.txt')
        with open(p, 'w') as f:
            f.write('a\nb')
        result = cat_hash.display_file_with_hashes(p)
        self.assertIn('a', result)
        self.assertIn('b', result)

    def test_display_missing(self):
        self.assertIsNone(cat_hash.display_file_with_hashes('/no/such'))

    def test_find_hash_range_normal(self):
        p = os.path.join(self.tmp, 'f.txt')
        with open(p, 'w') as f:
            f.write('a\nb\nc\nd')
        hashes, _ = cat_hash.get_hash_line_list(p)
        r = cat_hash.find_hash_range(p, hashes[1], hashes[3])
        self.assertEqual(r, (1, 3))

    def test_find_hash_range_missing(self):
        p = os.path.join(self.tmp, 'f.txt')
        with open(p, 'w') as f:
            f.write('a')
        hashes, _ = cat_hash.get_hash_line_list(p)
        self.assertIsNone(cat_hash.find_hash_range(p, 'aaaaaa', hashes[0]))

    def test_find_hash_range_inverted(self):
        p = os.path.join(self.tmp, 'f.txt')
        with open(p, 'w') as f:
            f.write('a\nb\nc')
        hashes, _ = cat_hash.get_hash_line_list(p)
        self.assertIsNone(cat_hash.find_hash_range(p, hashes[2], hashes[0]))

    def test_find_hash_range_unreadable(self):
        self.assertIsNone(cat_hash.find_hash_range('/no/such', 'a', 'b'))

    def test_validate_hash_range_ok(self):
        p = os.path.join(self.tmp, 'f.txt')
        with open(p, 'w') as f:
            f.write('a\nb\nc')
        hashes, _ = cat_hash.get_hash_line_list(p)
        ok, msg = cat_hash.validate_hash_range(p, hashes[0], hashes[2])
        self.assertTrue(ok)
        self.assertIn('Valid', msg)

    def test_validate_hash_range_empty_file(self):
        p = os.path.join(self.tmp, 'empty.txt')
        with open(p, 'w'): pass
        ok, msg = cat_hash.validate_hash_range(p, 'a', 'b')
        self.assertFalse(ok)
        self.assertIn('empty', msg)

    def test_validate_hash_range_missing_start(self):
        p = os.path.join(self.tmp, 'f.txt')
        with open(p, 'w') as f:
            f.write('a\nb')
        hashes, _ = cat_hash.get_hash_line_list(p)
        ok, msg = cat_hash.validate_hash_range(p, 'aaaaaa', hashes[1])
        self.assertFalse(ok)
        self.assertIn('Start hash', msg)

    def test_validate_hash_range_missing_end(self):
        p = os.path.join(self.tmp, 'f.txt')
        with open(p, 'w') as f:
            f.write('a\nb')
        hashes, _ = cat_hash.get_hash_line_list(p)
        ok, msg = cat_hash.validate_hash_range(p, hashes[0], 'zzzzzz')
        self.assertFalse(ok)
        self.assertIn('End hash', msg)

    def test_validate_hash_range_inverted(self):
        p = os.path.join(self.tmp, 'f.txt')
        with open(p, 'w') as f:
            f.write('a\nb\nc')
        hashes, _ = cat_hash.get_hash_line_list(p)
        ok, msg = cat_hash.validate_hash_range(p, hashes[2], hashes[0])
        self.assertFalse(ok)
        self.assertIn('Invalid', msg)

    def test_validate_hash_range_unreadable(self):
        ok, msg = cat_hash.validate_hash_range('/no/such', 'a', 'b')
        self.assertFalse(ok)
        self.assertIn('Cannot read', msg)

    def test_strip_hash_prefixes_empty(self):
        self.assertEqual(cat_hash.strip_hash_prefixes([]), [])

    def test_strip_hash_prefixes_mixed(self):
        # 'abc123 line' has valid hex prefix
        out = cat_hash.strip_hash_prefixes(['abc123 hello', 'nohash here', '', 'abcdef\n', 'shortx'])
        self.assertEqual(out[0], 'hello')
        self.assertEqual(out[1], 'nohash here')
        self.assertEqual(out[2], '')
        self.assertEqual(out[3], '')  # exactly 6 hex chars → strip
        self.assertEqual(out[4], 'shortx')

    def test_strip_hash_prefixes_not_hex(self):
        # 'zzzzzz hello' should NOT be stripped (not hex)
        out = cat_hash.strip_hash_prefixes(['zzzzzz hello'])
        self.assertEqual(out, ['zzzzzz hello'])

    def test_main_script_via_runpy(self):
        p = os.path.join(self.tmp, 'f.txt')
        with open(p, 'w') as f:
            f.write('a\nb')
        with patch.object(sys, 'argv', ['cat_hash.py', p]):
            runpy.run_path(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'cat_hash.py'),
                           run_name='__main__')

    def test_main_script_unreadable(self):
        with patch.object(sys, 'argv', ['cat_hash.py', '/no/such/file/xyz']):
            runpy.run_path(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'cat_hash.py'),
                           run_name='__main__')


# ----------------------------- db_query.py -----------------------------------

class TestDbQuery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = os.path.join(self.tmp, 'test.db')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _project_root(self):
        return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    def test_db_query_with_configs_data(self):
        # Create the db with some data
        from modules.state_manager import StateManager
        sm = StateManager(self.db)
        sm.init_db()
        sm.upsert_config('agents', {'a': {'tools': ['shell']}})
        sm.close()
        with patch.object(sys, 'argv', ['db_query.py', self.db]):
            runpy.run_path(os.path.join(self._project_root(), 'db_query.py'), run_name='__main__')

    def test_db_query_with_empty(self):
        from modules.state_manager import StateManager
        sm = StateManager(self.db); sm.init_db(); sm.close()
        with patch.object(sys, 'argv', ['db_query.py', self.db]):
            runpy.run_path(os.path.join(self._project_root(), 'db_query.py'), run_name='__main__')

    def test_db_query_missing_db_exits(self):
        with patch.object(sys, 'argv', ['db_query.py', '/no/such/db/xyz']):
            with self.assertRaises(SystemExit):
                runpy.run_path(os.path.join(self._project_root(), 'db_query.py'), run_name='__main__')


# ----------------------------- token_estimate.py ----------------------------

class TestTokenEstimate(unittest.TestCase):
    def test_estimate_tokens(self):
        try:
            import tiktoken  # noqa
        except ImportError:
            self.skipTest('tiktoken not installed')
        import token_estimate
        # gpt-3.5-turbo is supported by older tiktoken; if missing, try gpt-4
        for m in ('gpt-3.5-turbo', 'gpt-4', 'gpt-4o'):
            try:
                n = token_estimate.estimate_tokens('hello world', model=m)
                self.assertIsInstance(n, int)
                self.assertGreater(n, 0)
                return
            except KeyError:
                continue
        self.skipTest('No supported tiktoken model found')


# ----------------------------- shell_helper.py -------------------------------

class TestShellHelperCli(unittest.TestCase):
    def _project_root(self):
        return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

    def test_missing_api_key_exits(self):
        # Run script with no AI_API_KEY
        with patch.object(sys, 'argv', ['shell_helper.py']), \
             patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(SystemExit):
                runpy.run_path(os.path.join(self._project_root(), 'shell_helper.py'),
                               run_name='__main__')

    def test_main_runs_helper(self):
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.object(sys, 'argv', ['shell_helper.py', '--workdir', '/tmp']), \
             patch.dict(os.environ, env, clear=True), \
             patch('shell_helper_core.ShellHelperCore') as MockCore:
            inst = MagicMock()
            MockCore.return_value = inst
            runpy.run_path(os.path.join(self._project_root(), 'shell_helper.py'),
                           run_name='__main__')
        inst.start.assert_called()
        inst.cleanup.assert_called()

    def test_main_keyboard_interrupt(self):
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.object(sys, 'argv', ['shell_helper.py']), \
             patch.dict(os.environ, env, clear=True), \
             patch('shell_helper_core.ShellHelperCore') as MockCore:
            inst = MagicMock()
            inst.start.side_effect = KeyboardInterrupt()
            MockCore.return_value = inst
            runpy.run_path(os.path.join(self._project_root(), 'shell_helper.py'),
                           run_name='__main__')
        inst.cleanup.assert_called()


# ----------------------------- sub_agent.py (top-level) ---------------------

def _load_top_level_sub_agent():
    """Force-import the top-level sub_agent.py — the tool_loader pollutes
    sys.modules['sub_agent'] with tools/sub_agent.py, so we always reload
    from the top-level path."""
    import importlib.util
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    path = os.path.join(project_root, 'sub_agent.py')
    spec = importlib.util.spec_from_file_location('sub_agent', path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['sub_agent'] = mod
    spec.loader.exec_module(mod)
    return mod


class TestSubAgentScript(unittest.TestCase):
    def test_missing_api_key_exits(self):
        sub_agent_mod = _load_top_level_sub_agent()
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(SystemExit):
                sub_agent_mod.SubAgent()

    def test_missing_model_exits(self):
        sub_agent_mod = _load_top_level_sub_agent()
        with patch.dict(os.environ, {'AI_API_KEY': 'k'}, clear=True):
            with self.assertRaises(SystemExit):
                sub_agent_mod.SubAgent()

    def test_run_task_returns_text(self):
        sub_agent_mod = _load_top_level_sub_agent()
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(sub_agent_mod, 'TaskOrchestrator') as MockOrch, \
             patch.object(sub_agent_mod, 'OrchestratorLogger'):
            inst = MagicMock()
            inst.ai_handler.get_last_assistant_text.return_value = 'done'
            MockOrch.return_value = inst
            sa = sub_agent_mod.SubAgent()
            result = sa.run_task('hi')
        self.assertEqual(result, 'done')

    def test_run_task_keyboard_interrupt_exits(self):
        sub_agent_mod = _load_top_level_sub_agent()
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(sub_agent_mod, 'TaskOrchestrator') as MockOrch, \
             patch.object(sub_agent_mod, 'OrchestratorLogger'):
            inst = MagicMock()
            inst.run_task.side_effect = KeyboardInterrupt()
            MockOrch.return_value = inst
            sa = sub_agent_mod.SubAgent()
            with self.assertRaises(SystemExit):
                sa.run_task('do')

    def test_del_cleanup_invoked(self):
        sub_agent_mod = _load_top_level_sub_agent()
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(sub_agent_mod, 'TaskOrchestrator') as MockOrch, \
             patch.object(sub_agent_mod, 'OrchestratorLogger'):
            inst = MagicMock()
            MockOrch.return_value = inst
            sa = sub_agent_mod.SubAgent()
            sa.__del__()
            inst._cleanup.assert_called()

    def test_del_cleanup_handles_exception(self):
        sub_agent_mod = _load_top_level_sub_agent()
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(sub_agent_mod, 'TaskOrchestrator') as MockOrch, \
             patch.object(sub_agent_mod, 'OrchestratorLogger'):
            inst = MagicMock()
            inst._cleanup.side_effect = RuntimeError('boom')
            MockOrch.return_value = inst
            sa = sub_agent_mod.SubAgent()
            sa.__del__()  # should not raise


if __name__ == '__main__':
    unittest.main()
