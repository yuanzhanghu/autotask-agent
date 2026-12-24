import subprocess
import os
import signal
import tempfile
import uuid
import re
from typing import Dict, Any

# Per-command wall-clock limit. Kept generous because a single tool call often
# runs a full test suite (e.g. the bracket e2e Playwright run is ~340s); a tighter
# limit forced agents into a background-`&`-then-poll workaround that left orphaned
# pytest processes running and corrupted shared state.
COMMAND_TIMEOUT = 900

# Longer stdout/stderr keeps its start and end; the full text goes to a file.
MAX_OUTPUT_CHARS = 10000

# Commands that can destroy the filesystem or the whole user session/machine.
# Blocked before execution. Regexes (not substrings) so e.g. `kill -9 -1` is
# blocked while a normal `kill <pid>` is allowed.
BLACKLIST_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r'\brm\s+-[a-z]*r[a-z]*f[a-z]*\s+/(\s|$)',     # rm -rf /
        r'\bmkfs',                                       # format a filesystem
        r'>\s*/dev/(?!null(?![\w./-]))',                 # clobber a device node (/dev/null is fine)
        r'\bkill\s+(-[\w]+\s+)*-1\b',                    # kill -1 / kill -9 -1 (every signalable proc)
        r'\bpkill\b[^\n]*\s-u\b',                        # pkill -u <user>
        r'\bkillall\b',                                  # killall <name>
        r'\b(reboot|poweroff|halt)\b',                   # power state
        r'\bshutdown\b',
        r'\bloginctl\s+terminate-(user|session)\b',      # nuke a login session
        r'\bsystemctl(\s+--user)?\s+(exit|stop|kill)\b',  # stop/kill the user manager
    )
]

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "shell",
        "description": "Start a new shell and execute a command, please do not use heredoc or multiline commands or interactive commands; Note: stdout and stderr over 10000 characters each are shortened to their first and last 5000, and the full text is saved to a file named in the output; runs the command in its own process group with a 900s timeout, on timeout the whole group is killed (no orphaned children);",
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "The command to execute"},
                "workdir": {"type": "string", "description": "Working directory"}
            },
            "required": ["command", "workdir"]
        }
    }
}

# Custom exception for sudo rejection to trigger interactive mode
class SudoRejectedError(Exception):
    pass

def execute(args: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    """Execute shell command with safety checks.
    
    Args:
        args: dict with 'command' and 'workdir'
        context: dict containing:
            - logger: logging interface
            - workdir: current working directory
            - tool_executor: reference for advanced operations
            - sudo_enabled: bool if sudo support is enabled
            - sudo_password: str of sudo password if enabled
    
    Returns:
        dict with status, output, error, returncode
    """
    logger = context.get('logger')
    sudo_enabled = context.get('sudo_enabled', False)
    sudo_password = context.get('sudo_password', None)
    # Safety blacklist. The agent runs autonomously, so a single bad command can
    # take down the whole user session: e.g. `kill -9 -1` / `pkill -u <user>`
    # SIGKILL the systemd --user manager and tear down the entire uid slice
    # (gnome-shell, tmux, the agent itself), which presents as a "reboot".
    # Regex-based so we catch the session/machine-wide forms without blocking a
    # normal `kill <pid>`.
    cmd_str = args["command"]
    for pattern in BLACKLIST_PATTERNS:
        if pattern.search(cmd_str):
            return {"status": "error", "message": f"Blocked unsafe command (matched {pattern.pattern})"}
    
    workdir = args.get("workdir", ".")
    if not os.path.isdir(workdir):
        return {"status": "error", "message": f"Workdir '{workdir}' does not exist; command was not run"}

    askpass_path = None
    env = os.environ.copy()
    try:
        # Handle sudo command if enabled
        sudo_regex = re.compile(r'\bsudo\b(\s+-[A-Za-z]*S[A-Za-z]*)*', re.IGNORECASE)
        sudo_matches = list(sudo_regex.finditer(cmd_str))
        if sudo_enabled and len(sudo_matches) > 0:
            if not sudo_password:
                return {"status": "error", "message": "sudo_enabled but no sudo password provided"}
            # Confirm with user
            confirm = input(f"\nAllow executing sudo command: {cmd_str}? (y/n): ").strip().lower()
            if confirm != 'y':
                logger.info("Sudo command rejected by user")
                raise SudoRejectedError("Sudo command rejected by user")
            # Generate temporary askpass script
            script_id = str(uuid.uuid4())
            askpass_path = f"/tmp/askpass_{script_id}.sh"
            # Escape single quotes in password for shell
            escaped_pw = sudo_password.replace("'", "'\\''")
            with open(askpass_path, 'w') as f:
                f.write(f"#!/bin/sh\nprintf '%s\n' '{escaped_pw}'\n")
            os.chmod(askpass_path, 0o700)
            # Modify all sudo invocations to use -A flag, remove existing -S flags
            cmd_str = sudo_regex.sub('sudo -A', cmd_str)
            # Set environment variables for sudo
            env["SUDO_ASKPASS"] = askpass_path
            if logger:
                logger.info(f"Executing confirmed sudo command with askpass: {cmd_str}")
        # start_new_session=True puts the child (the `sh -c` wrapper) in its own
        # process group so that, on timeout, we can SIGKILL the ENTIRE group.
        # subprocess.run/Popen on timeout only kills the direct child, leaking
        # long-running grandchildren (e.g. `python3 -m pytest`) that keep running
        # and corrupt shared state (the e2e loop's shared Postgres DB).
        proc = subprocess.Popen(
            cmd_str, shell=True, cwd=workdir,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env=env, start_new_session=True,
        )
        try:
            stdout, stderr = proc.communicate(timeout=COMMAND_TIMEOUT)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as e:
            try:
                pgid = os.getpgid(proc.pid)
                # Guard: os.killpg(pgid) == kill(-pgid); pgid<=1 would become
                # kill(-1)/kill(0), SIGKILLing every process of this user
                # (incl. systemd --user) and tearing down the whole login
                # session. A real child from start_new_session is its own
                # group leader, so pgid == proc.pid and is always > 1.
                if pgid > 1:
                    os.killpg(pgid, signal.SIGKILL)
                else:
                    proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=10)
            except Exception:
                pass
            if isinstance(e, KeyboardInterrupt):
                raise
            return {"status": "error", "message": f"Command timed out ({COMMAND_TIMEOUT}); process group killed"}

        def truncate_output(text: str) -> str:
            if not text or len(text) <= MAX_OUTPUT_CHARS:
                return text or ""
            half = MAX_OUTPUT_CHARS // 2
            try:
                with tempfile.NamedTemporaryFile('w', prefix='autotask_shell_', suffix='.log', delete=False) as f:
                    f.write(text)
                where = f'full output in {f.name}'
            except OSError as e:
                where = f'full output not saved: {e}'
            return (f'{text[:half]}\n...... {len(text) - 2 * half} characters omitted, '
                    f'{where} ......\n{text[-half:]}')
        output = truncate_output(stdout)
        error = truncate_output(stderr)
        return {
            "status": "success",
            "output": output,
            "error": error,
            "returncode": proc.returncode
        }
    except SudoRejectedError:
        # Re-raise to be handled by orchestrator
        raise
    except Exception as e:
        return {"status": "error", "message": f"Execution failed: {str(e)}"}
    finally:
        # Cleanup resources
        if askpass_path is not None and os.path.exists(askpass_path):
            try:
                os.unlink(askpass_path)
            except OSError:
                pass