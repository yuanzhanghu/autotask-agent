"""Compaction: replace a long conversation with a summary and carry on."""
import contextlib
import io
import unittest
from unittest.mock import MagicMock, patch

from modules.ai_handler import AIHandler, COMPACT_TOKENS, MID_TURN_COMPACT_TOKENS
from modules.task_orchestrator import TaskOrchestrator


def _reply(content='', tool_calls=None, prompt_tokens=1000, finish_reason='stop'):
    message = {'role': 'assistant', 'content': content}
    if tool_calls:
        message['tool_calls'] = tool_calls
    return {'id': 'r', 'choices': [{'message': message, 'finish_reason': finish_reason}], 'usage': {'prompt_tokens': prompt_tokens}}


CALL = {'id': 'c1', 'type': 'function', 'function': {'name': 'shell', 'arguments': '{}'}}


class TestCompact(unittest.TestCase):
    def setUp(self):
        with patch('modules.ai_handler.openai.OpenAI'):
            self.ai = AIHandler(api_key='k', model='m', base_url='http://x', tools=[{'function': {'name': 'shell'}}])
        self.sent = []
        self.ai.send_initial_context('CONFIG')

    def replies(self, *replies):
        replies = iter(replies)

        def stream(**kwargs):
            self.sent.append(list(kwargs['messages']))
            reply = next(replies)
            if isinstance(reply, BaseException):
                raise reply
            return reply
        self.ai._stream_completion = MagicMock(side_effect=stream)

    def work(self, prompt_tokens):
        """One request that calls a tool, and the tool's result."""
        self.replies(_reply('', [CALL], prompt_tokens))
        self.ai.send_message_and_run('THE TASK')
        self.ai.submit_tool_outputs([{'tool_call_id': 'c1', 'output': '"TOOL OUTPUT"'}])
        self.sent.clear()

    def test_threshold_is_400k(self):
        self.assertEqual(COMPACT_TOKENS, 400_000)

    def test_history_becomes_the_users_messages_and_the_summary(self):
        self.work(COMPACT_TOKENS)
        start = self.ai.input_history[:2]
        self.replies(_reply('SUMMARY TEXT', prompt_tokens=COMPACT_TOKENS), _reply('done'))
        self.assertTrue(self.ai.compact())
        self.ai.send_message_and_run('NEXT QUESTION')
        summarize, after = self.sent
        self.assertIn('TOOL OUTPUT', str(summarize))
        self.assertEqual(after[:2], start)
        self.assertEqual(after[2], {'role': 'user', 'content': 'THE TASK'})
        self.assertIn('SUMMARY TEXT', after[3]['content'])
        self.assertEqual(after[4]['content'], 'NEXT QUESTION')
        self.assertEqual(len(after), 5)
        self.assertEqual(self.ai.get_context_tokens(), 1000)

    def test_work_in_progress_is_not_compacted(self):
        self.work(COMPACT_TOKENS * 2)
        self.replies(_reply('done'))
        self.ai.send_message_and_run('')
        self.assertEqual(len(self.sent), 1)
        self.assertIn('TOOL OUTPUT', str(self.sent[0]))

    def test_second_compaction_replaces_the_first_summary(self):
        self.work(1000)
        self.replies(_reply('SUMMARY ONE'), _reply('SUMMARY TWO'))
        self.assertTrue(self.ai.compact())
        self.assertTrue(self.ai.compact())
        self.assertIn('SUMMARY ONE', str(self.sent[1]))
        text = str(self.ai.input_history)
        self.assertNotIn('SUMMARY ONE', text)
        self.assertIn('SUMMARY TWO', text)
        self.assertEqual(text.count('THE TASK'), 1)

    def test_history_is_kept_when_no_summary_comes_back(self):
        for bad in (_reply(''), _reply('Let me look', [CALL]), RuntimeError('down'),
                    _reply('CUT OFF SUMM', finish_reason='length')):
            with self.subTest(bad=bad):
                self.ai.input_history = []
                self.ai.send_initial_context('CONFIG')
                self.work(1000)
                before = list(self.ai.input_history)
                self.replies(bad)
                self.assertFalse(self.ai.compact())
                self.assertEqual(self.ai.input_history, before)

    def test_final_answer_is_kept_for_the_reply(self):
        self.replies(_reply('Option A or option B?'), _reply('SUMMARY TEXT'), _reply('SUMMARY TWO'), _reply('ok'))
        self.ai.send_message_and_run('plan?')
        self.ai.compact()
        self.ai.compact()
        self.ai.send_message_and_run('B')
        self.assertEqual([m['role'] for m in self.sent[-1]], ['system', 'user', 'user', 'user', 'assistant', 'user'])
        self.assertEqual(self.sent[-1][-2]['content'], 'Option A or option B?')

    def test_user_text_that_looks_like_a_summary_is_kept(self):
        self.replies(_reply('ok'), _reply('SUMMARY TEXT'))
        self.ai.send_message_and_run('[SUMMARY] of my notes')
        self.ai.compact()
        self.assertIn({'role': 'user', 'content': '[SUMMARY] of my notes'}, self.ai.input_history)

    def test_images_are_dropped(self):
        self.work(1000)
        self.ai.submit_tool_outputs([{'tool_call_id': 'c1', 'output': '""', 'image_parts': [{'type': 'image_url'}]}])
        self.replies(_reply('SUMMARY TEXT'))
        self.ai.compact()
        self.assertNotIn('image_url', str(self.ai.input_history))

    def test_user_sees_notices_but_not_the_summary(self):
        self.work(COMPACT_TOKENS)
        self.ai.on_text, self.ai.on_notice = MagicMock(), MagicMock()

        def stream(**kwargs):
            if self.ai.on_text:
                self.ai.on_text('SUMMARY TEXT')
            return _reply('SUMMARY TEXT')
        self.ai._stream_completion = stream
        self.ai.compact()
        self.ai.on_text.assert_not_called()
        self.assertEqual(self.ai.on_notice.call_count, 2)
        self.assertLess(self.ai.get_context_tokens(), 10_000)

    def test_ctrl_c_keeps_history_and_output_callback(self):
        self.work(1000)
        before = list(self.ai.input_history)
        self.ai.on_text = shown = MagicMock()
        self.replies(KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.ai.compact()
        self.assertEqual(self.ai.input_history, before)
        self.assertIs(self.ai.on_text, shown)

    def test_unanswered_tool_call_is_closed_first(self):
        self.replies(_reply('', [CALL]), _reply('SUMMARY TEXT'))
        self.ai.send_message_and_run('THE TASK')
        self.assertTrue(self.ai.compact())
        self.assertIn('c1', [m.get('tool_call_id') for m in self.sent[1]])

    def test_new_conversation_forgets_the_old_size(self):
        self.work(COMPACT_TOKENS)
        self.ai.input_history = []
        self.ai.send_initial_context('CONFIG')
        self.assertLess(self.ai.get_context_tokens(), 10_000)

    def test_api_error_during_work_is_not_a_final_answer(self):
        self.work(COMPACT_TOKENS)
        self.replies(RuntimeError('502'), _reply('done'))
        self.assertEqual(self.ai.send_message_and_run(''), [])
        self.assertIsNone(self.ai.final_answer())
        self.ai.send_message_and_run('')
        self.assertEqual(self.ai.final_answer()['content'], 'done')


class TestCompactAfterTurn(unittest.TestCase):
    def run_turn(self, tokens, interrupt=False, answer={'role': 'assistant'}):
        """Events of one interactive turn with one tool call, then the next prompt."""
        events = []
        with patch('modules.task_orchestrator.AIHandler') as ai_cls:
            ai = ai_cls.return_value
            ai.get_context_tokens.return_value = tokens
            ai.final_answer.return_value = answer
            ai.compact.side_effect = lambda: events.append('compact')
            orch = TaskOrchestrator('k', 'm', 'http://x')

        def send(message):
            events.append('request')
            return [MagicMock()] if message else []
        ai.send_message_and_run.side_effect = send
        orch.tool_executor = MagicMock()
        if interrupt:
            orch.tool_executor.execute_tools.side_effect = KeyboardInterrupt()

        def inputs(_):
            events.append('prompt')
            return 'go' if events.count('prompt') == 1 else '/exit'
        with patch.object(orch, '_read_interactive_input', side_effect=inputs), \
             patch.multiple('modules.task_orchestrator.readline', read_history_file=MagicMock(),
                            write_history_file=MagicMock(), add_history=MagicMock()), \
             contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            orch.enter_interactive()
        return events

    def test_compacts_after_the_turn_and_before_the_next_prompt(self):
        self.assertEqual(self.run_turn(COMPACT_TOKENS), ['prompt', 'request', 'request', 'compact', 'prompt'])

    def test_not_below_the_threshold(self):
        self.assertNotIn('compact', self.run_turn(COMPACT_TOKENS - 1))

    def test_not_after_an_api_error(self):
        self.assertNotIn('compact', self.run_turn(COMPACT_TOKENS, answer=None))

    def test_not_after_an_interrupted_turn(self):
        self.assertNotIn('compact', self.run_turn(COMPACT_TOKENS, interrupt=True))


class TestCompactDuringTurn(unittest.TestCase):
    def run_task(self, *sizes):
        """Run a task whose requests report these prompt sizes; all but the
        last call a tool. Returns the messages of each request."""
        sent, sizes = [], list(sizes)

        def stream(**kwargs):
            sent.append(list(kwargs['messages']))
            if 'Do not call any tools' in str(kwargs['messages'][-1]['content']):
                return _reply('SUMMARY TEXT')
            size = sizes.pop(0)
            return _reply('' if sizes else 'done', [CALL] if sizes else None, size)
        with patch('modules.ai_handler.openai.OpenAI'):
            orch = TaskOrchestrator('k', 'm', 'http://x', logger_instance=MagicMock())
        orch.ai_handler.logger_instance = None
        orch.ai_handler._stream_completion = stream
        orch.tool_executor = MagicMock()
        orch.tool_executor.execute_tools.return_value = [{'tool_call_id': 'c1', 'output': '"TOOL OUTPUT"'}]
        with patch('modules.task_orchestrator.signal.signal'), patch.object(orch, '_cleanup'), \
             contextlib.redirect_stdout(io.StringIO()):
            orch.run_task('THE TASK')
        return sent

    def test_compacts_and_continues(self):
        sent = self.run_task(MID_TURN_COMPACT_TOKENS, 1000)
        self.assertEqual(len(sent), 3)
        self.assertIn('TOOL OUTPUT', str(sent[1]))
        self.assertEqual(sent[2][-2]['content'], 'THE TASK')
        self.assertIn('Continue the unfinished work', sent[2][-1]['content'])
        self.assertIn('SUMMARY TEXT', sent[2][-1]['content'])

    def test_not_below_the_threshold(self):
        self.assertEqual(len(self.run_task(MID_TURN_COMPACT_TOKENS - 1, 1000)), 2)


class TestCompactCommand(unittest.TestCase):
    def run_command(self, history, compacted):
        with patch('modules.task_orchestrator.AIHandler') as ai_cls:
            ai = ai_cls.return_value
            ai.input_history = []
            ai.send_initial_context.side_effect = lambda _: ai.input_history.extend(history)
            ai.compact.side_effect = lambda: ai.on_notice('NOTICE') or compacted
            ai.get_context_tokens.return_value = 10
            orch = TaskOrchestrator('k', 'm', 'http://x')
        out = io.StringIO()
        with patch.object(orch, '_read_interactive_input', side_effect=['/compact', '/exit']), \
             patch.multiple('modules.task_orchestrator.readline', read_history_file=MagicMock(),
                            write_history_file=MagicMock(), add_history=MagicMock()), \
             contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            orch.enter_interactive()
        ai.send_message_and_run.assert_not_called()
        return ai, out.getvalue()

    def test_compact(self):
        ai, out = self.run_command([1, 2, 3], True)
        self.assertIn('NOTICE', out)
        ai.compact.assert_called_once()

    def test_nothing_to_compact(self):
        ai, out = self.run_command([1, 2], True)
        ai.compact.assert_not_called()
        self.assertIn('Nothing to compact', out)


if __name__ == '__main__':
    unittest.main()
