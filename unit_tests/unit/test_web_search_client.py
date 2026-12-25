"""ddgs must identify as desktop Chrome: with its random choice, about half of
the Yahoo searches got a page it can't parse."""
import unittest
from unittest.mock import patch

from ddgs.engines.yahoo import Yahoo

import tools.web_search  # noqa: F401  (sets the client ddgs uses)


class TestSearchClient(unittest.TestCase):
    def test_engines_use_desktop_chrome(self):
        with patch('tools.web_search.primp.Client') as client:
            engine = Yahoo(timeout=7)
        self.assertIs(engine.http_client.client, client.return_value)
        last = client.call_args.kwargs
        self.assertEqual((last['impersonate'], last['impersonate_os'], last['timeout']), ('chrome', 'windows', 7))


if __name__ == '__main__':
    unittest.main()
