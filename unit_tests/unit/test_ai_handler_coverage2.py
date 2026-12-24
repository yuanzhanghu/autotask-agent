"""Extra coverage tests for modules/ai_handler.py: timeout env, usage logging, export."""
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from modules.ai_handler import AIHandler


def _stream_chunk(id=None, role=None, content=None, tool_calls=None, finish_reason=None,
                  usage=None, reasoning_content=None):
    delta = SimpleNamespace(role=role, content=content, reasoning_content=reasoning_content, tool_calls=tool_calls)
    choice = SimpleNamespace(delta=delta, finish_reason=finish_reason)
    return SimpleNamespace(id=id, choices=[choice], usage=usage)


class TestAIHandlerInitTimeout(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_ai_timeout_env_sets_client_kwargs(self, mock_oai):
        with patch.dict(os.environ, {'AI_TIMEOUT': '12.5', 'AI_MAX_RETRIES': '5'}):
            AIHandler(api_key='k', model='m', base_url='http://x')
        kwargs = mock_oai.call_args[1]
        self.assertEqual(kwargs['timeout'], 12.5)
        self.assertEqual(kwargs['max_retries'], 5)


class TestStreamCompletionUsage(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_usage_obj_model_dump_fallback(self, _):
        """Lines 252-255: usage_obj.model_dump() raises -> fallback to attribute access."""
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        # Build a usage object whose model_dump() raises.
        usage = Mock(spec=['prompt_tokens', 'completion_tokens'])
        usage.prompt_tokens = 10
        usage.completion_tokens = 20
        usage.model_dump = Mock(side_effect=RuntimeError('nope'))
        chunks = [
            _stream_chunk(id='r', role='assistant', content='hi', usage=usage,
                          finish_reason='stop'),
        ]
        ai.client.chat.completions.create.return_value = iter(chunks)
        out = ai._stream_completion(messages=[], model='m', stream=True)
        # usage_dict should fall back to the simple form with just prompt/completion.
        self.assertEqual(out['usage']['prompt_tokens'], 10)
        self.assertEqual(out['usage']['completion_tokens'], 20)


class TestGetContextTokens(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_last_prompt_tokens_used_when_positive(self, _):
        """Line 274: if last_prompt_tokens > 0, return it."""
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        ai.last_prompt_tokens = 12345
        self.assertEqual(ai.get_context_tokens(), 12345)


class TestAIHandlerUsageLogging(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_usage_logged_with_cache_hit_miss(self, _):
        """Lines 335-343: usage logging path with cache hit/miss."""
        logger = Mock(); logger.logger = Mock()
        ai = AIHandler(api_key='k', model='m', base_url='http://x', logger_instance=logger)
        # Build a Pydantic-like usage object with model_dump() that returns the cache fields.
        usage = Mock()
        usage.model_dump = Mock(return_value={
            'prompt_tokens': 100, 'completion_tokens': 50,
            'prompt_cache_hit_tokens': 30, 'prompt_cache_miss_tokens': 70,
        })
        ai.client.chat.completions.create.return_value = iter([
            _stream_chunk(id='r', role='assistant', content='ok', usage=usage,
                          finish_reason='stop'),
        ])
        ai.send_message_and_run('hi')
        self.assertEqual(ai.last_prompt_tokens, 100)
        msgs = '\n'.join(c[0][0] for c in logger.logger.info.call_args_list)
        self.assertIn('[USAGE]', msgs)
        self.assertIn('cache_hit=30', msgs)

    @patch('modules.ai_handler.openai.OpenAI')
    def test_usage_logged_with_prompt_tokens_details(self, _):
        """prompt_cache_hit_tokens missing -> derive from prompt_tokens_details."""
        logger = Mock(); logger.logger = Mock()
        ai = AIHandler(api_key='k', model='m', base_url='http://x', logger_instance=logger)
        usage = Mock()
        usage.model_dump = Mock(return_value={
            'prompt_tokens': 100, 'completion_tokens': 50,
            'prompt_tokens_details': {'cached_tokens': 40},
        })
        ai.client.chat.completions.create.return_value = iter([
            _stream_chunk(id='r', role='assistant', content='ok', usage=usage,
                          finish_reason='stop'),
        ])
        ai.send_message_and_run('hi')
        msgs = '\n'.join(c[0][0] for c in logger.logger.info.call_args_list)
        self.assertIn('cache_hit=40', msgs)
        self.assertIn('cache_miss=60', msgs)


class TestAIHandlerNullCachedTokens(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_null_cached_tokens_keeps_tool_calls(self, _):
        """Kimi K3.2 Flash on OpenCode Go reports cached_tokens=null on a cold cache."""
        ai = AIHandler(api_key='k', model='m', base_url='http://x', logger_instance=Mock())
        usage = Mock()
        usage.model_dump = Mock(return_value={
            'prompt_tokens': 100, 'completion_tokens': 5,
            'prompt_tokens_details': {'cached_tokens': None},
        })
        call = SimpleNamespace(index=0, id='c1', function=SimpleNamespace(name='shell', arguments='{"command": "ls"}'))
        ai.client.chat.completions.create.return_value = iter([
            _stream_chunk(id='r', role='assistant', tool_calls=[call], usage=usage, finish_reason='tool_calls'),
        ])
        self.assertEqual([c.type for c in ai.send_message_and_run('hi')], ['shell'])


class TestAIHandlerNoReasoningEnv(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_ai_no_reasoning_with_minimax(self, _):
        """Lines 307-308: AI_NO_REASONING=1 + minimax base_url sets thinking=disabled."""
        with patch.dict(os.environ, {'AI_NO_REASONING': '1'}):
            ai = AIHandler(api_key='k', model='m',
                           base_url='https://api.minimax.com/v1')
            ai.client.chat.completions.create.return_value = iter([
                _stream_chunk(id='r', role='assistant', content='ok', finish_reason='stop'),
            ])
            ai.send_message_and_run('hi')
            kwargs = ai.client.chat.completions.create.call_args[1]
            self.assertEqual(kwargs['extra_body']['thinking'], {'type': 'disabled'})


class TestAIHandlerNoChoices(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_no_choices_returns_empty(self, _):
        """Line 360: no choices in response -> return []."""
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        empty_chunk = SimpleNamespace(id='r', choices=[], usage=None)
        ai.client.chat.completions.create.return_value = iter([empty_chunk])
        result = ai.send_message_and_run('hi')
        self.assertEqual(result, [])


class TestExportReportUnknownPart(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_export_renders_unknown_list_part_as_str(self, _):
        """Line 504: unknown part type in user list message is stringified."""
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        ai.input_history = [{
            'role': 'user',
            'content': [
                {'type': 'text', 'text': 'hi'},
                {'type': 'weird_unknown_type', 'payload': 42},
            ],
        }]
        path = os.path.join(tempfile.mkdtemp(), 'r.md')
        ai.export_thread_to_report(path)
        with open(path) as f:
            report = f.read()
        self.assertIn("weird_unknown_type", report)


if __name__ == '__main__':
    unittest.main()
