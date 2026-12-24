"""Tests for modules/memory_loader.py: frontmatter parsing, validation, type filter."""
import os
import tempfile
import shutil
import unittest
from unittest.mock import patch, Mock

from modules import memory_loader as mem_mod


VALID_MD = (
    "---\n"
    "name: valid-memory\n"
    "description: A perfectly valid memory entry.\n"
    "type: project\n"
    "---\nbody line 1\nbody line 2\n"
)


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


class TestMemoryLoaderCore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.fake_home = os.path.join(self.tmp, "fake_home_xxx")
        os.makedirs(self.fake_home)
        # Global root resolves to a clean dir under the fake home so the loader
        # doesn't try to read the real ~/.autotask/memory.
        self.global_root = os.path.join(self.fake_home, ".autotask", "memory")
        os.makedirs(self.global_root)
        self._patches = [
            patch.object(mem_mod, "HOME_DIR", self.fake_home),
            patch.object(mem_mod, "GLOBAL_ROOT", self.global_root),
        ]
        for p in self._patches:
            p.start()

        # Project root with one .autotask/memory dir.
        self.project = os.path.join(self.tmp, "proj")
        self.proj_memory = os.path.join(self.project, ".autotask", "memory")
        os.makedirs(self.proj_memory)

    def tearDown(self):
        for p in self._patches:
            p.stop()
        shutil.rmtree(self.tmp)

    # -- _parse_frontmatter --------------------------------------------------

    def test_parse_frontmatter_valid(self):
        _write(os.path.join(self.global_root, "ok.md"), VALID_MD)
        ml = mem_mod.MemoryLoader(self.tmp)
        meta = ml._parse_frontmatter(os.path.join(self.global_root, "ok.md"))
        self.assertEqual(meta["name"], "valid-memory")
        self.assertEqual(meta["type"], "project")

    def test_parse_frontmatter_quoted_value(self):
        _write(
            os.path.join(self.global_root, "q.md"),
            "---\nname: 'quoted-name'\ndescription: \"dq-desc\"\ntype: user\n---\nbody\n",
        )
        ml = mem_mod.MemoryLoader(self.tmp)
        meta = ml._parse_frontmatter(os.path.join(self.global_root, "q.md"))
        self.assertEqual(meta["name"], "quoted-name")
        self.assertEqual(meta["description"], "dq-desc")

    def test_parse_frontmatter_non_matching_line_skipped(self):
        _write(
            os.path.join(self.global_root, "m.md"),
            "---\n"
            "name: ok\n"
            "this line has no colon so should be skipped\n"
            "type: project\n"
            "---\nbody\n",
        )
        ml = mem_mod.MemoryLoader(self.tmp)
        meta = ml._parse_frontmatter(os.path.join(self.global_root, "m.md"))
        self.assertEqual(meta.get("name"), "ok")
        self.assertEqual(meta.get("type"), "project")
        # Unrecognized line is dropped (not present as a key).
        self.assertNotIn("this line has no colon so should be skipped", meta)

    def test_parse_frontmatter_missing_terminator_warns(self):
        _write(
            os.path.join(self.global_root, "bad.md"),
            "---\nname: unfinished\ndescription: x\ntype: user\n",
        )
        logger = Mock()
        ml = mem_mod.MemoryLoader(self.tmp, logger=logger)
        result = ml._parse_frontmatter(os.path.join(self.global_root, "bad.md"))
        self.assertIsNone(result)
        logger.warning.assert_called()

    def test_parse_frontmatter_missing_open_brace_warns(self):
        _write(
            os.path.join(self.global_root, "nofront.md"),
            "name: ok\ndescription: x\ntype: user\n---\nbody\n",
        )
        logger = Mock()
        ml = mem_mod.MemoryLoader(self.tmp, logger=logger)
        result = ml._parse_frontmatter(os.path.join(self.global_root, "nofront.md"))
        self.assertIsNone(result)
        logger.warning.assert_called()

    def test_parse_frontmatter_read_oserror_warns(self):
        logger = Mock()
        ml = mem_mod.MemoryLoader(self.tmp, logger=logger)
        result = ml._parse_frontmatter("/no/such/path.md")
        self.assertIsNone(result)
        logger.warning.assert_called()

    # -- _scan: validation paths --------------------------------------------

    def test_scan_skips_non_md_entry(self):
        # A non-md file in the memory dir should be ignored.
        with open(os.path.join(self.global_root, "junk.txt"), "w") as f:
            f.write("ignored")
        ml = mem_mod.MemoryLoader(self.tmp)
        ml.load()
        self.assertEqual(ml.memories, {})

    def test_scan_skips_directory_named_md(self):
        # A directory ending in .md is not a file, must be skipped.
        os.makedirs(os.path.join(self.global_root, "notmem.md"))
        ml = mem_mod.MemoryLoader(self.tmp)
        ml.load()
        self.assertEqual(ml.memories, {})

    def test_scan_skips_missing_frontmatter(self):
        _write(
            os.path.join(self.global_root, "nofm.md"),
            "name: x\ndescription: y\ntype: user\n---\nbody\n",
        )
        logger = Mock()
        ml = mem_mod.MemoryLoader(self.tmp, logger=logger)
        ml.load()
        self.assertEqual(ml.memories, {})
        logger.warning.assert_called()

    def test_scan_skips_invalid_name(self):
        # Name with capital letters fails the NAME_RE.
        _write(
            os.path.join(self.global_root, "BadName.md"),
            "---\nname: BadName\ndescription: x\ntype: user\n---\nbody\n",
        )
        logger = Mock()
        ml = mem_mod.MemoryLoader(self.tmp, logger=logger)
        ml.load()
        self.assertNotIn("BadName", ml.memories)
        logger.warning.assert_called()

    def test_scan_skips_name_filename_mismatch(self):
        # The frontmatter `name` must equal the filename stem.
        _write(
            os.path.join(self.global_root, "filename.md"),
            "---\nname: different\ndescription: x\ntype: user\n---\nbody\n",
        )
        logger = Mock()
        ml = mem_mod.MemoryLoader(self.tmp, logger=logger)
        ml.load()
        self.assertNotIn("filename", ml.memories)
        logger.warning.assert_called()

    def test_scan_skips_missing_description(self):
        _write(
            os.path.join(self.global_root, "nodesc.md"),
            "---\nname: nodesc\ntype: user\n---\nbody\n",
        )
        logger = Mock()
        ml = mem_mod.MemoryLoader(self.tmp, logger=logger)
        ml.load()
        self.assertNotIn("nodesc", ml.memories)
        logger.warning.assert_called()

    def test_scan_skips_missing_type(self):
        _write(
            os.path.join(self.global_root, "notype.md"),
            "---\nname: notype\ndescription: x\n---\nbody\n",
        )
        logger = Mock()
        ml = mem_mod.MemoryLoader(self.tmp, logger=logger)
        ml.load()
        self.assertNotIn("notype", ml.memories)
        logger.warning.assert_called()

    def test_scan_warns_on_unknown_type_but_loads(self):
        _write(
            os.path.join(self.global_root, "weird.md"),
            "---\nname: weird\ndescription: x\ntype: not_a_real_type\n---\nbody\n",
        )
        logger = Mock()
        ml = mem_mod.MemoryLoader(self.tmp, logger=logger)
        ml.load()
        # Even with an unknown type, the entry is loaded (warning only).
        self.assertIn("weird", ml.memories)
        self.assertEqual(ml.memories["weird"]["type"], "not_a_real_type")
        logger.warning.assert_called()

    def test_scan_truncates_long_description(self):
        long_desc = "x" * 500  # way past DESC_MAX=150
        _write(
            os.path.join(self.global_root, "longd.md"),
            f"---\nname: longd\ndescription: {long_desc}\ntype: user\n---\nbody\n",
        )
        ml = mem_mod.MemoryLoader(self.tmp)
        ml.load()
        self.assertIn("longd", ml.memories)
        # Truncated to DESC_MAX or less (rstrip may shorten by one).
        self.assertLessEqual(len(ml.memories["longd"]["description"]), mem_mod.DESC_MAX)

    def test_scan_handles_listdir_oserror(self):
        # If listdir raises, _scan should warn and return cleanly.
        logger = Mock()
        with patch("os.listdir", side_effect=OSError("perm denied")):
            ml = mem_mod.MemoryLoader(self.tmp, logger=logger)
            ml.load()  # must not raise
        logger.warning.assert_called()

    # -- get_index_block -----------------------------------------------------

    def test_get_index_block_empty(self):
        ml = mem_mod.MemoryLoader(self.tmp)
        self.assertEqual(ml.get_index_block(), "")

    def test_get_index_block_with_type_filter(self):
        _write(
            os.path.join(self.global_root, "u.md"),
            "---\nname: u\ndescription: user-mem\ntype: user\n---\nbody\n",
        )
        _write(
            os.path.join(self.global_root, "p.md"),
            "---\nname: p\ndescription: project-mem\ntype: project\n---\nbody\n",
        )
        ml = mem_mod.MemoryLoader(self.tmp)
        ml.load()
        # Filter to project only
        block = ml.get_index_block(types=["project"])
        self.assertIn("project-mem", block)
        self.assertNotIn("user-mem", block)
        # Empty filter set returns nothing.
        self.assertEqual(ml.get_index_block(types=["nonexistent"]), "")

    # -- _warn ----------------------------------------------------------------

    def test_warn_without_logger_is_noop(self):
        ml = mem_mod.MemoryLoader(self.tmp, logger=None)
        # Just must not raise.
        ml._warn("anything")


if __name__ == "__main__":
    unittest.main()
