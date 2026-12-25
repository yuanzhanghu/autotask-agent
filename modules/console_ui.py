"""Compact terminal output for interactive mode. Full detail goes to the log file."""
import difflib
import os
import shutil
import sys

# The argument that best identifies each call, in order of preference.
KEY_ARGS = ('command', 'file_path', 'query', 'url', 'task', 'plan')
THINKING = 'Thinking...'


def _one_line(text, width):
    text = ' '.join(str(text).split())
    return text if len(text) <= width else text[:max(width - 3, 0)] + '...'


def _read_lines(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return []


class ConsoleUI:
    def __init__(self, workdir):
        self.workdir = workdir
        self._thinking = False
        self._line_open = False
        self._in_text = False
        self._before = []

    def _write(self, text):
        sys.stdout.write(text)
        sys.stdout.flush()
        self._line_open = not text.endswith('\n')

    def _start_line(self):
        """Erase the waiting indicator, or end a partly written line."""
        if self._thinking:
            self._thinking = False
            self._write('\r' + ' ' * len(THINKING) + '\r')
            self._line_open = False
        elif self._line_open:
            self._write('\n')

    def thinking(self):
        self._start_line()
        self._in_text = False
        if sys.stdout.isatty():
            self._write(THINKING)
            self._thinking = True

    def text(self, delta):
        """Show a piece of the model's answer as it arrives."""
        if not self._in_text:
            delta = delta.lstrip()
            if not delta:
                return
            self._start_line()
            self._in_text = True
        self._write(delta)

    def tool_start(self, call):
        self._start_line()
        args = call.args if isinstance(call.args, dict) else {}
        detail = next((args[k] for k in KEY_ARGS if args.get(k)), '')
        if args.get('file_path'):
            path = self._path(args)
            detail = os.path.relpath(path, self.workdir)
            if detail.startswith('..'):
                detail = path
            if call.type == 'write_file':
                self._before = _read_lines(path)
        width = shutil.get_terminal_size().columns
        self._write('  ' + _one_line(f'{call.type} {detail}', width * 3 // 5))

    def tool_end(self, call, output):
        output = output if isinstance(output, dict) else {}
        last_line = ((output.get('output') or '').strip().splitlines() or [''])[-1]
        if output.get('status') == 'error':
            result = f"error: {output.get('message', '')}"
        elif output.get('returncode'):
            error = ((output.get('error') or '').strip().splitlines() or [last_line])[-1]
            result = f"exit {output['returncode']}: {error}"
        elif call.type == 'write_file':
            # [2:] skips the '---' and '+++' header lines
            diff = list(difflib.unified_diff(self._before, _read_lines(self._path(call.args)), n=0, lineterm=''))[2:]
            result = f"+{sum(d[0] == '+' for d in diff)} -{sum(d[0] == '-' for d in diff)}"
        elif output.get('lines_read') is not None:
            result = f"{output['lines_read']} lines"
        elif call.type == 'shell':
            result = last_line or 'ok'
        else:
            result = 'ok'
        self._write(f"  -> {_one_line(result, shutil.get_terminal_size().columns // 3)}\n")

    def turn_end(self, seconds, tokens):
        self._start_line()
        self._write(f'[{seconds:.0f}s, {tokens / 1000:.1f}k tokens]\n\n')

    def notice(self, text):
        self._start_line()
        self._write(text + '\n')

    def interrupted(self):
        self._start_line()
        self._write('Interrupted.\n\n')

    @staticmethod
    def _path(args):
        return os.path.join(args.get('workdir') or '.', args['file_path'])
