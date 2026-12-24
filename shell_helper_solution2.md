# Shell Task Helper - Solution 2 (Standalone Wrapper) - Optimized Version

## Issues in Original Design

The original design (shell_helper_solution2.md) had several issues that this optimized version addresses:

1. **Inconsistent truncation limits**: Original used 1000-character truncation while autotask shell tool uses 2000 characters. This could cause confusion and misalignment with token optimization expectations.

2. **Custom shell tool bypassed safety checks**: The `CustomShellTool` class used pexpect.spawn directly, bypassing the existing `ShellTool` blacklist and safety checks (`rm -rf /`, `mkfs`, `> /dev`). This created a security gap.

3. **Missing blacklist integration**: Command classification relied only on regex patterns, not integrating with autotask's existing blacklist.

4. **Complex timeout handling**: On timeout, the design attempted to enter interactive mode via `child.interact()`, which could leave processes hanging and create unpredictable behavior.

5. **Shell suspension with Ctrl+Z**: Using `sendcontrol('z')` to suspend the shell introduces job control complexity and potential issues with shell state.

6. **Redundant tool implementation**: Duplicated shell execution logic instead of reusing existing `ShellTool` from `modules.tool_executor`.

7. **Inconsistent output format**: `CustomShellTool` returned different result keys (`output_truncated`) than the standard shell tool.

8. **Missing error handling**: Limited error handling for edge cases like shell process death.

9. **Circular import issues**: `shell_helper_core` imported `shell_helper_tools` which imported `modules.logger`, creating potential import complications.

10. **No integration with ToolExecutor**: The design didn't leverage the existing `ToolExecutor` for consistent tool execution patterns.

11. **Heredoc and quoting issues**: The previous pexpect-based command execution with markers caused problems with multi-line commands (heredoc) and quoting, leading to shell secondary prompts and command failures. This has been addressed by: enabling echo for user input visibility, implementing a `_send_command` method that properly handles multi-line commands and heredoc syntax, fixing prompt matching regex patterns, and improving output capture to separate echoed commands from actual output. Commands are executed via the existing pexpect shell session (not subprocess.run) while preserving shell state for `cd` commands and maintaining SSH session continuity.

## Overview

A standalone wrapper script that provides an AI-assisted interactive shell experience by importing autotask modules as a library. This approach maintains minimal impact on the existing autotask codebase while adding pexpect-based interactive shell with AI command generation, using the same pexpect session for command execution to preserve SSH connections.

**Key Features:**
1. **Multi‑round shell tool execution** with per‑command confirmation for write/update/install operations
2. **Simplified confirmation flow**: (1) yes, (2) edit, (3) no – with optional feedback
3. **Output truncation**: 2000 characters per command for AI context (aligned with autotask's shell tool)
4. **Interactive shell output capture**: Recent commands and output provided as AI context
5. **Heredoc and multi‑line command support**: Commands with heredoc syntax and multi‑line blocks execute correctly
6. **Echo enabled**: User input visible during interactive typing
7. **5‑minute command timeout**: Same as autotask shell tool (300 seconds timeout, returns error)
8. **Tool restriction**: Only shell tool enabled (no read_file, write_file, plan)
9. **Safety inheritance**: Reuses existing autotask blacklist patterns (`rm -rf /`, `mkfs`, `> /dev`) and command classification.
10. **Preserved shell state**: Commands are executed via the existing pexpect shell session, preserving SSH connections, environment variables, and working directory.
## Design Philosophy

1. **Separation of Concerns**: Shell helper functionality separate from main autotask orchestration
2. **Reuse, Don't Rewrite**: Leverage existing autotask modules (AIHandler, StateManager) and reuse blacklist patterns for consistency and safety.
3. **Minimal Dependencies**: Add only `pexpect` as new dependency (for interactive shell session)
4. **User Experience First**: Intuitive mode switching (CTRL+]), clear feedback, command history
5. **Safety First**: Confirm dangerous commands; allow edit/reject with feedback; reuse autotask blacklist
6. **Context Awareness**: Capture interactive shell state (cwd, env, recent output) for AI

## Architecture

```
shell_helper.py (Standalone Entry Point)
├── ShellHelperCLI (Argument parsing, main loop)
├── PexpectSessionManager (Shell session management, output capture)
├── HelperModeController (AI-assisted command mode)
├── CommandClassifier (Detect modifying vs read-only commands)
└── CommandConfirmationUI (User confirmation flow)
    ↓
Imports from autotask/modules:
├── ai_handler.AIHandler (configured with shell tool only)
├── tool_executor (for blacklist patterns and safety checks)
├── state_manager.StateManager
└── logger (optional, for debugging)
```

## Component Overview

### 1. `shell_helper.py` – Main Entry Point
A lightweight CLI wrapper that parses command-line arguments (workdir, shell path, config DB, log file), reads environment variables (`AI_API_KEY`, `AI_MODEL_NAME`, etc.), and instantiates the `ShellHelperCore`. It catches keyboard interrupts and ensures cleanup.

### 2. `shell_helper_core.py` – Core Implementation
Contains the main classes that orchestrate the interactive shell session and AI-assisted helper mode.

#### PexpectSessionManager
- Manages a persistent interactive shell session using the `pexpect` library.
- Starts a child shell process (default `/bin/bash`) with a simple prompt and disabled rc files, with echo enabled so users can see their typed commands.
- Captures shell state: current working directory, environment variables, command history, and recent output.
- Provides mode switching between **interactive** (user types directly) and **helper** (AI-assisted) modes.
 - Implements `execute_command` that uses the `_send_command` method to properly send multi-line commands (including heredoc syntax) to the existing pexpect shell session (preserving SSH connections), respecting a 300‑second timeout, truncating output to 2000 characters, and inheriting the same blacklist. Improved output capture separates echoed commands from actual command output and correctly strips shell prompts (`$` or `#`). For `cd` commands, updates the shell session's working directory accordingly.
- Integrates the same blacklist as autotask (`rm -rf /`, `mkfs`, `> /dev`).
#### CommandClassifier
- Classifies commands as read‑only or modifying based on regex patterns.
- Read‑only patterns include `ls`, `cat`, `grep`, `pwd`, `git status`, etc. – these do not require user confirmation.
- Modifying patterns include `rm`, `cp`, `mv`, `>`, `git commit`, package manager commands, etc. – these always trigger a confirmation prompt.
- Always requires confirmation for blacklisted commands (even if they match a read‑only pattern).

#### HelperModeController
- Orchestrates the AI‑assisted helper mode.
- Builds an AI context that includes the current shell state (cwd, env, recent commands and output) and a list of constraints (only shell tool available, truncation, timeout, confirmation requirements).
- Uses the `AIHandler` with a custom system message and a tool list that contains **only the shell tool** (achieved via the new `set_tools` and `set_system_message` methods added to `AIHandler`).
- For each AI‑proposed shell tool call, invokes the confirmation flow:
  - If the command is classified as read‑only, it is executed immediately.
  - If classified as modifying, the user is presented with a confirmation dialog (yes/edit/no with optional feedback).
  - The user can edit the command, accept it, or reject it (with feedback that is fed back to the AI in the next request).
- Records executed commands in the shell session’s history and captures their output for future AI context.

#### ShellHelperCore
- The main orchestrator that wires together the `PexpectSessionManager`, `AIHandler`, `StateManager`, and `HelperModeController`.
- Implements the main event loop that switches between interactive and helper modes.
- In interactive mode, it delegates to `pexpect.interact()` with an escape character (CTRL+]) that triggers a switch to helper mode.
- In helper mode, it prompts the user for a natural‑language request, passes it to the `HelperModeController`, and processes the results (including mode‑switch or quit commands).
- Ensures proper cleanup of the shell process and database connection on exit.

## Workflow

1. **Startup**: The user runs `python shell_helper.py` (optionally with `--workdir`, `--shell`, etc.). The script reads the required API credentials from environment variables and launches an interactive shell session.

2. **Interactive Shell Mode**: The user sees a normal shell prompt (`$ `) and can type any shell command directly. All output is captured (up to 1000 lines) for later AI context. Pressing **CTRL+]** switches to helper mode.

3. **Helper Mode**: A banner announces the switch. The user is presented with a prompt `(helper) [cwd: ...] >`. The user can:
   - Type a natural‑language request (e.g., “find all Python files and count lines”).
    - Use built‑in commands: `:interactive` (return to shell), `:quit` (exit), `:feedback <message>` (give feedback on previous commands), `:history [N]` (show command history), `:reset` (reset AI context).

4. **AI Command Generation**: The request is sent to the AI with a context that includes the current shell state. The AI responds with one or more `shell` tool calls. The proposed commands are displayed to the user.

5. **Confirmation Flow**:
   - For each command, the `CommandClassifier` determines whether it is read‑only or modifying.
   - Read‑only commands are executed immediately; their output is displayed.
   - Modifying commands trigger a confirmation dialog showing the command and work directory. The user can choose:
     - **y** – execute the command.
     - **e** – edit the command (then re‑evaluate confirmation).
     - **n** – reject the command (optionally provide feedback, which is remembered for the next AI request).
   - If a command is rejected with feedback, the feedback is attached to the next user request.

6. **Command Execution**: Accepted commands are executed via the existing pexpect shell session (preserving SSH connections) using the shell session's current working directory and environment. Multi‑line commands and heredoc syntax are supported. Output is captured (including separation of echoed commands from actual output), truncated to 2000 characters, and displayed.

7. **Loop**: After processing all proposed commands, the helper prompt reappears, ready for the next request. The user can continue issuing requests or switch back to interactive mode with `:interactive`.

## Safety & Security

### Command Safety
- Inherits the same blacklist as autotask’s shell tool (`rm -rf /`, `mkfs`, `> /dev`). Commands containing these strings are blocked outright.
- Command classification based on regex patterns identifies potentially dangerous operations (file modifications, package installation, etc.) and always requires explicit user confirmation.
- Users can edit a proposed command before execution, or reject it with feedback that guides the AI toward a safer alternative.

### Shell Security
- Runs with the user’s existing permissions; no privilege escalation.
- Shell session is isolated to the user’s process; no cross‑user interference.
- Timeout of 300 seconds per command prevents hanging processes.
- Output is captured and truncated, limiting exposure of sensitive data in AI context.

### Data Privacy
- Command history is kept only in memory (not persisted to disk).
- Shell output is retained only for the duration of the session and used solely as AI context.
- Environment variables are filtered to a minimal set (`HOME`, `USER`, `PWD`).

## Installation & Usage

### Installation
```bash
cd /path/to/autotask

# Install pexpect (the only additional dependency)
pip install pexpect

# Make script executable (optional)
chmod +x shell_helper.py
```

### Usage
```bash
export AI_API_KEY="your-key"
export AI_MODEL_NAME="your-model"
python shell_helper.py --workdir /path/to/project
```

Optional arguments:
- `--workdir` – working directory (default `.`)
- `--shell` – shell executable (default `/bin/bash`)
- `--config-db` – SQLite config database (default `./autotask.db`)
- `--log-file` – log file (default `shell_helper.log`)

### Interactive Session Example
```
$ python shell_helper.py
Starting /bin/bash in /home/user/project...

SHELL HELPER MODE
============================================================
Interactive shell is running. Commands:
  • Press CTRL+] to switch to AI helper mode
  • In helper mode: type ':interactive' to return
  • In helper mode: type ':quit' to exit
  • In helper mode: type ':feedback <msg>' to give feedback
============================================================

[user@host project]$ ls -la
total 48
drwxr-xr-x  8 user group 4096 Feb 15 10:30 .

[Press CTRL+]]
Switching to HELPER MODE (AI command assistance)
============================================================

(helper) [cwd: /home/user/project] > Find all Python files and count lines

============================================================
[AI PROPOSAL - REQUIRES CONFIRMATION]
Command: find . -name "*.py" -exec wc -l {} + | tail -1
Workdir: /home/user/project
============================================================

Confirm? (y)es/(e)dit/(n)o - with feedback: y

Command executed: success
Output: 1245 total

(helper) [cwd: /home/user/project] > :interactive
Switching to INTERACTIVE SHELL MODE
============================================================

[user@host project]$
```

## Testing Strategy

### Unit Tests
Unit tests are located in `unit_tests/unit/test_shell_helper.py`. They cover:
- `CommandClassifier` – verification that modifying commands are correctly identified and read‑only commands are not.
- `PexpectSessionManager` – mocked shell process to test command execution, output capture, and mode switching.
- `HelperModeController` – mocked AI responses to test the confirmation flow, feedback recording, and error handling.
- `ShellHelperCore` – integration tests with mocked dependencies.

### End‑to‑End Tests
End‑to‑end tests are in `unit_tests/e2e/test_shell_helper_e2e.py`. These tests simulate a complete session:
- Starting the shell helper in interactive mode.
- Switching to helper mode via CTRL+].
- Sending a user request and mocking the AI response with a shell tool call.
- Confirming (or rejecting) the command and verifying the expected behavior.
- Switching back to interactive mode.

All tests use extensive mocking to avoid real API calls and shell processes, making them fast and reliable.

## Alignment with design.md

This solution aligns with the autotask design in the following ways:

1. **Token Optimization**: Output truncation (2000 characters) matches the autotask shell tool policy.
2. **Tool Schema**: Uses the same shell tool schema as design.md (`command`, `workdir`).
3. **Safety**: Inherits blacklist patterns and safety checks from autotask.
4. **Logging**: Compatible logging format (console INFO+, file DEBUG+).
5. **Context Management**: Provides recent context and logs current context bytes after each tool execution (similar to autotask). The helper also includes a `:context` command to display current context bytes. It does not enforce the 1000k‑byte limit but logs a warning when exceeded.
6. **Fresh Conversations**: Each helper session starts fresh (no `previous_response_id`).
7. **SQLite Configs**: Uses the same `autotask.db` for configuration (though the helper does not currently read/write configs).
8. **Consistent Execution**: Uses the existing pexpect shell session for command execution with the same timeout and truncation as the autotask shell tool, preserving SSH connections and shell state.
9. **Enhanced Command Support**: Supports multi‑line commands and heredoc syntax via the `_send_command` method, with echo enabled for user input visibility and improved output capture that separates echoed commands from actual output.
10. **AIHandler Extensions**: Leverages the newly added `set_tools` and `set_system_message` methods to restrict the AI to only the shell tool and to provide a tailored system prompt.

## Known Limitations

1. **Command Pattern Matching**: Regex‑based classification may miss some dangerous commands or incorrectly flag benign ones.
2. **No Full Sandbox**: Runs with user permissions; no containerization or sandboxing beyond the existing blacklist.
3. **Memory‑Only History**: Command history is lost on exit (could be extended with optional persistence).
4. **Single Shell Session**: Only one shell session per helper instance; cannot manage multiple concurrent shells.
5. **Timeout Handling**: 5‑minute timeout is the same as autotask; there is no interactive fallback on timeout.
6. **No Context Limit Enforcement**: Unlike autotask's 1000k‑byte limit, long helper sessions may exceed API token limits (though the context is kept small by design). A warning is logged when context exceeds 1000k bytes, but the session continues.
7. **Workdir Ignored**: The `workdir` parameter in shell tool calls is currently ignored; commands are executed in the shell's current directory (which is tracked and displayed). This matches typical interactive shell behavior.
8. **Heredoc Secondary Prompts**: Heredoc commands may display shell secondary prompts (`>`) in the output, which is normal shell behavior but may affect output parsing.
## Future Enhancements

1. **Session Persistence**: Save/restore shell sessions to file.
2. **Command Macros**: User‑defined command shortcuts.
3. **Multi‑shell Support**: bash, zsh, fish, Python REPL.
4. **Plugin System**: Custom command handlers.
5. **Configurable Patterns**: User‑defined confirmation patterns via YAML config.
6. **Interactive Timeout Fallback**: Option to enter interactive mode on timeout (as in the original design).
7. **Context Limit Enforcement**: Implement a token‑based limit similar to autotask’s 1000k‑byte check.
8. **Workdir Awareness**: Change directory before executing commands when the requested `workdir` differs from the shell’s current directory.

## Conclusion

Solution 2 provides a clean, standalone implementation of AI‑assisted shell helper functionality with:

- ✅ **Multi‑round shell tool execution** with simplified confirmation flow (yes/edit/no + feedback)
- ✅ **Tool restriction**: Only shell tool enabled (no read_file, write_file, plan)
- ✅ **Output truncation**: 2000 characters for AI context (matches autotask)
- ✅ **Interactive context capture**: Recent commands and output provided to AI
- ✅ **Heredoc and multi‑line command support**: Commands with heredoc syntax and multi‑line blocks execute correctly
- ✅ **Echo enabled**: User input visible during interactive typing
- ✅ **5‑minute timeout**: Consistent with autotask shell tool
- ✅ **Minimal impact**: Reuses autotask modules without modification
- ✅ **Safety features**: Command classification, confirmation, feedback mechanism, inherited blacklist
The solution maintains separation from the main autotask codebase while providing a robust, user‑friendly shell helper experience that is consistent with the existing autotask design and safety features.