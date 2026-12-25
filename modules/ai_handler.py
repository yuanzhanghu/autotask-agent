from typing import List, Optional, Dict, Any
from dataclasses import dataclass
import json
import os
import time
import uuid
import ast
import openai
from modules.logger import log_tool_execution, OrchestratorLogger
from modules.utils import summarize_tool_call

def parse_custom_headers(headers_str: Optional[str]) -> Dict[str, str]:
    """Parse custom headers from newline-separated 'Header: Value' strings.
    Returns a dictionary of header keys to values.
    """
    headers = {}
    if not headers_str:
        return headers
    for line in headers_str.splitlines():
        line = line.strip()
        if not line:
            continue
        # Split on first colon
        if ':' not in line:
            continue
        key, value = line.split(':', 1)
        key = key.strip()
        value = value.strip()
        if key:
            headers[key] = value
    return headers

@dataclass
class ToolCall:
    id: str
    type: str
    args: Dict[str, Any]


# Hard conversation-history budget, in tokens. Defined at module scope (and
# re-exported as a class attribute) so consumers can `import` the value
# directly — that keeps the threshold a real int even in tests that patch the
# AIHandler class itself. Hardcoded 1000K.
CONTEXT_BUDGET_TOKENS = 1_000_000

# When an interactive turn ends at this size or more, the conversation is
# replaced by a summary (see AIHandler.compact).
COMPACT_TOKENS = 400_000
# Work in progress is compacted only here, to keep it from hitting the hard
# budget. The gap leaves room for one turn's tool output.
MID_TURN_COMPACT_TOKENS = 800_000

COMPACT_PROMPT = (
    "The conversation is about to be replaced by a summary you write now. Do not call any tools; reply with the summary only. "
    "You will continue from it without seeing the tool calls, tool results, images or your earlier messages. "
    "The user's messages, your final answer and the project config are kept word for word, so don't repeat them. Cover:\n"
    "1. What has been done, and what the user has decided or corrected.\n"
    "2. The current state: files created or changed (full paths), running processes, the latest plan with completed steps marked.\n"
    "3. Facts found that are still needed: exact names, paths, commands, values, error messages, sources.\n"
    "4. What was tried and failed, and why.\n"
    "5. What was verified and how, and what has not been verified.\n"
    "6. What remains to be done, starting with the immediate next step."
)


# HTTP 429s that are a hard quota/billing stop — retrying in place can't clear
# them, so they must propagate (so you can fail over to another plan/provider).
# The marker is provider-specific; these cover the backends we use. Extend via
# env AI_RATELIMIT_FATAL_MARKERS (comma-separated, matched case-insensitively).
_FATAL_429_MARKERS = (
    "accountquotaexceeded",         # 火山方舟 / Volcengine Ark: 5-hour usage quota
    "insufficient_quota",           # OpenAI: out of credits / billing
    "insufficient balance",         # DeepSeek / MiniMax: account balance exhausted
    "exceeded your current quota",  # OpenAI message text
)


def _fatal_429_markers():
    extra = os.getenv("AI_RATELIMIT_FATAL_MARKERS", "")
    custom = tuple(m.strip().lower() for m in extra.split(",") if m.strip())
    return _FATAL_429_MARKERS + custom


def _is_transient_overload(err) -> bool:
    """True for a transient HTTP 429 / server-overload that should be retried in
    place; False for a hard quota/billing 429 (which must propagate so the outer
    loop can fail over to another plan/provider).

    Both arrive as HTTP 429 with type=TooManyRequests, so they are told apart by
    the error code/message, not the status. The fatal-marker check is FIRST
    because a quota payload also contains "429"/"TooManyRequests". Markers are
    provider-specific (Ark `AccountQuotaExceeded`, OpenAI `insufficient_quota`,
    DeepSeek/MiniMax "insufficient balance", ...); extend via env."""
    s = str(err).lower()
    if any(m in s for m in _fatal_429_markers()):
        return False
    return ("serveroverloaded" in s) or ("429" in s) or ("toomanyrequests" in s)


class AIHandler:
    CONTEXT_BUDGET_TOKENS = CONTEXT_BUDGET_TOKENS
    BUDGET_TAG = "[BUDGET]"

    # Default cap on generated (completion) tokens per request, sent as
    # `max_tokens` (the portable parameter across OpenAI-compatible providers).
    # Capped at 128000 (not 128*1024=131072): the 火山方舟 agent plan rejects
    # max_tokens > 128000 with a 400 InvalidParameter.
    DEFAULT_MAX_TOKENS = 128000

    # Transient 429 / server-overload retry: a "please retry later" overload is
    # not quota, so retry the SAME request in place rather than killing the agent
    # session. Overrideable via env for slow/fast backends.
    RATELIMIT_MAX_RETRIES = int(os.getenv("AI_RATELIMIT_MAX_RETRIES", "10"))
    RATELIMIT_WAIT_SECONDS = int(os.getenv("AI_RATELIMIT_WAIT_SECONDS", "120"))

    DEFAULT_SYSTEM_MESSAGE = (
        "You are a very capable and helpful AI agent who uses tools to complete tasks; "
        "Always use the read_file tool to get line numbers of a file, and use write_file to modify a file; "
        "Use the plan tool for complex tasks and update it accordingly; "
        "If you need to create temporary scripts/files for test/verification purpose, create them in /tmp/ directory;"
        "**IMPORTANT: Multiple write_file calls in one response are allowed and will be merged if they target the same file.** "
        "\n\nContext budget: the task is hard-capped at 1,000,000 tokens of conversation history; on hit, the loop terminates with a forced summary. "
        "After each tool result you will see a `[BUDGET] Context: X / 1,000,000 tokens (Y%)` message — treat it as a real signal, not noise. "
        "Stay frugal so you can finish:"
        " 1. Do NOT speculatively read files. Locate the relevant code first"
        " (`grep -rn`, `rg`, `find`, or `ls`) and only then read the specific file."
        " 2. Prefer `read_file` with `start_line`/`end_line` over reading whole files."
        " Re-read only the line range you're about to edit."
        " 3. Limit shell output: redirect to a log (`> /tmp/x.log`) and `tail`/`grep` it,"
        " or use `head -n`, `tail -n`, `grep -A/-B/-C`, `wc -l` to summarize."
        " Do not `cat` large files."
        " 4. Run one focused test (e.g. `pytest path::Test::case`) before the whole suite."
        " 5. Call read_file to get correct line numbers before each write_file,"
        " since line numbers shift after a write_file in the same turn."
        " 6. Batch independent tool calls in one response when safe."
        " 7. If `[BUDGET]` is above ~60%, switch to write-only mode: stop exploring,"
        " finish the edits you already have line numbers for, and wrap up."
    )

    DEFAULT_TOOLS = []  # Tool schemas are now loaded dynamically from tools/ directory

    def __init__(self, api_key: str, model: str, base_url: str, provider: Optional[str] = None,
                 tools: Optional[List[Dict]] = None, system_message: Optional[str] = None,
                 custom_headers: Optional[Dict[str, str]] = None, logger_instance: Optional[OrchestratorLogger] = None,
                 thinking_enabled: bool = False):
        """Initialize AIHandler.

        Args:
            api_key: API key for the service.
            model: Model name.
            base_url: Base URL for API.
            provider: Optional provider preference for OpenRouter.
            tools: List of tool schemas.
            system_message: Custom system message.
            custom_headers: Additional HTTP headers as dict.
            logger_instance: Optional logger instance for logging.
            thinking_enabled: Whether to enable extended thinking mode.
        """
        self.api_key = api_key
        self.base_url = base_url.rstrip('/')
        self.model = model
        self.provider = provider
        self.thinking_enabled = thinking_enabled
        self.previous_response_id = None
        self.last_response_id: Optional[str] = None
        # Provider-reported prompt token count from the most recent response;
        # drives the token-based context budget (0 until the first response).
        self.last_prompt_tokens: int = 0
        self.last_finish_reason: Optional[str] = None
        self._summary: Optional[Dict[str, Any]] = None  # message left by the last compact()

        self.input_history: List[Dict[str, Any]] = []
        self._logged_messages: List[Dict[str, Any]] = []  # history at the last logged request
        self._logged_settings: Dict[str, Any] = {}
        self.response_ids: List[str] = []

        # Store logger instance
        self.logger_instance = logger_instance
        self.on_text = None  # called with each piece of answer text as it streams
        self.on_notice = None  # called with a line to show the user

        # Parse custom headers from environment variable and parameter
        headers_env = os.getenv('AI_CUSTOM_HEADERS')
        env_headers = parse_custom_headers(headers_env)
        param_headers = custom_headers or {}
        # Merge: environment headers take precedence over parameter headers (but both override defaults)
        merged_headers = {
            "HTTP-Referer": "https://github.com/yuanzhanghu/autotask-agent",
            "X-Title": "autotask",
            "User-Agent": "autotask/1.0",
        }
        # OpenCode Go requires clients to identify themselves and to send a
        # stable session ID per conversation (400 MissingSessionID otherwise).
        self.is_opencode = "opencode.ai" in self.base_url.lower()
        self.session_id = str(uuid.uuid4())
        if self.is_opencode:
            merged_headers = {"User-Agent": "autotask/1.0"}
        merged_headers.update(param_headers)
        merged_headers.update(env_headers)  # environment overrides
        if logger_instance:
            logger_instance.logger.info(f"default_headers: {merged_headers}")

        # Initialize OpenAI client
        client_kwargs = dict(
            api_key=api_key,
            base_url=base_url,
            default_headers=merged_headers,
        )
        # Opt-in request timeout / retries via env (unset => SDK defaults, so
        # other projects are unaffected). Useful when an upstream stalls a
        # non-streaming long generation: the call fails at the timeout and the
        # SDK auto-retries instead of hanging forever.
        _ai_timeout = os.getenv("AI_TIMEOUT")
        if _ai_timeout:
            client_kwargs["timeout"] = float(_ai_timeout)
            client_kwargs["max_retries"] = int(os.getenv("AI_MAX_RETRIES", "3"))
        self.client = openai.OpenAI(**client_kwargs)

        # Tools definition
        self.tools = tools if tools is not None else self.DEFAULT_TOOLS.copy()
        self.system_message = system_message if system_message is not None else self.DEFAULT_SYSTEM_MESSAGE

    def _log_request(self, kwargs: Dict[str, Any]):
        """Log what this request adds: messages not sent before, and settings
        that changed. The full conversation would be rewritten every turn."""
        settings = {k: v for k, v in kwargs.items() if k != "messages"}
        entry = {k: v for k, v in settings.items() if self._logged_settings.get(k) != v}
        seen = {id(m) for m in self._logged_messages}
        entry["new_messages"] = [m for m in kwargs["messages"] if id(m) not in seen]
        self._logged_messages = list(kwargs["messages"])
        self._logged_settings = settings
        self.logger_instance.logger.debug(
            f"AI API Request ({len(kwargs['messages'])} messages, new ones and changed settings below):\n"
            f"{json.dumps(entry, indent=2)}")

    def supports_images(self) -> Optional[bool]:
        """Whether the provider's /models listing says the model accepts images.
        None when it doesn't say: request failed, model not listed, or no
        modality fields."""
        try:
            models = self.client.models.list(
                timeout=10, extra_headers={"x-opencode-session": self.session_id})
            for m in models:
                if m.id != self.model:
                    continue
                info = m.model_dump()
                modalities = ((info.get("architecture") or {}).get("input_modalities")  # OpenRouter
                              or (info.get("modalities") or {}).get("input"))  # OpenCode
                if not modalities:
                    return None
                return any(x.startswith("image") for x in modalities)
        except Exception as e:
            if self.logger_instance:
                self.logger_instance.logger.debug(f"Model modality lookup failed: {e}")
        return None

    def set_tools(self, tools: List[Dict]):
        """Dynamically update the tools available to the AI."""
        self.tools = tools

    def set_system_message(self, system_message: str):
        """Dynamically update the system message."""
        self.system_message = system_message

    def clear_history(self):
        """Clear input history (conversation)."""
        self.input_history = []

    def send_initial_context(self, context_json: str):
        """
        Appends initial context to the agent's input history.

        The system message holds only the static system prompt — it is byte-stable
        across runs/iterations so prompt-prefix caches (e.g. DeepSeek, Anthropic
        ephemeral cache) can hit. Per-run variable data (workdir, AUTOTASK.md
        content) goes into a separate following user message.

        Args:
            context_json (str): JSON string containing project configs.
        """
        self.session_id = str(uuid.uuid4())  # new conversation
        if not self.input_history:
            self.last_prompt_tokens = 0
        self.input_history.append({"role": "system", "content": self.system_message})
        self.input_history.append({
            "role": "user",
            "content": (
                "Follow the project config below. Keys you may see:\n"
                "- `workdir`: your working directory.\n"
                "- `autotask_md_global` / `autotask_md`: house rules (global + project). "
                "Read both; the project file layers on top of the global one.\n"
                "- `interactive_session`: how to work with the user watching. Present only in interactive mode.\n"
                "- `skills_index`: reusable skill playbooks. To use one, read its SKILL.md body, then follow it. "
                "If you solve something general-purpose worth reusing, write or update a SKILL.md.\n"
                "- `memory_index`: persistent facts (user, feedback, project, reference). "
                "Read a body when its description looks relevant. "
                "When you learn something surprising or non-obvious that future sessions should know, capture it as a memory.\n"
                f"Where to save them (`<root>` is `{os.path.expanduser('~/.autotask')}` for what applies to every project; otherwise the nearest "
                "existing `.autotask/` in workdir or its parents below the home directory, else create `<workdir>/.autotask`):\n"
                "- Skill: `<root>/skills/<name>/SKILL.md`. Memory: `<root>/memory/<name>.md`.\n"
                "- Both start with frontmatter between `---` lines: `name` (same as the skill directory or memory file name; "
                "lowercase letters, digits, `-`, `_`; max 40 characters for skills, 60 for memories) and a one-line `description` "
                "(max 120 characters for skills, 150 for memories). Memories also need `type`: user, feedback, project or reference.\n"
                "Update an existing entry rather than adding a near-duplicate. Changes load on the next run.\n"
                f"\nProject configs: {context_json}"
            ),
        })

    def _stream_completion(self, **kwargs) -> Dict[str, Any]:
        """Stream a chat completion and reconstruct a non-streaming-shaped
        response dict ({id, choices:[{message:{role,content,tool_calls,
        reasoning_content}}], usage}). Streaming avoids the upstream stall some
        backends exhibit when buffering a long non-streamed generation."""
        stream = self.client.chat.completions.create(**kwargs)
        api_id = None
        finish_reason = None
        role = "assistant"
        content_parts: List[str] = []
        reasoning_parts: List[str] = []
        tool_calls_acc: Dict[int, Dict[str, Any]] = {}
        order: List[int] = []
        usage_obj = None
        error = None
        reasoning_summary = None
        for chunk in stream:
            if getattr(chunk, "id", None):
                api_id = chunk.id
            if getattr(chunk, "usage", None) is not None:
                usage_obj = chunk.usage
            # OpenRouter (and some other gateways) stream API failures as a data
            # chunk carrying an `error` field rather than raising; surface it so
            # send_message_and_run's error branch isn't silently bypassed.
            if getattr(chunk, "error", None):
                error = chunk.error
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            ch0 = choices[0]
            if getattr(ch0, "finish_reason", None):
                finish_reason = ch0.finish_reason
            delta = getattr(ch0, "delta", None)
            if delta is None:
                continue
            if getattr(delta, "role", None):
                role = delta.role
            if getattr(delta, "content", None):
                content_parts.append(delta.content)
                if self.on_text:
                    self.on_text(delta.content)
            if getattr(delta, "reasoning_content", None):
                reasoning_parts.append(delta.reasoning_content)
            rs = getattr(delta, "reasoning", None)
            if isinstance(rs, dict) and rs.get("summary"):
                reasoning_summary = rs["summary"]
            for tc in (getattr(delta, "tool_calls", None) or []):
                idx = getattr(tc, "index", 0) or 0
                if idx not in tool_calls_acc:
                    tool_calls_acc[idx] = {"id": None, "type": "function",
                                           "function": {"name": "", "arguments": ""}}
                    order.append(idx)
                slot = tool_calls_acc[idx]
                if getattr(tc, "id", None):
                    slot["id"] = tc.id
                fn = getattr(tc, "function", None)
                if fn is not None:
                    if getattr(fn, "name", None):
                        slot["function"]["name"] = fn.name
                    if getattr(fn, "arguments", None):
                        slot["function"]["arguments"] += fn.arguments
        message: Dict[str, Any] = {"role": role, "content": "".join(content_parts)}
        if reasoning_parts:
            message["reasoning_content"] = "".join(reasoning_parts)
        if reasoning_summary:
            message["reasoning"] = {"summary": reasoning_summary}
        if order:
            message["tool_calls"] = [tool_calls_acc[i] for i in order]
        usage_dict: Dict[str, Any] = {}
        if usage_obj is not None:
            try:
                usage_dict = usage_obj.model_dump()
            except Exception:
                usage_dict = {"prompt_tokens": getattr(usage_obj, "prompt_tokens", 0),
                              "completion_tokens": getattr(usage_obj, "completion_tokens", 0)}
        result: Dict[str, Any] = {"id": api_id,
                                  "choices": [{"message": message, "finish_reason": finish_reason}],
                                  "usage": usage_dict}
        if error is not None:
            result["error"] = error
        return result

    def get_context_bytes(self) -> int:
        return len(json.dumps(self.input_history, ensure_ascii=False).encode("utf-8"))

    def get_context_tokens(self) -> int:
        """Best-effort token count of the current conversation history, used for
        the context budget. Prefers the provider's own prompt_tokens from the
        most recent response (its exact tokenizer); before any response — or if
        the provider omits usage — falls back to a ~4 bytes/token estimate so the
        cap still engages."""
        if self.last_prompt_tokens > 0:
            return self.last_prompt_tokens
        return self.get_context_bytes() // 4

    def get_last_assistant_text(self) -> str:
        for item in reversed(self.input_history):
            if item.get("role") == "assistant":
                return (item.get("content") or "").strip()
        return ""

    def send_message_and_run(self, message: str, include_tools: bool = True) -> List[ToolCall]:
        if message.strip():
            self.input_history.append({"role": "user", "content": message.strip()})

        kwargs = {
            "model": self.model,
            "messages": self.input_history,
            "max_tokens": self.DEFAULT_MAX_TOKENS,
        }

        if self.is_opencode:
            kwargs["extra_headers"] = {"x-opencode-session": self.session_id}

        extra_body: Dict[str, Any] = {}
        if self.thinking_enabled:
            # MiniMax rejects thinking.type "enabled" (allowed: adaptive,
            # disabled); Anthropic/OpenRouter use "enabled".
            thinking_type = "adaptive" if "minimax" in self.base_url.lower() else "enabled"
            extra_body["thinking"] = {"type": thinking_type}
            # Also send reasoning_effort=high at top level for OpenAI-compatible
            # backends (e.g. litellm + vllm). litellm injects reasoning_effort
            # =minimal as its default when it sees a reasoning hint, and vllm
            # only accepts low|medium|high — sending high explicitly overrides.
            kwargs["reasoning_effort"] = "high"
        elif os.getenv("AI_NO_REASONING") == "1":
            # Opt-in hard-off: --no-thinking still lets MiniMax default to heavy
            # reasoning; set AI_NO_REASONING=1 to actually disable it (faster but
            # lower quality on tic/length cleanup). Default keeps reasoning on.
            if "minimax" in self.base_url.lower():
                extra_body["thinking"] = {"type": "disabled"}

        if self.provider and 'openrouter' in self.base_url.lower():
            provider_order = self.provider.split(',') if not isinstance(self.provider, list) else self.provider
            extra_body["provider"] = {"order": provider_order, "allow_fallbacks": False}

        if include_tools:
            kwargs["tools"] = self.tools
            kwargs["tool_choice"] = "auto"

        if extra_body:
            kwargs["extra_body"] = extra_body

        if self.logger_instance:
            self._log_request(kwargs)

        try:
            kwargs["stream"] = True
            kwargs["stream_options"] = {"include_usage": True}
            # Retry a transient 429 / server-overload IN PLACE so a brief overload
            # doesn't end the agent session (autotask otherwise returns no tool
            # calls, which the orchestrator reads as "done"). A real quota error
            # (AccountQuotaExceeded) is NOT retried here — it propagates so the
            # outer loop can fail over to the other plan.
            resp_json = None
            _attempt = 0
            while True:
                try:
                    resp_json = self._stream_completion(**kwargs)
                    _err = resp_json.get("error") if isinstance(resp_json, dict) else None
                    _retryable = bool(_err) and _is_transient_overload(_err)
                except Exception as _call_err:
                    if _is_transient_overload(_call_err) and _attempt < self.RATELIMIT_MAX_RETRIES:
                        _attempt += 1
                        if self.logger_instance:
                            self.logger_instance.logger.warning(
                                f"Transient 429/overload (attempt {_attempt}/{self.RATELIMIT_MAX_RETRIES}); "
                                f"retrying same request in {self.RATELIMIT_WAIT_SECONDS}s: {str(_call_err)[:200]}"
                            )
                        time.sleep(self.RATELIMIT_WAIT_SECONDS)
                        continue
                    raise
                if _retryable and _attempt < self.RATELIMIT_MAX_RETRIES:
                    _attempt += 1
                    if self.logger_instance:
                        self.logger_instance.logger.warning(
                            f"Transient 429/overload (attempt {_attempt}/{self.RATELIMIT_MAX_RETRIES}); "
                            f"retrying same request in {self.RATELIMIT_WAIT_SECONDS}s: {str(_err)[:200]}"
                        )
                    time.sleep(self.RATELIMIT_WAIT_SECONDS)
                    continue
                break
            usage = resp_json.get("usage") or {}
            prompt = usage.get("prompt_tokens", 0)
            if prompt:
                self.last_prompt_tokens = prompt
            if self.logger_instance:
                self.logger_instance.logger.debug(f"AI API Response:\n{json.dumps(resp_json, indent=2)}")
                if usage:
                    completion = usage.get("completion_tokens", 0)
                    hit = usage.get("prompt_cache_hit_tokens")
                    miss = usage.get("prompt_cache_miss_tokens")
                    if hit is None:
                        details = usage.get("prompt_tokens_details") or {}
                        hit = details.get("cached_tokens") or 0  # null when nothing was cached
                        miss = max(prompt - (hit or 0), 0)
                    hit_pct = (hit / prompt * 100) if prompt else 0
                    self.logger_instance.logger.info(
                        f"[USAGE] prompt={prompt} completion={completion} "
                        f"cache_hit={hit} cache_miss={miss} hit_rate={hit_pct:.1f}%"
                    )

            if resp_json.get("error"):
                if self.logger_instance:
                    self.logger_instance.logger.error(f"API error: {resp_json}")
                raise ValueError("API call failed")

            api_id = resp_json.get("id")
            if api_id:
                self.last_response_id = api_id
                self.previous_response_id = api_id

            choices = resp_json.get("choices", [])
            if not choices:
                return []

            self.last_finish_reason = choices[0].get("finish_reason")
            assistant_message = choices[0].get("message", {})
            self.input_history.append(assistant_message)

            tool_calls: List[ToolCall] = []
            api_tool_calls = assistant_message.get("tool_calls")
            if not api_tool_calls:
                api_tool_calls = []
            for tc in api_tool_calls:
                if tc.get("type") == "function":
                    func = tc.get("function", {})
                    func_name = func.get("name", "")
                    args_str = func.get("arguments", "{}")
                    tc_id = tc.get("id", "")
                    try:
                        args = json.loads(args_str)
                        tool_calls.append(ToolCall(id=tc_id, type=func_name, args=args))
                    except json.JSONDecodeError:
                        try:
                            args = ast.literal_eval(args_str)
                            tool_calls.append(ToolCall(id=tc_id, type=func_name, args=args))
                            if self.logger_instance:
                                self.logger_instance.logger.warning(f"Used ast.literal_eval for tool call '{tc_id}' due to JSON parsing issues")
                        except Exception as e2:
                            if self.logger_instance:
                                self.logger_instance.logger.error(f"Invalid JSON in tool call '{tc_id}': {args_str[:300]}... Error: {e2}")
                            args = {"__error": True, "__raw_args": args_str[:500]}
                            tool_calls.append(ToolCall(id=tc_id, type=func_name, args=args))
            assistant_text = assistant_message.get("content", "") or ""
            reasoning_content = assistant_message.get("reasoning_content", None)
            reasoning_summary = None
            if assistant_message.get("reasoning") and isinstance(assistant_message.get("reasoning"), dict):
                reasoning_summary = assistant_message["reasoning"].get("summary")

            if reasoning_content:
                if self.logger_instance:
                    self.logger_instance.logger.info(f"Reasoning content: {reasoning_content[:500]}{'...' if len(reasoning_content) > 500 else ''}")
            if reasoning_summary:
                if self.logger_instance:
                    self.logger_instance.logger.info(f"Reasoning summary: {reasoning_summary}")
            if self.logger_instance:
                self.logger_instance.logger.info(f"Assistant: {assistant_text}")

            if tool_calls:
                write_file_count = sum(1 for tc in tool_calls if tc.type == 'write_file')
                if write_file_count > 1:
                    if self.logger_instance:
                        self.logger_instance.logger.info(f"Multiple write_file calls detected: {write_file_count} files will be modified")
                tool_calls_str = '\n'.join(summarize_tool_call(tc.type, tc.args) for tc in tool_calls)
            else:
                tool_calls_str = 'None'
            if self.logger_instance:
                self.logger_instance.logger.info(f"Tool calls:\n{tool_calls_str}")
            return tool_calls

        except Exception as e:
            if self.logger_instance:
                self.logger_instance.logger.error(f"API call failed: {e}")
            return []

    def final_answer(self) -> Optional[Dict[str, Any]]:
        """The model's answer if the conversation ends with one. None while
        work is unfinished, which includes a turn ended by an API error."""
        last = self.input_history[-1] if self.input_history else {}
        return last if last.get("role") == "assistant" and not last.get("tool_calls") else None

    def compact(self, mid_turn: bool = False) -> bool:
        """Replace the conversation with a summary written by the model. Keeps
        the system prompt, project config, the user's messages and the final
        answer, which the user may be about to reply to, word for word.
        If no summary comes back, the conversation is left as it was."""
        self.close_open_tool_calls()
        history, on_text, answer = self.input_history, self.on_text, self.final_answer()
        tokens = self.get_context_tokens()
        self._notice(f"Compacting the conversation ({tokens:,} tokens)...")
        self.input_history = list(history)
        self.on_text = None
        try:
            # Same messages and tools as a normal request, so the provider's
            # prompt cache covers them.
            tool_calls = self.send_message_and_run(COMPACT_PROMPT)
            reply = self.input_history[-1]
        finally:
            self.input_history, self.on_text = history, on_text
        summary = (reply.get("content") or "").strip() if reply.get("role") == "assistant" else ""
        if tool_calls or not summary or self.last_finish_reason == "length":
            self._notice("Compacting failed; the conversation is unchanged.")
            return False
        user_messages = [
            m for m in history[2:]
            if m.get("role") == "user" and isinstance(m.get("content"), str)
            and m is not self._summary and not m["content"].startswith(self.BUDGET_TAG)
        ]
        self._summary = {
            "role": "user",
            "content": (
                "[SUMMARY] The conversation so far was replaced by the summary below, which you wrote. "
                "The user's messages above are the originals; the summary says which are already dealt with. "
                + ("Continue the unfinished work now." if mid_turn else "Wait for the user's next message.")
                + " Read a file again before editing it.\n\n" + summary
            ),
        }
        self.input_history = history[:2] + user_messages + [self._summary] + ([answer] if answer else [])
        self.last_prompt_tokens = 0  # unknown until the next response
        self._notice(f"Compacted to about {self.get_context_tokens():,} tokens.")
        return True

    def _notice(self, text: str):
        if self.logger_instance:
            self.logger_instance.logger.info(text)
        if self.on_notice:
            self.on_notice(text)

    def submit_tool_outputs(self, tool_outputs: List[Dict[str, Any]]):
        image_parts: List[Dict[str, Any]] = []
        for out in tool_outputs:
            tool_msg = {
                "role": "tool",
                "tool_call_id": out['tool_call_id'],
                "content": out['output']
            }
            self.input_history.append(tool_msg)
            if out.get('image_parts'):
                image_parts.extend(out['image_parts'])
            try:
                json.loads(out['output'])
            except json.JSONDecodeError:
                if self.logger_instance:
                    log_tool_execution(f"Submitted tool output for {out['tool_call_id']}", {'status': 'unknown', 'message': 'Non-JSON output', 'output': out['output'][:500]}, self.logger_instance)
            except Exception as e:
                if self.logger_instance:
                    self.logger_instance.logger.error(f"Error logging tool output for {out['tool_call_id']}: {e}")
        # Tool-role messages can't carry images on OpenAI-compatible APIs, so any
        # images produced this turn (e.g. by view_image) are appended as a single
        # user message with image_url content parts for the model to view next turn.
        if image_parts:
            self.input_history.append({
                "role": "user",
                "content": [{"type": "text", "text": "Image(s) attached from the preceding tool call(s):"}] + image_parts,
            })
            if self.logger_instance:
                self.logger_instance.logger.info(f"Attached {len(image_parts)} image(s) to conversation for viewing")
        self.append_context_status()

    def close_open_tool_calls(self):
        """Answer tool calls left without a result by an interrupt. The API
        rejects every later request while one is unanswered."""
        answered = {m.get("tool_call_id") for m in self.input_history if m.get("role") == "tool"}
        for i in range(len(self.input_history) - 1, -1, -1):
            calls = self.input_history[i].get("tool_calls")
            if not calls:
                continue
            missing = [tc["id"] for tc in calls if tc["id"] not in answered]
            self.input_history[i + 1:i + 1] = [{
                "role": "tool",
                "tool_call_id": call_id,
                "content": json.dumps({"status": "error", "message": "Interrupted by the user; it may have run partly or completely"}),
            } for call_id in missing]
            return

    def append_context_status(self):
        """Append a single, replace-in-place [BUDGET] user message reporting
        current context tokens against CONTEXT_BUDGET_TOKENS. Prior [BUDGET]
        messages are stripped first so history does not accumulate.

        Role is `user` (not `system`) because DeepSeek's prompt-prefix cache
        is zeroed by mid-conversation system messages — empirically a system
        message inserted after a tool result drops cache_hit_tokens to 0 on
        the next request. user role does not have that effect.
        """
        self.input_history = [
            m for m in self.input_history
            if not (
                m.get("role") in ("system", "user")
                and isinstance(m.get("content"), str)
                and m["content"].startswith(self.BUDGET_TAG)
            )
        ]
        used = self.get_context_tokens()
        cap = self.CONTEXT_BUDGET_TOKENS
        pct = (used / cap * 100) if cap else 0.0
        self.input_history.append({
            "role": "user",
            "content": f"{self.BUDGET_TAG} Context: {used:,} / {cap:,} tokens ({pct:.1f}%). On hit, the loop terminates."
        })
    def export_thread_to_report(self, report_path: str = '/tmp/autotask/report.md'):
        if not self.input_history:
            return {"status": "error", "message": "No messages"}

        report_content = "# Autotask Conversation Report\n\n"
        for item in self.input_history:
            role = item.get("role", "unknown").upper()
            if role == "SYSTEM":
                content = item.get("content", "")
            elif role == "USER":
                content = item.get("content", "")
                if isinstance(content, list):
                    # Multimodal user message (e.g. view_image): render text parts
                    # verbatim and collapse images to a placeholder so the report
                    # isn't flooded with base64.
                    rendered = []
                    for part in content:
                        if isinstance(part, dict) and part.get("type") == "image_url":
                            url = (part.get("image_url") or {}).get("url", "")
                            rendered.append(f"[image: {url[:64]}{'...' if len(url) > 64 else ''}]")
                        elif isinstance(part, dict) and part.get("type") == "text":
                            rendered.append(part.get("text", ""))
                        else:
                            rendered.append(str(part))
                    content = "\n".join(rendered)
            elif role == "ASSISTANT":
                content = item.get("content", "") or ""
                if item.get("tool_calls"):
                    content += "\n\nTool calls:\n" + json.dumps(item.get("tool_calls"), indent=2, ensure_ascii=False)
                if item.get("reasoning_summary"):
                    content += f"\n\nReasoning summary:\n{item.get('reasoning_summary')}"
            elif role == "TOOL":
                content = f"Tool call id: {item.get('tool_call_id', '')}\n\n{item.get('content', '')}"
            else:
                content = json.dumps(item, ensure_ascii=False, indent=2)

            report_content += f"## {role}\n\n{content}\n\n---\n\n"

        os.makedirs(os.path.dirname(report_path), exist_ok=True)
        with open(report_path, "w") as f:
            f.write(report_content)
        return {"status": "success", "report_path": report_path}