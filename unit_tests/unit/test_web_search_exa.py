"""Exa is used when the search engines return nothing."""
import json
import unittest
from unittest.mock import MagicMock, patch

from tools.web_search import execute

FOUND = {'status': 'success', 'output': 'x', 'results_count': 1, 'returncode': 0}
FAILED = {'status': 'error', 'message': 'No results found.', 'returncode': 1}
TEXT = 'Title: One\nURL: https://a.example\nHighlights:\nabc\n\n---\n\nTitle: Two\nURL: https://b.example\nHighlights:\ndef'


def _reply(text, **result):
    body = {'result': {'content': [{'type': 'text', 'text': text}], **result}, 'jsonrpc': '2.0', 'id': 1}
    return MagicMock(text=f'event: message\ndata: {json.dumps(body)}\n\n')


class TestExaFallback(unittest.TestCase):
    def search(self, first, reply=None, error=None):
        with patch('tools.web_search.ddg_search', return_value=dict(first)), \
             patch('tools.web_search.httpx.post', return_value=reply, side_effect=error) as self.post:
            return execute({'mode': 'search', 'query': 'q', 'max_results': 2}, {})

    def test_not_asked_when_the_engines_answer(self):
        self.assertEqual(self.search(FOUND), FOUND)
        self.post.assert_not_called()

    def test_used_when_the_engines_fail(self):
        result = self.search(FAILED, _reply(TEXT))
        self.assertEqual((result['status'], result['results_count'], result['source']), ('success', 2, 'exa'))
        self.assertIn('https://b.example', result['output'])
        args = self.post.call_args.kwargs['json']['params']['arguments']
        self.assertEqual((args['query'], args['numResults']), ('q', 2))

    def test_both_failures_are_reported(self):
        cases = {'rate limited': dict(reply=_reply('error (429): rate limited', isError=True)),
                 'nothing here': dict(reply=_reply('nothing here')),
                 'offline': dict(error=OSError('offline'))}
        for text, case in cases.items():
            with self.subTest(text):
                result = self.search(FAILED, **case)
                self.assertEqual(result['status'], 'error')
                self.assertIn('No results found.', result['message'])
                self.assertIn(text, result['message'])


if __name__ == '__main__':
    unittest.main()
