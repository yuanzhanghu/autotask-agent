import unittest
import tempfile
import os
import shutil
from unittest.mock import Mock
from modules.tool_executor import ToolExecutor
from modules.ai_handler import ToolCall
from modules.logger import OrchestratorLogger

# Create a shared logger instance for tests
test_logger = OrchestratorLogger(name='test')


class TestToolExecutor(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        # create a temporary tools directory and copy real tool files
        project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        src_tools_dir = os.path.join(project_root, 'tools')
        dst_tools_dir = os.path.join(self.temp_dir, 'tools')
        os.makedirs(dst_tools_dir, exist_ok=True)
        for filename in os.listdir(src_tools_dir):
            if filename.endswith('.py') and not filename.startswith('_'):
                src = os.path.join(src_tools_dir, filename)
                dst = os.path.join(dst_tools_dir, filename)
                shutil.copy2(src, dst)
        # create tool loader with the copied tools
        from modules.tool_loader import ToolLoader
        self.tool_loader = ToolLoader(tools_dir=dst_tools_dir)
        self.tool_loader.load_all_tools()
        # create ToolExecutor with the loaded tool loader
        self.te = ToolExecutor(state_manager=None, workdir=self.temp_dir, tool_loader=self.tool_loader, logger_instance=test_logger)
        self.test_file = os.path.join(self.temp_dir, 'test.txt')
        with open(self.test_file, 'w') as f:
            f.write('line1\nline2\nline3\n')
    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    def _call_shell(self, command, workdir=None):
        if workdir is None:
            workdir = self.temp_dir
        context = {
            'logger': test_logger,
            'state_manager': None,
            'workdir': workdir,
            'tool_executor': self.te
        }
        args = {'command': command, 'workdir': workdir}
        return self.te.tool_loader.execute_tool('shell', args, context)

    def _call_read(self, file_path, workdir=None, start_line=None, end_line=None):
        if workdir is None:
            workdir = self.temp_dir
        context = {
            'logger': test_logger,
            'state_manager': None,
            'workdir': workdir,
            'tool_executor': self.te
        }
        args = {'file_path': file_path, 'workdir': workdir}
        if start_line is not None:
            args['start_line'] = start_line
        if end_line is not None:
            args['end_line'] = end_line
        return self.te.tool_loader.execute_tool('read_file', args, context)

    def _call_write(self, file_path, new_content, workdir=None, start_line=None, end_line=None):
        if workdir is None:
            workdir = self.temp_dir
        context = {
            'logger': test_logger,
            'state_manager': None,
            'workdir': workdir,
            'tool_executor': self.te
        }
        new_content_str = '\n'.join(new_content) if isinstance(new_content, list) else new_content
        args = {'file_path': file_path, 'workdir': workdir, 'new_content': new_content_str}
        if start_line is not None:
            args['start_line'] = start_line
        if end_line is not None:
            args['end_line'] = end_line
        return self.te.tool_loader.execute_tool('write_file', args, context)
        result = self._call_shell('echo hello')
        self.assertEqual(result['status'], 'success')
        self.assertIn('hello', result['output'])

    def test_shell_tool_unsafe_command_blocked(self):
        result = self._call_shell('rm -rf /')
        self.assertEqual(result['status'], 'error')

    def test_read_tool_cat(self):
        result = self._call_read('test.txt')
        self.assertIn('line1', result['content'])

    def test_read_tool_range(self):
        # Read lines 2-3 (1-indexed)
        result = self._call_read('test.txt', start_line=2, end_line=3)
        self.assertEqual(result['status'], 'success')
        self.assertEqual(result['lines_read'], 2)
        content = result['content']
        self.assertIn('     2 line2', content)
        self.assertIn('     3 line3', content)
        self.assertNotIn('line1', content)

    def test_file_mod_tool_full(self):
        result = self._call_write('newfile.txt', ['new line1', 'new line2'])
        self.assertEqual(result['status'], 'success')
        with open(os.path.join(self.temp_dir, 'newfile.txt'), 'r') as f:
            self.assertEqual(f.read().strip(), 'new line1\nnew line2')

    def test_file_mod_tool_range(self):
        # Create a file with known content
        target = os.path.join(self.temp_dir, 'range.txt')
        with open(target, 'w') as f:
            f.write('a\nb\nc\nd\ne')
        # read_before_write gate: must read existing file before editing it.
        self.assertEqual(self._call_read('range.txt')['status'], 'success')
        # Replace lines 2-3 (1-indexed) with new content
        result = self._call_write('range.txt', ['x', 'y'], start_line=2, end_line=3)
        self.assertEqual(result['status'], 'success')
        with open(target, 'r') as f:
            lines = f.read().splitlines()
            self.assertEqual(lines, ['a', 'x', 'y', 'd', 'e'])

    def test_file_mod_tool_range_end_of_file(self):
        target = os.path.join(self.temp_dir, 'range_eof.txt')
        with open(target, 'w') as f:
            f.write('line1\nline2\nline3')
        # read_before_write gate: must read existing file before editing it.
        self.assertEqual(self._call_read('range_eof.txt')['status'], 'success')
        # Replace from line 2 to end of file (end_line = -1)
        result = self._call_write('range_eof.txt', ['new2', 'new3'], start_line=2, end_line=-1)
        self.assertEqual(result['status'], 'success')
        with open(target, 'r') as f:
            lines = f.read().splitlines()
            self.assertEqual(lines, ['line1', 'new2', 'new3'])

    def test_file_mod_tool_invalid_action(self):
        # Invalid range: start_line > end_line
        # Note: validation is done by the tool, not by the tool class
        result = self._call_write('test.txt', [], start_line=5, end_line=3)
        self.assertEqual(result['status'], 'error')

    def test_file_mod_tool_start_line_less_than_one(self):
        # start_line must be >= 1
        result = self._call_write('test.txt', [], start_line=0, end_line=5)
        self.assertEqual(result['status'], 'error')


    def test_merge_write_file_full_actions(self):
        """Multiple full actions on same file: last full wins."""
        from modules.ai_handler import ToolCall
        calls = [
            ToolCall(id='1', type='write_file', args={'file_path': 'test.txt', 'workdir': self.temp_dir, 'new_content': 'a\nb'}),
            ToolCall(id='2', type='write_file', args={'file_path': 'test.txt', 'workdir': self.temp_dir, 'new_content': 'c\nd'}),
            ToolCall(id='3', type='write_file', args={'file_path': 'test.txt', 'workdir': self.temp_dir, 'new_content': 'e\nf'}),
        ]
        merged, mapping = self.te._merge_write_file_calls(calls)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].args['new_content'], 'e\nf')
        self.assertEqual(mapping[merged[0].id], ['1', '2', '3'])

    def test_merge_write_file_full_and_range(self):
        """Full action and range actions: full dominates, ranges ignored."""
        from modules.ai_handler import ToolCall
        calls = [
            ToolCall(id='1', type='write_file', args={'file_path': 'test.txt', 'workdir': self.temp_dir, 'new_content': 'a\nb', 'start_line': 2, 'end_line': 3}),
            ToolCall(id='2', type='write_file', args={'file_path': 'test.txt', 'workdir': self.temp_dir, 'new_content': 'c\nd'}),  # full
            ToolCall(id='3', type='write_file', args={'file_path': 'test.txt', 'workdir': self.temp_dir, 'new_content': 'e\nf', 'start_line': 5, 'end_line': 6}),
        ]
        merged, mapping = self.te._merge_write_file_calls(calls)
        self.assertEqual(len(merged), 1)
        # full action should be the last full (call id 2)
        self.assertEqual(merged[0].id, '2')
        self.assertEqual(merged[0].args['new_content'], 'c\nd')
        self.assertEqual(mapping[merged[0].id], ['1', '2', '3'])

    def test_merge_write_file_range_actions_sequential(self):
        """Multiple range actions on same file should be merged sequentially."""
        # Create a file with initial content
        target = os.path.join(self.temp_dir, 'merge.txt')
        with open(target, 'w') as f:
            f.write('1\n2\n3\n4\n5\n6')
        from modules.ai_handler import ToolCall
        calls = [
            ToolCall(id='a', type='write_file', args={'file_path': 'merge.txt', 'workdir': self.temp_dir, 'new_content': 'a\nb', 'start_line': 2, 'end_line': 3}),
            ToolCall(id='b', type='write_file', args={'file_path': 'merge.txt', 'workdir': self.temp_dir, 'new_content': 'c', 'start_line': 4, 'end_line': 4}),
        ]
        merged, mapping = self.te._merge_write_file_calls(calls)
        self.assertEqual(len(merged), 1)
        # Expect merged full action with lines: 1, a, b, c, 5, 6
        expected_content = '1\na\nb\nc\n5\n6'
        self.assertEqual(merged[0].args['new_content'], expected_content)
        # read_before_write gate: existing target must be read first.
        self.assertEqual(self._call_read('merge.txt')['status'], 'success')
        # Execute merged call to verify
        result = self._call_write('merge.txt', merged[0].args['new_content'])
        self.assertEqual(result['status'], 'success')
        with open(target, 'r') as f:
            lines = f.read().splitlines()
            self.assertEqual(lines, ['1', 'a', 'b', 'c', '5', '6'])

    def test_merge_write_file_different_workdirs(self):
        """Calls with different workdirs should not be merged."""
        from modules.ai_handler import ToolCall
        calls = [
            ToolCall(id='1', type='write_file', args={'file_path': 'test.txt', 'workdir': self.temp_dir, 'new_content': 'a'}),
            ToolCall(id='2', type='write_file', args={'file_path': 'test.txt', 'workdir': '/tmp', 'new_content': 'b'}),
        ]
        merged, mapping = self.te._merge_write_file_calls(calls)
        # Should remain two separate calls (no merging)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0].id, '1')
        self.assertEqual(merged[1].id, '2')

    def test_merge_write_file_overlapping_ranges(self):
        """Overlapping ranges: later range applied after earlier, may produce unexpected results but should still merge."""
        # This test just ensures merging doesn't crash; correctness of overlapping ranges is not guaranteed.
        from modules.ai_handler import ToolCall
        calls = [
            ToolCall(id='1', type='write_file', args={'file_path': 'overlap.txt', 'workdir': self.temp_dir, 'new_content': 'x', 'start_line': 2, 'end_line': 3}),
            ToolCall(id='2', type='write_file', args={'file_path': 'overlap.txt', 'workdir': self.temp_dir, 'new_content': 'y', 'start_line': 3, 'end_line': 4}),
        ]
        # Create file with 5 lines
        target = os.path.join(self.temp_dir, 'overlap.txt')
        with open(target, 'w') as f:
            f.write('1\n2\n3\n4\n5')
        merged, mapping = self.te._merge_write_file_calls(calls)
        # Should merge into one call
        self.assertEqual(len(merged), 1)
        # read_before_write gate: existing target must be read first.
        self.assertEqual(self._call_read('overlap.txt')['status'], 'success')
        # Execute merged call
        result = self._call_write('overlap.txt', merged[0].args['new_content'])
        self.assertEqual(result['status'], 'success')
        # We can inspect final content if needed
        # We can inspect final content if needed
        with open(target, 'r') as f:
            lines = f.read().splitlines()
            # No assertion about length because overlapping ranges behavior undefined
            pass

    def test_merge_write_file_error_fallback(self):
        """If merging fails, fall back to executing each original call individually
        so every original tool_call_id gets its own real result."""
        from modules.ai_handler import ToolCall
        # Range action against a non-existent file raises during merge.
        calls = [
            ToolCall(id='1', type='write_file', args={'file_path': 'nonexistent.txt', 'workdir': self.temp_dir, 'new_content': 'a', 'start_line': 2, 'end_line': 3}),
            ToolCall(id='2', type='write_file', args={'file_path': 'nonexistent.txt', 'workdir': self.temp_dir, 'new_content': 'b', 'start_line': 4, 'end_line': 5}),
        ]
        merged, mapping = self.te._merge_write_file_calls(calls)
        # Both originals pass through and mapping is empty (no merged-id rewrite).
        self.assertEqual([c.id for c in merged], ['1', '2'])
        self.assertEqual(mapping, {})

    # ---- read_before_write gate (range edits only) ----

    def test_gate_blocks_range_write_to_existing_file_without_prior_read(self):
        target = os.path.join(self.temp_dir, 'gated_range.txt')
        with open(target, 'w') as f:
            f.write('a\nb\nc')
        result = self._call_write('gated_range.txt', 'X', start_line=2, end_line=2)
        self.assertEqual(result['status'], 'error')
        self.assertIn('read_before_write', result['message'])

    def test_gate_allows_full_write_to_existing_file_without_read(self):
        """Full-file replacements are exempt — they don't depend on stale line numbers."""
        # test.txt is created in setUp; no read called yet.
        result = self._call_write('test.txt', 'overwritten')
        self.assertEqual(result['status'], 'success')

    def test_gate_allows_create_new_file_without_prior_read(self):
        """Files that don't exist yet are exempt — you can't read what isn't there."""
        result = self._call_write('brand_new.txt', 'hello')
        self.assertEqual(result['status'], 'success')

    def test_gate_allows_range_write_after_read(self):
        self.assertEqual(self._call_read('test.txt')['status'], 'success')
        result = self._call_write('test.txt', 'X', start_line=1, end_line=1)
        self.assertEqual(result['status'], 'success')

    def test_gate_allows_partial_range_read_to_satisfy_range_write(self):
        """A read_file with start_line/end_line still satisfies the gate."""
        self.assertEqual(self._call_read('test.txt', start_line=1, end_line=1)['status'], 'success')
        result = self._call_write('test.txt', 'X', start_line=2, end_line=2)
        self.assertEqual(result['status'], 'success')

    def test_gate_invalidates_read_after_range_write(self):
        """A successful range write consumes the read entry; the next range write needs a fresh read."""
        self.assertEqual(self._call_read('test.txt')['status'], 'success')
        self.assertEqual(self._call_write('test.txt', 'X', start_line=1, end_line=1)['status'], 'success')
        # Second range write without re-reading must fail.
        second = self._call_write('test.txt', 'Y', start_line=1, end_line=1)
        self.assertEqual(second['status'], 'error')
        self.assertIn('read_before_write', second['message'])
        # After re-reading, the next range write succeeds again.
        self.assertEqual(self._call_read('test.txt')['status'], 'success')
        self.assertEqual(self._call_write('test.txt', 'Z', start_line=1, end_line=1)['status'], 'success')

    def test_gate_full_write_invalidates_read_for_followup_range_edit(self):
        """A full write changes file content too — the on-disk state diverges, so any
        following range edit needs a fresh read."""
        self.assertEqual(self._call_read('test.txt')['status'], 'success')
        # Full write succeeds without needing the gate, but invalidates the read.
        self.assertEqual(self._call_write('test.txt', 'a\nb\nc')['status'], 'success')
        # Range edit afterwards must re-read.
        result = self._call_write('test.txt', 'X', start_line=2, end_line=2)
        self.assertEqual(result['status'], 'error')
        self.assertIn('read_before_write', result['message'])

    def test_gate_preserves_invalid_range_error(self):
        """Arg-validation errors still fire before the gate, so error messages don't regress."""
        # test.txt exists, no prior read; but range is structurally invalid.
        result = self._call_write('test.txt', '', start_line=5, end_line=3)
        self.assertEqual(result['status'], 'error')
        self.assertIn('Invalid range', result['message'])
        self.assertNotIn('read_before_write', result['message'])

    def test_gate_blocks_merged_writes_without_prior_read(self):
        """Multi-call merged write_file goes through the gate at execute() time."""
        target = os.path.join(self.temp_dir, 'merge_gate.txt')
        with open(target, 'w') as f:
            f.write('1\n2\n3\n4\n5')
        calls = [
            ToolCall(id='m1', type='write_file', args={'file_path': 'merge_gate.txt', 'workdir': self.temp_dir, 'new_content': 'X', 'start_line': 2, 'end_line': 2}),
            ToolCall(id='m2', type='write_file', args={'file_path': 'merge_gate.txt', 'workdir': self.temp_dir, 'new_content': 'Y', 'start_line': 4, 'end_line': 4}),
        ]
        outputs = self.te.execute_tools(calls)
        import json as _json
        for out in outputs:
            payload = _json.loads(out['output'])
            self.assertEqual(payload['status'], 'error')
            self.assertIn('read_before_write', payload['message'])

    def test_gate_allows_merged_writes_after_read(self):
        target = os.path.join(self.temp_dir, 'merge_gate2.txt')
        with open(target, 'w') as f:
            f.write('1\n2\n3\n4\n5')
        self.assertEqual(self._call_read('merge_gate2.txt')['status'], 'success')
        calls = [
            ToolCall(id='m1', type='write_file', args={'file_path': 'merge_gate2.txt', 'workdir': self.temp_dir, 'new_content': 'X', 'start_line': 2, 'end_line': 2}),
            ToolCall(id='m2', type='write_file', args={'file_path': 'merge_gate2.txt', 'workdir': self.temp_dir, 'new_content': 'Y', 'start_line': 4, 'end_line': 4}),
        ]
        outputs = self.te.execute_tools(calls)
        import json as _json
        for out in outputs:
            payload = _json.loads(out['output'])
            self.assertEqual(payload['status'], 'success')
        with open(target) as f:
            self.assertEqual(f.read().splitlines(), ['1', 'X', '3', 'Y', '5'])

    def test_plan_tool(self):
        """Plan tool is a no-op acknowledgement: never writes to the DB."""
        mock_state = Mock()
        te = ToolExecutor(state_manager=mock_state, workdir=self.temp_dir, tool_loader=self.tool_loader, logger_instance=test_logger)
        context = {
            'logger': test_logger,
            'state_manager': mock_state,
            'workdir': self.temp_dir,
            'tool_executor': te
        }
        args = {'plan': '1. Step one\\n2. Step two'}
        result = te.tool_loader.execute_tool('plan', args, context)
        self.assertEqual(result['status'], 'success')
        mock_state.upsert_config.assert_not_called()
        mock_state.get_config.assert_not_called()
if __name__ == '__main__':
    unittest.main()