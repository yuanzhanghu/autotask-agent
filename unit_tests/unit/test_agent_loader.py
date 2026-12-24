"""Tests for modules/agent_loader.py."""
import glob
import os

import pytest

from modules import agent_loader
from modules.agent_loader import load_agent
from modules.tool_loader import ToolLoader


@pytest.fixture
def roots(tmp_path, monkeypatch):
    builtin = tmp_path / "builtin"
    project = tmp_path / "proj" / ".autotask" / "agents"
    builtin.mkdir()
    project.mkdir(parents=True)
    monkeypatch.setattr(agent_loader, "BUILTIN_ROOT", str(builtin))
    return builtin, project, str(tmp_path / "proj")


def _agent(root, name, body, tools="shell, read_file"):
    (root / f"{name}.md").write_text(f"---\nname: {name}\ntools: {tools}\n---\n{body}\n", encoding="utf-8")


def test_loads_prompt_and_tools(roots):
    builtin, _, workdir = roots
    _agent(builtin, "dev", "Line one\n---\nname: not meta\n\u4e2d\u6587")
    agent = load_agent("dev", workdir)
    assert agent["system_prompt"] == "Line one\n---\nname: not meta\n\u4e2d\u6587"
    assert agent["enabled_tools"] == ["shell", "read_file"]


def test_project_overrides_builtin_from_subdirectory(roots):
    builtin, project, workdir = roots
    _agent(builtin, "dev", "builtin")
    _agent(project, "dev", "project")
    sub = os.path.join(workdir, "a", "b")
    os.makedirs(sub)
    assert load_agent("dev", sub)["system_prompt"] == "project"


@pytest.mark.parametrize("name", ["missing", "../dev", "/etc/passwd", ""])
def test_unknown_or_unsafe_name_returns_none(roots, name):
    _agent(roots[0].parent, "dev", "outside")
    assert load_agent(name, roots[2]) is None


@pytest.mark.parametrize("text", [
    "no frontmatter",
    "---\nname: dev\ntools: shell\nno end",
    "---\nname: other\ntools: shell\n---\nbody\n",
    "---\nname: dev\n---\nbody\n",
    "---\nname: dev\ntools: shell\n---\n \n",
])
def test_malformed_file_raises(roots, text):
    (roots[0] / "dev.md").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        load_agent("dev", roots[2])


def test_shipped_agents_are_valid(tmp_path):
    loader = ToolLoader()
    loader.load_all_tools()
    paths = glob.glob(os.path.join(agent_loader.BUILTIN_ROOT, "*.md"))
    names = {os.path.basename(p)[:-3] for p in paths}
    assert {"software_developer", "task_decomposer"} <= names
    for name in names:
        assert set(load_agent(name, str(tmp_path))["enabled_tools"]) <= set(loader.list_tools())
