"""Tests for tools/plan.py."""
import os
import sys
import importlib.util
import unittest
from unittest.mock import Mock


def _load_plan_module():
    here = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(os.path.dirname(here))
    path = os.path.join(project_root, 'tools', 'plan.py')
    spec = importlib.util.spec_from_file_location('plan_tool_under_test', path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules['plan_tool_under_test'] = mod
    spec.loader.exec_module(mod)
    return mod


plan_mod = _load_plan_module()


class TestPlanTool(unittest.TestCase):
    def test_schema(self):
        s = plan_mod.TOOL_SCHEMA
        self.assertEqual(s['function']['name'], 'plan')
        self.assertIn('plan', s['function']['parameters']['required'])

    def test_returns_success_with_state_manager(self):
        state = Mock()
        r = plan_mod.execute({'plan': '1. step'}, {'state_manager': state, 'logger': Mock()})
        self.assertEqual(r['status'], 'success')
        # No DB writes — the plan tool is a pure acknowledgement now.
        state.upsert_config.assert_not_called()
        state.get_config.assert_not_called()

    def test_returns_success_without_state_manager(self):
        r = plan_mod.execute({'plan': 'x'}, {'state_manager': None, 'logger': Mock()})
        self.assertEqual(r['status'], 'success')

    def test_no_logger_ok(self):
        r = plan_mod.execute({'plan': 'x'}, {'state_manager': None, 'logger': None})
        self.assertEqual(r['status'], 'success')

    def test_default_empty_plan(self):
        r = plan_mod.execute({}, {'state_manager': None, 'logger': None})
        self.assertEqual(r['status'], 'success')
        self.assertIn('0 chars', r['message'])


if __name__ == '__main__':
    unittest.main()
