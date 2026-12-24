"""Tests for image input support: the view_image tool plus the executor/handler
plumbing that injects an image as a user message the model can view."""
import base64
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import Mock, patch

from modules.ai_handler import AIHandler, ToolCall
from modules.tool_executor import ToolExecutor
from modules.tool_loader import ToolLoader
from modules.logger import OrchestratorLogger
from tools import view_image

test_logger = OrchestratorLogger(name='test')

# A minimal valid 1x1 transparent PNG.
_PNG_1x1 = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='
)


class TestViewImageTool(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.ctx = {'logger': test_logger, 'workdir': self.temp_dir}

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    def _write(self, name, data):
        p = os.path.join(self.temp_dir, name)
        with open(p, 'wb') as f:
            f.write(data)
        return p

    def test_encodes_local_png_as_data_url(self):
        self._write('cap.png', _PNG_1x1)
        out = view_image.execute({'file_path': 'cap.png', 'workdir': self.temp_dir}, self.ctx)
        self.assertEqual(out['status'], 'success')
        self.assertEqual(out['media_type'], 'image/png')
        self.assertEqual(out['size_bytes'], len(_PNG_1x1))
        parts = out['__image_parts__']
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0]['type'], 'image_url')
        url = parts[0]['image_url']['url']
        self.assertTrue(url.startswith('data:image/png;base64,'))
        # Round-trips back to the original bytes.
        self.assertEqual(base64.b64decode(url.split(',', 1)[1]), _PNG_1x1)
        self.assertNotIn('detail', parts[0]['image_url'])

    def test_detail_hint_passed_through(self):
        self._write('cap.png', _PNG_1x1)
        out = view_image.execute(
            {'file_path': 'cap.png', 'workdir': self.temp_dir, 'detail': 'high'}, self.ctx)
        self.assertEqual(out['__image_parts__'][0]['image_url']['detail'], 'high')

    def test_invalid_detail_ignored(self):
        self._write('cap.png', _PNG_1x1)
        out = view_image.execute(
            {'file_path': 'cap.png', 'workdir': self.temp_dir, 'detail': 'ultra'}, self.ctx)
        self.assertNotIn('detail', out['__image_parts__'][0]['image_url'])

    def test_media_type_sniffed_when_extension_wrong(self):
        # .bin extension but real PNG bytes → sniffed as png.
        self._write('cap.bin', _PNG_1x1)
        out = view_image.execute({'file_path': 'cap.bin', 'workdir': self.temp_dir}, self.ctx)
        self.assertEqual(out['media_type'], 'image/png')

    def test_jpeg_extension(self):
        self._write('cap.jpg', b'\xff\xd8\xff\xe0junk')
        out = view_image.execute({'file_path': 'cap.jpg', 'workdir': self.temp_dir}, self.ctx)
        self.assertEqual(out['media_type'], 'image/jpeg')

    def test_http_url_passthrough(self):
        out = view_image.execute(
            {'file_path': 'https://example.com/c.png', 'workdir': self.temp_dir}, self.ctx)
        self.assertEqual(out['status'], 'success')
        self.assertIsNone(out['media_type'])
        self.assertEqual(out['__image_parts__'][0]['image_url']['url'],
                         'https://example.com/c.png')

    def test_data_url_passthrough(self):
        durl = 'data:image/png;base64,' + base64.b64encode(_PNG_1x1).decode()
        out = view_image.execute({'file_path': durl, 'workdir': self.temp_dir}, self.ctx)
        self.assertEqual(out['__image_parts__'][0]['image_url']['url'], durl)

    def test_missing_file_errors(self):
        out = view_image.execute({'file_path': 'nope.png', 'workdir': self.temp_dir}, self.ctx)
        self.assertEqual(out['status'], 'error')
        self.assertNotIn('__image_parts__', out)

    def test_missing_file_path_errors(self):
        out = view_image.execute({'workdir': self.temp_dir}, self.ctx)
        self.assertEqual(out['status'], 'error')

    def test_too_large_errors(self):
        self._write('big.png', b'\x89PNG\r\n\x1a\n' + b'0' * (view_image._MAX_BYTES + 1))
        out = view_image.execute({'file_path': 'big.png', 'workdir': self.temp_dir}, self.ctx)
        self.assertEqual(out['status'], 'error')
        self.assertIn('too large', out['message'])

    def test_blacklisted_path_errors(self):
        out = view_image.execute({'file_path': '/etc/hosts', 'workdir': self.temp_dir}, self.ctx)
        self.assertEqual(out['status'], 'error')
        self.assertIn('Invalid path', out['message'])


class TestExecutorImageExtraction(unittest.TestCase):
    """The executor must pull __image_parts__ out of the JSON tool result and
    carry it as a separate `image_parts` field."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.tool_loader = ToolLoader(tools_dir=os.path.join(project_root, 'tools'))
        self.tool_loader.load_all_tools()
        self.te = ToolExecutor(state_manager=None, workdir=self.temp_dir,
                               tool_loader=self.tool_loader, logger_instance=test_logger)
        with open(os.path.join(self.temp_dir, 'cap.png'), 'wb') as f:
            f.write(_PNG_1x1)

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    def test_image_parts_carried_and_stripped_from_output(self):
        call = ToolCall(id='v1', type='view_image',
                        args={'file_path': 'cap.png', 'workdir': self.temp_dir})
        outputs = self.te.execute_tools([call])
        self.assertEqual(len(outputs), 1)
        entry = outputs[0]
        self.assertIn('image_parts', entry)
        self.assertEqual(entry['image_parts'][0]['type'], 'image_url')
        # The base64 must NOT leak into the text tool message.
        parsed = json.loads(entry['output'])
        self.assertNotIn('__image_parts__', parsed)
        self.assertEqual(parsed['status'], 'success')

    def test_non_image_tool_has_no_image_parts(self):
        with open(os.path.join(self.temp_dir, 'f.txt'), 'w') as f:
            f.write('hello\n')
        call = ToolCall(id='r1', type='read_file',
                        args={'file_path': 'f.txt', 'workdir': self.temp_dir})
        outputs = self.te.execute_tools([call])
        self.assertNotIn('image_parts', outputs[0])


class TestHandlerImageInjection(unittest.TestCase):
    @patch('modules.ai_handler.openai.OpenAI')
    def test_image_parts_appended_as_user_message(self, _):
        logger = Mock()
        logger.logger = Mock()
        ai = AIHandler(api_key='k', model='m', base_url='http://x', logger_instance=logger)
        ai.input_history = []
        part = {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,AAAA'}}
        ai.submit_tool_outputs([
            {'tool_call_id': 'v1', 'output': json.dumps({'status': 'success'}),
             'image_parts': [part]},
        ])
        # tool message first, then the image user message (before the budget msg).
        roles = [m['role'] for m in ai.input_history]
        self.assertEqual(roles[0], 'tool')
        img_msgs = [m for m in ai.input_history
                    if m['role'] == 'user' and isinstance(m.get('content'), list)]
        self.assertEqual(len(img_msgs), 1)
        contents = img_msgs[0]['content']
        self.assertEqual(contents[0]['type'], 'text')
        self.assertEqual(contents[1], part)

    @patch('modules.ai_handler.openai.OpenAI')
    def test_no_image_no_user_list_message(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        ai.input_history = []
        ai.submit_tool_outputs([
            {'tool_call_id': 't1', 'output': json.dumps({'status': 'success'})},
        ])
        list_msgs = [m for m in ai.input_history if isinstance(m.get('content'), list)]
        self.assertEqual(list_msgs, [])

    @patch('modules.ai_handler.openai.OpenAI')
    def test_export_collapses_image_to_placeholder(self, _):
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        ai.input_history = [{
            'role': 'user',
            'content': [
                {'type': 'text', 'text': 'look at this'},
                {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + 'A' * 500}},
            ],
        }]
        path = os.path.join(tempfile.mkdtemp(), 'report.md')
        ai.export_thread_to_report(path)
        with open(path) as f:
            report = f.read()
        self.assertIn('look at this', report)
        self.assertIn('[image: data:image/png;base64,', report)
        self.assertNotIn('A' * 200, report)  # base64 body collapsed

    @patch('modules.ai_handler.openai.OpenAI')
    def test_image_message_survives_budget_strip(self, _):
        # append_context_status strips only BUDGET string messages, not the
        # list-content image message.
        ai = AIHandler(api_key='k', model='m', base_url='http://x')
        ai.input_history = []
        part = {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,AAAA'}}
        ai.submit_tool_outputs([
            {'tool_call_id': 'v1', 'output': json.dumps({'status': 'success'}),
             'image_parts': [part]},
        ])
        ai.append_context_status()  # second call would drop a stale image if mishandled
        img_msgs = [m for m in ai.input_history if isinstance(m.get('content'), list)]
        self.assertEqual(len(img_msgs), 1)


if __name__ == '__main__':
    unittest.main()
