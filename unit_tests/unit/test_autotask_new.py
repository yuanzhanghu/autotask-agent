"""Tests for autotask_new.py CLI entry point."""
import os
import sys
import unittest
from unittest.mock import patch, MagicMock

import autotask_new


class TestParseArgs(unittest.TestCase):
    def test_parse_task(self):
        with patch.object(sys, 'argv', ['autotask_new.py', '--task', 'do x']):
            a = autotask_new.parse_args()
        self.assertEqual(a.task, 'do x')
        self.assertFalse(a.interactive)

    def test_thinking_defaults_to_true(self):
        with patch.object(sys, 'argv', ['autotask_new.py', '--task', 'x']):
            a = autotask_new.parse_args()
        self.assertTrue(a.thinking)

    def test_no_thinking_flag_disables(self):
        with patch.object(sys, 'argv', ['autotask_new.py', '--task', 'x', '--no-thinking']):
            a = autotask_new.parse_args()
        self.assertFalse(a.thinking)

    def test_parse_interactive(self):
        with patch.object(sys, 'argv', ['autotask_new.py', '--interactive']):
            a = autotask_new.parse_args()
        self.assertTrue(a.interactive)
        self.assertIsNone(a.task)

    def test_parse_all_flags(self):
        with patch.object(sys, 'argv', ['autotask_new.py', '--task', 'x',
                                        '--workdir', '/tmp', '--agent', 'foo',
                                        '--db', 'x.db', '--sudo', '--thinking',
                                        '--log-file', 'l.log']):
            a = autotask_new.parse_args()
        self.assertTrue(a.sudo)
        self.assertTrue(a.thinking)
        self.assertEqual(a.workdir, '/tmp')
        self.assertEqual(a.agent, 'foo')
        self.assertEqual(a.db, 'x.db')


class TestMain(unittest.TestCase):
    def test_missing_api_key_exits(self):
        with patch.object(sys, 'argv', ['autotask_new.py', '--task', 't']), \
             patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(SystemExit) as cm:
                autotask_new.main()
            self.assertEqual(cm.exception.code, 1)

    def test_missing_model_exits(self):
        with patch.object(sys, 'argv', ['autotask_new.py', '--task', 't']), \
             patch.dict(os.environ, {'AI_API_KEY': 'k'}, clear=True):
            with self.assertRaises(SystemExit) as cm:
                autotask_new.main()
            self.assertEqual(cm.exception.code, 1)

    def test_missing_workdir_exits(self):
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.object(sys, 'argv', ['autotask_new.py', '--task', 't', '--workdir', '/no/such/dir/xyz']), \
             patch.dict(os.environ, env, clear=True):
            with self.assertRaises(SystemExit) as cm:
                autotask_new.main()
            self.assertEqual(cm.exception.code, 1)

    def test_main_runs_task(self):
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm', 'AI_PROVIDER': 'a,b'}
        with patch.object(sys, 'argv', ['autotask_new.py', '--task', 'go']), \
             patch.dict(os.environ, env, clear=True), \
             patch('autotask_new.TaskOrchestrator') as MockOrch:
            inst = MagicMock()
            MockOrch.return_value = inst
            autotask_new.main()
        inst.run_task.assert_called_with('go')

    def test_main_runs_interactive(self):
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.object(sys, 'argv', ['autotask_new.py', '--interactive']), \
             patch.dict(os.environ, env, clear=True), \
             patch('autotask_new.TaskOrchestrator') as MockOrch:
            inst = MagicMock()
            MockOrch.return_value = inst
            autotask_new.main()
        inst.enter_interactive.assert_called()

    def test_main_sudo_prompts_for_password(self):
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.object(sys, 'argv', ['autotask_new.py', '--task', 't', '--sudo']), \
             patch.dict(os.environ, env, clear=True), \
             patch('autotask_new.TaskOrchestrator') as MockOrch, \
             patch('autotask_new.getpass.getpass', return_value='pw') as gp:
            inst = MagicMock()
            MockOrch.return_value = inst
            autotask_new.main()
        gp.assert_called()

    def test_keyboard_interrupt_in_task_calls_cleanup(self):
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.object(sys, 'argv', ['autotask_new.py', '--task', 'go']), \
             patch.dict(os.environ, env, clear=True), \
             patch('autotask_new.TaskOrchestrator') as MockOrch:
            inst = MagicMock()
            inst.run_task.side_effect = KeyboardInterrupt()
            MockOrch.return_value = inst
            with self.assertRaises(SystemExit):
                autotask_new.main()
            inst._cleanup.assert_called()

    def test_keyboard_interrupt_in_interactive_reenters(self):
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.object(sys, 'argv', ['autotask_new.py', '--interactive']), \
             patch.dict(os.environ, env, clear=True), \
             patch('autotask_new.TaskOrchestrator') as MockOrch:
            inst = MagicMock()
            # First enter_interactive raises, second is called from KeyboardInterrupt handler
            inst.enter_interactive.side_effect = [KeyboardInterrupt(), None]
            MockOrch.return_value = inst
            autotask_new.main()
        # Should call enter_interactive twice (initial + re-enter)
        self.assertEqual(inst.enter_interactive.call_count, 2)

    def test_general_exception_logged_and_exits(self):
        env = {'AI_API_KEY': 'k', 'AI_MODEL_NAME': 'm'}
        with patch.object(sys, 'argv', ['autotask_new.py', '--task', 'go']), \
             patch.dict(os.environ, env, clear=True), \
             patch('autotask_new.TaskOrchestrator') as MockOrch:
            inst = MagicMock()
            inst.run_task.side_effect = RuntimeError('boom')
            MockOrch.return_value = inst
            with self.assertRaises(SystemExit):
                autotask_new.main()


if __name__ == '__main__':
    unittest.main()
