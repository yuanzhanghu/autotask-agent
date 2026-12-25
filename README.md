# autotask-agent

A command-line agent harness for any OpenAI-compatible chat completions API. Give it a task; it calls the model, runs the tools the model asks for, and repeats until the model stops requesting tools.

## Contents

- [Warning](#warning)
- [Install](#install)
- [Usage](#usage)
- [Providers](#providers)
  - [OpenRouter](#openrouter)
  - [OpenCode Go](#opencode-go)
  - [Other endpoints](#other-endpoints)
- [Environment variables](#environment-variables)
- [Tools](#tools)
- [Agents](#agents)
- [House rules, skills and memory](#house-rules-skills-and-memory)
  - [AUTOTASK.md](#autotaskmd)
  - [Skills](#skills)
  - [Memory](#memory)
- [Tests](#tests)
- [License](#license)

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

In an interactive session, the screen shows one line per tool call and the answer as it is generated. Full details go to the log file.

| Input | Effect |
|---|---|
| `/help` | List the commands |
| `/new` | Clear the conversation and start again |
| `/compact` | Replace the conversation with a summary written by the model |
| `/exit`, `exit` or Ctrl+D | Quit |
| Ctrl+C | Stop the current work, or clear the input line when idle. The conversation is kept |

When an answer finishes and the conversation is at 400,000 tokens or more, it is compacted automatically before your next message. A turn or `--task` run still in progress is compacted only at 800,000 tokens, and stopped if it passes 1,000,000 anyway. Your own messages and the latest answer are kept word for word; tool results and the model's earlier messages are replaced by the summary, and stay readable in the log file. With a model whose context window is under 400,000 tokens, use `/compact` yourself before it fills up: writing the summary needs the whole conversation to fit.

Run it from the repository root: tools are loaded from the relative `tools/` directory. Use `--workdir` to point it at your project.

| Option | Purpose |
|---|---|
| `--workdir DIR` | Project directory (default: current directory). Relative paths used by the model resolve against it, but it is not a sandbox: the model can still use absolute paths elsewhere |
| `--agent NAME` | Agent to use (default: `task_decomposer`); unknown names fall back to `software_developer` |
| `--no-thinking` | Turn off extended thinking (on by default) |
| `--sudo` | Allow `sudo`, with a y/n confirmation for each command |
| `--log-file PATH` | Log file (default: `logs.txt`) |

Logs contain full prompts and tool output, so check them before sharing. Command output over 10,000 characters is also saved in full to `/tmp/autotask_shell_*.log`, readable only by you; these files are not removed automatically.

## Providers

Any OpenAI-compatible endpoint works. Set the key, base URL and model name for the one you use.

### OpenRouter

This is the default endpoint, so `AI_BASE_URL` can be omitted.

```bash
export AI_API_KEY=your-openrouter-key
export AI_BASE_URL=https://openrouter.ai/api/v1
export AI_MODEL_NAME=z-ai/glm-5.3-flash
```

Model names use the `vendor/model` form listed at [openrouter.ai/models](https://openrouter.ai/models). To restrict which upstream providers serve the model, set `AI_PROVIDER` to a comma-separated list of provider slugs. They are tried in order, with no fallback to providers outside the list.

### OpenCode Go

```bash
export AI_API_KEY=your-opencode-key
export AI_BASE_URL=https://opencode.ai/inference/go/openai/v1
export AI_MODEL_NAME=kimi-k3.2-flash
```

Model names have no vendor prefix. OpenCode Go rejects requests without an `x-opencode-session` header; the agent adds it automatically when the base URL contains `opencode.ai`.

### Other endpoints

| Provider | `AI_BASE_URL` |
|---|---|
| DeepSeek | `https://api.deepseek.com` |
| MiniMax (China) | `https://api.minimaxi.com/v1` |
| Z.ai coding plan | `https://api.z.ai/api/coding/paas/v4` |
| Volcano Ark coding plan | `https://ark.cn-beijing.volces.com/api/coding/v3` |

Use the model names from the provider's own documentation.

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
| `web_search` | Search the web or fetch a page. Searches go to public search engines; if they return nothing, the query is sent to [Exa](https://exa.ai/mcp), which needs no key but has a rate limit |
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

## House rules, skills and memory

The agent loads three kinds of plain files at the start of a run. All are optional. Each has a global version for every project and a project version.

| Kind | Global | Project | What is loaded |
|---|---|---|---|
| House rules | `~/.autotask/AUTOTASK.md` | `<workdir>/AUTOTASK.md` | Full text of both |
| Skills | `~/.autotask/skills/<name>/SKILL.md` | `<project>/.autotask/skills/<name>/SKILL.md` | Name, description and path |
| Memory | `~/.autotask/memory/<name>.md` | `<project>/.autotask/memory/<name>.md` | Name, type, description and path |

For skills and memory, `<project>/.autotask/` is the nearest one found in the working directory or its parents. The project version wins when names collide. The model sees only the index and reads a file's body with `read_file` when it looks relevant.

### AUTOTASK.md

Free-form instructions, no frontmatter: conventions, commands to run, things not to touch.

```markdown
- Run `pytest -q` before finishing.
- Only edit files under `tests/`; never modify `src/`.
```

### Skills

A skill is a reusable playbook. The directory name must match `name` (lowercase letters, digits, `-`, `_`; up to 40 characters). Descriptions are cut at 120 characters.

```markdown
---
name: release
description: Steps to cut and publish a release
---
1. Run the tests.
2. Update the changelog.
3. Tag and push.
```

### Memory

A memory is one persistent fact. The file name must match `name` (same characters; up to 60). `type` is required and should be `user`, `feedback`, `project` or `reference`. Descriptions are cut at 150 characters.

```markdown
---
name: staging-db
description: Staging database is reset every Monday
type: project
---
Do not store test fixtures there; load them from `fixtures/`.
```

You can write these files yourself. The agent is also prompted to add skills and memories when it learns something reusable, so review them from time to time. New files take effect on the next run.

See [design.md](design.md) for the architecture.

## Tests

With the virtual environment active:

```bash
pip install -r requirements-dev.txt
python3 -m pytest
```

## License

[MIT](LICENSE)
