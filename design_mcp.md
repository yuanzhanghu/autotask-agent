# Playwright MCP Integration — Design (Final)

> Not implemented. Written when agents were stored in SQLite; `StateManager` and
> `agent_config.py` no longer exist, so MCP settings would now belong in agent files.

## Overview

This document specifies how to add Model Context Protocol (MCP) support to
`autotask`, with Playwright MCP (`@playwright/mcp`) as the first and reference
implementation. The integration exposes each MCP-server tool as a regular
autotask tool (registered into `ToolLoader.tool_registry`) using a
`mcp__<server>__<tool>` naming convention so the existing orchestrator loop,
write-file merge, logging, sub-agent and interactive REPL paths all work
unchanged. The MCP server is a stdio JSON-RPC subprocess managed by an
`MCPRegistry` that lives for the orchestrator's lifetime, started lazily but
prewarmed in parallel with the model's first turn so the human never observes
the npx cold-start.

## Goals

- Let the model drive a real browser through Playwright MCP without changing
  the existing tool-call protocol (`{"type":"function","function":{...}}`).
- Be transparent to every existing tool (`shell`, `write_file`, `read_file`,
  `plan`, `sub_agent`, etc.) — registration is additive.
- Schemas available **instantly** at orchestrator startup (no waiting for
  `npx`) via a checked-in static snapshot, with live reconciliation when the
  subprocess finishes initializing.
- Robust failure semantics: server crash, hang, missing `npx`, schema drift,
  isError — all surface as `{"status":"error", ...}` to the model with an
  actionable message; never silently hang.
- Clean process teardown on normal exit, on `SIGINT` (already handled), on
  `SIGTERM`, and on `atexit`. No orphan `node`/Chromium processes.

## Non-goals

- Vision passthrough (model receiving browser screenshots as inline images).
  Screenshots are saved to disk; the model reads via `read_file`/`shell`.
- Persistent Chromium profile (`--user-data-dir`). Default is ephemeral.
- Parallel/concurrent MCP calls. Calls are serialized per server.
- Auto-restart of a dead MCP server with backoff.
- `--mcp-only` mode (run only MCP tools, disable native tools).
- Windows. Implementation uses POSIX-only `os.killpg`.
- Other MCP servers (filesystem MCP, git MCP, etc.). Out of scope but the
  design is server-agnostic.

## 1. Architecture Overview

```
autotask_new.py
   |
   v
TaskOrchestrator.__init__         tools/sub_agent.py
   |                                       |
   +-- StateManager                        +-- (recursively builds a new
   +-- ToolLoader.load_all_tools()             TaskOrchestrator with its
   +-- if agent.mcp_servers and not --no-mcp:  own MCPRegistry)
   |     MCPRegistry(...)
   |       .seed_from_snapshots()           # instant schemas
   |       .register_external_tools(loader) # added to tool_registry
   |       .prewarm_async()                 # background subprocess start
   +-- AIHandler(tools = loader.get_tool_schemas(enabled_tools))
   +-- ToolExecutor(tool_loader=loader, ...)

ToolExecutor.execute_tools()
   -> tool_func = tool_loader.get_tool("mcp__playwright__browser_navigate")
   -> tool_func(args, context)              # wrapper registered by MCPRegistry
        -> MCPRegistry.call("playwright", "browser_navigate", args)
             -> _ready["playwright"].wait(timeout=init_timeout+5)
             -> MCPClient.call(name, args, timeout=...)
             -> translate_result(mcp_result, scratch_dir) -> tool result dict
```

The orchestrator continues to think it's dispatching to a Python tool with
`schema` + `execute`. The wrappers registered by `MCPRegistry` simply call
into the registry, which owns the live `MCPClient` instances.

### File/module map

| Path                                      | Status   | Purpose                                         |
|-------------------------------------------|----------|-------------------------------------------------|
| `modules/mcp_client.py`                   | NEW      | `MCPClient` stdio JSON-RPC framing client       |
| `modules/mcp_registry.py`                 | NEW      | `MCPRegistry` lifecycle + tool wrappers         |
| `modules/mcp_errors.py`                   | NEW      | Exception hierarchy                             |
| `modules/mcp_defaults.py`                 | NEW      | `DEFAULT_MCP_SERVERS` dict (playwright, ...)    |
| `modules/mcp_snapshots/playwright.json`   | NEW      | Pinned MCP `tools/list` snapshot (checked in)   |
| `modules/tool_loader.py`                  | MOD      | `+register_external_tools()`                    |
| `modules/task_orchestrator.py`            | MOD      | Wire MCPRegistry; cleanup ordering              |
| `autotask_new.py`                         | MOD      | `--no-mcp` flag                                 |
| `agent_config.py`                         | MOD      | Subcommands `agent` / `mcp` with compat shim    |
| `AUTOTASK.md`                             | MOD      | Browser tools section                           |
| `requirements.txt`                        | MOD      | Note: Node 18+ required for MCP                 |
| `unit_tests/unit/test_mcp_client.py`      | NEW      | MCPClient framing/dead/timeout/init tests       |
| `unit_tests/unit/test_mcp_registry.py`    | NEW      | Registration, naming, sanitize, reconcile       |
| `unit_tests/unit/test_mcp_translate.py`   | NEW      | Result translation (text/image/resource/error)  |

## 2. MCP Client (`modules/mcp_client.py`)

Stdio JSON-RPC client. Two daemon threads (reader, stderr-drain) per server.
All writes go through `_stdin_lock`. Frame format is `Content-Length` headers
with a newline-delimited JSON fallback for servers that emit bare lines.

### Class sketch

```python
class MCPClient:
    """One MCP server subprocess. Thread-safe writes; single reader thread."""

    def __init__(self, name: str, command: str, args: list[str],
                 env: dict[str, str], cwd: str | None,
                 logger, init_timeout: float = 15.0):
        self.name = name
        self.command = command
        self.args = args
        self.env = {**os.environ, **(env or {})}
        self.cwd = cwd
        self.logger = logger
        self.init_timeout = init_timeout

        self._proc: subprocess.Popen | None = None
        self._stdin_lock = threading.Lock()
        self._reader_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None
        self._stderr_tail = collections.deque(maxlen=8192)  # 8 KB rolling
        self._next_id = itertools.count(1)
        self._pending: dict[int, queue.Queue] = {}          # id -> 1-slot queue
        self._pending_lock = threading.Lock()
        self._dead: MCPError | None = None                  # sticky, set on death
        self._initialized = False

    # ---- lifecycle ----
    def start(self) -> None:
        """Launch subprocess, start threads, send `initialize`. Raises on failure."""
        # Pre-flight: check command exists (shutil.which) -> raise FileNotFoundError
        # (caller converts to WARNING + disable for that server)
        if not shutil.which(self.command):
            raise FileNotFoundError(f"{self.command!r} not found on PATH")

        self._proc = subprocess.Popen(
            [self.command, *self.args],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=self.env, cwd=self.cwd,
            start_new_session=True,   # so killpg can take down node+chromium
            bufsize=0,
        )
        self._reader_thread = threading.Thread(target=self._reader, daemon=True,
                                               name=f"mcp-rd-{self.name}")
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True,
                                               name=f"mcp-er-{self.name}")
        self._reader_thread.start()
        self._stderr_thread.start()

        # MCP initialize handshake
        self._request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "autotask", "version": "2.6.x"},
        }, timeout=self.init_timeout)
        # 'initialized' is a notification, no id, no response expected
        self._notify("notifications/initialized", {})
        self._initialized = True

    def list_tools(self, timeout: float = 10.0) -> list[dict]:
        result = self._request("tools/list", {}, timeout=timeout)
        return result.get("tools", [])

    def call(self, tool_name: str, arguments: dict, timeout: float = 60.0) -> dict:
        effective = min(max(timeout, 1.0), 300.0)
        return self._request("tools/call",
                             {"name": tool_name, "arguments": arguments},
                             timeout=effective)

    def stop(self, grace: float = 3.0) -> None:
        """Best-effort teardown: close stdin -> wait -> killpg SIGTERM -> wait
        -> killpg SIGKILL -> join threads. Idempotent."""
        proc = self._proc
        if proc is None:
            return
        # Cancel all pending requests
        with self._pending_lock:
            for q in self._pending.values():
                q.put(MCPServerDeadError(f"{self.name}: shutting down"))
            self._pending.clear()
        try:
            with self._stdin_lock:
                try: proc.stdin.close()
                except Exception: pass
            try: proc.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                try: os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except (ProcessLookupError, PermissionError): pass
                try: proc.wait(timeout=grace)
                except subprocess.TimeoutExpired:
                    try: os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    except (ProcessLookupError, PermissionError): pass
                    try: proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired: pass
        finally:
            for t in (self._reader_thread, self._stderr_thread):
                if t and t.is_alive():
                    t.join(timeout=1.0)
            self._proc = None

    # ---- internals ----
    def _request(self, method: str, params: dict, timeout: float) -> dict:
        if self._dead is not None:
            raise self._dead
        rid = next(self._next_id)
        slot: queue.Queue = queue.Queue(maxsize=1)
        with self._pending_lock:
            self._pending[rid] = slot
        payload = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}
        self._write(payload)
        try:
            item = slot.get(timeout=timeout)
        except queue.Empty:
            with self._pending_lock:
                self._pending.pop(rid, None)
            raise MCPTimeoutError(f"{self.name}/{method} timed out after {timeout:.1f}s")
        if isinstance(item, BaseException):
            raise item
        if "error" in item:
            err = item["error"]
            raise MCPError(f"{self.name}/{method} RPC error: "
                           f"{err.get('code')} {err.get('message')}")
        return item.get("result", {})

    def _notify(self, method: str, params: dict) -> None:
        self._write({"jsonrpc": "2.0", "method": method, "params": params})

    def _write(self, payload: dict) -> None:
        if self._dead is not None: raise self._dead
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        frame = b"Content-Length: " + str(len(data)).encode() + b"\r\n\r\n" + data
        with self._stdin_lock:
            try:
                self._proc.stdin.write(frame)
                self._proc.stdin.flush()
            except (BrokenPipeError, OSError) as e:
                self._mark_dead(MCPServerDeadError(
                    f"{self.name}: stdin closed: {e}; stderr tail: "
                    f"{bytes(self._stderr_tail).decode('utf-8','replace')[-512:]}"
                ))
                raise self._dead

    def _reader(self) -> None:
        """Read Content-Length framed JSON; fall back to one-message-per-line."""
        buf = b""
        try:
            while True:
                # Try header parse first
                # ... read until \r\n\r\n header found, parse Content-Length,
                #     read N bytes, json.loads
                # If first byte is '{' and no header arrives within a few reads,
                # treat as newline-delimited mode.
                msg = self._read_one_message(buf)
                if msg is None: break
                self._dispatch(msg)
        except Exception as e:
            self._mark_dead(MCPServerDeadError(
                f"{self.name}: reader died: {e}; stderr tail: "
                f"{bytes(self._stderr_tail).decode('utf-8','replace')[-512:]}"
            ))

    def _dispatch(self, msg: dict) -> None:
        rid = msg.get("id")
        if rid is None:
            # Notification: log at DEBUG, no routing
            self.logger.debug(f"mcp[{self.name}] notification: {msg.get('method')}")
            return
        with self._pending_lock:
            slot = self._pending.pop(rid, None)
        if slot is not None:
            slot.put(msg)

    def _drain_stderr(self) -> None:
        for line in iter(self._proc.stderr.readline, b""):
            self._stderr_tail.extend(line)
            self.logger.debug(f"mcp[{self.name}] stderr: {line.decode('utf-8','replace').rstrip()}")

    def _mark_dead(self, exc: MCPError) -> None:
        if self._dead is None:
            self._dead = exc
            self.logger.warning(str(exc))
        with self._pending_lock:
            for q in self._pending.values():
                try: q.put(exc, block=False)
                except queue.Full: pass
            self._pending.clear()
```

### Notes

- `start_new_session=True` puts node and any Chromium it spawns in a single
  process group rooted at the node PID, so `killpg` on `getpgid(proc.pid)`
  reliably reaps the whole tree.
- `bufsize=0` is required so framed writes hit the pipe immediately.
- A single reader thread + per-request `queue.Queue` slot is the simplest
  correct dispatch. Once any thread dies, `_dead` is sticky and every
  subsequent `_request`/`_write` raises immediately.
- `_stderr_tail` is an 8 KB rolling deque so any death message includes the
  last bit of server stderr — invaluable for diagnosing npx network failures.

## 3. MCP Registry (`modules/mcp_registry.py`)

Owns the dict `{server_name: MCPClient}`, the per-server `_ready` Events, the
scratch directories for saved files, and the tool wrappers that get registered
into `ToolLoader.tool_registry`.

### Class sketch

```python
# Module-level: weak-set of live registries for atexit/signal fallback cleanup.
_LIVE_REGISTRIES: "weakref.WeakSet[MCPRegistry]" = weakref.WeakSet()
_SIGNAL_HOOKS_INSTALLED = False
_PREV_SIGTERM_HANDLER = None

def _install_signal_hooks_once():
    """Install atexit + SIGTERM handlers exactly once, on the main thread.
    Idempotent; safe to call from any MCPRegistry __init__."""
    global _SIGNAL_HOOKS_INSTALLED, _PREV_SIGTERM_HANDLER
    if _SIGNAL_HOOKS_INSTALLED:
        return
    atexit.register(_atexit_cleanup)
    if threading.current_thread() is threading.main_thread():
        try:
            _PREV_SIGTERM_HANDLER = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGTERM, _sigterm_cleanup)
        except (ValueError, OSError):
            # Not main thread or restricted env; atexit still covers normal exit.
            pass
    _SIGNAL_HOOKS_INSTALLED = True

def _atexit_cleanup():
    for reg in list(_LIVE_REGISTRIES):
        try: reg.stop_all(grace=1.5)
        except Exception: pass

def _sigterm_cleanup(signum, frame):
    for reg in list(_LIVE_REGISTRIES):
        try: reg.stop_all(grace=1.5)
        except Exception: pass
    # Chain to previous handler (often SIG_DFL) so the process actually exits.
    prev = _PREV_SIGTERM_HANDLER
    if callable(prev): prev(signum, frame)
    else: os._exit(143)


class MCPRegistry:
    def __init__(self, server_configs: dict, workdir: str, logger,
                 snapshots_dir: str = "modules/mcp_snapshots"):
        self.server_configs = server_configs              # name -> config dict
        self.workdir = workdir
        self.logger = logger
        self.snapshots_dir = snapshots_dir

        self._clients: dict[str, MCPClient] = {}
        self._started_clients: set[str] = set()           # ownership marker
        self._ready: dict[str, threading.Event] = {}
        self._live_schemas: dict[str, list[dict]] = {}    # set after reconcile
        self._snapshot_schemas: dict[str, list[dict]] = {}
        self._scratch_root = os.path.join(workdir, ".autotask", "mcp")
        self._sweep_old_scratch()
        os.makedirs(self._scratch_root, exist_ok=True)

        _install_signal_hooks_once()
        _LIVE_REGISTRIES.add(self)

    def _sweep_old_scratch(self):
        """Delete subdirs older than 7 days. Best effort."""
        if not os.path.isdir(self._scratch_root): return
        cutoff = time.time() - 7 * 86400
        for srv in os.listdir(self._scratch_root):
            srv_dir = os.path.join(self._scratch_root, srv)
            if not os.path.isdir(srv_dir): continue
            for sub in os.listdir(srv_dir):
                p = os.path.join(srv_dir, sub)
                try:
                    if os.path.getmtime(p) < cutoff:
                        shutil.rmtree(p, ignore_errors=True)
                except OSError: pass

    # ---- snapshot seeding (instant) ----
    def seed_from_snapshots(self) -> list[dict]:
        """Load static snapshot JSONs. Returns list of entries ready to
        register_external_tools. Missing snapshot for a configured server is
        a WARNING and that server gets no preregistered tools (it can still
        be hot-registered after prewarm if desired — but iteration scope is
        snapshot-first; missing snapshot = server effectively unusable)."""
        entries = []
        for server, cfg in self.server_configs.items():
            snap_path = os.path.join(self.snapshots_dir, f"{server}.json")
            if not os.path.exists(snap_path):
                self.logger.warning(f"MCP snapshot missing for {server!r} at {snap_path}; "
                                    f"server tools will be unavailable until snapshot is added")
                continue
            with open(snap_path) as f:
                snap = json.load(f)
            tools = snap.get("tools", [])
            self._snapshot_schemas[server] = tools
            for t in tools:
                entries.append(self._wrap_entry(server, t))
            self._ready[server] = threading.Event()
        return entries

    def _wrap_entry(self, server: str, tool_dict: dict) -> dict:
        """Convert an MCP tool descriptor into a {name, schema, execute} entry."""
        external_name = self._mangle_name(server, tool_dict["name"])
        sanitized = sanitize_schema(tool_dict.get("inputSchema") or {})
        desc = (tool_dict.get("description") or "")[:1024 - 24] \
               + f" [server={server}; via MCP]"
        schema = {
            "type": "function",
            "function": {
                "name": external_name,
                "description": desc,
                "parameters": sanitized,
            },
        }
        def execute(args, context, _srv=server, _tool=tool_dict["name"]):
            return self.call(_srv, _tool, args)
        return {"name": external_name, "schema": schema, "execute": execute}

    @staticmethod
    def _mangle_name(server: str, tool: str) -> str:
        name = f"mcp__{server}__{tool}"
        if not re.match(r"^mcp__[a-z0-9_-]{1,20}__[a-z0-9_-]{1,40}$", name) \
                or len(name) > 64:
            raise MCPSchemaError(f"Mangled name fails constraint: {name!r}")
        return name

    def register_external_tools(self, tool_loader, entries: list[dict]):
        tool_loader.register_external_tools(entries)

    # ---- prewarm ----
    def prewarm_async(self):
        """Spawn one background thread per server. Each runs start + list_tools
        + reconcile, then sets _ready[server]. _ready is set even on failure
        (in the finally block) so callers never wait forever."""
        for server, cfg in self.server_configs.items():
            if server not in self._snapshot_schemas:
                continue
            t = threading.Thread(target=self._prewarm_one, args=(server,),
                                 daemon=True, name=f"mcp-warm-{server}")
            t.start()

    def _prewarm_one(self, server: str):
        cfg = self.server_configs[server]
        client = MCPClient(name=server,
                           command=cfg["command"],
                           args=cfg.get("args", []),
                           env=cfg.get("env", {}),
                           cwd=self.workdir,
                           logger=self.logger,
                           init_timeout=cfg.get("timeout_init", 15.0))
        try:
            client.start()
            self._started_clients.add(server)
            live_tools = client.list_tools(timeout=10.0)
            self._live_schemas[server] = live_tools
            self._reconcile(server, live_tools)
            self._clients[server] = client
            self.logger.info(f"MCP[{server}] ready with {len(live_tools)} tools")
        except FileNotFoundError as e:
            # npx/command missing
            self.logger.warning(f"MCP[{server}] cannot start ({e}); calls will return error")
        except Exception as e:
            self.logger.warning(f"MCP[{server}] prewarm failed: {e}; calls will return error")
        finally:
            # ALWAYS set ready so callers don't block forever; call() checks
            # whether client is actually alive.
            self._ready[server].set()

    def _reconcile(self, server: str, live_tools: list[dict]):
        """Compare live vs snapshot. Log WARNING per difference. Live wins for
        future schema introspection but we do NOT re-register schemas with the
        AI mid-session (those have already been sent in the first turn). The
        per-call execute path uses tool name only; missing tools surface as
        actionable errors on first invocation."""
        snap_names = {t["name"] for t in self._snapshot_schemas.get(server, [])}
        live_names = {t["name"] for t in live_tools}
        for missing in snap_names - live_names:
            self.logger.warning(f"MCP[{server}] snapshot lists {missing!r} but live "
                                f"server does not — calls to it will error")
        for added in live_names - snap_names:
            self.logger.warning(f"MCP[{server}] live server exposes {added!r} not in "
                                f"snapshot — model cannot see it until snapshot is updated")

    # ---- call dispatch ----
    def call(self, server: str, tool: str, args: dict) -> dict:
        ev = self._ready.get(server)
        if ev is None:
            return {"status": "error",
                    "message": f"MCP server {server!r} not configured"}
        cfg = self.server_configs[server]
        wait_budget = cfg.get("timeout_init", 15.0) + 5.0
        if not ev.wait(timeout=wait_budget):
            return {"status": "error",
                    "message": f"MCP[{server}] prewarm did not complete within "
                               f"{wait_budget:.0f}s"}
        client = self._clients.get(server)
        if client is None:
            return {"status": "error",
                    "message": f"MCP[{server}] failed to start; check logs"}
        # Sanity: tool actually exists live
        live_names = {t["name"] for t in self._live_schemas.get(server, [])}
        if live_names and tool not in live_names:
            return {"status": "error",
                    "message": f"MCP[{server}] live server has no tool {tool!r} "
                               f"(snapshot drift — update modules/mcp_snapshots/"
                               f"{server}.json)"}
        try:
            raw = client.call(tool, args,
                              timeout=cfg.get("timeout_call_default", 60.0))
        except MCPServerDeadError as e:
            return {"status": "error",
                    "message": f"MCP[{server}] server died: {e}. "
                               f"Restart the autotask process to retry."}
        except MCPTimeoutError as e:
            return {"status": "error", "message": str(e)}
        except MCPError as e:
            return {"status": "error", "message": str(e)}
        scratch = self._scratch_for(server)
        return translate_result(raw, scratch_dir=scratch, workdir=self.workdir)

    def _scratch_for(self, server: str) -> str:
        # Per-orchestrator unique to survive concurrent sessions
        if not hasattr(self, "_scratch_paths"):
            self._scratch_paths = {}
        if server not in self._scratch_paths:
            tag = f"{os.getpid()}_{uuid.uuid4().hex[:8]}"
            p = os.path.join(self._scratch_root, server, tag)
            os.makedirs(p, exist_ok=True)
            self._scratch_paths[server] = p
        return self._scratch_paths[server]

    # ---- teardown ----
    def stop_all(self, grace: float = 3.0):
        for server in list(self._started_clients):
            client = self._clients.get(server)
            if client is not None:
                try: client.stop(grace=grace)
                except Exception as e:
                    self.logger.warning(f"MCP[{server}] stop error: {e}")
        self._clients.clear()
        self._started_clients.clear()
```

### Why `_ready` is always set (the critical invariant)

In `_prewarm_one`, **every** exit path runs the `finally:` block that calls
`self._ready[server].set()`. If `MCPClient.start()` raises (`npx` missing,
`initialize` timeout, subprocess crashes before handshake), the client is
never added to `self._clients`, but `_ready` is set. The first `call()` then
discovers `client is None` and returns an actionable error to the model
instead of blocking forever.

### Why `_install_signal_hooks_once` is safe

- `TaskOrchestrator.run_task()` (`modules/task_orchestrator.py:105`) and
  `enter_interactive()` (`modules/task_orchestrator.py:186`) install a
  `SIGINT` handler. The MCP code only touches `SIGTERM`, so there is no
  conflict.
- The hook installer is idempotent (guarded by `_SIGNAL_HOOKS_INSTALLED`).
- Signal handlers must be installed on the main thread; `MCPRegistry` is
  constructed inside `TaskOrchestrator.__init__`, which is called from
  `autotask_new.main()` (`autotask_new.py:59`) on the main thread. Sub-agents
  construct an orchestrator on the parent's main thread too (the `sub_agent`
  tool runs inside `ToolExecutor.execute_tools()` which runs synchronously on
  the main thread — see `modules/tool_executor.py:174`). So the
  `current_thread() is main_thread()` check holds in every code path that
  exists today, and degrades gracefully (skips SIGTERM, keeps atexit) if it
  ever doesn't.
- The previous SIGTERM disposition is captured and chained so default
  termination semantics are preserved.

### Why the weakref set works for sub-agents

A sub-agent runs in the **same process** as its parent (`sub_agent.py:116`
constructs `TaskOrchestrator` directly — no `os.fork`/`subprocess`). When the
sub-agent finishes, its `_cleanup` calls `mcp_registry.stop_all()` which
empties `_started_clients`. The registry object goes out of scope shortly
after; the `WeakSet` drops the reference automatically. The parent's
registry remains live in the set. At process exit, `atexit` iterates whatever
is still in the set — only the parent's registry, which calls `stop_all` on
already-stopped clients (idempotent via the `_proc is None` short-circuit in
`MCPClient.stop`).

## 4. Naming Convention

```
mcp__<server>__<tool>
```

- `^mcp__[a-z0-9_-]{1,20}__[a-z0-9_-]{1,40}$`
- Total length ≤ 64 (OpenAI/OpenRouter limit).
- Collision with an existing tool registered by `ToolLoader.load_all_tools()`
  is a hard error from `register_external_tools` — fail fast at startup.
- Name overflow is a hard error from `_mangle_name`.

Examples: `mcp__playwright__browser_navigate`,
`mcp__playwright__browser_click`, `mcp__playwright__browser_take_screenshot`.

## 5. Schema Translation (`sanitize_schema`)

MCP `inputSchema` is JSON Schema. The OpenAI-compatible function-tool
`parameters` field accepts a JSON-Schema subset. `modules/ai_handler.py:158`
does NOT set `strict: true`, so most JSON-Schema features pass through fine.
We apply only the three transforms that empirically break things:

```python
def sanitize_schema(schema: dict, _depth: int = 0) -> dict:
    """Three transforms, recursive on properties/items:
    (a) one-level $ref/$defs inlining; unresolved -> {"type": "object"}.
    (b) type-array containing "null" -> first non-null (or "object").
    (c) description truncated to 1024 chars.
    """
    if not isinstance(schema, dict) or _depth > 32:
        return {"type": "object"}
    out = dict(schema)

    # (a) inline $ref
    if "$ref" in out:
        ref = out.pop("$ref")
        defs = schema.get("$defs") or schema.get("definitions") or {}
        # Resolve "#/$defs/Foo" or "#/definitions/Foo"
        target = _resolve_ref(ref, defs)
        out = dict(target) if target else {"type": "object"}

    # (b) null in type array
    t = out.get("type")
    if isinstance(t, list):
        non_null = [x for x in t if x != "null"]
        out["type"] = non_null[0] if non_null else "object"

    # (c) description cap
    if "description" in out and isinstance(out["description"], str):
        out["description"] = out["description"][:1024]

    # Recurse
    if "properties" in out and isinstance(out["properties"], dict):
        out["properties"] = {k: sanitize_schema(v, _depth + 1)
                             for k, v in out["properties"].items()}
    if "items" in out and isinstance(out["items"], dict):
        out["items"] = sanitize_schema(out["items"], _depth + 1)
    if "items" in out and isinstance(out["items"], list):
        out["items"] = [sanitize_schema(i, _depth + 1) for i in out["items"]]

    # Drop $defs/definitions from the surface; refs were already inlined.
    out.pop("$defs", None)
    out.pop("definitions", None)
    return out
```

Verified against the existing tool flow: `modules/ai_handler.py:158-176`
sends `kwargs["tools"]` straight to `client.chat.completions.create` with no
strict mode and no schema pre-processing, so these three transforms are
sufficient.

## 6. Result Translation (`translate_result`)

MCP `tools/call` result shape (per spec 2024-11-05):

```jsonc
{
  "content": [
    {"type": "text", "text": "..."},
    {"type": "image", "mimeType": "image/png", "data": "<base64>"},
    {"type": "resource", "resource": {"uri":"...", "mimeType":"...", "text|blob":"..."}}
  ],
  "isError": false,
  "structuredContent": { ... }   // top-level, sibling of content
}
```

Translation rules:

```python
def translate_result(raw: dict, scratch_dir: str, workdir: str) -> dict:
    content = raw.get("content") or []
    is_error = bool(raw.get("isError"))
    structured = raw.get("structuredContent")      # TOP-LEVEL, not inside content[]

    text_parts: list[str] = []
    saved_files: list[dict] = []

    for block in content:
        btype = block.get("type")
        if btype == "text":
            text_parts.append(block.get("text", ""))
        elif btype == "image":
            try:
                data = base64.b64decode(block.get("data", ""), validate=True)
                mime = block.get("mimeType", "image/png")
                ext = mimetypes.guess_extension(mime) or ".bin"
                path = os.path.join(scratch_dir, f"img_{uuid.uuid4().hex[:8]}{ext}")
                with open(path, "wb") as f: f.write(data)
                sha = hashlib.sha256(data).hexdigest()
                rel = os.path.relpath(path, workdir)
                saved_files.append({"path": path, "mime": mime, "sha256": sha})
                text_parts.append(f"[image saved to {rel}]")
            except (binascii.Error, ValueError) as e:
                text_parts.append(f"[image decode failed: {e}]")
        elif btype == "resource":
            res = block.get("resource", {})
            mime = res.get("mimeType", "application/octet-stream")
            if "text" in res:
                body = res["text"].encode("utf-8")
            else:
                try: body = base64.b64decode(res.get("blob", ""), validate=True)
                except Exception: body = b""
            if len(body) <= 2048:
                # inline
                if "text" in res:
                    text_parts.append(f"[resource {res.get('uri','')}]:\n{res['text']}")
                else:
                    text_parts.append(f"[binary resource {res.get('uri','')}, "
                                      f"{len(body)} bytes; base64 omitted]")
            else:
                ext = mimetypes.guess_extension(mime) or ".bin"
                path = os.path.join(scratch_dir, f"res_{uuid.uuid4().hex[:8]}{ext}")
                with open(path, "wb") as f: f.write(body)
                sha = hashlib.sha256(body).hexdigest()
                rel = os.path.relpath(path, workdir)
                saved_files.append({"path": path, "mime": mime, "sha256": sha})
                text_parts.append(f"[resource saved to {rel}]")

    text = "\n\n".join(text_parts)
    if len(text) > 8000:
        text = text[:8000] + "\n…[truncated]"

    if is_error:
        msg = text or "MCP tool reported isError without details"
        return {"status": "error", "message": msg,
                "text": text, "saved_files": saved_files, "structured": structured}
    return {"status": "success", "text": text,
            "saved_files": saved_files, "structured": structured}
```

Notes:
- `saved_files` is a list of `{path, mime, sha256}` so the model can decide
  whether to read or skip.
- `AUTOTASK.md` will instruct the model: when a `saved_files` entry is
  returned, use `read_file`/`shell cat` to inspect (text) or treat as
  artifact (binary).
- `structured` is preserved untouched so the model can use it for assertions
  (e.g. accessibility tree snapshots from `browser_snapshot`).

## 7. Configuration

### Defaults (`modules/mcp_defaults.py`)

```python
DEFAULT_MCP_SERVERS = {
    "playwright": {
        "command": "npx",
        "args": ["-y", "@playwright/mcp@latest", "--headless"],
        "env": {},
        "timeout_init": 15.0,
        "timeout_call_default": 60.0,
    },
}
```

### State storage

A new `StateManager` config key `mcp_servers` (sibling of `agents`,
`last_response_id`). Stored value is deep-merged over `DEFAULT_MCP_SERVERS`
at load time so partial overrides work (e.g. set just `timeout_call_default`
without restating `command`/`args`).

### Per-agent enablement

An agent record gains an optional `mcp_servers` list. Example:

```json
{
  "system_prompt": "...",
  "enabled_tools": ["shell", "write_file", "read_file", "plan"],
  "mcp_servers": ["playwright"]
}
```

`TaskOrchestrator.__init__` (modify `modules/task_orchestrator.py:55`):

```python
agent_config = agents_config.get(self.agent_name, {})
enabled_tools = agent_config.get("enabled_tools", [])
mcp_server_names = agent_config.get("mcp_servers", []) if not no_mcp else []

if mcp_server_names:
    mcp_cfgs_raw = self.state_manager.get_config("mcp_servers") or {}
    merged = deep_merge(DEFAULT_MCP_SERVERS, mcp_cfgs_raw)
    server_configs = {n: merged[n] for n in mcp_server_names if n in merged}
    self.mcp_registry = MCPRegistry(server_configs, self.workdir, self.logger)
    entries = self.mcp_registry.seed_from_snapshots()
    self.tool_loader.register_external_tools(entries)
    # Enable every MCP tool whose name made it into the registry
    enabled_tools = list(enabled_tools) + [e["name"] for e in entries]
    self.mcp_registry.prewarm_async()
else:
    self.mcp_registry = None
```

The `--no-mcp` CLI flag (passed via the orchestrator constructor) disables
MCP wholesale for the session.

### `agent_config.py` subcommand split

Iteration 4 switches from a flat flag parser to subcommands while keeping the
old `--agent ... --system-prompt ...` invocations working.

```python
def main():
    # Backward-compat shim: if the user invoked the old flat form
    # (e.g. `agent_config.py --agent foo --list-agents`), prepend 'agent'
    # so argparse routes to the agent subparser.
    KNOWN_SUBCMDS = {"agent", "mcp"}
    HELP_FLAGS = {"-h", "--help"}
    argv = sys.argv[1:]
    if argv and argv[0] not in KNOWN_SUBCMDS and argv[0] not in HELP_FLAGS:
        sys.argv = [sys.argv[0], "agent"] + argv

    parser = argparse.ArgumentParser(...)
    sub = parser.add_subparsers(dest="cmd", required=True)

    # agent subcommands ...
    agent_p = sub.add_parser("agent")
    agent_p.add_argument("--agent")
    agent_p.add_argument("--system-prompt")
    agent_p.add_argument("--system-prompt-from-file")
    agent_p.add_argument("--enabled-tools")
    agent_p.add_argument("--mcp-servers",
                         help="Comma-separated server names to enable for this agent")
    agent_p.add_argument("--delete", action="store_true")
    agent_p.add_argument("--list-agents", action="store_true")
    agent_p.add_argument("--db-path", default=DEFAULT_DB_PATH)

    # mcp subcommands ...
    mcp_p = sub.add_parser("mcp")
    mcp_sub = mcp_p.add_subparsers(dest="mcp_cmd", required=True)
    mcp_sub.add_parser("list")
    mcp_set = mcp_sub.add_parser("set")
    mcp_set.add_argument("name")
    mcp_set.add_argument("--command", required=True)
    mcp_set.add_argument("--args", help="JSON array of args")
    mcp_set.add_argument("--env", help="JSON object of env vars")
    mcp_set.add_argument("--timeout-init", type=float)
    mcp_set.add_argument("--timeout-call-default", type=float)
    mcp_del = mcp_sub.add_parser("delete"); mcp_del.add_argument("name")
    mcp_discover = mcp_sub.add_parser("discover")
    mcp_discover.add_argument("name", help="Use defaults for this server name")
    mcp_sub.add_parser("enable"); mcp_sub.add_parser("disable")  # global kill switch
    ...
```

The `-h` / `--help` check is what makes `agent_config.py --help` work — the
shim only prepends `agent` when the first arg is something else.

`mcp discover <name>` launches the server transiently, calls `tools/list`,
and prints the JSON to **stdout only**. The developer then commits the
output to `modules/mcp_snapshots/<server>.json` if they want it bundled.

## 8. Lifecycle & Failure Modes

### Startup

1. `TaskOrchestrator.__init__` loads `ToolLoader` (`tool_loader.py:11`).
2. Resolve agent record from DB (`task_orchestrator.py:41-57`).
3. If `agent.mcp_servers` and not `--no-mcp`:
   a. Construct `MCPRegistry`.
   b. `seed_from_snapshots()` → list of `{name, schema, execute}`.
   c. `tool_loader.register_external_tools(entries)` (new method, §9).
   d. Extend `enabled_tools` with the MCP names.
   e. `prewarm_async()` spawns one thread per server.
4. `get_tool_schemas(enabled_tools)` — schemas (snapshot-derived) are ready;
   `AIHandler` receives them and ships them on turn 1.
5. While the model thinks/streams, npx is downloading/launching.

### First MCP call

1. Wrapper invoked from `ToolExecutor.execute_tools()`.
2. `MCPRegistry.call()` waits on `_ready[server]` with budget
   `init_timeout + 5`.
3. If `_ready` is set but `_clients[server]` is missing → "failed to start"
   error to model.
4. If `_ready` never fires within budget → "prewarm did not complete" error.
5. Otherwise dispatch through `MCPClient.call`.

### Per-call failures

| Condition                       | Returned to model                                     |
|---------------------------------|-------------------------------------------------------|
| `MCPTimeoutError`               | `error: <server>/<method> timed out after Ns`         |
| `MCPServerDeadError`            | `error: server died: ...; restart autotask to retry`  |
| RPC `error` field               | `error: <server>/<method> RPC error: <code> <msg>`    |
| `isError: true` content         | `error: <text from content>` or default message       |
| Snapshot says tool exists, live doesn't | `error: live server has no tool X (snapshot drift)` |

### Cleanup ordering

`TaskOrchestrator._cleanup` (`modules/task_orchestrator.py:140`) is amended to:

```python
def _cleanup(self, success: bool = False):
    if self.ai_handler.last_response_id:
        self.state_manager.set_last_response_id(self.ai_handler.last_response_id)
    # 1. Stop MCP servers BEFORE closing the DB — subprocess might log or
    #    a future enhancement might write state.
    if getattr(self, "mcp_registry", None) is not None:
        try: self.mcp_registry.stop_all(grace=3.0)
        except Exception as e: self.logger.warning(f"MCP cleanup error: {e}")
    self.state_manager.close()
    self.ai_handler.export_thread_to_report()
    log_task_end(success, self.logger)
```

Grace defaults: 3 s soft + 3 s hard. `MCPClient.stop` enforces the per-step
budget; total worst-case is ~8 s per server.

### Safety nets

- Module-level `atexit` handler iterates `_LIVE_REGISTRIES`, calls
  `stop_all(grace=1.5)` on each.
- Module-level `SIGTERM` handler does the same, then chains to the previous
  disposition so the process actually terminates.
- `_signal_handler` for SIGINT already exists in `TaskOrchestrator`
  (`task_orchestrator.py:135`). On `Ctrl+C`, `run_task` raises
  `KeyboardInterrupt`, the `except` swallows it, and `_cleanup` runs
  normally. The MCP cleanup path therefore covers SIGINT for free.

## 9. ToolLoader extension

Add to `modules/tool_loader.py`:

```python
def register_external_tools(self, entries: list[dict]) -> None:
    """Register tools that were NOT loaded from files.

    Each entry must be: {"name": str, "schema": dict, "execute": callable}.
    Raises ValueError on collision with an existing registered tool.
    """
    for e in entries:
        name = e["name"]
        if name in self.tool_registry:
            raise ValueError(f"Tool collision: {name!r} already registered")
        self.tool_registry[name] = {
            "schema": e["schema"],
            "execute": e["execute"],
        }
```

The internal `tool_registry` (`tool_loader.py:9`) is `{name -> {schema, execute}}`,
which matches the per-entry dict shape exactly. The external **interface** is
a list of dicts to allow ordered registration and easier validation; the
internal **storage** stays a dict — no change to `get_tool_schemas`,
`execute_tool`, `get_tool`, or `list_tools`.

## 10. Sub-agent Interaction

`tools/sub_agent.py:116` constructs a fresh `TaskOrchestrator` for each
sub-agent. With this design:

- The fresh orchestrator runs `__init__` and builds its own `MCPRegistry`
  if the sub-agent's record has `mcp_servers`.
- A new `MCPClient` subprocess is spawned for the sub-agent → fresh Chromium
  context, isolated from the parent's session.
- The Playwright MCP server uses stdio only (no listening port), so the
  parent + N sub-agents launching simultaneously cannot collide on a port.
- Sub-agent finishes → `_cleanup` runs `mcp_registry.stop_all` first, then
  `state_manager.close`. Weakref drops the registry from `_LIVE_REGISTRIES`.
- Parent process `atexit` only sees the parent registry by then.

Sub-agents do NOT inherit `--thinking` or `--sudo` (`sub_agent.py:72-125`
shows no such pass-through). For consistency, sub-agents also do not inherit
`--no-mcp` — MCP is controlled per-agent via the agent record, and `--no-mcp`
is a session-wide kill switch only honoured at the top-level CLI entry.

## 11. CLI Surface

### `autotask_new.py` change

Add (after line `autotask_new.py:18`):

```python
parser.add_argument('--no-mcp', action='store_true',
                    help='Disable MCP entirely for this session')
```

And pass `no_mcp=args.no_mcp` through to the `TaskOrchestrator` constructor
(new keyword argument, default `False`).

### Examples

```bash
# Configure an agent to use playwright MCP
python3 agent_config.py agent --agent web_tester \
    --system-prompt-from-file prompts/web_tester.txt \
    --enabled-tools shell,write_file,read_file,plan \
    --mcp-servers playwright

# Override default playwright command (e.g. pin version)
python3 agent_config.py mcp set playwright \
    --command npx \
    --args '["-y", "@playwright/mcp@0.0.40", "--headless"]'

# Refresh the bundled snapshot after upgrading @playwright/mcp
python3 agent_config.py mcp discover playwright > modules/mcp_snapshots/playwright.json

# Run a session with MCP forcibly disabled
python3 autotask_new.py --task "..." --agent web_tester --no-mcp
```

## 12. Testing Strategy

### Unit test layout

```
unit_tests/unit/test_mcp_client.py
unit_tests/unit/test_mcp_registry.py
unit_tests/unit/test_mcp_translate.py
```

Per `pytest.ini`: `asyncio_mode=auto`, `pythonpath=.`. All tests run with
`pytest unit_tests/unit/test_mcp_*.py`.

### Mock MCP server

Provide a `FakeMCPServer` helper class (test-local, not shipped) that
emulates the stdio protocol so we never depend on `npx` in CI:

```python
class FakeMCPServer:
    """Speaks Content-Length framed JSON-RPC over a pair of in-memory pipes.
    Used as a Popen replacement via monkeypatch."""
    def __init__(self, scripted_responses: dict[str, callable]):
        # scripted_responses maps method name -> (params -> result | Exception)
        ...

    def stdin_write(self, data: bytes): ...
    def stdout_read(self, n: int) -> bytes: ...
    def stderr_read(self, n: int) -> bytes: ...
```

To inject, monkeypatch `subprocess.Popen` inside `modules.mcp_client` to
return a stand-in object whose `stdin`, `stdout`, `stderr` are
`io.BufferedReader/Writer` over `os.pipe()` pairs that a server thread drives.

### `test_mcp_client.py` cases

1. **Happy path**: `start()` performs `initialize` handshake; `list_tools()`
   returns scripted tools; `call()` returns scripted result; `stop()` joins
   cleanly.
2. **Init timeout**: server never responds to `initialize` → `start()` raises
   `MCPTimeoutError` within `init_timeout`.
3. **Command missing**: `command="nope_does_not_exist"` → `start()` raises
   `FileNotFoundError` (caller logs WARNING and disables).
4. **Newline-delimited fallback**: server emits one JSON message per line
   with no `Content-Length` header → reader still parses correctly.
5. **Death mid-call**: server kills itself between request send and response
   → pending request resolves to `MCPServerDeadError`; subsequent calls fail
   immediately with sticky `_dead`.
6. **Broken pipe**: write to closed stdin → `MCPServerDeadError` raised,
   `_stderr_tail` content included in message.
7. **Notification drain**: server sends notifications (no `id`); reader logs
   at DEBUG and does not corrupt request routing.
8. **Concurrent writes**: two threads calling `call()` simultaneously do not
   interleave bytes on stdin (verify via lock).
9. **`stop()` idempotence**: calling twice does not raise; second call is
   a no-op.
10. **Killpg path**: simulate slow exit; verify `SIGTERM`, then `SIGKILL`
    paths execute in order.

### `test_mcp_registry.py` cases

1. **Snapshot seeding**: with a fixture `playwright.json` containing two
   tools, `seed_from_snapshots()` returns two entries with mangled names and
   sanitized schemas; descriptions are suffixed.
2. **Missing snapshot**: configured server has no JSON file → WARNING logged,
   no entries returned, that server's `_ready` is NOT created (call to it
   returns "not configured" error).
3. **Reconcile drift**: snapshot has tool A, live has B → both WARNINGs
   logged; `call("server","A")` returns "live server has no tool A".
4. **Prewarm failure sets `_ready` anyway**: monkeypatch `MCPClient.start` to
   raise; `_ready[server].is_set()` is `True` after thread joins; first
   `call()` returns "failed to start" rather than hanging.
5. **Name collision** with a native tool: register an entry named
   `mcp__x__shell` (improbable but possible) → collision is hard error from
   `register_external_tools`. Also test: an entry whose mangled name happens
   to collide with another MCP entry (two servers exposing the same
   `<tool>` under the same `<server>` name — shouldn't happen but defended).
6. **Name overflow**: tool name 50 chars + server name 20 chars → 64+
   chars → `MCPSchemaError`.
7. **`sanitize_schema`**: $ref inlining (resolved + unresolved), type-array
   null normalization, description cap, deep recursion termination at
   depth 32.
8. **Scratch sweep**: place a >7-day-old dir under `.autotask/mcp/foo/`;
   construct registry; old dir is gone.
9. **stop_all idempotence**: call twice; second has nothing to do.
10. **atexit/weakref integration**: construct a registry, drop the local
    reference, force GC, verify the registry is no longer in
    `_LIVE_REGISTRIES`.

### `test_mcp_translate.py` cases

1. Text-only result → `{"status": "success", "text": "...", "saved_files": [],
   "structured": None}`.
2. Multiple text blocks joined with `\n\n`.
3. Image: base64 PNG → saved file with correct sha256; `text` contains
   `[image saved to ...]` sentinel; `saved_files` has the entry.
4. Image: invalid base64 → graceful error, no file saved.
5. Resource text ≤ 2 KB → inlined in `text`.
6. Resource text > 2 KB → saved file, sentinel in `text`.
7. Resource blob → base64 decoded; sha256 correct.
8. `isError: true` with content → `status: error`, message extracted from
   text blocks.
9. `isError: true` empty content → default message used.
10. `structuredContent` preserved verbatim under `structured` field.
11. Total `text` truncated at 8000 chars with `…[truncated]` marker.

## 13. Operational Notes

### Adding a new MCP server

1. Add an entry to `DEFAULT_MCP_SERVERS` in `modules/mcp_defaults.py` (or
   register at runtime via `agent_config.py mcp set <name> ...`).
2. Run `python3 agent_config.py mcp discover <name> > modules/mcp_snapshots/<name>.json`
   while the server is reachable. This writes a pinned schema snapshot.
3. Commit the snapshot.
4. Add the server to the agent's `mcp_servers` list:
   `python3 agent_config.py agent --agent <my_agent> --mcp-servers <name>`.

### Refreshing the playwright snapshot

```bash
python3 agent_config.py mcp discover playwright > modules/mcp_snapshots/playwright.json
git add modules/mcp_snapshots/playwright.json
git commit -m "refresh @playwright/mcp tool snapshot"
```

If the model starts seeing reconcile WARNINGs in logs (`snapshot lists X but
live server does not`), that's the signal to refresh.

### Debugging

- All MCP traffic logged at DEBUG. Run with `--log-file logs.txt` (default)
  to get the file handler at DEBUG level (`modules/logger.py:17,21`).
- Server stderr is captured in `_stderr_tail` and re-logged at DEBUG; the
  last 512 bytes are included in death-message exceptions.
- To inspect saved files mid-session: look under
  `<workdir>/.autotask/mcp/<server>/<pid>_<uuid>/`.

### Requirements

- Node 18+ on PATH (`npx` must be runnable). Documented in
  `requirements.txt` as a comment near the top:
  ```
  # MCP support (browser automation via @playwright/mcp) requires Node 18+
  # and an internet connection on first launch (npx fetches @playwright/mcp).
  ```

## 14. AUTOTASK.md addendum

Add a "Browser tools (MCP)" section instructing the model:

- Use `mcp__playwright__browser_navigate` / `_click` / `_fill_form` /
  `_snapshot` for web automation.
- When a tool result contains `saved_files`, prefer reading text artifacts
  with `read_file` (or `shell cat`) before deciding next steps. Binary
  artifacts (PNG screenshots, PDFs) generally do not need to be read — the
  filename is informational.
- After `browser_close`, the next `browser_navigate` will auto-create a new
  context — no manual reopen needed.

## 15. Open Questions / Future Work

- **Vision passthrough.** When the model is multimodal, route image
  `content` blocks back as inline `image_url` parts instead of saving to
  disk. Requires upstream chat-completions support and provider parity.
- **Auto-restart with exponential backoff.** Today a dead server stays dead
  for the session. Could attempt 3 restarts with backoff (1s, 5s, 30s)
  before giving up.
- **Streaming progress.** Long Playwright operations (page loads) could
  send `notifications/progress` — currently logged at DEBUG and discarded.
- **Persistent profile.** Add a `playwright.user_data_dir` option so
  cookies/auth survive sessions.
- **Parallel MCP calls.** Requires a per-server worker queue rather than the
  global serial dispatch.
- **`--mcp-only` mode.** Disable native tools, useful for sandboxed
  browser-only agents.
- **Snapshot drift CI.** A GitHub-actions-equivalent job (we have no GitHub
  mirror — would run on the self-hosted box) that periodically re-discovers
  and diffs against checked-in snapshots.
- **Description token cost.** Full Playwright MCP surface adds ~4.5K tokens
  of tool descriptions per turn. Acceptable today; if it grows, consider
  per-agent tool-name allowlists in `enabled_tools`.
- **Windows support.** `start_new_session=True` and `os.killpg` are POSIX.
  Windows would need `CREATE_NEW_PROCESS_GROUP` and
  `signal.CTRL_BREAK_EVENT`. Out of scope.
