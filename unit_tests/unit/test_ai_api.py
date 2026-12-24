"""Tests for ai_api.py covering XAI/OpenAI/Gemini streaming and get_ai_response dispatch."""
import os
import sys
import importlib
import types
import unittest
from unittest.mock import patch, MagicMock, call

import ai_api


def _mk_chunk(content=None, reasoning_content=None):
    c = MagicMock()
    c.content = content
    c.reasoning_content = reasoning_content
    return c


class TestUsage(unittest.TestCase):
    def test_usage_defaults(self):
        u = ai_api.Usage()
        self.assertEqual(u.prompt_tokens, 0)
        self.assertEqual(u.completion_tokens, 0)
        self.assertEqual(u.reasoning_tokens, 0)
        self.assertEqual(u.cached_tokens, 0)

    def test_usage_specified(self):
        u = ai_api.Usage(prompt_tokens=1, completion_tokens=2, reasoning_tokens=3)
        self.assertEqual(u.prompt_tokens, 1)
        self.assertEqual(u.completion_tokens_details.reasoning_tokens, 3)


class TestAskXAIAvailability(unittest.TestCase):
    def test_xai_not_available(self):
        with patch.object(ai_api, 'XAI_AVAILABLE', False):
            calls = []
            def cb(text, usage=None, error=False, end=False):
                calls.append((text, error, end))
            ai_api.askXAIAiChat('k', 'm', [], cb)
            self.assertEqual(calls, [('Error: xai_sdk not available.', True, True)])


class TestAskXAIStreaming(unittest.TestCase):
    def test_xai_streams_and_finalizes(self):
        # Build a fake xai_sdk Client/chat that streams chunks
        fake_chat = MagicMock()
        chunks = [
            (MagicMock(), _mk_chunk(reasoning_content='think ' * 30)),
            (MagicMock(), _mk_chunk(content='answer ' * 30)),
        ]
        # Set response.usage on last response
        response_last = chunks[-1][0]
        response_last.usage = types.SimpleNamespace(prompt_tokens=10, completion_tokens=20, reasoning_tokens=5)
        fake_chat.stream.return_value = iter(chunks)
        fake_chat.append = MagicMock()

        fake_client = MagicMock()
        fake_client.chat.create.return_value = fake_chat

        with patch.object(ai_api, 'XAI_AVAILABLE', True), \
             patch.object(ai_api, 'Client', return_value=fake_client, create=True), \
             patch.object(ai_api, 'system', lambda c: ('system', c), create=True), \
             patch.object(ai_api, 'user', lambda c: ('user', c), create=True), \
             patch.object(ai_api, 'assistant', lambda c: ('assistant', c), create=True):
            calls = []
            def cb(text, usage=None, error=False, end=False):
                calls.append((text, usage, error, end))
            stream_cb = MagicMock()
            history = [
                {'role': 'system', 'content': 'sys'},
                {'role': 'user', 'content': 'hi'},
                {'role': 'assistant', 'content': 'prev'},
            ]
            ai_api.askXAIAiChat('k', 'm', history, cb, stream_callback=stream_cb)
        # Final call: empty text, usage filled, end=True
        last = calls[-1]
        self.assertEqual(last[3], True)
        self.assertEqual(last[0], '')
        self.assertIsNotNone(last[1])
        self.assertEqual(last[1].prompt_tokens, 10)
        # stream_callback was invoked
        self.assertTrue(stream_cb.called)

    def test_xai_no_reasoning_content_flag(self):
        fake_chat = MagicMock()
        chunks = [(MagicMock(), _mk_chunk(reasoning_content='r' * 200)),
                  (MagicMock(), _mk_chunk(content='c' * 200))]
        fake_chat.stream.return_value = iter(chunks)
        fake_chat.append = MagicMock()
        fake_client = MagicMock(); fake_client.chat.create.return_value = fake_chat

        with patch.object(ai_api, 'XAI_AVAILABLE', True), \
             patch.object(ai_api, 'Client', return_value=fake_client, create=True), \
             patch.object(ai_api, 'system', lambda c: c, create=True), \
             patch.object(ai_api, 'user', lambda c: c, create=True), \
             patch.object(ai_api, 'assistant', lambda c: c, create=True):
            calls = []
            ai_api.askXAIAiChat('k', 'm', [{'role': 'user', 'content': 'q'}],
                                lambda t, **k: calls.append((t, k)),
                                no_reasoning_content=True)
        full = ''.join(c[0] for c in calls)
        # reasoning_content should NOT appear, only content
        self.assertNotIn('rrrrr', full)

    def test_xai_exception_handled(self):
        # Exception during stream(), inside the try block — should be caught.
        fake_chat = MagicMock()
        fake_chat.stream.side_effect = RuntimeError('stream broke')
        fake_chat.append = MagicMock()
        fake_client = MagicMock(); fake_client.chat.create.return_value = fake_chat
        with patch.object(ai_api, 'XAI_AVAILABLE', True), \
             patch.object(ai_api, 'Client', return_value=fake_client, create=True), \
             patch.object(ai_api, 'system', lambda c: c, create=True), \
             patch.object(ai_api, 'user', lambda c: c, create=True), \
             patch.object(ai_api, 'assistant', lambda c: c, create=True):
            calls = []
            ai_api.askXAIAiChat('k', 'm', [{'role': 'user', 'content': 'q'}],
                                lambda t, **k: calls.append((t, k)),
                                stream_callback=MagicMock())
        self.assertTrue(any(c[1].get('error') for c in calls))


class TestAskOpenAI(unittest.TestCase):
    def test_openai_not_available(self):
        with patch.object(ai_api, 'OPENAI_AVAILABLE', False):
            calls = []
            ai_api.askOpenAiChat('k', 'm', [], lambda t, **kw: calls.append((t, kw)))
            self.assertTrue(calls[-1][1]['error'])

    def test_openai_streams_with_cache(self):
        # Build fake stream chunks
        ch1 = MagicMock(); ch1.choices = [MagicMock()]; ch1.choices[0].delta.content = 'hello ' * 30
        ch1.usage = None
        ch2 = MagicMock(); ch2.choices = [MagicMock()]; ch2.choices[0].delta.content = 'world'
        ch2.usage = types.SimpleNamespace(prompt_tokens=1, completion_tokens=2,
                                          completion_tokens_details=types.SimpleNamespace(reasoning_tokens=0),
                                          prompt_tokens_details=types.SimpleNamespace(cached_tokens=10))

        fake_stream = iter([ch1, ch2])
        fake_client = MagicMock()
        fake_client.chat.completions.create.return_value = fake_stream

        with patch.object(ai_api, 'OPENAI_AVAILABLE', True), \
             patch.object(ai_api, 'OpenAI', return_value=fake_client, create=True):
            calls = []
            sc = MagicMock()
            ai_api.askOpenAiChat('k', 'm',
                                 [{'role': 'user', 'content': 'hi'}],
                                 lambda t, **kw: calls.append((t, kw)),
                                 stream_callback=sc,
                                 cache_ttl='1h')
        # final call should have usage with cached_tokens
        end_calls = [c for c in calls if c[1].get('end')]
        self.assertTrue(end_calls)
        self.assertEqual(end_calls[-1][1]['usage'].cached_tokens, 10)
        # cache_control should have been used: inspect the messages passed
        args = fake_client.chat.completions.create.call_args
        msgs = args[1]['messages']
        self.assertIsInstance(msgs[0]['content'], list)
        self.assertEqual(msgs[0]['content'][0]['cache_control']['ttl'], '1h')

    def test_openai_no_cache(self):
        ch = MagicMock(); ch.choices = [MagicMock()]; ch.choices[0].delta.content = 'x'
        ch.usage = None
        fake_client = MagicMock()
        fake_client.chat.completions.create.return_value = iter([ch])
        with patch.object(ai_api, 'OPENAI_AVAILABLE', True), \
             patch.object(ai_api, 'OpenAI', return_value=fake_client, create=True):
            calls = []
            ai_api.askOpenAiChat('k', 'm', [{'role': 'user', 'content': 'hi'}],
                                 lambda t, **kw: calls.append((t, kw)))
        # End call without usage
        end_calls = [c for c in calls if c[1].get('end')]
        self.assertTrue(end_calls)

    def test_openai_exception(self):
        fake_client = MagicMock()
        fake_client.chat.completions.create.side_effect = RuntimeError('api gone')
        with patch.object(ai_api, 'OPENAI_AVAILABLE', True), \
             patch.object(ai_api, 'OpenAI', return_value=fake_client, create=True):
            calls = []
            ai_api.askOpenAiChat('k', 'm', [{'role': 'user', 'content': 'hi'}],
                                 lambda t, **kw: calls.append((t, kw)),
                                 stream_callback=MagicMock())
        self.assertTrue(any(c[1].get('error') for c in calls))


class TestAskGemini(unittest.TestCase):
    def test_gemini_not_available(self):
        with patch.object(ai_api, 'GEMINI_AVAILABLE', False):
            calls = []
            ai_api.askGeminiChat('k', 'm', [], lambda t, **kw: calls.append((t, kw)))
            self.assertTrue(calls[-1][1]['error'])

    def test_gemini_streams(self):
        # Build chunks
        def _make_chunk(text):
            chunk = MagicMock()
            cand = MagicMock()
            part = MagicMock(); part.text = text
            cand.content = MagicMock(); cand.content.parts = [part]
            chunk.candidates = [cand]
            return chunk

        chunks = [_make_chunk('hello ' * 30), _make_chunk('world')]
        chat_instance = MagicMock(); chat_instance.send_message.return_value = iter(chunks)
        model_instance = MagicMock()
        model_instance.start_chat.return_value = chat_instance
        model_instance.count_tokens.return_value = types.SimpleNamespace(total_tokens=42)

        fake_genai = MagicMock()
        fake_genai.GenerativeModel.return_value = model_instance

        with patch.object(ai_api, 'GEMINI_AVAILABLE', True), \
             patch.object(ai_api, 'genai', fake_genai, create=True):
            calls = []
            sc = MagicMock()
            ai_api.askGeminiChat('k', 'm',
                                 [{'role': 'system', 'content': 'sys'},
                                  {'role': 'user', 'content': 'first'},
                                  {'role': 'assistant', 'content': 'prev'},
                                  {'role': 'user', 'content': 'q'}],
                                 lambda t, **kw: calls.append((t, kw)),
                                 stream_callback=sc)
        end_calls = [c for c in calls if c[1].get('end')]
        self.assertTrue(end_calls)
        self.assertEqual(end_calls[-1][1]['usage'].prompt_tokens, 42)

    def test_gemini_exception(self):
        fake_genai = MagicMock()
        fake_genai.GenerativeModel.side_effect = RuntimeError('gemini down')
        with patch.object(ai_api, 'GEMINI_AVAILABLE', True), \
             patch.object(ai_api, 'genai', fake_genai, create=True):
            calls = []
            ai_api.askGeminiChat('k', 'm', [{'role': 'user', 'content': 'q'}],
                                 lambda t, **kw: calls.append((t, kw)),
                                 stream_callback=MagicMock())
        self.assertTrue(any(c[1].get('error') for c in calls))


class TestGetAIResponse(unittest.TestCase):
    def test_missing_api_key(self):
        with patch.dict(os.environ, {}, clear=True):
            error, msg, usage = ai_api.get_ai_response([{'role': 'user', 'content': 'hi'}])
            self.assertTrue(error)
            self.assertIn('AI_API_KEY', msg)

    def test_xai_unavailable(self):
        with patch.dict(os.environ, {'AI_API_KEY': 'k', 'AI_VENDOR': 'xai'}, clear=True), \
             patch.object(ai_api, 'XAI_AVAILABLE', False):
            error, msg, usage = ai_api.get_ai_response([{'role': 'user', 'content': 'hi'}])
            self.assertTrue(error)
            self.assertIn('xai_sdk', msg)

    def test_openai_unavailable(self):
        with patch.dict(os.environ, {'AI_API_KEY': 'k', 'AI_VENDOR': 'openai'}, clear=True), \
             patch.object(ai_api, 'OPENAI_AVAILABLE', False):
            error, msg, usage = ai_api.get_ai_response([{'role': 'user', 'content': 'hi'}])
            self.assertTrue(error)
            self.assertIn('openai', msg)

    def test_gemini_unavailable(self):
        with patch.dict(os.environ, {'AI_API_KEY': 'k', 'AI_VENDOR': 'gemini'}, clear=True), \
             patch.object(ai_api, 'GEMINI_AVAILABLE', False):
            error, msg, usage = ai_api.get_ai_response([{'role': 'user', 'content': 'hi'}])
            self.assertTrue(error)
            self.assertIn('google-generativeai', msg)

    def test_unsupported_vendor(self):
        with patch.dict(os.environ, {'AI_API_KEY': 'k', 'AI_VENDOR': 'noprovider'}, clear=True), \
             patch.object(ai_api, 'XAI_AVAILABLE', True), \
             patch.object(ai_api, 'OPENAI_AVAILABLE', True), \
             patch.object(ai_api, 'GEMINI_AVAILABLE', True):
            error, msg, usage = ai_api.get_ai_response([{'role': 'user', 'content': 'hi'}])
            self.assertTrue(error)
            self.assertIn('Unsupported', msg)

    def test_xai_success_path(self):
        # Inject a mock askXAIAiChat that calls cb with normal text and end
        def fake_ask(api_key, model, hist, cb, **kw):
            cb('\n\n########################## content ##########################\n\nhello,', usage=None, error=False, end=False)
            cb('', usage=ai_api.Usage(prompt_tokens=1), error=False, end=True)
        with patch.dict(os.environ, {'AI_API_KEY': 'k', 'AI_VENDOR': 'xai'}, clear=True), \
             patch.object(ai_api, 'XAI_AVAILABLE', True), \
             patch.object(ai_api, 'askXAIAiChat', side_effect=fake_ask):
            error, msg, usage = ai_api.get_ai_response([{'role': 'user', 'content': 'hi'}])
        self.assertFalse(error)
        self.assertEqual(msg, 'hello')
        self.assertEqual(usage.prompt_tokens, 1)

    def test_openai_success_no_content_marker(self):
        def fake_ask(api_key, model, hist, cb, **kw):
            cb('plain text', usage=None, error=False, end=False)
            cb('', usage=ai_api.Usage(), error=False, end=True)
        with patch.dict(os.environ, {'AI_API_KEY': 'k', 'AI_VENDOR': 'openai'}, clear=True), \
             patch.object(ai_api, 'OPENAI_AVAILABLE', True), \
             patch.object(ai_api, 'askOpenAiChat', side_effect=fake_ask):
            error, msg, usage = ai_api.get_ai_response([{'role': 'user', 'content': 'hi'}])
        self.assertFalse(error)
        self.assertEqual(msg, 'plain text')

    def test_gemini_error_path(self):
        sc = MagicMock()
        def fake_ask(api_key, model, hist, cb, **kw):
            cb('Error: boom', usage=None, error=True, end=True)
        with patch.dict(os.environ, {'AI_API_KEY': 'k', 'AI_VENDOR': 'gemini'}, clear=True), \
             patch.object(ai_api, 'GEMINI_AVAILABLE', True), \
             patch.object(ai_api, 'askGeminiChat', side_effect=fake_ask):
            error, msg, usage = ai_api.get_ai_response([{'role': 'user', 'content': 'hi'}],
                                                       stream_callback=sc)
        self.assertTrue(error)
        # stream_callback should have been called with error
        sc.assert_called()


if __name__ == '__main__':
    unittest.main()
