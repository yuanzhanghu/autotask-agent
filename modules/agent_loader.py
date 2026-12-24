"""Agent definitions, one markdown file per agent.

A file named `<agent>.md` holds frontmatter with `name` and `tools`
(comma-separated tool names), followed by the system prompt. The project's
`.autotask/agents/` is searched first, then the repository's `agents/`."""
import os
import re
from typing import Any, Dict, Optional

from modules.skill_loader import NAME_RE, _find_project_autotask

BUILTIN_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agents")


def load_agent(name: str, workdir: str) -> Optional[Dict[str, Any]]:
    """Return {'system_prompt', 'enabled_tools', 'path'} for the agent, or None
    if no file defines it. Raises ValueError if the file is malformed."""
    if not NAME_RE.match(name):
        return None
    project = _find_project_autotask(workdir)
    roots = [os.path.join(project, "agents")] if project else []
    for root in roots + [BUILTIN_ROOT]:
        path = os.path.join(root, f"{name}.md")
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            continue
        return _parse(text, name, path)
    return None


def _parse(text: str, name: str, path: str) -> Dict[str, Any]:
    m = re.match(r"---\n(.*?)\n---\n(.*)\Z", text, re.DOTALL)
    if not m:
        raise ValueError(f"{path}: missing or unterminated frontmatter")
    meta = dict(re.findall(r"^([a-z]+)[ \t]*:[ \t]*(.*?)[ \t]*$", m.group(1), re.MULTILINE))
    if meta.get("name") != name:
        raise ValueError(f"{path}: frontmatter name {meta.get('name')!r} does not match the file name")
    if "tools" not in meta:
        raise ValueError(f"{path}: missing 'tools' in frontmatter")
    prompt = m.group(2).strip()
    if not prompt:
        raise ValueError(f"{path}: empty system prompt")
    tools = [t.strip() for t in meta["tools"].split(",") if t.strip()]
    return {"system_prompt": prompt, "enabled_tools": tools, "path": path}
