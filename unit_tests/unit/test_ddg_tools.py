"""Tests for modules/ddg_tools.py."""
import unittest
from unittest.mock import patch, MagicMock


# We avoid importing modules.ddg_tools at top-level because ddgs.Client() runs at import time;
# import lazily after patching when possible.
def _import():
    from modules import ddg_tools
    return ddg_tools


class TestDdgSearch(unittest.TestCase):
    def test_ddg_search_success(self):
        mod = _import()
        with patch.object(mod, 'client') as cli:
            cli.text.return_value = [
                {'title': 'T', 'href': 'http://u', 'body': 'B'},
                {'title': 'T2', 'href': 'http://u2', 'body': 'B2'},
            ]
            r = mod.ddg_search('query', max_results=2)
        self.assertEqual(r['status'], 'success')
        self.assertEqual(r['results_count'], 2)
        self.assertIn('Title: T', r['output'])
        self.assertIn('URL: http://u2', r['output'])

    def test_ddg_search_failure(self):
        mod = _import()
        with patch.object(mod, 'client') as cli:
            cli.text.side_effect = RuntimeError('rate limit')
            r = mod.ddg_search('q')
        self.assertEqual(r['status'], 'error')
        self.assertIn('rate limit', r['message'])


class TestDdgFetch(unittest.TestCase):
    def test_ddg_fetch_success(self):
        mod = _import()
        html = b'<html><body><p>Hello <b>world</b></p><script>noisy()</script></body></html>'
        resp = MagicMock()
        resp.text = html.decode()
        resp.raise_for_status = MagicMock()
        with patch('modules.ddg_tools.httpx.get', return_value=resp):
            r = mod.ddg_fetch('http://example.com')
        self.assertEqual(r['status'], 'success')
        self.assertIn('Hello', r['output'])
        self.assertNotIn('noisy()', r['output'])

    def test_ddg_fetch_truncates_long(self):
        mod = _import()
        big = '<html><body>' + ('x ' * 10000) + '</body></html>'
        resp = MagicMock()
        resp.text = big
        resp.raise_for_status = MagicMock()
        with patch('modules.ddg_tools.httpx.get', return_value=resp):
            r = mod.ddg_fetch('http://x')
        self.assertEqual(r['status'], 'success')
        self.assertTrue(r['output'].endswith('...'))
        self.assertLessEqual(r['content_length'], 8003)

    def test_ddg_fetch_http_error(self):
        mod = _import()
        with patch('modules.ddg_tools.httpx.get', side_effect=RuntimeError('connection failed')):
            r = mod.ddg_fetch('http://broken')
        self.assertEqual(r['status'], 'error')
        self.assertIn('connection failed', r['message'])


if __name__ == '__main__':
    unittest.main()
