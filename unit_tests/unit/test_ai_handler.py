import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch, MagicMock
from modules.ai_handler import AIHandler, ToolCall


def _stream_chunk(id=None, role=None, content=None, tool_calls=None, finish_reason=None, usage=None):
    """Build one streaming chat-completion chunk (as the OpenAI SDK yields)."""
    delta = SimpleNamespace(role=role, content=content, reasoning_content=None, tool_calls=tool_calls)
    choice = SimpleNamespace(delta=delta, finish_reason=finish_reason)
    return SimpleNamespace(id=id, choices=[choice], usage=usage)


def _stream_tool_call(index=0, id=None, name=None, arguments=None):
    return SimpleNamespace(index=index, id=id, function=SimpleNamespace(name=name, arguments=arguments))


class TestAIHandler(unittest.TestCase):

    @patch('modules.ai_handler.openai.OpenAI')
    def test_send_message_and_run(self, mock_openai_class):
        ai = AIHandler(api_key='test_key', model='test_model', base_url='test_base')

        mock_chat = MagicMock()
        mock_openai_class.return_value.chat.completions = mock_chat

        # Simulate a streamed response carrying a tool call
        mock_chat.create.return_value = iter([
            _stream_chunk(id='test_id', role='assistant', content='Test response',
                          tool_calls=[_stream_tool_call(
                              index=0, id='call123', name='shell',
                              arguments='{"command": "ls", "workdir": "."}')]),
            _stream_chunk(finish_reason='tool_calls'),
        ])

        tool_calls = ai.send_message_and_run('test msg')

        self.assertEqual(len(tool_calls), 1)
        self.assertEqual(tool_calls[0].id, 'call123')
        self.assertEqual(tool_calls[0].type, 'shell')
        self.assertEqual(tool_calls[0].args['command'], 'ls')
        self.assertEqual(tool_calls[0].args['workdir'], '.')

    @patch('modules.ai_handler.openai.OpenAI')
    def test_send_message_and_run_with_provider_openrouter(self, mock_openai_class):
        # Test with OpenRouter base URL and provider - provider SHOULD be included
        ai = AIHandler(api_key='test_key', model='test_model', base_url='https://openrouter.ai/api/v1', provider='openai')

        mock_chat = MagicMock()
        mock_openai_class.return_value.chat.completions = mock_chat
        mock_chat.create.return_value = iter([
            _stream_chunk(id='test_id', role='assistant', content='Test response with provider',
                          finish_reason='stop'),
        ])

        tool_calls = ai.send_message_and_run('test msg')

        # Verify provider was included in the request (because base_url contains openrouter)
        call_args = mock_chat.create.call_args
        kwargs = call_args[1]
        # The extra_body should contain provider dict
        self.assertIn('extra_body', kwargs)
        extra_body = kwargs['extra_body']
        self.assertIn('provider', extra_body)
        self.assertEqual(extra_body['provider']['order'], ['openai'])
        self.assertEqual(extra_body['provider']['allow_fallbacks'], False)

        self.assertEqual(len(tool_calls), 0)  # No tool calls in this response

    @patch('modules.ai_handler.openai.OpenAI')
    def test_send_message_and_run_without_provider_for_openai(self, mock_openai_class):
        # Test with OpenAI base URL - provider should NOT be included
        ai = AIHandler(api_key='test_key', model='test_model', base_url='https://api.openai.com/v1', provider='openai')

        mock_chat = MagicMock()
        mock_openai_class.return_value.chat.completions = mock_chat
        mock_chat.create.return_value = iter([
            _stream_chunk(id='test_id', role='assistant', content='Test response', finish_reason='stop'),
        ])

        tool_calls = ai.send_message_and_run('test msg')

        # Verify provider was NOT included in the request (because base_url doesn't contain openrouter)
        call_args = mock_chat.create.call_args
        kwargs = call_args[1]
        # extra_body should not contain provider
        if 'extra_body' in kwargs:
            self.assertNotIn('provider', kwargs['extra_body'])

        self.assertEqual(len(tool_calls), 0)  # No tool calls in this response


    @patch('modules.ai_handler.openai.OpenAI')
    def test_submit_tool_outputs_appends_budget_message(self, mock_openai_class):
        ai = AIHandler(api_key='k', model='m', base_url='b')
        ai.input_history = [{"role": "user", "content": "hi"}]
        ai.submit_tool_outputs([{"tool_call_id": "c1", "output": "{\"status\":\"success\"}"}])
        # last message is the budget tag (user role — system role mid-conversation
        # zeroes DeepSeek's prompt cache on every tool turn)
        last = ai.input_history[-1]
        self.assertEqual(last["role"], "user")
        self.assertTrue(last["content"].startswith(AIHandler.BUDGET_TAG))
        self.assertIn(f"{AIHandler.CONTEXT_BUDGET_TOKENS:,}", last["content"])

    @patch('modules.ai_handler.openai.OpenAI')
    def test_budget_message_replaces_prior_instance(self, mock_openai_class):
        ai = AIHandler(api_key='k', model='m', base_url='b')
        ai.input_history = [{"role": "user", "content": "hi"}]
        ai.submit_tool_outputs([{"tool_call_id": "c1", "output": "{\"a\":1}"}])
        ai.submit_tool_outputs([{"tool_call_id": "c2", "output": "{\"b\":2}"}])
        budget_msgs = [m for m in ai.input_history
                       if m.get("role") == "user"
                       and isinstance(m.get("content"), str)
                       and m["content"].startswith(AIHandler.BUDGET_TAG)]
        self.assertEqual(len(budget_msgs), 1)
        # both tool outputs still present and in order
        tool_msgs = [m for m in ai.input_history if m.get("role") == "tool"]
        self.assertEqual([m["tool_call_id"] for m in tool_msgs], ["c1", "c2"])


if __name__ == '__main__':
    unittest.main()