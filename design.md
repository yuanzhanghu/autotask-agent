# Autotask - Modular AI Task Orchestrator

## Overview

Autotask is a modular system for executing AI-driven software engineering tasks using OpenRouter `/responses` API (sync, no stream). Key features:

- **Fresh conversation chains per task** (`previous_response_id` is tracked but not sent to avoid context bloat).
- **File-based agents**: one markdown file per agent in `agents/` (shared) or `<project>/.autotask/agents/` (project-specific, wins on name collision). No database.
- **Dynamic tool loading**: Tool schemas are loaded from modular Python files in `tools/` directory via `ToolLoader`. Each tool defines a `TOOL_SCHEMA` and `execute` function.
- **Agent definitions**: each agent file sets its system prompt and tool list. Shipped agents: `task_decomposer` (CLI default) and `software_developer` (fallback).
- **Safety-first tools**: shell (blacklist/900s/10000-char output, start and end kept), read_file (<100KB, line-number prefixed), write_file (batch/merge per file, full & range replacements), **plan** (kept in the transcript only).
- **Batch file modifications**: write_file operations are accumulated per file and merged before execution (fulls and ranges).
- **Context mgmt**: >1,000,000 **tokens** (provider-reported `prompt_tokens`, with a ~4 bytes/token fallback) → immediate exit with failure (no summary generated). Interactive mode compacts the conversation into a summary when a turn ends at >=400,000 tokens, before the next user message. A turn still in progress, in any mode, is compacted only at >=800,000 tokens, to keep it from reaching the hard stop.
- **Simplified loop**: `handle_turn` (single API) → tools → submit → ctx check → repeat; **no self-check/retries** (max_retries param unused).
- **Realtime logging**: After each API: `=== Response ID: {id} ===` plus assistant text, reasoning content (if any), reasoning summary (if any), and tool calls list formatted as `tool_name({args})`. Example: `shell({command:'ls',workdir:'.'}), write_file(file_path='design.md'), plan({plan:'1. ...'}), read_file(file_path='...') or None`.
- **Task cleanup**: `_cleanup(success)` saves last ID, closes DB, exports report, logs task end; on context limit or interruption `success=False`.
- **Interactive**: `/new` → `_reset_conversation()` (clear history + re-init ctx). `/compact` → `compact()`. KBInt never clears history: at the prompt it drops the typed line, during work it stops the turn and returns to the prompt.
- **Export**: Task-only `/tmp/autotask/report.md` (history from oldest to newest as ## USER/ASSISTANT/FUNCTION_CALL(args)/FUNCTION_OUTPUT etc.).
- **Per-orchestrator logging**: Each `TaskOrchestrator` instance has its own `OrchestratorLogger` for isolated logging. Sub-agents create child loggers.
Console INFO+ (realtime), file DEBUG+ (full API/tool). Interactive mode uses `quiet_console` (WARNING+) and shows progress through `ConsoleUI` instead.
## Project Structure

```
.
├── autotask_new.py          # CLI: mutually excl. `--task STR` / `--interactive`; `--log-file` opt ('logs.txt' def); `--workdir` opt (default '.'); `--agent` opt (default 'task_decomposer'). Env `AI_API_KEY`/`AI_MODEL_NAME` req, `AI_BASE_URL` def. Optional `AI_PROVIDER`. main(): logging → TaskOrchestrator → run_task/enter_interactive. KBInt/Exception → _cleanup (interactive stays).
├── cat_hash.py             # Hash utility: md5(fullpath+linenum)[:6] **unique/file-stable**; get_hash_line_list(hashes,lines), strip_hash_prefixes, display_file_with_hashes, validate_hash_range etc. CLI mode. (Currently not used by main tool flow.)
├── modules/
│   ├── __init__.py     # empty
│   ├── ai_handler.py   # /responses, ToolCall dataclass, realtime log/export MD, get_context_bytes precise, sys policy+configs JSON (exact).
│   ├── console_ui.py   # ConsoleUI: compact interactive output (tool lines, streamed answer, time/token footer).
│   ├── logger.py       # Console INFO+/File DEBUG+; `OrchestratorLogger` class for per-instance logging; log_task/tool/api/error (task_end success bool; tool shell/read last-3-lines).
│   ├── agent_loader.py  # load_agent(name, workdir): parses agents/<name>.md (frontmatter name/tools + system prompt)
│   ├── task_orchestrator.py # Orchestrates loops; per-instance logger; handle_turn simple; ctx check; _reset_conversation; readline interactive (ESC=\\x1b).
│   ├── tool_executor.py # **Batch write_file first** (per file_path+workdir); shell/read/plan; safety/validate/trunc. Uses ToolLoader; accepts logger_instance.
│   ├── tool_loader.py   # Dynamic tool loading: scans tools/ directory, loads TOOL_SCHEMA and execute functions.
│   └── utils.py        # validate_file_path (blacklist /etc /usr etc.); safe_quote_shell unused.
│   └── ddg_tools.py    # **Unused**: DDG (ddgs/bs4/httpx).
├── tools/
│   ├── shell.py            # Shell tool: blacklist, timeout, truncation.
│   ├── write_file.py       # File modification with line‑number ranges and batch merging.
│   ├── read_file.py        # File reading with line‑number prefixes (100KB limit).
│   ├── plan.py             # Plan tool (stores plan in config key 'plan').
│   ├── shell_helper_cmd.py # Specialized tool for interactive shell sessions (used by shell_helper_core).
│   ├── web_search.py       # Web search/fetch tool: DDG search and URL content retrieval (trunc ~8k).
│   ├── view_image.py       # Image input: encodes a local image (or http(s)/data URL) into an image_url part so the model can view it (captcha/screenshot). Needs a vision-capable model.
│   └── sub_agent.py        # Sub-agent tool: creates isolated TaskOrchestrator; creates child logger.
├── unit_tests/
│   ├── __init__.py
│   ├── test_autotask.py     # **Legacy**: old autotask.py tests
│   ├── test_multi_expect.py # Multi-expect pattern tests
│   ├── test_parser.py       # Parser tests
│   ├── test_regex.py        # Regex tests
│   ├── unit/
│   │   ├── test_ai_handler.py      # AIHandler unit tests
│   │   ├── test_logger.py          # Logger unit tests
│   │   ├── test_agent_loader.py    # Agent file loading tests
│   │   ├── test_task_orchestrator.py # TaskOrchestrator unit tests
│   │   ├── test_tool_executor.py   # ToolExecutor unit tests
│   │   ├── test_tool_loader.py     # ToolLoader unit tests
│   │   ├── test_utils.py           # Utils unit tests
│   │   └── test_web_search.py      # WebSearch tool unit tests
│   └── e2e/
│       ├── conftest.py        # pytest fixtures
│       ├── test_integration.py # Integration tests with mocks
│       └── test_web_search_e2e.py # WebSearch tool e2e tests

## Core Components

### 1. autotask_new.py

- Mutually exclusive group `--task STR` / `--interactive`; `--log-file` opt (defaults to 'logs.txt'); `--workdir` opt (default '.'); `--agent` opt (default 'task_decomposer').
- Env: `AI_API_KEY`/`AI_MODEL_NAME` req; `AI_BASE_URL` def https://openrouter.ai/api/v1. Optional `AI_PROVIDER` for provider preference. Optional `AI_CUSTOM_HEADERS` (newline-separated 'Header: Value') to add custom HTTP headers (e.g., 'X-Title: my-app').
- `setup_file_logging(log_file)` → `TaskOrchestrator(...)` → `run_task`/`enter_interactive`.
- `main()` try/except: **KBInt**: interactive → log + re-`enter_interactive()`; task → log + `_cleanup()` + `exit(1)`. **Exception**: log + try `_cleanup()` + `exit(1)`.

### 2. TaskOrchestrator (task_orchestrator.py)

- Composes AIHandler/ToolExecutor; `load_configs()` → sys ctx.
- **Per-instance logger**: Each orchestrator creates its own `OrchestratorLogger` instance (or accepts one via constructor). Sub-agents create child loggers.
- **Agent definition**: `load_agent()` reads the agent named by `--agent` (CLI default `task_decomposer`); an unknown name falls back to `software_developer` with a warning; a malformed file raises `ValueError`.
- **Dynamic tool loading**: Creates `ToolLoader` instance, loads all tools from `tools/` directory, filters by `enabled_tools` list, passes schemas to AIHandler and loader to ToolExecutor.
- `load_configs()`: Returns dict with `workdir` and optional `autotask_md` (if `AUTOTASK.md` exists in workdir). This dict is JSON‑serialized and sent as initial context.
- `run_task(task)`: SIGINT handler (set interrupted=True); `log_task_start`; `send_initial_context(configs)`; `tool_calls=handle_turn(task)` → **while tool_calls & !interrupted**: exec tools → submit → ctx_tokens log → **>1,000,000 tokens?** immediate exit with failure (no summary) → `_cleanup(False)` + `exit(0)` → else `handle_turn('')`. **Post-loop: `_cleanup(success=not interrupted)`** (save ID/close/export/log_task_end). If any exception occurs, it is caught by outer `main()` which calls `_cleanup` before exit.
- `enter_interactive()`: print model/agent/workdir; attach `ConsoleUI` to `ai_handler.on_text` and `tool_executor.ui`; readline history `.autotask_history`; **same init/loop/ctx mgmt** (conclusion + 'next steps'). Commands `/help`, `/new` (`_reset_conversation()`), `/compact`, `/exit` or `exit` are handled locally. **KBInt**: kills the running shell command, propagates out of sub-agents, and `close_open_tool_calls()` answers the unfinished tool calls before the next message so the API accepts the history. Bracketed paste is on, so a multi-line paste is one message. No task_start/end/export. On context limit, `_cleanup()` (no argument, default `success=False`) and exit.
- `_cleanup(success=False)`: **if last_id** save; `close()`; `export_thread_to_report()`; `log_task_end(success)`.
- `_reset_conversation()`: Clears input_history, resets response IDs, reloads configs, re‑sends initial context.
### 3. handle_turn(msg, max_retries=3 unused) → List[ToolCall]

- `tool_calls = send_message_and_run(msg)` (append user msg if non-empty).
- `main_id=last_id`; ctx_bytes; metadata str "Previous response id: {id}, total context length for now: {bytes} bytes." → **sys msg prepared but NOT appended** (commented out).
- if main_id: save/set prev/last_id; response_ids.append (tracked but unused for API calls).
- return tool_calls or [].

### 4. AIHandler (ai_handler.py)

- Sync POST /responses (input=history, tools=schemas provided via constructor (loaded dynamically from `tools/` directory; `DEFAULT_TOOLS` is empty), tool_choice=auto, reasoning.summary=concise; **no previous_response_id** sent). Includes extra_body `thinking` enabled and optional provider ordering for OpenRouter.
- Custom HTTP headers can be set via `AI_CUSTOM_HEADERS` environment variable (newline-separated 'Header: Value'), and are sent with each request. Default headers include `X-Title: autotask` and `User-Agent: autotask/1.0`.
- `ToolCall(id, type=name, args=json.loads(arguments))` dataclass.
- **Realtime INFO**: `=== Response ID: {id} ===` plus assistant text, reasoning content (if any), reasoning summary (if any), and tool calls list formatted as `tool_name({args})`. Example: `shell({command:'find...',workdir:'.'}), write_file(file_path='design.md'), plan({plan:'1. ...'}), read_file(file_path='...') or None`.
- `send_initial_context(json)`: Appends system message (DEFAULT_SYSTEM_MESSAGE) with appended JSON configs. DEFAULT_SYSTEM_MESSAGE includes token optimization guidelines and note about write‑file merging. The JSON config includes agent config (filtered), workdir, and optional `autotask_md`. `high_level_experience` is omitted. Interactive mode adds an `interactive_session` config (`INTERACTIVE_NOTE`) asking the model to say what it is about to do. The user message that carries the configs also tells the model where to save skills and memories and which frontmatter the loaders require; keep it in step with `skill_loader.py` and `memory_loader.py`.
- **Request log**: `_log_request` writes each message to the log once, and settings (model, tools, ...) only when they change, so the log grows with the conversation rather than with its square.
- `submit_tool_outputs`: append function_call_output (id=out_{call_id}, call_id={call_id}, output=json.dumps str). **Image input**: a tool may return a reserved `__image_parts__` list (OpenAI image_url parts); the executor pops it out of the JSON result (keeping base64 out of the text tool message) and carries it as `image_parts`, which submit_tool_outputs appends as one follow-up `user` message with list `content` so the model can view it. `view_image` is the producer. **Vision check**: TaskOrchestrator removes `view_image` for text-only models. `AIHandler.supports_images()` reads the input modalities from the provider's `/models` listing (OpenRouter `architecture.input_modalities`, OpenCode `modalities.input`); if the provider does not state them, `guess_vision_from_name()` decides (glm/deepseek assumed text-only).
- `get_context_bytes()`: **len(json.dumps(history, ensure_ascii=False).encode('utf-8'))**.
- `get_context_tokens()`: provider `prompt_tokens` from the last response (`last_prompt_tokens`), else `get_context_bytes()//4`. Drives compaction (400k after a turn, 800k during one) and the 1000k-token hard stop.
- `compact()`: asks the model for a summary (same messages and tools as a normal request, to hit the prompt cache), then history = system prompt + config + the user's text messages unchanged + one `[SUMMARY]` user message + the final answer, if the conversation ends with one. A later compaction replaces the earlier summary. No text, a summary cut off by the length limit, a tool call, an API error or Ctrl+C leaves the history as it was. `enter_interactive()` calls it after a turn that ended with an answer (`final_answer()`; not an interrupt or API error) when `get_context_tokens() >= COMPACT_TOKENS`, and for `/compact`. `handle_turn('')` calls `compact(mid_turn=True)` at `MID_TURN_COMPACT_TOKENS`, which covers `--task` runs, sub-agents and long interactive turns; the summary then tells the model to continue instead of waiting for the user. shell_helper does not compact.
- `export_thread_to_report('/tmp/autotask/report.md')`: history from oldest to newest → ## ROLE\n{content/[no content]/name(args)/output} ---; makedirs.
- `get_last_assistant_text()`: Returns last assistant message text (currently unused).

### 5. Agent files (agent_loader.py)

- `agents/<name>.md`: frontmatter `name` (must match the file name) and `tools` (comma-separated), then the system prompt.
- Lookup order: nearest `.autotask/agents/` walking up from the workdir, then the repository's `agents/`.
- Names are restricted to `[a-z0-9_-]`, so a model-supplied sub-agent name cannot escape these directories.

### 6. ToolLoader (tool_loader.py)

- **Dynamic tool discovery**: Scans `tools/` directory for `.py` files (excluding those starting with `_`).
- Each tool module must define `TOOL_SCHEMA` (OpenAI‑style function schema) and `execute(args, context)` function.
- `load_all_tools()`: Imports each module, stores `{'schema': TOOL_SCHEMA, 'execute': execute}` in registry.
- `get_tool_schemas(enabled_names)`: Returns list of schemas for enabled tool names (default all).
- `execute_tool(name, args, context)`: Calls the tool's execute function with `args` and `context` dict (logger, workdir, tool_executor, shell_manager).
- Used by `ToolExecutor` and `shell_helper_core` (optional).

### 7. ToolExecutor (tool_executor.py) & Tools

**Batch: write_file groups first (per file_path+workdir), then shell/read/plan original order.** Uses line numbers (not hash‑based); validate_file_path. Tool execution is delegated to `ToolLoader.execute_tool`, which calls the appropriate tool's `execute` function with a context dict (logger, workdir, tool_executor, shell_manager). The following table describes the default tool set.

| Tool | Params | Safety/Impl | Output/Log |
|------|--------|-------------|------------|
| shell | command:str, workdir:str | `subprocess.run(shell=True,cwd=workdir,timeout=900,text)` **blacklist** ('rm -rf /','mkfs','> /dev'); **out/err >10000 chars → first and last 5000, full text in a temp file named in the output** | {'status','output','error','returncode'} **log_tool**: status + **last 3 lines** out/err (DEBUG full) |
| read_file | file_path:str, workdir:str | validate/exists/**size<100KB** → **line‑number prefixed** '   1 line\\n' | {'status','content','lines_read':N} **log_tool**: status + lines_read (DEBUG full) |
| write_file (**batched/grouped**) | file_path:str, start_line:int (optional), end_line:int (optional), new_lines:array, workdir:str | validate/exists(range); **Group merging**: per (file_path, workdir). If any `full` action (no start_line/end_line), last `full` wins. If all `range` actions: sort by start_line, read current file, apply each range sequentially (replace lines start_idx..end_idx with new_lines). **Delta tracking** shifts subsequent indices. Merged call becomes `full` action with resulting lines. Fallback on error. | {'status','message', 'lines_written'} **log_tool**: status + lines_written |
| plan | plan:str | Acknowledges the plan; kept in the transcript only | {'status','message':'Updated ... ({len} chars)'} |
| shell_helper_cmd | command:str, workdir:str (ignored) | Executes command via existing interactive shell session (pexpect). Used by shell_helper_core. Output truncated 2000 chars. | same as shell output format |
| web_search | mode:str ('search'/'fetch'), query:str (for search), url:str (for fetch), max_results:int (1-50, default 10) | **DDG search**: uses `ddgs.DDGS()` context manager with the engines in `BACKENDS` (brave and duckduckgo return unusable results in ddgs 9.16.1), always as desktop Chrome (`DesktopHttpClient`; the random browser ddgs picks gets pages from Yahoo that it cannot parse); if that fails, **Exa** (`exa_search`): one `tools/call` POST to its hosted MCP server, no key, free rate limit, result has `source: exa`; **URL fetch**: httpx.get with verify=False, follow_redirects=True, 30s timeout; **HTML cleaning**: removes script/style/nav/footer/header; **trunc content >8000 → 8000+'...'** | {'status','output','results_count' (search), 'url'/'content_length' (fetch), 'returncode'} |
| sub_agent | task:str, agent_name:str, workdir:str | Creates isolated TaskOrchestrator; uses env vars (AI_API_KEY, AI_MODEL_NAME, AI_BASE_URL, AI_PROVIDER); validates required params & env vars; creates child logger | {'status','output','agent_name','task','response_length'} |
- Tool schemas are loaded dynamically; the above tools are the default set.
- `ToolExecutor` makes each call's `workdir` absolute before merging or running it; relative or missing values resolve against the orchestrator's workdir. `shell` returns an error if the directory does not exist.
- Each tool's `execute` function receives a `context` dict with logger, workdir, tool_executor, shell_manager (optional).

**Write‑file merging algorithm** (`_merge_write_file_calls`):
1. Separate `write_file` calls from other calls.
2. Group by `(file_path, workdir)`.
3. For each group:
   - If any call is `full` action (no `start_line` or `end_line`), use the last `full` call (discard earlier ones and all `range` calls in that group).
   - If all calls are `range` actions:
     - Sort by `start_line`.
     - Read current file content (or empty if file doesn't exist).
     - Apply each range sequentially (replace lines `[start_idx:end_idx]` with `new_lines` array; if `new_lines` missing, fallback to `new_content.splitlines()`). **Delta tracking**: line count changes shift subsequent range indices.
     - Create a new merged `full` call with the resulting lines.
   - If merging fails, fall back to the last call in the group.
4. Reconstruct tool‑call order: iterate original list, replacing the first occurrence of each merged group with the merged call, preserving positions of non‑write calls.
5. During execution, each merged call’s result is duplicated to all original call IDs.
**Note:** The tool schema uses **line numbers** (`start_line`, `end_line`), not hash‑based line identifiers. The separate `cat_hash.py` utility is not used in the main tool flow.
### 8. Logger (logger.py) & Utils

- Console INFO+ '%(asctime)s - %(name)s - %(levelname)s - %(message)s'; File DEBUG+ added via `setup_file_logging(file)` (same fmt).
- `log_task_start/end(success)`; `log_tool_execution` (shell/read summary+last3; write_file logs status and lines_written); `log_api_request/response` (DEBUG json); `log_error`.
- utils.py: `validate_file_path`: abspath !startswith ['/etc','/usr','/bin','/sbin','/dev','/proc','/sys','/root']. `safe_quote_shell` unused.

### 9. cat_hash.py

- `get_hash_line_list(absolute_path)` → (ordered_hashes, ordered_lines) or None. Hash = md5(f\"{absolute_path}{line_num}\")[:6].
- `get_line_hash(absolute_path, line_number)` - Single line hash computation.
- `display_file_with_hashes(absolute_path)` - Debug display.
- `find_hash_range(absolute_path, start_hash, end_hash)` - Find line numbers for hash range.
- `validate_hash_range(absolute_path, start_hash, end_hash)` - Validate range exists and is valid.
- `strip_hash_prefixes(lines)` - Strip 'hash ' prefixes (6 hex + space) from lines independently.
- CLI mode: `python cat_hash.py <paths...>` displays hash-indexed files.
- **Note:** This module is currently **not used** by the main Autotask tool flow (tools use line numbers, not hashes).

## Workflow

```mermaid
graph TD
    CLI[task/interactive] -->|main try| Orchestrator[TaskOrchestrator]
    Orchestrator --> LoadConfigs[DB agents/experience] --> InitCtx[send_initial_context(sys policy+JSON)]
    InitCtx --> HT1[handle_turn(task or '> ')]
    HT1 --> TC?[tool_calls?] -->|yes| Batch[execute_tools: write_file batch/group1st → shell/read/plan]
    Batch --> Submit[submit_tool_outputs]
    Submit --> CtxCheck{context >1000k tokens?}
    CtxCheck -->|yes| Exit[immediate exit] --> Cleanup[log stopped + _cleanup(False) + exit(0)]
    CtxCheck -->|no| HT2[handle_turn('')] --> TC?
    TC? -->|no| EndNormal[normal end: _cleanup(success=True) task-only]

    HT[handle_turn] --> Send[send_message_and_run + realtime log ID/Assistant/ToolCalls] --> Meta[metadata sys #not appended] -->|tools?| TC?
    Interactive[enter_interactive] --> Readline[readline '> ' history .autotask_history] -->|/new| Reset[_reset_conversation clear+re-init] --> Interactive
```

## Interactive (--interactive)

- Same tool/context/loop as task (**context limit exits immediately**; compacts after a turn that ends at >=400k tokens). `/new` resets the conversation, `/compact` compacts it now, `/exit` quits, Ctrl+C interrupts the current operation and returns to the prompt (preserves conversation).

## Tests

- **unit/** : pytest mocks (test_ai_handler.py, test_logger.py, test_agent_loader.py, test_task_orchestrator.py, test_tool_executor.py, test_tool_loader.py, test_utils.py).
- **e2e/** : mock OpenRouter/DB (test_integration.py/conftest.py). Exception: test_web_search_live.py searches the real network, and skips when offline or rate-limited.
- **root**: test_autotask.py **legacy** (old autotask.py), test_multi_expect.py, test_parser.py, test_regex.py.

## Design Strengths

- Modular/safe (batch write_file line‑number precise, blacklist/size/timeout/trunc).
- Dynamic tool loading (extensible via tools/ directory).
- Agent configuration (custom system prompts and enabled tools).
- Persistent/fresh (DB configs/plan tool; fresh chains).
- Resilient interactive (readline/ESC reset; KBInt re-enter).
- Token-based ctx budget (hard stop at 1000k tokens, compaction at 400k after a turn or 800k during one, via provider prompt_tokens; verbose reasoning/token opt policy).
- Rich logging/report (realtime tool str, MD export task-end).

## Known Issues/TODOs/Unused

- Hardcoded: report `/tmp/autotask/report.md`, limits (1000k tokens, compaction at 400k/800k, 100KB read, 900s shell timeout, 10000 shell output chars).
- CLI options: `--workdir`, `--agent` (default 'task_decomposer'); `--log-file` optional.
- **No retries/self‑check**; max_retries unused; sync no stream.
- `response_ids`/`load_previous_response_id`/`migrate_from_json`/`safe_quote_shell`/`get_last_assistant_text` tracked but **unused**.
- `ddg_tools.py` **unused** (replaced by `tools/web_search.py`).
- CLI no post‑task interactive; token count via provider prompt_tokens (bytes/4 fallback).
- Security: **blacklist only**; no full sandbox (errors may crash).
- `metadata_msg` prepared in `handle_turn` but **not appended** to history (commented out).
- **Context limit handling**: When context exceeds 1000k tokens, system logs conclusion_prompt but exits immediately without generating summary.
- **Plan tool**: plan content is persisted in config key 'plan'; high_level_experience no longer contains plan.
- **Hash‑based line identification**: `cat_hash.py` provides utilities but not integrated; tools use line numbers.
- **Write‑file merging**: Range merges may produce unexpected results if overlapping ranges are given; no overlap detection beyond simple ordering. Uses `new_lines` array, fallback to `new_content`.
- **Shell blacklist** limited; no protection against other destructive commands.
- **Configs sent to AI**: agent config (filtered to exclude `system_prompt`), `workdir`, optional `autotask_md`. `high_level_experience` omitted.
- **Tool dependencies**: Tools rely on context dict; shell_helper_cmd requires `shell_manager` context.
- **Web search tool**: requires `ddgs`, `beautifulsoup4`, `httpx` packages; uses `verify=False` for https requests (SSL verification disabled).
*Updated Feb 2025: Dynamic tool loading, agent configuration, modular tools, shell_helper_cmd tool, delta‑aware write‑file merging.*