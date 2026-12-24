"""The log records each message once, not the whole conversation per request."""
import unittest
from unittest.mock import MagicMock, patch

from modules.ai_handler import AIHandler

REPLY = {'id': 'r', 'choices': [{'message': {'role': 'assistant', 'content': 'ok'}}]}


class TestRequestLogging(unittest.TestCase):
    def setUp(self):
        self.logger = MagicMock()
        with patch('modules.ai_handler.openai.OpenAI'):
            self.ai = AIHandler(api_key='k', model='m', base_url='http://x', logger_instance=self.logger,
                                tools=[{'function': {'name': 'TOOL_ONE'}}])
        self.ai._stream_completion = MagicMock(side_effect=lambda **kw: {
            **REPLY, 'choices': [{'message': dict(REPLY['choices'][0]['message'])}]})
        self.ai.send_initial_context('{"key": "CONFIG"}')

    def _requests(self):
        texts = [c.args[0] for c in self.logger.logger.debug.call_args_list]
        return [t for t in texts if t.startswith('AI API Request')]

    def test_messages_and_settings_are_logged_once(self):
        for text in ('FIRST', 'SECOND', 'THIRD'):
            self.ai.append_context_status()  # replaces the previous status message
            self.ai.send_message_and_run(text)
        log = ''.join(self._requests())
        self.assertEqual(len(self._requests()), 3)
        for text in ('CONFIG', 'FIRST', 'SECOND', 'THIRD', 'TOOL_ONE'):
            self.assertEqual(log.count(text), 1, text)
        # what is sent is still the whole conversation
        sent = str(self.ai._stream_completion.call_args.kwargs['messages'])
        self.assertIn('FIRST', sent)

    def test_changed_tools_are_logged_again(self):
        self.ai.send_message_and_run('FIRST')
        self.ai.set_tools([{'function': {'name': 'TOOL_TWO'}}])
        self.ai.send_message_and_run('SECOND')
        self.assertIn('TOOL_TWO', self._requests()[1])

    def test_new_conversation_is_logged_in_full(self):
        self.ai.send_message_and_run('FIRST')
        self.ai.clear_history()
        self.ai.send_initial_context('{"key": "CONFIG"}')
        self.ai.send_message_and_run('SECOND')
        self.assertIn('CONFIG', self._requests()[1])


if __name__ == '__main__':
    unittest.main()
