import os
from typing import Dict, Any
from modules.utils import validate_file_path

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read file with line numbers. Returns content with line numbers prefixed. each line format is:<line-number> <line-content>, there is one space between line-number-prefix and content. Optional start_line/end_line parameters can be used to read a range of lines (1-indexed inclusive). end_line=-1 means end of file. Files larger than 100KB must be read with a range; the returned slice itself is also capped at 100KB.",
        "parameters": {
            "type": "object",
            "properties": {
                "file_path": {"type": "string"},
                "workdir": {"type": "string"},
                "start_line": {
                    "type": "integer",
                    "description": "Optional start line number (1-indexed inclusive). If omitted, start from line 1."
                },
                "end_line": {
                    "type": "integer",
                    "description": "Optional end line number (1-indexed inclusive). Use -1 to indicate end of file. If omitted, read until end of file."
                }
            },
            "required": ["file_path", "workdir"]
        }
    }
}

_CAP_BYTES = 100 * 1024


def execute(args: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    """Execute file read with line numbers prefixed."""
    logger = context.get('logger')
    workdir = args.get('workdir', '.')
    file_path = args['file_path']
    start_line = args.get('start_line')
    end_line = args.get('end_line')

    try:
        if not validate_file_path(file_path, workdir):
            return {'status': 'error', 'message': f'Invalid path: {file_path}'}
    except Exception as e:
        return {'status': 'error', 'message': f'Invalid path: {file_path}: {str(e)}'}

    full_path = os.path.join(workdir, file_path)
    if not os.path.exists(full_path):
        return {'status': 'error', 'message': f'File does not exist: {full_path}'}

    ranged = (start_line is not None) or (end_line is not None)
    if start_line is None or start_line < 1:
        start_line = 1
    # None or -1 both mean "to EOF".
    end_at_eof = end_line is None or end_line == -1

    try:
        file_size = os.path.getsize(full_path)
        # Whole-file reads stay capped — they pull every line into context.
        # Range reads bypass the whole-file cap and stream to a slice-level cap below.
        if not ranged and file_size > _CAP_BYTES:
            return {
                'status': 'error',
                'message': (
                    f'File size exceeds 100KB limit (file is {file_size} bytes). '
                    'Pass start_line/end_line to read a slice.'
                )
            }

        selected_lines = []
        slice_bytes = 0
        with open(full_path, 'r', encoding='utf-8') as f:
            for lineno, raw in enumerate(f, start=1):
                if lineno < start_line:
                    continue
                if not end_at_eof and lineno > end_line:
                    break
                line = raw.rstrip('\n')
                # Account for the 6-char line-number prefix + space + newline (~8 bytes overhead).
                approx_cost = len(line) + 8
                if slice_bytes + approx_cost > _CAP_BYTES:
                    last_ok = start_line + len(selected_lines) - 1
                    return {
                        'status': 'error',
                        'message': (
                            f'Slice exceeds 100KB cap at line {lineno}; '
                            f'narrow the range (start_line={start_line}, end_line={last_ok} fits).'
                        )
                    }
                selected_lines.append(line)
                slice_bytes += approx_cost

        newlines = [
            f"{i+1:>6d} {line}"
            for i, line in enumerate(selected_lines, start=start_line - 1)
        ]
        formatted_content = '\n'.join(newlines)

        # Mark this path as "read" so the executor's write_file gate will allow
        # subsequent edits. Any range covers it — the model accepts responsibility
        # for knowing the file's state.
        te = context.get('tool_executor')
        if te is not None and hasattr(te, 'read_files'):
            te.read_files.add(os.path.realpath(full_path))

        return {
            'status': 'success',
            'content': formatted_content,
            'lines_read': len(selected_lines),
            'file_size': file_size
        }
    except Exception as e:
        if logger:
            logger.error(f'Read failed for {full_path}: {str(e)}')
        return {'status': 'error', 'message': str(e)}
