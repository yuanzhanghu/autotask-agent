"""Extra tests for modules/ai_handler.py to cover headers, parsing, export, thinking, errors."""
import json
import os
import sys
import tempfile
import shutil
import unittest
from unittest.mock import Mock, MagicMock, patch

from modules.ai_handler import AIHandler, ToolCall, parse_custom_headers
from types import SimpleNamespace


def _stream_from_response(resp):
    """Build a fake streaming iterator that _stream_completion reconstructs back
    into `resp` (a non-streaming-shaped response dict). send_message_and_run now
    streams, so tests feed the response as chunks instead of `.model_dump()`."""
    error = resp.get('error')
    if error and not (resp.get('choices') or [{}])[0].get('message'):
        yield SimpleNamespace(id=resp.get('id'), usage=None, choices=None, error=error)
        return
    msg = (resp.get('choices') or [{}])[0].get('message', {})
    delta_tcs = []
    for i, tc in enumerate(msg.get('tool_calls') or []):
        fn = tc.get('function', {})
        delta_tcs.append(SimpleNamespace(
            index=i, id=tc.get('id'),
            function=SimpleNamespace(name=fn.get('name'), arguments=fn.get('arguments', ''))))
    delta = SimpleNamespace(
        role=msg.get('role', 'assistant'),
        content=msg.get('content') or None,
        reasoning_content=msg.get('reasoning_content'),
        reasoning=msg.get('reasoning'),
        tool_calls=delta_tcs or None)
    choice = SimpleNamespace(finish_reason='stop', delta=delta)
    yield SimpleNamespace(id=resp.get('id'), usage=None, choices=[choice], error=None)


class TestParseCustomHeaders(unittest.TestCase):
    def test_empty_string(self):
        self.assertEqual(parse_custom_headers(''), {})

    def test_none(self):
        self.assertEqual(parse_custom_headers(None), {})

    def test_basic_headers(self):
        h = parse_custom_headers('X-Foo: bar\nX-Baz: qux')
        self.assertEqual(h, {'X-Foo': 'bar', 'X-Baz': 'qux'})

    def test_skip_lines_without_colon(self):
        h = parse_custom_headers('Valid: a\nnocolon\nAnother: b')
        self.assertEqual(h, {'Valid': 'a', 'Another': 'b'})

    def test_skip_empty_key(self):
        # ": value" should be skipped
        h = parse_custom_headers(': v\nGood: 1')
        self.assertEqual(h, {'Good': '1'})

    def test_strips_whitespace(self):
        h = parse_custom_headers('  K  :   v   ')
        self.assertEqual(h, {'K': 'v'})

    def test_value_with_colon(self):
        h = parse_custom_headers('Date: 2024-01-01T00:00:00')
        self.assertEqual(h, {'Date': '2024-01-01T00:00:00'})


class TestAIHandlerInit(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_default_headers_set(self, mock_oai):
        AIHandler(api_key='k', model='m', base_url='http://x')
        kwargs = mock_oai.call_args[1]
        h = kwargs['default_headers']
        self.assertIn('HTTP-Referer', h)
        self.assertIn('X-Title', h)
        self.assertIn('User-Agent', h)

    @patch('modules.ai_handler.openai.OpenAI')
    def test_opencode_identity_and_session_header(self, mock_oai):
        ai = AIHandler(api_key='k', model='m', base_url='https://opencode.ai/inference/go/openai/v1')
        self.assertEqual(mock_oai.call_args[1]['default_headers'], {'User-Agent': 'autotask/1.0'})
        create = ai.client.chat.completions.create
        create.side_effect = lambda **kw: iter([])

        def sent_session():
            ai.send_message_and_run('hi')
            return create.call_args[1]['extra_headers']['x-opencode-session']

        ai.send_initial_context('{}')
        first = sent_session()
        self.assertTrue(first)
        self.assertEqual(sent_session(), first)  # stable within a conversation
        ai.send_initial_context('{}')
        self.assertNotEqual(sent_session(), first)  # new conversation, new session

    @patch('modules.ai_handler.openai.OpenAI')
    def test_no_session_header_for_other_providers(self, mock_oai):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        ai.client.chat.completions.create.side_effect = lambda **kw: iter([])
        ai.send_message_and_run('hi')
        self.assertNotIn('extra_headers', ai.client.chat.completions.create.call_args[1])

    @patch('modules.ai_handler.openai.OpenAI')
    def test_custom_headers_param_override(self, mock_oai):
        AIHandler(api_key='k', model='m', base_url='http://x',
                  custom_headers={'X-Custom': 'value'})
        h = mock_oai.call_args[1]['default_headers']
        self.assertEqual(h['X-Custom'], 'value')

    @patch('modules.ai_handler.openai.OpenAI')
    def test_env_headers_override_param(self, mock_oai):
        with patch.dict(os.environ, {'AI_CUSTOM_HEADERS': 'X-Override: from-env'}):
            AIHandler(api_key='k', model='m', base_url='http://x',
                      custom_headers={'X-Override': 'from-param'})
        h = mock_oai.call_args[1]['default_headers']
        self.assertEqual(h['X-Override'], 'from-env')

    @patch('modules.ai_handler.openai.OpenAI')
    def test_logger_logs_default_headers(self, mock_oai):
        logger = Mock()
        logger.logger = Mock()
        AIHandler(api_key='k', model='m', base_url='http://x', logger_instance=logger)
        logger.logger.info.assert_called()

    @patch('modules.ai_handler.openai.OpenAI')
    def test_base_url_strips_trailing_slash(self, mock_oai):
        ai = AIHandler(api_key='k', model='m', base_url='http://x/')
        self.assertEqual(ai.base_url, 'http://x')


class TestSetters(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_set_tools(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='b')
        ai.set_tools([{'a': 1}])
        self.assertEqual(ai.tools, [{'a': 1}])

    @patch('modules.ai_handler.openai.OpenAI')
    def test_set_system_message(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='b')
        ai.set_system_message('hello')
        self.assertEqual(ai.system_message, 'hello')

    @patch('modules.ai_handler.openai.OpenAI')
    def test_clear_history(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='b')
        ai.input_history.append({'role': 'user', 'content': 'x'})
        ai.clear_history()
        self.assertEqual(ai.input_history, [])

    @patch('modules.ai_handler.openai.OpenAI')
    def test_initial_context_says_where_to_save_skills_and_memory(self, _):
        ai = AIHandler('k', 'm', 'http://x')
        ai.send_initial_context('{}')
        content = ai.input_history[-1]['content']
        self.assertIn('<root>/skills/<name>/SKILL.md', content)
        self.assertIn('<root>/memory/<name>.md', content)
        # Tools do not expand `~`, so the global root must be absolute.
        self.assertIn(os.path.expanduser('~/.autotask'), content)
        self.assertNotIn('~/', content)

    @patch('modules.ai_handler.openai.OpenAI')
    def test_send_initial_context(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='b')
        ai.send_initial_context('{"workdir": "."}')
        # System message is now byte-stable (no variable content); workdir goes
        # into a separate user message so prompt-prefix caching can hit.
        self.assertEqual(len(ai.input_history), 2)
        self.assertEqual(ai.input_history[0]['role'], 'system')
        self.assertNotIn('workdir', ai.input_history[0]['content'])
        self.assertEqual(ai.input_history[1]['role'], 'user')
        self.assertIn('workdir', ai.input_history[1]['content'])

    @patch('modules.ai_handler.openai.OpenAI')
    def test_get_last_assistant_text(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='b')
        ai.input_history = [
            {'role': 'user', 'content': 'q'},
            {'role': 'assistant', 'content': 'first  '},
            {'role': 'tool', 'content': 'r'},
            {'role': 'assistant', 'content': 'second'},
        ]
        self.assertEqual(ai.get_last_assistant_text(), 'second')

    @patch('modules.ai_handler.openai.OpenAI')
    def test_get_last_assistant_text_none(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='b')
        self.assertEqual(ai.get_last_assistant_text(), '')

    @patch('modules.ai_handler.openai.OpenAI')
    def test_get_last_assistant_text_null_content(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='b')
        ai.input_history = [{'role': 'assistant', 'content': None}]
        self.assertEqual(ai.get_last_assistant_text(), '')


class TestSendMessageAndRun(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_thinking_mode_adds_extra_body(self, mock_oai):
        ai = AIHandler(api_key='k', model='m', base_url='http://x', thinking_enabled=True)
        ai.client.chat.completions.create.return_value.model_dump.return_value = {
            'id': 'r', 'choices': [{'message': {'role': 'assistant', 'content': 'hi'}}]
        }
        ai.send_message_and_run('test')
        kwargs = ai.client.chat.completions.create.call_args[1]
        self.assertIn('extra_body', kwargs)
        self.assertEqual(kwargs['extra_body']['thinking'], {'type': 'enabled'})
        # Top-level reasoning_effort=high overrides litellm's default "minimal"
        # which vllm rejects (accepts only low|medium|high).
        self.assertEqual(kwargs.get('reasoning_effort'), 'high')

    @patch('modules.ai_handler.openai.OpenAI')
    def test_thinking_disabled_no_reasoning_effort(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='http://x', thinking_enabled=False)
        ai.client.chat.completions.create.return_value.model_dump.return_value = {
            'id': 'r', 'choices': [{'message': {'role': 'assistant', 'content': 'hi'}}]
        }
        ai.send_message_and_run('test')
        kwargs = ai.client.chat.completions.create.call_args[1]
        self.assertNotIn('reasoning_effort', kwargs)

    @patch('modules.ai_handler.openai.OpenAI')
    def test_include_tools_false_skips_tools(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        ai.client.chat.completions.create.return_value.model_dump.return_value = {
            'id': 'r', 'choices': [{'message': {'role': 'assistant', 'content': 'hi'}}]
        }
        ai.send_message_and_run('test', include_tools=False)
        kwargs = ai.client.chat.completions.create.call_args[1]
        self.assertNotIn('tools', kwargs)

    @patch('modules.ai_handler.openai.OpenAI')
    def test_empty_message_not_appended(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        ai.client.chat.completions.create.return_value.model_dump.return_value = {
            'id': 'r', 'choices': [{'message': {'role': 'assistant', 'content': 'hi'}}]
        }
        ai.send_message_and_run('   ')
        # No user message added
        self.assertFalse(any(m.get('role') == 'user' for m in ai.input_history))

    @patch('modules.ai_handler.openai.OpenAI')
    def test_reasoning_content_preserved_before_send(self, _):
        # Reasoning models (e.g. DeepSeek thinking-mode) require reasoning_content
        # to be passed back in subsequent requests, so we preserve it.
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        ai.input_history = [{'role': 'assistant', 'content': 'x', 'reasoning_content': 'r'}]
        ai.client.chat.completions.create.return_value.model_dump.return_value = {
            'id': 'r', 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]
        }
        ai.send_message_and_run('hi')
        self.assertEqual(ai.input_history[0].get('reasoning_content'), 'r')

    @patch('modules.ai_handler.openai.OpenAI')
    def test_api_error_raises_and_returns_empty(self, _):
        logger = Mock()
        logger.logger = Mock()
        ai = AIHandler(api_key='k', model='m', base_url='http://x', logger_instance=logger)
        ai.client.chat.completions.create.return_value = _stream_from_response({
            'error': {'message': 'boom'}, 'choices': []
        })
        result = ai.send_message_and_run('hi')
        self.assertEqual(result, [])
        logger.logger.error.assert_called()

    @patch('modules.ai_handler.openai.OpenAI')
    def test_no_choices_returns_empty(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        ai.client.chat.completions.create.return_value.model_dump.return_value = {
            'id': 'r', 'choices': []
        }
        self.assertEqual(ai.send_message_and_run('q'), [])

    @patch('modules.ai_handler.openai.OpenAI')
    def test_invalid_json_arguments_fallback_to_ast(self, _):
        logger = Mock(); logger.logger = Mock()
        ai = AIHandler(api_key='k', model='m', base_url='http://x', logger_instance=logger)
        ai.client.chat.completions.create.return_value = _stream_from_response({
            'id': 'r', 'choices': [{'message': {
                'role': 'assistant', 'content': '',
                'tool_calls': [{'id': 'c1', 'type': 'function',
                                'function': {'name': 'shell', 'arguments': "{'cmd': 'ls'}"}}]
            }}]
        })
        calls = ai.send_message_and_run('hi')
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args, {'cmd': 'ls'})
        logger.logger.warning.assert_called()

    @patch('modules.ai_handler.openai.OpenAI')
    def test_unparseable_arguments_returns_error_marker(self, _):
        logger = Mock(); logger.logger = Mock()
        ai = AIHandler(api_key='k', model='m', base_url='http://x', logger_instance=logger)
        ai.client.chat.completions.create.return_value = _stream_from_response({
            'id': 'r', 'choices': [{'message': {
                'role': 'assistant', 'content': '',
                'tool_calls': [{'id': 'c1', 'type': 'function',
                                'function': {'name': 'shell', 'arguments': "@@@not valid@@@"}}]
            }}]
        })
        calls = ai.send_message_and_run('hi')
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].args.get('__error'))
        logger.logger.error.assert_called()

    @patch('modules.ai_handler.openai.OpenAI')
    def test_multiple_write_file_logs_message(self, _):
        logger = Mock(); logger.logger = Mock()
        ai = AIHandler(api_key='k', model='m', base_url='http://x', logger_instance=logger)
        ai.client.chat.completions.create.return_value = _stream_from_response({
            'id': 'r', 'choices': [{'message': {
                'role': 'assistant', 'content': '',
                'tool_calls': [
                    {'id': 'a', 'type': 'function', 'function': {'name': 'write_file', 'arguments': '{}'}},
                    {'id': 'b', 'type': 'function', 'function': {'name': 'write_file', 'arguments': '{}'}},
                ],
            }}]
        })
        ai.send_message_and_run('hi')
        infos = '\n'.join(c[0][0] for c in logger.logger.info.call_args_list)
        self.assertIn('Multiple write_file', infos)

    @patch('modules.ai_handler.openai.OpenAI')
    def test_reasoning_log_path(self, _):
        logger = Mock(); logger.logger = Mock()
        ai = AIHandler(api_key='k', model='m', base_url='http://x', logger_instance=logger)
        ai.client.chat.completions.create.return_value = _stream_from_response({
            'id': 'r', 'choices': [{'message': {
                'role': 'assistant', 'content': 'final',
                'reasoning_content': 'long ' * 200,
                'reasoning': {'summary': 'summarized'},
            }}]
        })
        ai.send_message_and_run('hi')
        # at least one info call should mention "Reasoning"
        msgs = '\n'.join(c[0][0] for c in logger.logger.info.call_args_list)
        self.assertIn('Reasoning content', msgs)
        self.assertIn('Reasoning summary', msgs)

    @patch('modules.ai_handler.openai.OpenAI')
    def test_exception_during_call_returns_empty(self, _):
        logger = Mock(); logger.logger = Mock()
        ai = AIHandler(api_key='k', model='m', base_url='http://x', logger_instance=logger)
        ai.client.chat.completions.create.side_effect = RuntimeError('net down')
        self.assertEqual(ai.send_message_and_run('hi'), [])
        logger.logger.error.assert_called()

    @patch('modules.ai_handler.openai.OpenAI')
    def test_provider_as_list(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='https://openrouter.ai/api/v1',
                       provider=['anthropic', 'openai'])
        ai.client.chat.completions.create.return_value.model_dump.return_value = {
            'id': 'r', 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]
        }
        ai.send_message_and_run('hi')
        eb = ai.client.chat.completions.create.call_args[1].get('extra_body', {})
        self.assertEqual(eb['provider']['order'], ['anthropic', 'openai'])

    @patch('modules.ai_handler.openai.OpenAI')
    def test_response_id_stored(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        ai.client.chat.completions.create.return_value = _stream_from_response({
            'id': 'my-id', 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]
        })
        ai.send_message_and_run('hi')
        self.assertEqual(ai.last_response_id, 'my-id')


class TestSubmitToolOutputs(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_non_json_output_warns(self, _):
        logger = Mock(); logger.logger = Mock()
        ai = AIHandler(api_key='k', model='m', base_url='b', logger_instance=logger)
        ai.submit_tool_outputs([{'tool_call_id': 'c1', 'output': 'not-json-at-all'}])
        # Last item is BUDGET, previous is tool msg
        self.assertEqual(ai.input_history[-2]['role'], 'tool')


class TestExportReport(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    @patch('modules.ai_handler.openai.OpenAI')
    def test_no_messages_error(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='b')
        r = ai.export_thread_to_report(os.path.join(self.tmpdir, 'r.md'))
        self.assertEqual(r['status'], 'error')

    @patch('modules.ai_handler.openai.OpenAI')
    def test_export_full_thread(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='b')
        ai.input_history = [
            {'role': 'system', 'content': 'sys'},
            {'role': 'user', 'content': 'q'},
            {'role': 'assistant', 'content': 'a',
             'tool_calls': [{'id': '1', 'function': {'name': 'shell'}}],
             'reasoning_summary': 'thought'},
            {'role': 'tool', 'tool_call_id': '1', 'content': 'res'},
            {'role': 'weird_role', 'content': 'odd'},
        ]
        p = os.path.join(self.tmpdir, 'r.md')
        r = ai.export_thread_to_report(p)
        self.assertEqual(r['status'], 'success')
        with open(p) as f:
            txt = f.read()
        self.assertIn('## SYSTEM', txt)
        self.assertIn('## USER', txt)
        self.assertIn('## ASSISTANT', txt)
        self.assertIn('Tool calls', txt)
        self.assertIn('Reasoning summary', txt)
        self.assertIn('## TOOL', txt)
        self.assertIn('## WEIRD_ROLE', txt)


if __name__ == '__main__':
    unittest.main()
