"""Layered memory system. Scans a global tree and a per-project tree for
memory entries (markdown files with frontmatter), and produces an index block
the orchestrator injects into the model's initial context. Memory bodies are
loaded by the model on demand via read_file."""
import os
import re
from typing import Dict, List, Optional


MEMORY_GLOB_EXT = ".md"
NAME_RE = re.compile(r"^[a-z0-9_-]{1,60}$")
DESC_MAX = 150
KNOWN_TYPES = {"user", "feedback", "project", "reference"}
GLOBAL_ROOT = os.path.expanduser("~/.autotask/memory")
HOME_DIR = os.path.expanduser("~")


def _find_project_autotask(workdir: str) -> str:
    """Walk up from workdir looking for a `.autotask/` directory. Stop at the
    user's home directory so the global `~/.autotask/` is never mistaken for
    a project root. Returns the project's `.autotask/` path, or "" if none."""
    current = os.path.abspath(workdir)
    home = os.path.abspath(HOME_DIR)
    while True:
        candidate = os.path.join(current, ".autotask")
        if current != home and os.path.isdir(candidate):
            return candidate
        parent = os.path.dirname(current)
        if parent == current:
            return ""
        current = parent


class MemoryLoader:
    def __init__(self, workdir: str, logger=None):
        self.workdir = workdir
        self.logger = logger
        self.global_root = GLOBAL_ROOT
        project_autotask = _find_project_autotask(workdir)
        self.project_root = (
            os.path.join(project_autotask, "memory") if project_autotask else ""
        )
        self.memories: Dict[str, Dict[str, str]] = {}

    def load(self) -> Dict[str, Dict[str, str]]:
        self.memories = {}
        self._scan(self.global_root, scope="global")
        self._scan(self.project_root, scope="project")
        return self.memories

    def get_index_block(self, types: Optional[List[str]] = None) -> str:
        """Return the index block. If `types` is a non-empty list, only entries
        whose `type` is in that list are included; otherwise all entries appear."""
        if not self.memories:
            return ""
        type_filter = set(types) if types else None
        lines = ["Memory (read body to use):"]
        included = 0
        for name in sorted(self.memories):
            entry = self.memories[name]
            if type_filter is not None and entry["type"] not in type_filter:
                continue
            lines.append(
                f"- {name} [{entry['type']}, {entry['scope']}] — {entry['description']}  ({entry['path']})"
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
            if not entry.endswith(MEMORY_GLOB_EXT):
                continue
            path = os.path.join(root, entry)
            if not os.path.isfile(path):
                continue
            meta = self._parse_frontmatter(path)
            if meta is None:
                continue
            name = meta.get("name")
            desc = meta.get("description")
            mtype = meta.get("type")
            expected_name = entry[: -len(MEMORY_GLOB_EXT)]
            if not name or not NAME_RE.match(name):
                self._warn(f"Skipping memory at {path}: invalid or missing name {name!r}")
                continue
            if name != expected_name:
                self._warn(
                    f"Skipping memory at {path}: filename {expected_name!r} "
                    f"does not match frontmatter name {name!r}"
                )
                continue
            if not desc:
                self._warn(f"Skipping memory {name!r}: missing description")
                continue
            if not mtype:
                self._warn(f"Skipping memory {name!r}: missing type")
                continue
            if mtype not in KNOWN_TYPES:
                self._warn(
                    f"Memory {name!r} has unknown type {mtype!r}; "
                    f"loading anyway but agent filtering may exclude it"
                )
            if len(desc) > DESC_MAX:
                desc = desc[:DESC_MAX].rstrip()
            self.memories[name] = {
                "scope": scope,
                "type": mtype,
                "description": desc,
                "path": path,
            }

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
