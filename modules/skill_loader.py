"""Layered skills system. Scans a global tree and a per-project tree for
SKILL.md files, parses minimal frontmatter, and produces an index block the
orchestrator injects into the model's initial context. Bodies are not loaded
here — the model reads them on demand via read_file."""
import os
import re
from typing import Dict, List, Optional


SKILL_FILENAME = "SKILL.md"
NAME_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
DESC_MAX = 120
GLOBAL_ROOT = os.path.expanduser("~/.autotask/skills")
HOME_DIR = os.path.expanduser("~")


def _find_project_autotask(workdir: str) -> str:
    """Walk up from workdir looking for a `.autotask/` directory. Stop at the
    user's home directory so the global `~/.autotask/` is never mistaken for
    a project root. Returns the project's `.autotask/` path, or "" if none."""
    current = os.path.abspath(workdir)
    home = os.path.abspath(HOME_DIR)
    while True:
        candidate = os.path.join(current, ".autotask")
        # Skip the global root: it is the home directory's own `.autotask/`
        # and is loaded separately as global scope.
        if current != home and os.path.isdir(candidate):
            return candidate
        parent = os.path.dirname(current)
        if parent == current:  # reached filesystem root
            return ""
        current = parent


class SkillLoader:
    def __init__(self, workdir: str, logger=None):
        self.workdir = workdir
        self.logger = logger
        self.global_root = GLOBAL_ROOT
        project_autotask = _find_project_autotask(workdir)
        self.project_root = (
            os.path.join(project_autotask, "skills") if project_autotask else ""
        )
        self.skills: Dict[str, Dict[str, str]] = {}

    def load(self) -> Dict[str, Dict[str, str]]:
        self.skills = {}
        self._scan(self.global_root, scope="global")
        self._scan(self.project_root, scope="project")
        return self.skills

    def get_index_block(self, enabled: Optional[List[str]] = None) -> str:
        """Return the index block. If `enabled` is a non-empty list, only
        skills whose name is in that list are included; otherwise all
        loaded skills appear."""
        if not self.skills:
            return ""
        name_filter = set(enabled) if enabled else None
        lines = ["Available skills (read the SKILL.md body to use one):"]
        included = 0
        for name in sorted(self.skills):
            if name_filter is not None and name not in name_filter:
                continue
            entry = self.skills[name]
            lines.append(
                f"- {name} [{entry['scope']}] — {entry['description']}  ({entry['path']})"
            )
            included += 1
        return "\n".join(lines) if included else ""

    def _scan(self, root: str, scope: str):
        if not os.path.isdir(root):
            return
        try:
            entries = sorted(os.listdir(root))
        except OSError as e:
            self._warn(f"Failed to list {root}: {e}")
            return
        for entry in entries:
            skill_dir = os.path.join(root, entry)
            if not os.path.isdir(skill_dir):
                continue
            md_path = os.path.join(skill_dir, SKILL_FILENAME)
            if not os.path.isfile(md_path):
                continue
            meta = self._parse_frontmatter(md_path)
            if meta is None:
                continue
            name = meta.get("name")
            desc = meta.get("description")
            if not name or not NAME_RE.match(name):
                self._warn(f"Skipping skill at {md_path}: invalid or missing name {name!r}")
                continue
            if name != entry:
                self._warn(
                    f"Skipping skill at {md_path}: directory {entry!r} "
                    f"does not match frontmatter name {name!r}"
                )
                continue
            if not desc:
                self._warn(f"Skipping skill {name!r}: missing description")
                continue
            if len(desc) > DESC_MAX:
                desc = desc[:DESC_MAX].rstrip()
            self.skills[name] = {"scope": scope, "description": desc, "path": md_path}

    def _parse_frontmatter(self, path: str) -> Optional[Dict[str, str]]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                lines = f.readlines()
        except OSError as e:
            self._warn(f"Failed to read {path}: {e}")
            return None
        if not lines or lines[0].strip() != "---":
            self._warn(f"Skipping {path}: missing frontmatter")
            return None
        meta: Dict[str, str] = {}
        for line in lines[1:]:
            if line.strip() == "---":
                return meta
            m = re.match(r"^([a-z][a-z0-9_-]*)\s*:\s*(.*)$", line.rstrip())
            if not m:
                continue
            key, value = m.group(1), m.group(2).strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            meta[key] = value
        self._warn(f"Skipping {path}: unterminated frontmatter")
        return None

    def _warn(self, msg: str):
        if self.logger is not None:
            self.logger.warning(msg)
