"""Extra coverage for modules/ai_handler.py: line 360 (no choices -> return [])."""
import unittest
from unittest.mock import Mock, patch

from modules.ai_handler import AIHandler


class TestSendMessageNoChoicesDirect(unittest.TestCase):
    """Line 360: no choices in resp_json -> return [].
    Mock _stream_completion directly to control the response shape."""

    @patch('modules.ai_handler.openai.OpenAI')
    def test_no_choices_returns_empty(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        # Bypass streaming: return a response with empty choices.
        with patch.object(ai, '_stream_completion',
                          return_value={'choices': []}):
            result = ai.send_message_and_run('hi')
        self.assertEqual(result, [])


if __name__ == '__main__':
    unittest.main()
