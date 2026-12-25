import re
import signal
import sys
import json
import time
from typing import Dict, Any, Optional, List
from modules.ai_handler import AIHandler, ToolCall, CONTEXT_BUDGET_TOKENS, COMPACT_TOKENS, MID_TURN_COMPACT_TOKENS
from modules.tool_executor import ToolExecutor
from modules.agent_loader import load_agent
from modules.tool_loader import ToolLoader
from modules.skill_loader import SkillLoader
from modules.memory_loader import MemoryLoader
from modules.console_ui import ConsoleUI
from modules.logger import OrchestratorLogger, log_task_start, log_task_end
import readline
import os

# Fallback for providers whose /models listing doesn't state input modalities:
# model families assumed text-only. A guess, since both families also have
# vision models (glm-5.3 is text-only, glm-5.3-flash is not).
VISION_UNSUPPORTED_MODELS = ("glm", "deepseek")


# Sent with the project configs in interactive mode only.
INTERACTIVE_NOTE = (
    "The user is watching and sees only your text and a short line per tool call. "
    "For each user message, before your first tool call, say in one sentence what you are going to do; "
    "say so again when you change approach."
)

INTERACTIVE_HELP = """Commands:
  /help     Show this help
  /new      Clear the conversation and start again
  /compact  Replace the conversation with a summary (automatic after a turn that ends at 400k tokens or more)
  /exit     Quit (also: exit, Ctrl+D)

Ctrl+C stops the current work, or clears the input line when idle.
Full details are in the log file (--log-file, default logs.txt).
"""


def guess_vision_from_name(model: str) -> bool:
    """Guess from the model name whether it accepts image input. Only for when
    AIHandler.supports_images() returns None."""
    name = (model or "").lower()
    return not any(s in name for s in VISION_UNSUPPORTED_MODELS)


class TaskOrchestrator:
    def __init__(self, api_key: str, model: str, base_url: str, provider: Optional[str] = None, workdir: str = '.', agent: str = 'software_developer', logger_instance: Optional[OrchestratorLogger] = None, log_file: Optional[str] = None, sudo_enabled: bool = False, sudo_password: Optional[str] = None, thinking_enabled: bool = False):
        # Initialize logger - either use provided instance or create new one
        if logger_instance is not None:
            self.logger = logger_instance
        else:
            # Create a new logger instance for this orchestrator
            logger_name = f"{agent}_{id(self)}"  # Unique name per orchestrator
            self.logger = OrchestratorLogger(name=logger_name, log_file=log_file)
        
        self.workdir = workdir
        self.agent_name = agent
        self.logger.info(f"Working directory: {self.workdir}")
        
        # Load tool files
        self.tool_loader = ToolLoader()
        try:
            self.tool_loader.load_all_tools()
        except Exception as e:
            self.logger.warning(f"Failed to load tools: {e}")
        
        # Load the agent definition; fall back to software_developer if not found
        self.agent = load_agent(self.agent_name, self.workdir)
        if self.agent is None:
            self.logger.warning(f"Agent '{self.agent_name}' not found, falling back to 'software_developer'")
            self.agent_name = "software_developer"
            self.agent = load_agent(self.agent_name, self.workdir)
            if self.agent is None:
                raise FileNotFoundError("No definition found for agent 'software_developer'")
        enabled_tools = self.agent["enabled_tools"]
        self.logger.info(f"Using agent '{self.agent_name}' from {self.agent['path']} with enabled tools: {enabled_tools}")
        system_prompt = self.agent["system_prompt"]
        
        # Get tool schemas for enabled tools
        tool_schemas = self.tool_loader.get_tool_schemas(enabled_tools)

        # Create AIHandler with dynamic tools and system prompt
        self.ai_handler = AIHandler(api_key, model, base_url, provider=provider,
                                    tools=tool_schemas, system_message=system_prompt, logger_instance=self.logger,
                                    thinking_enabled=thinking_enabled)

        # Strip view_image when the model can't see images, so a text-only model
        # is never offered a tool whose injected image would be rejected.
        if any(t.get("function", {}).get("name") == "view_image" for t in tool_schemas):
            vision = self.ai_handler.supports_images()
            source = "provider model list"
            if vision is None:
                vision = guess_vision_from_name(model)
                source = "guess from model name"
            if not vision:
                self.ai_handler.set_tools([t for t in tool_schemas if t.get("function", {}).get("name") != "view_image"])
                self.logger.info(f"Model '{model}' is text-only ({source}); view_image tool disabled.")

        # Create ToolExecutor with tool_loader and workdir
        self.tool_executor = ToolExecutor(tool_loader=self.tool_loader,
                                          workdir=self.workdir,
                                          logger_instance=self.logger,
                                          sudo_enabled=sudo_enabled,
                                          sudo_password=sudo_password)
        
        self.interrupted = False

    def load_configs(self) -> Dict[str, Any]:
        configs = {}
        # Add workdir
        configs['workdir'] = self.workdir
        # Read global AUTOTASK.md (cross-project house rules) first so the
        # project file appears later in the JSON and effectively overrides on
        # any contradiction.
        global_autotask_path = os.path.expanduser('~/.autotask/AUTOTASK.md')
        if os.path.exists(global_autotask_path):
            try:
                with open(global_autotask_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                if content.strip():
                    configs['autotask_md_global'] = content
            except Exception as e:
                self.logger.warning(f"Failed to read global AUTOTASK.md: {e}")
        # Read AUTOTASK.md if exists in workdir
        autotask_path = os.path.join(self.workdir, 'AUTOTASK.md')
        if os.path.exists(autotask_path):
            try:
                with open(autotask_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                if content.strip():
                    configs['autotask_md'] = content
                # Do not include autotask_md_path as per requirement
            except Exception as e:
                self.logger.warning(f"Failed to read AUTOTASK.md: {e}")
        # Skills index (global + project layered, project wins on collision).
        try:
            skill_loader = SkillLoader(self.workdir, logger=self.logger)
            skill_loader.load()
            idx = skill_loader.get_index_block()
            if idx:
                configs['skills_index'] = idx
        except Exception as e:
            self.logger.warning(f"Failed to load skills: {e}")
        # Memory index (same layering).
        try:
            memory_loader = MemoryLoader(self.workdir, logger=self.logger)
            memory_loader.load()
            mem_idx = memory_loader.get_index_block()
            if mem_idx:
                configs['memory_index'] = mem_idx
        except Exception as e:
            self.logger.warning(f"Failed to load memory: {e}")
        self.logger.info(f"Loaded config: agent '{self.agent_name}' enabled_tools: {self.agent['enabled_tools']}, workdir: {configs['workdir']}, autotask_md present: {'autotask_md' in configs}")
        return configs

    def run_task(self, task_description: str):
        signal.signal(signal.SIGINT, self._signal_handler)
        log_task_start(task_description, self.logger)
        # Clear any existing history when starting a new task
        self.ai_handler.input_history = []
        configs = self.load_configs()
        self.ai_handler.send_initial_context(json.dumps(configs, indent=2))
        try:
            tool_calls = self.handle_turn(task_description)
            while tool_calls and not self.interrupted:
                tool_outputs = self.tool_executor.execute_tools(tool_calls)
                self.ai_handler.submit_tool_outputs(tool_outputs)
                context_tokens = self.ai_handler.get_context_tokens()
                self.logger.info(f'Current context tokens: {context_tokens}')
                if context_tokens > CONTEXT_BUDGET_TOKENS:
                    self.logger.info(f'Context length exceeded {CONTEXT_BUDGET_TOKENS:,} tokens. Task stopped due to context limit.')
                    self._cleanup(success=False)
                    sys.exit(0)
                else:
                    tool_calls = self.handle_turn('')
            # If we got here normally (no exception), clean up with success
            self._cleanup(success=not self.interrupted)
        except Exception as e:
            self.logger.error(str(e))
            # Don't re-raise tool execution errors - just log and continue
            # The AI will see the tool error in the response and can decide what to do
            pass

    def _signal_handler(self, signum, frame):
        self.logger.info('SIGINT (Ctrl+C) received. Interrupting current operation.')
        self.interrupted = True
        raise KeyboardInterrupt()

    def _cleanup(self, success: bool = False):
        self.ai_handler.export_thread_to_report()
        log_task_end(success, self.logger)

    def handle_turn(self, msg: str) -> List[ToolCall]:
        ai = self.ai_handler
        if not msg and ai.get_context_tokens() >= MID_TURN_COMPACT_TOKENS:
            ai.compact(mid_turn=True)
        tool_calls = ai.send_message_and_run(msg)
        main_id = ai.last_response_id
        if main_id:
            ai.response_ids.append(main_id)
        ai.previous_response_id = main_id
        if tool_calls:
            return tool_calls
        return []

    def enter_interactive(self):
        """Enter interactive command mode after task completion."""
        print(f'Model: {self.ai_handler.model}  Agent: {self.agent_name}')
        print(f'Workdir: {self.workdir}')
        print('Type /help for commands.\n')
        ui = ConsoleUI(self.workdir)
        self.ai_handler.on_text = ui.text
        self.ai_handler.on_notice = ui.notice
        self.tool_executor.ui = ui
        import os
        history_file = '.autotask_history'
        try:
            if os.path.exists(history_file):
                readline.read_history_file(history_file)
        except Exception as e:
            self.logger.warning(f'Failed to load history file: {e}')
        readline.set_history_length(5000)
        # Python turns this off; without it each line of a paste is sent on its own
        readline.parse_and_bind('set enable-bracketed-paste on')
        # Disable readline auto-history so our explicit dedup/add/write below
        # owns persistence. Otherwise the typed line is added to in-memory
        # history before our code runs, making our "is this a duplicate of the
        # last entry?" check always true, and write_history_file never fires.
        try:
            readline.set_auto_history(False)
        except AttributeError:
            pass
        # Initialize context for interactive mode, just like run_task
        # Clear history when entering interactive mode
        self.ai_handler.input_history = []
        configs = self.load_configs()
        configs['interactive_session'] = INTERACTIVE_NOTE
        self.ai_handler.send_initial_context(json.dumps(configs, indent=2))
        # Set signal handler for SIGINT to allow interrupting tool execution
        signal.signal(signal.SIGINT, self._signal_handler)
        while True:
            try:
                msg = self._read_interactive_input("> ")
                if msg is None:
                    self._reset_conversation()
                    continue
                if not msg.strip():
                    continue
                try:
                    hist_len = readline.get_current_history_length()
                    last = readline.get_history_item(hist_len) if hist_len else None
                    if msg != last:
                        readline.add_history(msg)
                        readline.write_history_file(history_file)
                except:
                    pass
                command = msg.strip()
                if command in ('/exit', 'exit'):
                    sys.exit(0)
                if command == '/new':
                    self._reset_conversation()
                    continue
                if command == '/compact':
                    if len(self.ai_handler.input_history) > 2:  # more than system prompt and config
                        self.ai_handler.compact()
                    else:
                        print('Nothing to compact.')
                    continue
                if command == '/help' or re.fullmatch(r'/[a-z]+', command):
                    if command != '/help':
                        print(f'Unknown command: {command}')
                    print(INTERACTIVE_HELP)
                    continue
                started = time.time()
                self.interrupted = False  # Ctrl+C at the prompt also sets it
                self.ai_handler.close_open_tool_calls()
                ui.thinking()
                tool_calls = self.handle_turn(msg)
                while tool_calls and not self.interrupted:
                    try:
                        tool_outputs = self.tool_executor.execute_tools(tool_calls)
                        self.ai_handler.submit_tool_outputs(tool_outputs)
                        context_tokens = self.ai_handler.get_context_tokens()
                        self.logger.info(f'Current context tokens: {context_tokens}')
                        if context_tokens > CONTEXT_BUDGET_TOKENS:
                            self.logger.info(f'Context length exceeded {CONTEXT_BUDGET_TOKENS:,} tokens. Task stopped due to context limit.')
                            self._cleanup()
                            sys.exit(0)
                        else:
                            ui.thinking()
                            tool_calls = self.handle_turn('')
                    except KeyboardInterrupt:
                        self.logger.info('Interrupted during tool execution. Returning to prompt.')
                        self.interrupted = True
                        break
                if self.interrupted:
                    ui.interrupted()
                else:
                    context_tokens = self.ai_handler.get_context_tokens()
                    ui.turn_end(time.time() - started, context_tokens)
                    if context_tokens >= COMPACT_TOKENS and self.ai_handler.final_answer():
                        self.ai_handler.compact()
                self.interrupted = False
            except KeyboardInterrupt:
                self.logger.info('Interrupted during input or handle_turn. Returning to prompt.')
                ui.interrupted()
                self.interrupted = False
                continue
            except Exception as e:
                self.logger.error(str(e))
                # Don't re-raise tool execution errors - just log and continue
                # The AI will see the tool error in the response and can decide what to do
                pass
    def _reset_conversation(self):
        self.logger.info('Resetting conversation history.')
        configs = self.load_configs()
        configs['interactive_session'] = INTERACTIVE_NOTE
        self.ai_handler.input_history = []
        self.ai_handler.previous_response_id = None
        self.ai_handler.last_response_id = None
        self.ai_handler.response_ids = []
        self.ai_handler.send_initial_context(json.dumps(configs, indent=2))
        print('Conversation reset to initial state.')

    def _read_interactive_input(self, prompt: str) -> Optional[str]:
        try:
            if sys.stdin.isatty():
                try:
                    import readline
                    readline.set_completer(None)
                    line = readline.readline(prompt)
                    if line == '\x1b': # ESC key
                        return None
                    return line
                except (ImportError, AttributeError):
                    pass
            line = input(prompt)
            if line == '\x1b': # ESC key
                return None
            return line
        except KeyboardInterrupt:
            print()
            return ''  # drop the typed line, keep the conversation
        except EOFError:
            sys.exit(0)