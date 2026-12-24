import os
import json
from typing import Dict, Any, List, Optional, Tuple
from modules.ai_handler import ToolCall
from modules.logger import log_tool_execution, OrchestratorLogger
from modules.tool_loader import ToolLoader
from modules.utils import summarize_tool_call


class ToolExecutor:
    def __init__(self, workdir: str = '.', tool_loader=None, logger_instance: Optional[OrchestratorLogger] = None, sudo_enabled: bool = False, sudo_password: Optional[str] = None):
        self.workdir = workdir
        # Sudo settings
        self.sudo_enabled = sudo_enabled
        self.sudo_password = sudo_password
        # Use provided logger instance
        if logger_instance is None:
            raise ValueError("logger_instance is required for ToolExecutor")
        self.logger = logger_instance
        self.ui = None  # ConsoleUI in interactive mode
        if tool_loader is None:
            tool_loader = ToolLoader()
            try:
                tool_loader.load_all_tools()
            except Exception as e:
                self.logger.warning(f"Failed to load tools: {e}")
        self.tool_loader = tool_loader
        # Read-before-write gate: tracks realpaths the model has called read_file on.
        # Populated by tools/read_file.py on success; consumed and invalidated by
        # tools/write_file.py to force a fresh read between successive edits.
        self.read_files: set = set()
    def _merge_write_file_calls(self, tool_calls: List[ToolCall]) -> Tuple[List[ToolCall], Dict[str, List[str]]]:
        """
        Merge multiple write_file calls targeting the same file.
        Returns: (merged_tool_calls, merge_info)
        merge_info maps original call IDs to the merged call ID they belong to.
        """
        write_file_calls = []
        other_calls = []
        call_id_map = {}  # Maps merged call ID to list of original call IDs

        # Separate write_file calls from others
        for call in tool_calls:
            if call.type == 'write_file':
                write_file_calls.append(call)
            else:
                other_calls.append(call)

        if len(write_file_calls) <= 1:
            return tool_calls, {}

        # Group write_file calls by (file_path, workdir)
        file_groups: Dict[Tuple[str, str], List[ToolCall]] = {}
        for call in write_file_calls:
            key = (call.args['file_path'], call.args.get('workdir', self.workdir))
            if key not in file_groups:
                file_groups[key] = []
            file_groups[key].append(call)

        merged_write_calls = []

        # Merge each group
        for (file_path, workdir), calls in file_groups.items():
            if len(calls) == 1:
                # No merging needed
                merged_write_calls.append(calls[0])
                continue

            self.logger.info(f"Merging {len(calls)} write_file calls for {file_path}")

            # Check if any call is 'full' action
            full_actions = [c for c in calls if c.args.get("start_line") is None and c.args.get("end_line") is None]
            if full_actions:
                # If there's a 'full' action, use the last one
                merged_call = full_actions[-1]
                merged_id = merged_call.id
                call_id_map[merged_id] = [c.id for c in calls]
                merged_write_calls.append(merged_call)
                self.logger.info("Merged as 'full' replacement (using last full action)")
                continue

            # All calls are 'range' actions - need to merge them
            # Sort by start_line to apply in order
            sorted_calls = sorted(calls, key=lambda c: c.args.get('start_line', 1))

            try:
                # Read current file content. Range action requires the file to exist —
                # mirror tools/write_file.py so single- and multi-call paths behave the same.
                full_path = os.path.join(workdir, file_path)
                if not os.path.exists(full_path):
                    raise FileNotFoundError(f'File does not exist for range modification: {full_path}')
                with open(full_path, 'r', encoding='utf-8') as f:
                    lines = f.read().splitlines()

                # Apply each range modification sequentially
                delta = 0
                for call in sorted_calls:
                    start_line = call.args.get('start_line', 1)
                    end_line = call.args.get('end_line', -1)
                    start_idx = start_line - 1 + delta
                    if end_line == -1:
                        end_idx = len(lines) - 1
                    else:
                        end_idx = end_line - 1 + delta
                    
                    # Extract new_lines list from call args
                    if 'new_lines' in call.args:
                        new_lines = call.args['new_lines']
                        if not isinstance(new_lines, list):
                            self.logger.warning(f"new_lines is not a list in call {call.id}, treating as empty")
                            new_lines = []
                        else:
                            # Ensure each line is string
                            new_lines = [str(line) for line in new_lines]
                    else:
                        # Fallback to new_content
                        new_content = call.args.get('new_content', '')
                        if not isinstance(new_content, str):
                            new_content = ''
                        new_lines = new_content.splitlines()
                    
                    if start_idx < 0 or start_idx > len(lines):
                        self.logger.warning(f"Invalid start_line {start_line} in merge, skipping")
                        continue
                    
                    if end_idx < 0 or end_idx >= len(lines):
                        self.logger.warning(f"Invalid end_line {end_line} in merge, skipping")
                        continue
                    
                    # Apply the range replacement
                    lines = lines[:start_idx] + new_lines + lines[end_idx + 1:]
                    delta += len(new_lines) - (end_idx - start_idx + 1)

                # Create a merged call with 'full' action
                merged_id = f"merged_{sorted_calls[0].id}"
                merged_call = ToolCall(
                    id=merged_id,
                    type='write_file',
                    args={
                        'file_path': file_path,
                        'action': 'full',
                        'new_content': '\n'.join(lines),
                        'workdir': workdir,
                        # Marker: this synthesized full-write came from range edits,
                        # so write_file's read-before-write gate must still fire even
                        # though the surface call now looks like a full replacement.
                        '_merged_from_range': True,
                    }
                )
                call_id_map[merged_id] = [c.id for c in calls]
                merged_write_calls.append(merged_call)
                self.logger.info(f"Merged {len(calls)} range operations into single full replacement")

            except Exception as e:
                # Merging failed — fall back to executing each original call individually so
                # every original tool_call_id gets its own real result instead of being
                # silently collapsed onto a single late call.
                self.logger.error(f"Error merging write_file calls for {file_path}: {str(e)}; executing calls individually")
                merged_write_calls.extend(calls)

        # Combine with other calls (preserve original order roughly)
        result_calls = []
        write_idx = 0
        other_idx = 0

        for call in tool_calls:
            if call.type == 'write_file':
                if write_idx < len(merged_write_calls):
                    # Add merged call only once per group
                    if write_idx == 0 or merged_write_calls[write_idx].id != merged_write_calls[write_idx-1].id:
                        result_calls.append(merged_write_calls[write_idx])
                    write_idx += 1
            else:
                if other_idx < len(other_calls):
                    result_calls.append(other_calls[other_idx])
                    other_idx += 1

        return result_calls, call_id_map
    def _resolve_workdir(self, call: ToolCall) -> ToolCall:
        """Return the call with its workdir made absolute relative to the project workdir."""
        if not isinstance(call.args, dict) or '__error' in call.args:
            return call
        workdir = os.path.abspath(os.path.join(self.workdir, call.args.get('workdir') or '.'))
        return ToolCall(id=call.id, type=call.type, args={**call.args, 'workdir': workdir})

    def execute_tools(self, tool_calls: List[ToolCall]) -> List[Dict[str, Any]]:
        """Execute tools sequentially, merging multiple write_file calls for the same file."""

        # Relative workdirs are relative to the project, not the launch directory
        tool_calls = [self._resolve_workdir(call) for call in tool_calls]

        # Merge write_file calls first
        merged_calls, call_id_map = self._merge_write_file_calls(tool_calls)

        outputs: List[Dict[str, Any]] = []

        for call in merged_calls:
            if self.ui:
                self.ui.tool_start(call)
            try:
                # Prepare context for tool execution
                context = {
                    'logger': self.logger,
                    'workdir': self.workdir,
                    'tool_executor': self,
                    'sudo_enabled': self.sudo_enabled,
                    'sudo_password': self.sudo_password
                }
                # Get tool function and execute
                tool_func = self.tool_loader.get_tool(call.type)
                if not tool_func:
                    raise ValueError(f"Unknown tool type: {call.type}")
                output = tool_func(call.args, context)
                if self.ui:
                    self.ui.tool_end(call, output)
                # Image-producing tools (e.g. view_image) return a reserved
                # `__image_parts__` list. Pull it out before serializing so the
                # base64 never lands in the text-only tool message (or the byte
                # budget); it rides alongside as `image_parts` for ai_handler to
                # inject as a user message the model can actually view.
                image_parts = output.pop('__image_parts__', None) if isinstance(output, dict) else None
                # If this is a merged call, create outputs for all original call IDs
                if call.id in call_id_map:
                    original_ids = call_id_map[call.id]
                    for orig_id in original_ids:
                        outputs.append({'tool_call_id': orig_id, 'output': json.dumps(output)})
                    self.logger.info(f"Merged write_file result applied to {len(original_ids)} original calls")
                else:
                    entry = {'tool_call_id': call.id, 'output': json.dumps(output)}
                    if image_parts:
                        entry['image_parts'] = image_parts
                    outputs.append(entry)

                # Log tool execution
                tool_desc = summarize_tool_call(call.type, call.args)
                log_tool_execution(tool_desc, output, self.logger)

            except Exception as e:
                self.logger.error(f'Error executing tool {call.type} id={call.id}: {str(e)}')
                error_output = {"status": "error", "message": str(e)}
                if self.ui:
                    self.ui.tool_end(call, error_output)
                outputs.append({
                    'tool_call_id': call.id,
                    'output': json.dumps(error_output)
                })

        return outputs


if __name__ == '__main__':
    from modules.logger import OrchestratorLogger
    test_logger = OrchestratorLogger(name='test')
    te = ToolExecutor(logger_instance=test_logger)
    test_logger.info('Tool executor OK')