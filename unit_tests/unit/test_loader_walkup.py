"""Tests for the walk-up behavior of SkillLoader / MemoryLoader. A sub-agent
spawned with a workdir nested below the project root should still see the
project's `.autotask/` skills + memories — the loader walks up until it
finds one, stopping at home to avoid mistaking `~/.autotask/` as project."""
import os
import tempfile
import shutil
import unittest
from unittest.mock import patch

from modules import skill_loader as sk_mod
from modules import memory_loader as mem_mod


SKILL_FRONTMATTER = (
    "---\n"
    "name: walkup-skill\n"
    "description: Test skill for walk-up coverage\n"
    "---\n"
    "body\n"
)

MEMORY_FRONTMATTER = (
    "---\n"
    "name: walkup-memory\n"
    "description: Test memory for walk-up coverage\n"
    "type: project\n"
    "---\n"
    "body\n"
)


class TestLoaderWalkUp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.project = os.path.join(self.tmp, "proj")
        self.subdir = os.path.join(self.project, "deeper", "still_deeper")
        os.makedirs(self.subdir)
        os.makedirs(os.path.join(self.project, ".autotask", "skills", "walkup-skill"))
        os.makedirs(os.path.join(self.project, ".autotask", "memory"))
        with open(
            os.path.join(self.project, ".autotask", "skills", "walkup-skill", "SKILL.md"),
            "w",
        ) as f:
            f.write(SKILL_FRONTMATTER)
        with open(
            os.path.join(self.project, ".autotask", "memory", "walkup-memory.md"),
            "w",
        ) as f:
            f.write(MEMORY_FRONTMATTER)
        # Pretend home is outside the tmp tree so the walk doesn't bail early
        # and the global root resolves to a path with no skills/memories.
        self.fake_home = os.path.join(self.tmp, "fake_home_xxx")
        os.makedirs(self.fake_home)
        self._patches = [
            patch.object(sk_mod, "HOME_DIR", self.fake_home),
            patch.object(sk_mod, "GLOBAL_ROOT", os.path.join(self.fake_home, ".autotask", "skills")),
            patch.object(mem_mod, "HOME_DIR", self.fake_home),
            patch.object(mem_mod, "GLOBAL_ROOT", os.path.join(self.fake_home, ".autotask", "memory")),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        shutil.rmtree(self.tmp)

    def test_skill_workdir_at_project_root(self):
        sl = sk_mod.SkillLoader(self.project)
        sl.load()
        self.assertIn("walkup-skill", sl.skills)
        self.assertEqual(sl.skills["walkup-skill"]["scope"], "project")

    def test_skill_workdir_below_project_root(self):
        sl = sk_mod.SkillLoader(self.subdir)
        sl.load()
        self.assertIn(
            "walkup-skill", sl.skills,
            "walk-up should find project .autotask from a nested workdir",
        )
        self.assertEqual(sl.skills["walkup-skill"]["scope"], "project")

    def test_skill_workdir_unrelated_does_not_grab_home(self):
        unrelated = os.path.join(self.tmp, "unrelated_dir")
        os.makedirs(unrelated)
        sl = sk_mod.SkillLoader(unrelated)
        sl.load()
        self.assertNotIn("walkup-skill", sl.skills)

    def test_skill_workdir_at_home_does_not_promote_global(self):
        # Put a fake "skill" inside the fake home's .autotask
        os.makedirs(os.path.join(self.fake_home, ".autotask", "skills", "homeskill"))
        with open(
            os.path.join(self.fake_home, ".autotask", "skills", "homeskill", "SKILL.md"),
            "w",
        ) as f:
            f.write(
                "---\nname: homeskill\ndescription: Global skill\n---\nbody\n"
            )
        sl = sk_mod.SkillLoader(self.fake_home)
        sl.load()
        # The global skill should appear as scope=global, never as scope=project.
        self.assertEqual(sl.skills["homeskill"]["scope"], "global")

    def test_memory_workdir_below_project_root(self):
        ml = mem_mod.MemoryLoader(self.subdir)
        ml.load()
        self.assertIn(
            "walkup-memory", ml.memories,
            "walk-up should find project .autotask/memory from a nested workdir",
        )
        self.assertEqual(ml.memories["walkup-memory"]["scope"], "project")


if __name__ == "__main__":
    unittest.main()
