"""Extra coverage for modules/ai_handler.py: small remaining branches."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from modules.ai_handler import AIHandler, parse_custom_headers


class TestParseCustomHeadersEmptyLine(unittest.TestCase):
    """Line 20: empty line in headers is skipped."""

    def test_blank_line_in_headers_skipped(self):
        h = parse_custom_headers('X-Foo: bar\n\n  \nX-Baz: qux')
        self.assertEqual(h, {'X-Foo': 'bar', 'X-Baz': 'qux'})


class TestStreamCompletionDeltaNone(unittest.TestCase):
    """Line 218: delta is None -> skip chunk."""

    @patch('modules.ai_handler.openai.OpenAI')
    def test_delta_none_skipped(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        # Chunk with a choice whose delta is None.
        chunk_with_no_delta = SimpleNamespace(
            id='r', usage=None, error=None,
            choices=[SimpleNamespace(finish_reason='stop', delta=None)],
        )
        chunk_with_delta = SimpleNamespace(
            id='r', usage=None, error=None,
            choices=[SimpleNamespace(
                finish_reason='stop',
                delta=SimpleNamespace(role='assistant', content='hi',
                                      reasoning_content=None, tool_calls=None),
            )],
        )
        ai.client.chat.completions.create.return_value = iter([
            chunk_with_no_delta,
            chunk_with_delta,
        ])
        out = ai._stream_completion(messages=[], model='m', stream=True)
        self.assertIn('choices', out)
        # The content should be 'hi' (the None-delta chunk was skipped).
        self.assertEqual(out['choices'][0]['message']['content'], 'hi')


class TestSendMessageNoChoices(unittest.TestCase):
    """Line 360: no choices -> return []."""

    @patch('modules.ai_handler.openai.OpenAI')
    def test_no_choices_returns_empty_list(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        # Chunk with empty choices list.
        ai.client.chat.completions.create.return_value = iter([
            SimpleNamespace(id='r', usage=None, error=None, choices=[]),
        ])
        result = ai.send_message_and_run('hi')
        self.assertEqual(result, [])


if __name__ == '__main__':
    unittest.main()
