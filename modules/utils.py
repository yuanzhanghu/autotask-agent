import shlex
import os
from typing import List

def safe_quote_shell(args: List[str]) -> str:
    return ' '.join(shlex.quote(arg) for arg in args)

def summarize_tool_call(tool_type: str, args, max_value_len: int = 200) -> str:
    """Render a compact one-line summary of a tool call for logging.

    write_file is special-cased to drop the bulky `new_content` body and keep
    only the identifying fields (file_path, line range or "full", content size).
    For every other tool, long string argument values are truncated so a single
    log line stays readable.
    """
    if not isinstance(args, dict):
        s = str(args)
        return f"{tool_type}({s if len(s) <= max_value_len else s[:max_value_len] + f'...(+{len(s) - max_value_len} chars)'})"

    if tool_type == 'write_file' and '__error' not in args:
        parts = []
        if 'file_path' in args:
            parts.append(repr(args['file_path']))
        start, end = args.get('start_line'), args.get('end_line')
        if start is not None or end is not None:
            parts.append(f"lines {start if start is not None else 1}-{end if end is not None else -1}")
        else:
            parts.append("full")
        content = args.get('new_content')
        if content is not None:
            parts.append(f"{len(content)} chars")
        if 'workdir' in args:
            parts.append(f"workdir={args['workdir']!r}")
        return "write_file(" + ", ".join(parts) + ")"

    rendered = {}
    for k, v in args.items():
        if isinstance(v, str) and len(v) > max_value_len:
            rendered[k] = v[:max_value_len] + f"...(+{len(v) - max_value_len} chars)"
        else:
            rendered[k] = v
    return f"{tool_type}({rendered})"

def validate_file_path(file_path: str, workdir: str) -> bool:
    # realpath resolves symlinks so a workdir-internal symlink can't escape into a blacklisted dir.
    full_path = os.path.realpath(os.path.join(workdir, file_path))
    blacklisted = ['/etc', '/usr', '/bin', '/sbin', '/dev', '/proc', '/sys', '/root']
    for bl in blacklisted:
        bl_real = os.path.realpath(bl)
        if full_path == bl_real or full_path.startswith(bl_real + os.sep):
            return False
    return True

if __name__ == '__main__':
    pass
