# autotask-agent

A command-line agent harness for any OpenAI-compatible chat completions API. Give it a task; it calls the model, runs the tools the model asks for, and repeats until the model stops requesting tools.

## Warning

The agent runs shell commands and edits files **without asking for confirmation**. The built-in command blocklist only catches a few obvious mistakes and is not a sandbox. Run it in a container, a VM or a directory you can afford to lose.

## Install

Requires Python 3 on Linux.

```bash
git clone https://github.com/yuanzhanghu/autotask-agent.git
cd autotask-agent
python3 -m venv venv
. venv/bin/activate
pip install -r requirements.txt
```

## Usage

```bash
export AI_API_KEY=your-key
export AI_MODEL_NAME=your-model

# Run one task
python3 autotask_new.py --workdir /path/to/project --task "Add unit tests for parser.py"

# Interactive session
python3 autotask_new.py --workdir /path/to/project --interactive
```

Run it from the repository root: tools are loaded from the relative `tools/` directory. Use `--workdir` to point it at your project.

| Option | Purpose |
|---|---|
| `--workdir DIR` | Project directory given to the model (default: current directory). It is not enforced: the model passes a directory with each tool call, and relative ones resolve against the launch directory |
| `--agent NAME` | Agent to use (default: `task_decomposer`); unknown names fall back to `software_developer` |
| `--no-thinking` | Turn off extended thinking (on by default) |
| `--sudo` | Allow `sudo`, with a y/n confirmation for each command |
| `--log-file PATH` | Log file (default: `logs.txt`) |

Logs contain full prompts and tool output, so check them before sharing.

## Environment variables

| Variable | Purpose |
|---|---|
| `AI_API_KEY` | Required |
| `AI_MODEL_NAME` | Required |
| `AI_BASE_URL` | API endpoint (default: `https://openrouter.ai/api/v1`) |
| `AI_PROVIDER` | Comma-separated provider order, OpenRouter only |
| `AI_CUSTOM_HEADERS` | Extra request headers, one `Header: Value` per line |
| `AI_TIMEOUT` | Request timeout in seconds |

## Tools

| Tool | Purpose |
|---|---|
| `shell` | Run a command |
| `read_file` | Read a file with line numbers |
| `write_file` | Write a whole file or replace a line range |
| `plan` | Record the current plan |
| `view_image` | Show an image to a vision-capable model |
| `web_search` | Search DuckDuckGo or fetch a page |
| `sub_agent` | Delegate a task to another agent |

To add a tool, put a file in `tools/` that exports `TOOL_SCHEMA` and `execute(args, context)`.

## Agents

Each agent is one markdown file: a name, the tools it may use, and its system prompt.

```markdown
---
name: researcher
tools: web_search, read_file, write_file
---
You research topics and write short, sourced summaries.
```

| Location | Use |
|---|---|
| `agents/` | Agents shared with this repository |
| `<project>/.autotask/agents/` | Agents for one project; these win when names collide |

The file name must match `name`. Two agents are included: `task_decomposer` plans the work and delegates to sub-agents, and `software_developer` implements it. To share an agent, open a pull request that adds its file to `agents/`.

See [design.md](design.md) for the architecture.

## License

[MIT](LICENSE)
