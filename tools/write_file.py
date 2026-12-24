import os
import difflib
from typing import Dict, Any
from modules.utils import validate_file_path

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "write_file",
        "description": (
            "Modify file content by full replacement or line range replacement. "
            " EXTREMELY IMPORTANT COMMON PITFILLS (THESE ARE THE MOST FREQUENT ERRORS):"
            "  1. Always create parent directories first using `mkdir -p <directory>` via shell tool before writing to a new file in a non-existent directory - write_file will NOT create directories automatically."
            "  2. Always call `read_file` first before range modifications to confirm actual line count and avoid out-of-bounds range errors - line numbers change when files are modified!"
            "  3. Line numbers are 100% 1-indexed (first line of file is 1, NOT 0) - double check all start_line/end_line values, 0 is NEVER valid for start_line."
            "  4. For full file write: pass the complete file content as a single string in `new_content`."
            "  5. For range replacement: if you want to replace ONLY line X, set both start_line=X AND end_line=X (end_line is INCLUSIVE)."
            "  6. Multiple write_file calls in one response targeting the same file are automatically merged in order, you don't need to batch them."
            "  7. To delete a specific range of lines, pass an empty string \"\" for `new_content`."
            "  8. READ-BEFORE-WRITE GATE (range edits only): for a range modification (start_line/end_line set) on an existing file you MUST call read_file on it first, otherwise write_file fails with status=error. Full-file writes and brand-new-file creation are exempt. A successful write_file invalidates the read entry — re-read before the next range edit to the same file."
            "CRITICAL RULES:"
            "1. If start_line and end_line are omitted, the entire file is replaced with new_content (full replacement, creates file if it doesn't exist, no prior read_file required for this mode)."
            "2. If start_line and/or end_line are provided, lines from start_line to end_line (INCLUSIVE, 1-indexed) are replaced with new_content."
            "   - new_content is a single string (can contain newlines)."
            "   - end_line=-1 means end of the file (inclusive of last line)"
            "   - start_line defaults to 1 if omitted"
            "   - end_line defaults to -1 (end of file) if omitted"
            "3. Line numbers are 1-indexed (first line is 1)"
            "4. Multiple write_file calls in one response are allowed and will be merged if they target the same file"
            "5. write_file does not automatically create parent directories; ensure the target file's directory exists before calling this tool, otherwise the operation will fail. Run `mkdir -p <directory>` via the shell tool first to create missing parent directories."
            "6. For range modification operations, the target file MUST exist, and the specified line range must be within the existing line count of the file. It is strongly recommended to first call read_file on the target file to confirm actual line numbers to avoid range errors."
            "7. If end_line is not -1, it must be >= start_line AND <= total lines of target file."
            "8. Example usages: Full file write: {\"file_path\": \"test.txt\", \"new_content\": \"line 1 content\\nline 2 content\", \"workdir\": \"/home/user/project\"} | Range replacement (replace lines 2-3): {\"file_path\": \"test.txt\", \"start_line\": 2, \"end_line\": 3, \"new_content\": \"new line 2\\nnew line 3\", \"workdir\": \"/home/user/project\"} | Single line replace (replace line 5): {\"file_path\": \"test.txt\", \"start_line\": 5, \"end_line\": 5, \"new_content\": \"new line 5 content\", \"workdir\": \"/home/user/project\"} | Delete lines 4-6: {\"file_path\": \"test.txt\", \"start_line\":4, \"end_line\":6, \"new_content\": \"\", \"workdir\": \"/home/user/project\"}"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "file_path": {
                    "description": "Path to file, can be relative to workdir or absolute. Absolute paths are validated to be within allowed access directories. Relative paths are resolved relative to the provided workdir parameter, not the current process working directory.",
                    "type": "string",
                },
                "start_line": {
                    "type": "integer",
                    "description": "Start line number (1-indexed, INCLUSIVE). For full file write, use 1.",
                },
                "end_line": {
                    "type": "integer",
                    "description": "End line number (1-indexed, INCLUSIVE). Use -1 to indicate end of file (inclusive of last line). For full file write, use -1."

                },
                "new_content": {
                    "type": "string",
                    "description": "New content as a single string. Can contain newline characters (\\n). The string replaces lines from start_line to end_line. An empty string will delete the specified line range."
                },
                "workdir": {
                    "type": "string",
                    "description": "Absolute path of the working directory. File paths are resolved relative to this directory. Must be a valid absolute path within allowed access directories."
                }
            },
            "required": ["file_path", "new_content", "workdir"]
        }
    }
}

def execute(args: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    """Execute file write operation (full or range replacement).
    
    Args:
        args: dict with file_path, new_content, workdir, optional start_line, end_line
        context: dict containing logger, state_manager, workdir, tool_executor
    
    Returns:
        dict with status, message, lines_written
    """
    logger = context.get('logger')
    workdir = args.get('workdir', '.')
    file_path = args['file_path']
    new_content = args['new_content']
    start_line = args.get('start_line')
    end_line = args.get('end_line')
    
    # Validate new_content is a string
    if not isinstance(new_content, str):
        return {'status': 'error', 'message': f'new_content must be a string, got {type(new_content).__name__}'}
    
    # Determine action based on start_line/end_line presence
    if start_line is None and end_line is None:
        action = 'full'
        start_line = 1
        end_line = -1
    else:
        action = 'range'
        if start_line is None:
            start_line = 1
        if end_line is None:
            end_line = -1
    
    # Validate file path
    try:
        if not validate_file_path(file_path, workdir):
            return {'status': 'error', 'message': f'Invalid path: {file_path}'}
    except Exception as e:
        return {'status': 'error', 'message': f'Invalid path: {file_path}: {str(e)}'}
    
    if not file_path.startswith('/'):
        full_path = os.path.join(workdir, file_path)
    else:
        full_path = file_path
    
    # Validate range existence
    if action == 'range' and not os.path.exists(full_path):
        return {'status': 'error', 'message': f'File does not exist for range modification: {full_path}'}
    if action == 'range' and start_line < 1:
        return {'status': 'error', 'message': f'start_line must be >= 1 (1-indexed), got {start_line}'}
    if action == 'range' and end_line != -1 and start_line > end_line:
        return {'status': 'error', 'message': f'Invalid range: start_line ({start_line}) > end_line ({end_line})'}

    # Read-before-write gate. Only range edits to existing files require a prior
    # read_file — full replacements and new-file creation are exempt because they
    # don't depend on stale line numbers. The `_merged_from_range` marker on a
    # synthesized merged call (set by ToolExecutor._merge_write_file_calls) routes
    # multi-range turns through the gate even though the merged call now looks
    # like a full write. Tools invoked outside a real ToolExecutor (e.g. direct
    # unit tests of write_file) skip the gate.
    te = context.get('tool_executor')
    needs_gate = (action == 'range') or bool(args.get('_merged_from_range'))
    if te is not None and hasattr(te, 'read_files') and needs_gate and os.path.exists(full_path):
        if os.path.realpath(full_path) not in te.read_files:
            return {
                'status': 'error',
                'message': (
                    f'read_before_write violation: call read_file on {file_path} before '
                    f'a range edit. Existing files must be read first so range edits use '
                    f'current line numbers. A previous successful write_file on this path '
                    f'invalidates the read — re-read before the next range edit.'
                )
            }

    try:
        if not os.access(os.path.dirname(full_path) if os.path.dirname(full_path) else '.', os.W_OK):
            return {'status': 'error', 'message': f'No write permission for directory of {full_path}'}
        
        lines_written = 0
        
        if action == 'full':
            # Read original lines if file exists
            original_lines = []
            if os.path.exists(full_path):
                with open(full_path, 'r', encoding='utf-8') as f:
                    original_lines = f.read().splitlines()
            # Full overwrite (create if doesn't exist)
            with open(full_path, 'w', encoding='utf-8') as f:
                f.write(new_content)
            lines_written = len(new_content.splitlines()) if new_content else 0
            if logger:
                logger.info(f"Full write to {full_path}: {lines_written} lines")
            final_lines = new_content.splitlines()
            _log_diff(original_lines, final_lines, full_path, logger)
        
        elif action == 'range':
            # Range replacement
            with open(full_path, 'r', encoding='utf-8') as f:
                lines = f.read().splitlines()

            start_idx = start_line - 1
            if end_line == -1:
                end_idx = len(lines)
            else:
                end_idx = end_line  # 0-indexed end (exclusive)

            if start_idx > len(lines) or end_idx > len(lines):
                return {'status': 'error', 'message': f'Range out of bounds: lines={len(lines)}, range={start_line}-{end_line}'}

            new_lines_list = new_content.splitlines() if new_content else []
            updated_lines = lines[:start_idx] + new_lines_list + lines[end_idx:]
            updated_content = '\n'.join(updated_lines)

            with open(full_path, 'w', encoding='utf-8') as f:
                f.write(updated_content)
            new_lines_count = len(new_lines_list)
            total_lines = len(updated_lines)
            lines_written = new_lines_count
            if logger:
                logger.info(f'Range write to {full_path} (lines {start_line}-{end_line}): wrote {new_lines_count} new lines, total lines after write: {total_lines}')
            _log_diff(lines, updated_lines, full_path, logger)

        # Invalidate the read entry: file changed, so the model must re-read
        # before the next write to get fresh line numbers.
        if te is not None and hasattr(te, 'read_files'):
            te.read_files.discard(os.path.realpath(full_path))

        return {
            'status': 'success',
            'message': f'Wrote {lines_written} lines to {file_path}',
            'lines_written': lines_written
        }
    except Exception as e:
        if logger:
            logger.error(f'Write failed for {full_path}: {str(e)}')
        return {'status': 'error', 'message': str(e)}

def _log_diff(original_lines, final_lines, file_path, logger):
    if logger is None:
        return
    diff_iter = difflib.unified_diff(original_lines, final_lines,
                                     fromfile=os.path.basename(file_path),
                                     tofile=os.path.basename(file_path) + ' (modified)',
                                     lineterm='')
    diff_str = '\n'.join(diff_iter)
    if len(diff_str) > 12000:
        diff_str = diff_str[:6000] + '\n---\n[diff truncated]\n---\n' + diff_str[-6000:]
    logger.info(f'\n\nOne-shot unified diff (before -> after):\n{diff_str}')