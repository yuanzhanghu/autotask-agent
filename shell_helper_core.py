"""Core shell helper functionality."""

import pexpect
import select
import sys
import os
import time
import re
from typing import List, Dict, Any, Optional
from dataclasses import dataclass
import json

from modules.ai_handler import AIHandler, CONTEXT_BUDGET_TOKENS
from modules.state_manager import StateManager
from modules.logger import OrchestratorLogger
from modules.tool_executor import ToolExecutor
from modules.tool_loader import ToolLoader


@dataclass
class ShellState:
    """Captured state of the interactive shell."""
    cwd: str
    env_vars: Dict[str, str]
    command_history: List[str]          # Last N commands
    output_buffer: List[str]            # Last N lines of output
    pid: int


class PexpectSessionManager:
    """Manages pexpect interactive shell session with output capture."""
    
    MODE_INTERACTIVE = 'interactive'
    MODE_HELPER = 'helper'
    
    def __init__(self, shell_path: str = '/bin/bash', workdir: str = '.'):
        self.shell_path = shell_path
        self.workdir = workdir
        self.process = None
        self.current_mode = self.MODE_INTERACTIVE
        self.shell_state: Optional[ShellState] = None
        self.output_capture: List[str] = []
        self.max_output_lines = 1000  # Keep last N lines for context
        self._current_input = b''  # accumulate bytes for command capture
    def start(self):
        """Start the pexpect shell session."""
        print(f"Starting {self.shell_path} in {self.workdir}...")
        # Set simple prompt and disable rc files
        env = dict(os.environ, PS1="$ ", TERM="dumb")
        args = []
        if self.shell_path.endswith("bash"):
            args = ["--norc", "--noprofile"]
        self.process = pexpect.spawn(
            self.shell_path,
            args,
            cwd=self.workdir,
            encoding="utf-8",
            timeout=None,  # No timeout for interactive use
            env=env
        )
        sys.stderr.write(f'[DEBUG start] spawned shell pid={self.process.pid}\\n')
        sys.stderr.flush()
        self.process.setecho(True)  # enable echo of typed commands
        self.process.setwinsize(24, 80)
        time.sleep(0.1)
        self._capture_shell_state()

    def _drain_output(self):
        """Drain any pending output from shell."""
        if not self.process:
            return
        try:
            while True:
                out = self.process.read_nonblocking(size=4096, timeout=0)
                if not out:
                    break
        except:
            pass

    def _capture_shell_state(self):
        """Capture current shell state (cwd, env, etc.)."""
        if not self.process:
            return
        self._drain_output()
            
        # Get current directory
        self.process.sendline("pwd")
        # Wait for command output and prompt
        # Expect pattern: newline, any characters (greedy), then prompt "$ " or "# " (last occurrence)
        self.process.expect([r'\r?\n.*[\\$#] $', pexpect.TIMEOUT], timeout=2)
        if self.process.before:
            # Extract cwd from before (the line before prompt)
            lines = self.process.before.strip().splitlines()
            # Find last non-empty line that is not the command "pwd"
            cwd = self.workdir
            for line in reversed(lines):
                line = line.strip()
                if line and line != 'pwd':
                    cwd = line
                    break
        else:
            cwd = self.workdir
        self._drain_output()  # drain any leftover
        
        # Get key environment variables
        self.process.sendline('echo "HOME=$HOME;USER=$USER;PWD=$PWD"')
        self.process.expect([r'\r?\n.*[\\$#] $', pexpect.TIMEOUT], timeout=2)
        env_output = self.process.before.strip() if self.process.before else ""
        self._drain_output()
        
        env_vars = {}
        for line in env_output.split(";"):
            if "=" in line:
                key, value = line.split("=", 1)
                env_vars[key.strip()] = value.strip()
                
        self.shell_state = ShellState(
            cwd=cwd or self.workdir,
            env_vars=env_vars,
            command_history=[],
            output_buffer=[],
            pid=self.process.pid
        )
    def capture_output(self, output: str):
        """Capture shell output for AI context."""
        if not output:
            return
        lines = output.splitlines()
        self.output_capture.extend(lines)
        # Keep only last max_output_lines
        if len(self.output_capture) > self.max_output_lines:
            self.output_capture = self.output_capture[-self.max_output_lines:]
        # Update shell_state's output_buffer (last 50 lines for AI context)
        if self.shell_state:
            self.shell_state.output_buffer = self.output_capture[-50:]
            
    def record_command(self, command: str):
        """Record a command to history."""
        if self.shell_state:
            self.shell_state.command_history.append(command)
            # Keep last 100 commands
            if len(self.shell_state.command_history) > 100:
                self.shell_state.command_history = self.shell_state.command_history[-100:]
        
    def _update_cwd(self):
        """Update shell_state.cwd by sending pwd command."""
        if not self.process or not self.shell_state:
            return
        self._drain_output()
        self.process.sendline("pwd")
        try:
            self.process.expect([r'\r?\n.*[\\$#] $', pexpect.TIMEOUT], timeout=2)
            if self.process.before:
                lines = self.process.before.strip().splitlines()
                for line in reversed(lines):
                    line = line.strip()
                    if line and line != 'pwd':
                        self.shell_state.cwd = line
                        break
        except:
            pass
        self._drain_output()

    def switch_to_helper_mode(self):
        """Switch from interactive to helper mode."""
        if self.current_mode == self.MODE_HELPER:
            return
            
        print("\n" + "="*60)
        print("Switching to HELPER MODE (AI command assistance)")
        print("Type ':interactive' to return to shell, ':quit' to exit, ':reset' to reset AI context")
        print("="*60 + "\n")
        
        # Note: We don't suspend the shell process to avoid job control issues
        # Instead we simply stop sending user input to it temporarily
        self.current_mode = self.MODE_HELPER
        self._capture_shell_state()
        
    def switch_to_interactive_mode(self):
        """Switch from helper to interactive mode."""
        if self.current_mode == self.MODE_INTERACTIVE:
            return
            
        # Resume shell (if it was suspended, we would send SIGCONT)
        if self.process and not self.process.isalive():
            self.start()  # Restart if died
            
        print("\n" + "="*60)
        print("Switching to INTERACTIVE SHELL MODE")
        print("Press CTRL+] to return to helper mode")
        print("="*60 + "\n")
        
        self.current_mode = self.MODE_INTERACTIVE
    def enter_interactive(self):
        """Enter pexpect's interactive mode with escape character Ctrl+] to exit."""
        if not self.process or not self.process.isalive():
            self.start()
        
        # Capture output filter
        def output_filter(data):
            # data is bytes from child output
            if data:
                # decode to string (since capture_output expects string)
                try:
                    text = data.decode('utf-8', errors='ignore')
                except (UnicodeDecodeError, AttributeError):
                    # already string? (if encoding='utf-8' maybe data is str)
                    text = str(data)
                self.capture_output(text)
            return data
        
        # Capture input filter to record commands
        def input_filter(data):
            # data is bytes from stdin
            if data:
                # accumulate characters
                self._current_input += data
                # If newline detected, record command
                if b'\n' in data or b'\r' in data:
                    # extract line(s)
                    lines = self._current_input.splitlines()
                    # keep remaining incomplete line
                    self._current_input = lines[-1] if lines else b''
                    # record each complete line (excluding empty)
                    for line in lines[:-1]:
                        line = line.strip()
                        if line:
                            try:
                                cmd = line.decode('utf-8', errors='ignore')
                            except (UnicodeDecodeError, AttributeError):
                                cmd = str(line)
                            self.record_command(cmd)
            return data
        
        try:
            # Switch mode flag
            self.current_mode = self.MODE_INTERACTIVE
            # Call pexpect's interact with escape character Ctrl+] (ASCII 29)
            self.process.interact(input_filter=input_filter, output_filter=output_filter, escape_character='\x1d')
            # When interact returns, escape character was pressed
            # Switch to helper mode (caller will handle)
        except pexpect.EOF:
            # Shell died
            print("\nShell terminated. Restarting...")
            self.start()
        except Exception as e:
            print(f"Unexpected error in interactive mode: {e}")
            import traceback
            traceback.print_exc()
    def monitor_interactive(self, timeout: float = 0.1) -> str:
        """
        Monitor interactive shell for events.
        Returns: 'switch' if CTRL+] detected, 'input' if user input available
        """
        if not self.process:
            return 'exit'
            
        # Check for CTRL+] (ASCII 29)
        try:
            index = self.process.expect(['\x1d', pexpect.TIMEOUT, pexpect.EOF], timeout=timeout)
            if index == 0:  # CTRL+] detected
                return 'switch'
            elif index == 2:  # EOF - shell died
                return 'exit'
        except:
            pass
            
        # Check for user input
        if sys.stdin in select.select([sys.stdin], [], [], 0)[0]:
            return 'input'
            
        return 'none'
        
    def send_to_shell(self, data: str):
        """Send data to the shell process."""
        if self.process and self.process.isalive():
            sys.stderr.write(f'[DEBUG send_to_shell sending {repr(data)}]\\n')
            sys.stderr.flush()
            self.process.send(data)
    def read_from_shell(self) -> str:
        """Read available output from shell and capture it."""
        if not self.process:
            return ''
        
        try:
            output = self.process.read_nonblocking(size=4096, timeout=0)
            if output:
                self.capture_output(output)
                # Debug
                sys.stderr.write(f'[DEBUG read_from_shell captured {len(output)} chars]\\n')
                sys.stderr.flush()
            return output
        except:
            return ''
    def execute_command(self, command: str, timeout: int = 300) -> Dict[str, Any]:
        """Execute a command using existing pexpect shell session (same as autotask shell tool) and keep shell state in sync."""
        # Blacklist dangerous commands (same as autotask shell tool)
        blacklist = ['rm -rf /', 'mkfs', '> /dev']
        for bad in blacklist:
            if bad in command:
                return {'status': 'error', 'message': f'Blocked unsafe command: {bad}'}
        
        # Handle cd command: update shell state after successful cd
        if command.strip().startswith('cd '):
            # Execute cd command via pexpect (same as any other command)
            result = self._execute_via_pexpect(command, timeout)
            # If cd succeeded, update our tracked cwd
            if result.get('status') == 'success' and result.get('returncode') == 0:
                self._update_cwd()
            return result
        
        # Handle export commands: update shell state env (optional)
        # For now, ignore; just execute via pexpect
        
        # Execute command using existing pexpect shell session
        try:
            return self._execute_via_pexpect(command, timeout)
        except Exception as e:
            return {'status': 'error', 'message': f'Execution failed: {str(e)}'}
    def _send_command(self, command: str):
        """Send command to the shell process, handling multi-line commands and heredoc.
        Ensures exactly one newline at the end of command.
        """
        if not self.process or not self.process.isalive():
            self.start()
        # Remove trailing newlines
        while command.endswith('\n') or command.endswith('\r'):
            command = command.rstrip('\n\r')
        # Send command plus newline
        self.process.send(command + '\n')

    def _execute_via_pexpect(self, command: str, timeout: int) -> Dict[str, Any]:
        """Execute command via the existing pexpect shell session, capture output, and return result."""
        if not self.process or not self.process.isalive():
            # Restart shell if dead
            self.start()
        
        # Drain any pending output
        self._drain_output()
        
        # Send command
        self._send_command(command)
        
        # Wait for prompt with timeout
        try:
            self.process.expect([r'\r?\n.*[$#] $', pexpect.TIMEOUT], timeout=timeout)
        except pexpect.TIMEOUT:
            # Command timed out, enter interactive mode so user can interact
            print(f"\nCommand timed out after {timeout}s. Entering interactive mode...")
            print("Press Ctrl+] to return to helper mode.")
            self.current_mode = self.MODE_INTERACTIVE
            self.enter_interactive()
            # After user exits interactive mode, return error
            return {'status': 'error', 'message': f'Command timed out ({timeout}s), entered interactive_mode'}
        except pexpect.EOF:
            # Shell died
            return {'status': 'error', 'message': 'Shell terminated unexpectedly'}
        
        # Capture echoed command line (before) and raw after (including newline, output, prompt)
        echoed = self.process.before.strip() if self.process.before else ''
        after_raw = self.process.after if self.process.after else ''
        # after_raw format: '\noutput$ ' or '\noutput# ' (maybe with extra spaces)
        # Remove leading newline if present
        if after_raw.startswith('\n'):
            after_raw = after_raw[1:]
        # Remove trailing prompt ($ or # followed by space)
        after = re.sub(r'[$#] $', '', after_raw)
        # Combine echoed line and output (if any)
        output_lines = []
        if echoed:
            output_lines.append(echoed)
        if after:
            output_lines.append(after)
        output = '\n'.join(output_lines)
        # Drain any leftover output (should be minimal)
        self._drain_output()
        
        # Get exit status
        retcode = 0
        # Send echo command to retrieve exit status
        self.process.sendline('echo "__AUTOTASK_RETCODE=$?"')
        try:
            self.process.expect([r'\r?\n.*[$#] $', pexpect.TIMEOUT], timeout=5)
            if self.process.before:
                lines = self.process.before.strip().splitlines()
                for line in lines:
                    if line.startswith('__AUTOTASK_RETCODE='):
                        try:
                            retcode = int(line.split('=',1)[1].strip())
                        except:
                            pass
        except:
            # ignore errors, keep default retcode
            pass
        # Drain leftover
        self._drain_output()
        
        # Remove the retcode line from output (if present)
        # It may have been captured in output variable (since before includes output before first prompt)
        # Actually the retcode line appears after the first prompt, so it's not in output.
        # But we need to clean up output lines that may contain the retcode line (if any)
        # We'll filter out lines that start with __AUTOTASK_RETCODE=
        filtered_lines = []
        for line in output.splitlines():
            if not line.startswith('__AUTOTASK_RETCODE='):
                filtered_lines.append(line)
        output = '\n'.join(filtered_lines).strip()
        
        # Truncate output to 4000 characters (matching autotask shell tool)
        def truncate(text: str) -> str:
            if len(text) > 4000:
                return '...... truncated, only last 4000 characters displayed ......\\n' + text[-4000:]
            return text
        output_trunc = truncate(output)
        
        # Capture output for AI context
        self.capture_output(output_trunc)
        
        # Return result
        return {
            'status': 'success',
            'output': output_trunc,
            'error': '',
            'returncode': retcode
        }


    def cleanup(self):
        """Clean up shell process."""
        if self.process:
            try:
                self.process.close(force=True)
            except:
                pass
class CommandClassifier:
    """Classify commands for confirmation requirements."""
    
    # Patterns for commands that modify files/install software
    MODIFY_PATTERNS = [
        r'^\s*(rm|remove|del|delete)\b',
        r'^\s*(mv|move|rename)\b',
        r'^\s*(cp|copy)\b',
        r'^\s*(>|>>)\s*\S+',
        r'^\s*(echo|printf|cat).*>\s*\S+',
        r'^\s*(chmod|chown|chgrp)\b',
        r'^\s*(mkdir|rmdir|touch)\b',
        r'^\s*(git\s+(push|commit|merge|rebase|reset|checkout))\b',
        r'^\s*(apt|apt-get|yum|dnf|pacman|brew)\s+(install|remove|purge|upgrade)',
        r'^\s*(pip|pip3|conda|npm|yarn)\s+(install|uninstall|remove)',
        r'^\s*(curl|wget)\s+.*\|\s*(sh|bash|zsh)',
        r'^\s*(sudo)\b',
        r'^\s*(dd|diskutil)\b',
        r'^\s*make(\s|$)',
        r'^\s*cmake(\s|$)',
    ]
    
    # Patterns for read-only commands (no confirmation needed)
    READONLY_PATTERNS = [
        r'^\s*(ls|dir)\b',
        r'^\s*(cat|less|more|head|tail)\b',
        r'^\s*(grep|find|locate)\b',
        r'^\s*(pwd|whoami|hostname)\b',
        r'^\s*(echo|printf)\s+(?!.*>)',
        r'^\s*(ps|top|htop)\b',
        r'^\s*(df|du)\b',
        r'^\s*(date|cal)\b',
        r'^\s*(git\s+(status|log|diff|show))\b',
        r'^\s*(wc|sort|uniq)\b',
    ]
    
    @classmethod
    def requires_confirmation(cls, command: str) -> bool:
        """Return True if command likely modifies system or files."""
        cmd_lower = command.lower().strip()
        
        # First check for autotask blacklist patterns (these always require confirmation)
        blacklist = ['rm -rf /', 'mkfs', '> /dev']
        for bad in blacklist:
            if bad in cmd_lower:
                return True
                
        # Check for modify patterns
        for pattern in cls.MODIFY_PATTERNS:
            if re.search(pattern, cmd_lower):
                return True

        # Check for read-only patterns first
        for pattern in cls.READONLY_PATTERNS:
            if re.search(pattern, cmd_lower):
                return False
                
        # Default to requiring confirmation for safety
        return True
class HelperModeController:
    """Controls AI-assisted helper command mode with confirmation flow."""
    
    def __init__(self, ai_handler: AIHandler, shell_manager: PexpectSessionManager, tool_loader: Optional[ToolLoader] = None):
        self.ai = ai_handler
        self.shell = shell_manager
        self.tool_loader = tool_loader
        self.last_user_feedback = ""
        
    def get_helper_prompt(self) -> str:
        """Generate context-aware helper prompt."""
        state = self.shell.shell_state
        cwd = state.cwd if state else self.shell.workdir
        return f"(helper) [cwd: {cwd}] > "
    def _reset_ai_context(self):
        """Reset AI conversation history and feedback."""
        self.ai.clear_history()
        self.ai.previous_response_id = None
        self.ai.last_response_id = None
        self.ai.response_ids = []
        self.last_user_feedback = ""
    
    def _build_ai_context(self) -> Dict[str, Any]:
        """Build AI context with current shell state."""
        state = self.shell.shell_state
        if not state:
            state = ShellState(cwd=self.shell.workdir, env_vars={}, 
                             command_history=[], output_buffer=[], pid=0)
        
        # Truncate to save tokens (aligned with design.md token optimization)
        recent_output = state.output_buffer[-20:] if state.output_buffer else []
        recent_history = state.command_history[-10:] if state.command_history else []
        
        return {
            'cwd': state.cwd,
            'env_vars': state.env_vars,
            'recent_commands': recent_history,
            'recent_output': recent_output,
            'pid': state.pid,
            'constraints': [
                'You can only use the shell tool (no read_file, write_file, or plan tools).',
                'For reading files, use commands like cat, head, tail, grep, etc.',
                'For writing files, use commands like echo, tee, sed, etc.',
                'You have to carefully design commands, since all shell command outputs are truncated to 4000 characters for AI context.',
                'Commands have a 5-minute timeout; timeout returns error.',
                'Potentially dangerous commands require user confirmation.',
                'If user rejects a command, no feedback is collected; the command is simply rejected.'
            ]
        }

    def _execute_tool(self, call):
        """Execute a tool call using tool_loader if available, otherwise fallback."""
        if self.tool_loader is None:
            # fallback to shell.execute_command for shell or shell_helper_cmd tool
            if call.type in ('shell', 'shell_helper_cmd', 'shell_helper_calls'):
                return self.shell.execute_command(call.args.get('command', ''))
            else:
                raise ValueError(f'Unsupported tool type: {call.type}')
        # Prepare context similar to ToolExecutor - use AIHandler's logger_instance
        context = {
            'logger': self.ai.logger_instance,
            'state_manager': None,
            'workdir': call.args.get('workdir', '.'),
            'tool_executor': None,
            'shell_manager': self.shell
        }
        # Alias shell_helper_calls to shell_helper_cmd for compatibility
        tool_type = call.type
        if tool_type == 'shell_helper_calls':
            tool_type = 'shell_helper_cmd'
        return self.tool_loader.execute_tool(tool_type, call.args, context)
    def process_user_request(self, request: str) -> List[Dict[str, Any]]:
        """Process user request and return tool executions."""
        request = request.strip()

        if request == ':interactive':
            return [{'type': 'mode_switch', 'target': 'interactive'}]

        if request == ':quit':
            return [{'type': 'quit'}]
            
        if request.startswith(':history'):
            return self._show_command_history(request)
            
        if request == ':reset':
            self._reset_ai_context()
            print("AI context reset.")
            return [{'type': 'reset', 'message': 'AI context reset'}]

        if request == ':context':
            context_tokens = self.ai.get_context_tokens()
            print(f'Current context tokens: {context_tokens}')
            return [{'type': 'context', 'tokens': context_tokens}]
        # Prepare AI context with shell state
        context = self._build_ai_context()
        self.ai.send_initial_context(json.dumps(context, indent=2))
        
        # Include pending feedback if exists
        if self.last_user_feedback:
            enhanced_request = f"{request}\n\nUser feedback on previous commands: {self.last_user_feedback}"
            self.last_user_feedback = ""
        else:
            enhanced_request = request
        
        # Main loop: continue until AI produces no more tool calls
        all_results = []
        while True:
            # Check context tokens before each iteration
            context_tokens = self.ai.get_context_tokens()
            if context_tokens > CONTEXT_BUDGET_TOKENS:
                print(f"Context length exceeded {CONTEXT_BUDGET_TOKENS:,} tokens. Exiting program.")
                sys.exit(1)
            # Get AI response (only shell tool available)
            tool_calls = self.ai.send_message_and_run(enhanced_request)
            enhanced_request = ''  # subsequent iterations use empty user message
            
            # Print assistant text if any
            assistant_text = self.ai.get_last_assistant_text()
            if assistant_text:
                print(f"AI: {assistant_text}")
            
            # If no tool calls, break loop
            if not tool_calls:
                break
                
            # Print tool calls
            print(f"AI proposes {len(tool_calls)} command(s):")
            for i, call in enumerate(tool_calls, 1):
                if call.type in ('shell', 'shell_helper_cmd', 'shell_helper_calls'):
                    cmd = call.args.get('command', '')
                    # Truncate long commands
                    if len(cmd) > 100:
                        cmd = cmd[:97] + "..."
                    print(f"  {i}. {cmd}")
                else:
                    print(f"  {i}. {call.type}({call.args})")
            
            # Execute tools with confirmation for modifying commands
            tool_outputs = []
            rejected_encountered = False
            for call in tool_calls:
                if call.type in ('shell', 'shell_helper_cmd', 'shell_helper_calls'):
                    # If a previous command was rejected, skip execution and mark as cancelled
                    if rejected_encountered:
                        # Produce cancelled output for this tool call
                        if hasattr(call, 'id') and call.id is not None:
                            tool_outputs.append({
                                'tool_call_id': call.id,
                                'output': json.dumps({'status': 'cancelled', 'message': 'Command cancelled due to prior rejection'})
                            })
                        continue
                    result = self._execute_with_confirmation(call)
                    all_results.append(result)
                    # Prepare tool output for submission (if call has id)
                    if hasattr(call, 'id') and call.id is not None:
                        if result.get('result') == 'rejected':
                            tool_outputs.append({
                                'tool_call_id': call.id,
                                'output': json.dumps({'status': 'rejected', 'message': 'Command rejected by user'})
                            })
                            rejected_encountered = True
                        elif isinstance(result.get('result'), dict):
                            tool_outputs.append({
                                'tool_call_id': call.id,
                                'output': json.dumps(result.get('result', {}))
                            })
                        else:
                            # unknown result type, still submit empty JSON
                            tool_outputs.append({
                                'tool_call_id': call.id,
                                'output': json.dumps({'status': 'unknown', 'message': 'Unexpected result type'})
                            })
                    # If command was rejected, mark that we encountered rejection
                    if result.get('result') == 'rejected':
                        rejected_encountered = True
                else:
                    print(f"Warning: Unexpected tool call type: {call.type}")
            
            # Submit tool outputs to AI
            if tool_outputs:
                self.ai.submit_tool_outputs(tool_outputs)
                # Log context bytes
                context_tokens = self.ai.get_context_tokens()
                if self.ai.logger_instance:
                    self.ai.logger_instance.logger.info(f'Current context tokens: {context_tokens}')
                if context_tokens > CONTEXT_BUDGET_TOKENS:
                    if self.ai.logger_instance:
                        self.ai.logger_instance.logger.error(f'Context length exceeded {CONTEXT_BUDGET_TOKENS:,} tokens. Exiting program.')
                    sys.exit(1)
            # If any command was rejected, break out of the AI loop and return to prompt
            if rejected_encountered:
                break
        return all_results
        
    def _execute_with_confirmation(self, call) -> Dict[str, Any]:
        """Execute shell command with user confirmation if needed."""
        command = call.args.get('command', '')
        workdir = call.args.get('workdir', self.shell.shell_state.cwd if self.shell.shell_state else '.')
        
        requires_confirm = CommandClassifier.requires_confirmation(command)
        
        if requires_confirm:
            print(f"\n{'='*60}")
            print(f"[AI PROPOSAL - REQUIRES CONFIRMATION]")
            print(f"Command: {command}")
            print(f"Workdir: {workdir}")
            print(f"{'='*60}")
            
            while True:
                response = input("\nConfirm? (y)es/(n)o: ").lower().strip()
                
                if response in ['y', 'yes']:
                    result = self._execute_tool(call)
                    self._print_command_result(result)
                    self.shell.record_command(command)
                    return {'type': 'shell', 'call': call, 'result': result, 'confirmed': True}
                    
                elif response in ['n', 'no']:
                    print("Command rejected.")
                    return {'type': 'shell', 'call': call, 'result': 'rejected'}
                else:
                    print("Please enter y/n")
        else:
            print(f"\n[Executing read-only command: {command[:50]}...]")
            result = self._execute_tool(call)
            self._print_command_result(result)
            self.shell.record_command(command)
            return {'type': 'shell', 'call': call, 'result': result, 'confirmed': False}
    def _print_command_result(self, result: Dict[str, Any]):
        """Print command execution result to user."""
        if isinstance(result, dict):
            status = result.get('status', 'unknown')
            if status == 'success':
                output = result.get('output', '')
                if output:
                    print(f"Output:\n{output}")
                else:
                    print("Command executed successfully (no output).")
                rc = result.get('returncode', 0)
                if rc != 0:
                    print(f"Return code: {rc}")
            else:
                error = result.get('error', '')
                message = result.get('message', '')
                print(f"Command failed: {message}")
                if error:
                    print(f"Error:\n{error}")
        # else result may be 'rejected', ignore

    def _execute_shell_command(self, command: str, workdir: str) -> Dict[str, Any]:
        """Execute shell command using the same pexpect instance."""
        # Use the interactive shell's pexpect instance
        # Note: workdir is ignored because we reuse the current shell session
        # If workdir differs from shell's current directory, we could cd first,
        # but for now we trust the AI's workdir matches shell state
        return self.shell.execute_command(command)
        
    def _show_command_history(self, request: str) -> List[Dict[str, Any]]:
        """Show command history."""
        state = self.shell.shell_state
        n = 10
        if ' ' in request:
            try:
                n = int(request.split()[1])
            except:
                pass
                
        print(f"\nCommand History (last {n}):")
        for i, cmd in enumerate(state.command_history[-n:], 1):
            print(f"{i:3d}. {cmd}")
            
        return [{'type': 'history', 'count': n}]


class ShellHelperCore:
    """Main orchestrator for shell helper functionality."""
    
    def __init__(self, api_key: str, model: str, base_url: str,
                 provider: Optional[str], workdir: str, shell_path: str,
                 config_db: str, log_file: str):
        
        # Create logger instance with file logging
        self.logger = OrchestratorLogger(name='shell_helper', log_file=log_file)
        
        # Load shell helper tool from tools directory
        self.tool_loader = ToolLoader(tools_dir='tools')
        try:
            self.tool_loader.load_all_tools()
        except Exception as e:
            self.logger.error(f'Failed to load shell helper tools: {e}')
            raise
        tool_schemas = self.tool_loader.get_tool_schemas(['shell_helper_cmd'])

        shell_only_system_message = (
            "You are a very capable and helpful AI agent who uses the shell_helper_cmd tool to execute commands; "
            "You can only use the shell_helper_cmd tool (read_file, write_file, and plan tools are not available); "
            "For reading files, use commands like cat, head, tail, grep, etc.; "
            "For writing files, use commands like echo, tee, sed, etc.; "
            "For planning, you can describe steps in natural language; "
            "If you need to create temporary scripts/files for test/verification purpose, create them in /tmp/ directory;"
            "\n\nTo minimize token usage:"
            " 1. Shell command output is truncated to the LAST 4000 characters before you see it; design commands to keep output small (e.g., redirect to '>/tmp/xxx.log' then 'tail -n 50' / 'grep -A -B -C' / 'wc -l') so the part you need is in the last 4000 chars;"
            " 2. Try your best to reuse previous command outputs;"
            " 3. Try your best to batch commands if safe."
        )
        self.ai = AIHandler(api_key, model, base_url, provider=provider,
                           tools=tool_schemas, system_message=shell_only_system_message, logger_instance=self.logger)
        self.state_mgr = StateManager(config_db)
        self.state_mgr.init_db()
        
        # Initialize shell manager
        self.shell_mgr = PexpectSessionManager(shell_path, workdir)
        # Create tool executor for shell helper (with shell_manager attached)
        self.tool_executor = ToolExecutor(state_manager=self.state_mgr, workdir=workdir, tool_loader=self.tool_loader, logger_instance=self.logger)
        self.tool_executor.shell_manager = self.shell_mgr

        # Initialize helper controller
        self.helper = HelperModeController(self.ai, self.shell_mgr, tool_loader=self.tool_loader)
        
        self.running = True
    def start(self):
        """Start the main loop."""
        self.shell_mgr.start()
        
        print("\n" + "="*60)
        print("SHELL HELPER MODE")
        print("="*60)
        print("Interactive shell is running. Commands:")
        print("  \u2022 Press CTRL+] to switch to AI helper mode")
        print("  \u2022 In helper mode: type ':interactive' to return")
        print("  \u2022 In helper mode: type ':quit' to exit")
        print("  \u2022 In helper mode: type ':reset' to reset AI context")
        print("  \u2022 In helper mode: type ':context' to display current context bytes")
        print("="*60 + "\n")

        self._main_loop()

    def _main_loop(self):
        """Main event loop."""
        while self.running:
            if self.shell_mgr.current_mode == PexpectSessionManager.MODE_INTERACTIVE:
                self._interactive_loop()
            else:
                self._helper_loop()
                
    def _interactive_loop(self):
        """Handle interactive shell mode using pexpect's built-in interact."""
        while (self.running and 
               self.shell_mgr.current_mode == PexpectSessionManager.MODE_INTERACTIVE):
            self.shell_mgr.enter_interactive()
            # If we get here, either escape pressed or shell died
            if self.shell_mgr.current_mode == PexpectSessionManager.MODE_INTERACTIVE:
                # escape pressed, switch to helper mode
                self.shell_mgr.switch_to_helper_mode()
    def _helper_loop(self):
        """Handle helper command mode."""
        while (self.running and 
               self.shell_mgr.current_mode == PexpectSessionManager.MODE_HELPER):
            
            try:
                prompt = self.helper.get_helper_prompt()
                try:
                    user_input = input(prompt)
                except EOFError:
                    user_input = ':quit'
                except KeyboardInterrupt:
                    user_input = ':interactive'
                    
                if not user_input.strip():
                    continue
                    
                results = self.helper.process_user_request(user_input)
                
                # Handle special results
                for result in results:
                    if result.get('type') == 'mode_switch':
                        self.shell_mgr.switch_to_interactive_mode()
                        return
                    elif result.get('type') == 'quit':
                        self.running = False
                        return
                        
            except Exception as e:
                print(f"Error in helper mode: {e}")
                import traceback
                traceback.print_exc()
                
    def cleanup(self):
        """Clean up resources."""
        self.shell_mgr.cleanup()
        if hasattr(self.state_mgr, 'close'):
            self.state_mgr.close()