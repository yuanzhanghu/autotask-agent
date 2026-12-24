"""Transient 429 / server-overload retry in modules/ai_handler.py.

A ServerOverloaded 429 ("please retry later") must be retried IN PLACE so a brief
overload doesn't end the agent session; a real AccountQuotaExceeded 429 must NOT
be retried (it propagates so the outer loop can fail over to the other plan)."""
import unittest
from unittest.mock import patch

from modules.ai_handler import AIHandler, _is_transient_overload

OVERLOAD = ("Error code: 429 - {'error': {'code': 'ServerOverloaded', "
            "'message': 'server overload. Please retry later.', 'type': 'TooManyRequests'}}")
QUOTA = ("Error code: 429 - {'error': {'code': 'AccountQuotaExceeded', "
         "'message': 'exceeded the 5-hour usage quota', 'type': 'TooManyRequests'}}")
# Hard-stop 429s from other providers must also be treated as fatal, not retried.
OPENAI_QUOTA = ("Error code: 429 - {'error': {'message': 'You exceeded your current quota', "
                "'type': 'insufficient_quota', 'code': 'insufficient_quota'}}")
BALANCE = ("Error code: 429 - {'error': {'message': 'Insufficient Balance', "
           "'type': 'TooManyRequests'}}")

_OK_RESP = {'choices': [{'message': {'role': 'assistant', 'content': 'ok', 'tool_calls': []}}],
            'usage': {}}


class TestIsTransientOverload(unittest.TestCase):
    def test_server_overload_is_transient(self):
        self.assertTrue(_is_transient_overload(OVERLOAD))
        self.assertTrue(_is_transient_overload(Exception(OVERLOAD)))

    def test_account_quota_is_not_transient(self):
        # Carries 429 + TooManyRequests too, but quota must NOT be retried.
        self.assertFalse(_is_transient_overload(QUOTA))
        self.assertFalse(_is_transient_overload(Exception(QUOTA)))

    def test_other_provider_quota_is_not_transient(self):
        # OpenAI / DeepSeek / MiniMax hard-stops also carry 429 but must NOT retry.
        self.assertFalse(_is_transient_overload(OPENAI_QUOTA))
        self.assertFalse(_is_transient_overload(BALANCE))

    def test_fatal_markers_extendable_via_env(self):
        custom = "Error code: 429 - plan_suspended please contact support"
        self.assertTrue(_is_transient_overload(custom))  # unknown 429 -> transient by default
        with patch.dict('os.environ', {'AI_RATELIMIT_FATAL_MARKERS': 'plan_suspended'}):
            self.assertFalse(_is_transient_overload(custom))

    def test_other_error_is_not_transient(self):
        self.assertFalse(_is_transient_overload('Connection reset by peer'))


class TestRetryBehavior(unittest.TestCase):
    @patch('modules.ai_handler.time.sleep')
    @patch('modules.ai_handler.openai.OpenAI')
    def test_transient_overload_retried_then_succeeds(self, _oai, msleep):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        with patch.object(ai, '_stream_completion',
                          side_effect=[Exception(OVERLOAD), _OK_RESP]) as msc:
            result = ai.send_message_and_run('hi')
        self.assertEqual(msc.call_count, 2)      # one retry, then success
        self.assertEqual(result, [])             # no tool calls in _OK_RESP
        msleep.assert_called_once()              # waited once before retrying

    @patch('modules.ai_handler.time.sleep')
    @patch('modules.ai_handler.openai.OpenAI')
    def test_quota_not_retried(self, _oai, msleep):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        with patch.object(ai, '_stream_completion',
                          side_effect=Exception(QUOTA)) as msc:
            result = ai.send_message_and_run('hi')
        self.assertEqual(msc.call_count, 1)      # NOT retried
        self.assertEqual(result, [])             # propagated -> empty tool calls
        msleep.assert_not_called()

    @patch('modules.ai_handler.time.sleep')
    @patch('modules.ai_handler.openai.OpenAI')
    def test_transient_overload_exhausts_retries(self, _oai, msleep):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        with patch.object(ai, '_stream_completion',
                          side_effect=Exception(OVERLOAD)) as msc:
            result = ai.send_message_and_run('hi')
        # First attempt + RATELIMIT_MAX_RETRIES retries, then gives up.
        self.assertEqual(msc.call_count, AIHandler.RATELIMIT_MAX_RETRIES + 1)
        self.assertEqual(result, [])


if __name__ == '__main__':
    unittest.main()
