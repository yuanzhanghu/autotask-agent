"""Tests for agent_config.py CLI."""
import os
import sys
import tempfile
import shutil
import unittest
from unittest.mock import patch, MagicMock

import agent_config


class TestAgentConfigHelpers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dbpath = os.path.join(self.tmp, 'test.db')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parse_comma_list(self):
        self.assertEqual(agent_config.parse_comma_list(''), [])
        self.assertEqual(agent_config.parse_comma_list('a,b , c'), ['a', 'b', 'c'])
        self.assertEqual(agent_config.parse_comma_list(',a,,b,'), ['a', 'b'])

    def test_configure_agent_creates_new(self):
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath)
        sm.init_db()
        ok = agent_config.configure_agent(sm, 'foo')
        self.assertTrue(ok)
        agents = sm.get_config('agents')
        self.assertIn('foo', agents)
        self.assertEqual(agents['foo']['enabled_tools'], agent_config.DEFAULT_ENABLED_TOOLS)
        sm.close()

    def test_configure_agent_updates_existing(self):
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath)
        sm.init_db()
        agent_config.configure_agent(sm, 'foo', system_prompt='custom', enabled_tools=['shell'])
        agents = sm.get_config('agents')
        self.assertEqual(agents['foo']['system_prompt'], 'custom')
        self.assertEqual(agents['foo']['enabled_tools'], ['shell'])
        # Update only system_prompt
        agent_config.configure_agent(sm, 'foo', system_prompt='new')
        agents = sm.get_config('agents')
        self.assertEqual(agents['foo']['system_prompt'], 'new')
        self.assertEqual(agents['foo']['enabled_tools'], ['shell'])  # unchanged
        sm.close()

    def test_configure_agent_enabled_skills(self):
        """Line 76: enabled_skills branch in configure_agent()."""
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath)
        sm.init_db()
        agent_config.configure_agent(sm, 'agent', enabled_skills=['s1', 's2'])
        agents = sm.get_config('agents')
        self.assertEqual(agents['agent']['enabled_skills'], ['s1', 's2'])
        sm.close()

    def test_configure_agent_enabled_memory_types(self):
        """Line 78: enabled_memory_types branch in configure_agent()."""
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath)
        sm.init_db()
        agent_config.configure_agent(sm, 'agent', enabled_memory_types=['user'])
        agents = sm.get_config('agents')
        self.assertEqual(agents['agent']['enabled_memory_types'], ['user'])
        sm.close()

    def test_delete_agent_existing(self):
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath)
        sm.init_db()
        agent_config.configure_agent(sm, 'gone')
        ok = agent_config.delete_agent(sm, 'gone')
        self.assertTrue(ok)
        agents = sm.get_config('agents')
        self.assertNotIn('gone', agents)
        sm.close()

    def test_delete_agent_missing(self):
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath)
        sm.init_db()
        ok = agent_config.delete_agent(sm, 'never_existed')
        self.assertFalse(ok)
        sm.close()

    def test_list_agents_empty(self):
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath)
        sm.init_db()
        # Should not raise
        agent_config.list_agents(sm)
        sm.close()

    def test_list_agents_populated(self):
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath)
        sm.init_db()
        agent_config.configure_agent(sm, 'a1', system_prompt='p', enabled_tools=['shell'])
        agent_config.list_agents(sm)
        sm.close()


class TestAgentConfigMain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.dbpath = os.path.join(self.tmp, 'test.db')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_list_agents_via_main(self):
        with patch.object(sys, 'argv', ['agent_config.py', '--list-agents', '--db-path', self.dbpath]):
            agent_config.main()

    def test_main_missing_agent_errors(self):
        with patch.object(sys, 'argv', ['agent_config.py', '--db-path', self.dbpath]):
            with self.assertRaises(SystemExit):
                agent_config.main()

    def test_main_create_agent(self):
        with patch.object(sys, 'argv', ['agent_config.py', '--agent', 'newagent', '--db-path', self.dbpath]):
            agent_config.main()
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath); sm.init_db()
        self.assertIn('newagent', sm.get_config('agents'))
        sm.close()

    def test_main_set_enabled_tools(self):
        with patch.object(sys, 'argv', ['agent_config.py', '--agent', 'a',
                                        '--enabled-tools', 'shell,plan',
                                        '--db-path', self.dbpath]):
            agent_config.main()
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath); sm.init_db()
        self.assertEqual(sm.get_config('agents')['a']['enabled_tools'], ['shell', 'plan'])
        sm.close()

    def test_main_enabled_skills(self):
        """Line 140: --enabled-skills parsing in main()."""
        with patch.object(sys, 'argv', ['agent_config.py', '--agent', 'a',
                                        '--enabled-skills', 'skill1,skill2',
                                        '--db-path', self.dbpath]):
            agent_config.main()
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath); sm.init_db()
        self.assertEqual(sm.get_config('agents')['a']['enabled_skills'], ['skill1', 'skill2'])
        sm.close()

    def test_main_enabled_memory_types(self):
        """Line 143: --enabled-memory-types parsing in main()."""
        with patch.object(sys, 'argv', ['agent_config.py', '--agent', 'a',
                                        '--enabled-memory-types', 'user,feedback',
                                        '--db-path', self.dbpath]):
            agent_config.main()
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath); sm.init_db()
        self.assertEqual(sm.get_config('agents')['a']['enabled_memory_types'], ['user', 'feedback'])
        sm.close()

    def test_main_system_prompt_from_file(self):
        prompt_file = os.path.join(self.tmp, 'prompt.txt')
        with open(prompt_file, 'w') as f:
            f.write('file-prompt-content')
        with patch.object(sys, 'argv', ['agent_config.py', '--agent', 'a',
                                        '--system-prompt-from-file', prompt_file,
                                        '--db-path', self.dbpath]):
            agent_config.main()
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath); sm.init_db()
        self.assertEqual(sm.get_config('agents')['a']['system_prompt'], 'file-prompt-content')
        sm.close()

    def test_main_system_prompt_both_errors(self):
        prompt_file = os.path.join(self.tmp, 'p.txt')
        with open(prompt_file, 'w') as f:
            f.write('x')
        with patch.object(sys, 'argv', ['agent_config.py', '--agent', 'a',
                                        '--system-prompt', 'inline',
                                        '--system-prompt-from-file', prompt_file,
                                        '--db-path', self.dbpath]):
            with self.assertRaises(SystemExit):
                agent_config.main()

    def test_main_system_prompt_from_missing_file(self):
        with patch.object(sys, 'argv', ['agent_config.py', '--agent', 'a',
                                        '--system-prompt-from-file', '/no/such/file/xyz',
                                        '--db-path', self.dbpath]):
            with self.assertRaises(SystemExit):
                agent_config.main()

    def test_main_delete_existing(self):
        from modules.state_manager import StateManager
        sm = StateManager(self.dbpath); sm.init_db()
        agent_config.configure_agent(sm, 'killme')
        sm.close()
        with patch.object(sys, 'argv', ['agent_config.py', '--agent', 'killme', '--delete',
                                        '--db-path', self.dbpath]):
            agent_config.main()
        sm = StateManager(self.dbpath); sm.init_db()
        self.assertNotIn('killme', sm.get_config('agents'))
        sm.close()

    def test_main_delete_missing_exits(self):
        with patch.object(sys, 'argv', ['agent_config.py', '--agent', 'no', '--delete',
                                        '--db-path', self.dbpath]):
            with self.assertRaises(SystemExit):
                agent_config.main()


if __name__ == '__main__':
    unittest.main()
