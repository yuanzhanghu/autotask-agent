"""Tests for modules/skill_loader.py: frontmatter parsing, validation, name filter."""
import os
import tempfile
import shutil
import unittest
from unittest.mock import patch, Mock

from modules import skill_loader as sk_mod


VALID_SKILL = (
    "---\n"
    "name: valid-skill\n"
    "description: A perfectly valid skill entry.\n"
    "---\nbody line 1\nbody line 2\n"
)


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


class TestSkillLoaderCore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.fake_home = os.path.join(self.tmp, "fake_home_xxx")
        os.makedirs(self.fake_home)
        self.global_root = os.path.join(self.fake_home, ".autotask", "skills")
        os.makedirs(self.global_root)
        self._patches = [
            patch.object(sk_mod, "HOME_DIR", self.fake_home),
            patch.object(sk_mod, "GLOBAL_ROOT", self.global_root),
        ]
        for p in self._patches:
            p.start()

        self.project = os.path.join(self.tmp, "proj")
        self.proj_skills = os.path.join(self.project, ".autotask", "skills")
        os.makedirs(self.proj_skills)

    def tearDown(self):
        for p in self._patches:
            p.stop()
        shutil.rmtree(self.tmp)

    # -- _parse_frontmatter --------------------------------------------------

    def test_parse_frontmatter_valid(self):
        _write(os.path.join(self.global_root, "vskill", "SKILL.md"), VALID_SKILL)
        sl = sk_mod.SkillLoader(self.tmp)
        meta = sl._parse_frontmatter(
            os.path.join(self.global_root, "vskill", "SKILL.md")
        )
        self.assertEqual(meta["name"], "valid-skill")
        self.assertEqual(meta["description"], "A perfectly valid skill entry.")

    def test_parse_frontmatter_quoted_value(self):
        _write(
            os.path.join(self.global_root, "qskill", "SKILL.md"),
            "---\nname: 'qname'\ndescription: \"dval\"\n---\nbody\n",
        )
        sl = sk_mod.SkillLoader(self.tmp)
        meta = sl._parse_frontmatter(
            os.path.join(self.global_root, "qskill", "SKILL.md")
        )
        self.assertEqual(meta["name"], "qname")
        self.assertEqual(meta["description"], "dval")

    def test_parse_frontmatter_non_matching_line_skipped(self):
        _write(
            os.path.join(self.global_root, "mskill", "SKILL.md"),
            "---\nname: ok\nthis is not a yaml line\ndescription: d\n---\nbody\n",
        )
        sl = sk_mod.SkillLoader(self.tmp)
        meta = sl._parse_frontmatter(
            os.path.join(self.global_root, "mskill", "SKILL.md")
        )
        self.assertNotIn("this is not a yaml line", meta)
        self.assertEqual(meta["name"], "ok")

    def test_parse_frontmatter_unterminated_warns(self):
        _write(
            os.path.join(self.global_root, "uskill", "SKILL.md"),
            "---\nname: x\ndescription: y\n",
        )
        logger = Mock()
        sl = sk_mod.SkillLoader(self.tmp, logger=logger)
        self.assertIsNone(
            sl._parse_frontmatter(os.path.join(self.global_root, "uskill", "SKILL.md"))
        )
        logger.warning.assert_called()

    def test_parse_frontmatter_missing_open_warns(self):
        _write(
            os.path.join(self.global_root, "noskill", "SKILL.md"),
            "name: x\ndescription: y\n---\nbody\n",
        )
        logger = Mock()
        sl = sk_mod.SkillLoader(self.tmp, logger=logger)
        self.assertIsNone(
            sl._parse_frontmatter(os.path.join(self.global_root, "noskill", "SKILL.md"))
        )
        logger.warning.assert_called()

    def test_parse_frontmatter_read_oserror_warns(self):
        logger = Mock()
        sl = sk_mod.SkillLoader(self.tmp, logger=logger)
        self.assertIsNone(sl._parse_frontmatter("/no/such/file.md"))
        logger.warning.assert_called()

    # -- _scan: validation paths --------------------------------------------

    def test_scan_skips_non_directory(self):
        # A file directly under the skills dir (not a dir) is skipped.
        with open(os.path.join(self.global_root, "stray.txt"), "w") as f:
            f.write("nope")
        sl = sk_mod.SkillLoader(self.tmp)
        sl.load()
        self.assertEqual(sl.skills, {})

    def test_scan_skips_dir_without_skill_md(self):
        os.makedirs(os.path.join(self.global_root, "noskillmd"))
        with open(os.path.join(self.global_root, "noskillmd", "README.md"), "w") as f:
            f.write("not a skill")
        sl = sk_mod.SkillLoader(self.tmp)
        sl.load()
        self.assertEqual(sl.skills, {})

    def test_scan_skips_missing_frontmatter(self):
        os.makedirs(os.path.join(self.global_root, "nofm"))
        _write(
            os.path.join(self.global_root, "nofm", "SKILL.md"),
            "name: x\ndescription: y\n---\nbody\n",
        )
        logger = Mock()
        sl = sk_mod.SkillLoader(self.tmp, logger=logger)
        sl.load()
        self.assertEqual(sl.skills, {})
        logger.warning.assert_called()

    def test_scan_skips_invalid_name(self):
        os.makedirs(os.path.join(self.global_root, "BadName"))
        _write(
            os.path.join(self.global_root, "BadName", "SKILL.md"),
            "---\nname: BadName\ndescription: x\n---\nbody\n",
        )
        logger = Mock()
        sl = sk_mod.SkillLoader(self.tmp, logger=logger)
        sl.load()
        self.assertNotIn("BadName", sl.skills)
        logger.warning.assert_called()

    def test_scan_skips_name_dir_mismatch(self):
        os.makedirs(os.path.join(self.global_root, "dirname"))
        _write(
            os.path.join(self.global_root, "dirname", "SKILL.md"),
            "---\nname: different\ndescription: x\n---\nbody\n",
        )
        logger = Mock()
        sl = sk_mod.SkillLoader(self.tmp, logger=logger)
        sl.load()
        self.assertNotIn("different", sl.skills)
        self.assertNotIn("dirname", sl.skills)
        logger.warning.assert_called()

    def test_scan_skips_missing_description(self):
        os.makedirs(os.path.join(self.global_root, "nodesc"))
        _write(
            os.path.join(self.global_root, "nodesc", "SKILL.md"),
            "---\nname: nodesc\n---\nbody\n",
        )
        logger = Mock()
        sl = sk_mod.SkillLoader(self.tmp, logger=logger)
        sl.load()
        self.assertNotIn("nodesc", sl.skills)
        logger.warning.assert_called()

    def test_scan_truncates_long_description(self):
        os.makedirs(os.path.join(self.global_root, "longd"))
        long_desc = "x" * 500
        _write(
            os.path.join(self.global_root, "longd", "SKILL.md"),
            f"---\nname: longd\ndescription: {long_desc}\n---\nbody\n",
        )
        sl = sk_mod.SkillLoader(self.tmp)
        sl.load()
        self.assertIn("longd", sl.skills)
        self.assertLessEqual(len(sl.skills["longd"]["description"]), sk_mod.DESC_MAX)

    def test_scan_listdir_oserror(self):
        logger = Mock()
        with patch("os.listdir", side_effect=OSError("perm denied")):
            sl = sk_mod.SkillLoader(self.tmp, logger=logger)
            sl.load()
        logger.warning.assert_called()

    # -- get_index_block -----------------------------------------------------

    def test_get_index_block_empty(self):
        sl = sk_mod.SkillLoader(self.tmp)
        self.assertEqual(sl.get_index_block(), "")

    def test_get_index_block_with_enabled_filter(self):
        os.makedirs(os.path.join(self.global_root, "alpha"))
        _write(
            os.path.join(self.global_root, "alpha", "SKILL.md"),
            "---\nname: alpha\ndescription: a\n---\nbody\n",
        )
        os.makedirs(os.path.join(self.global_root, "beta"))
        _write(
            os.path.join(self.global_root, "beta", "SKILL.md"),
            "---\nname: beta\ndescription: b\n---\nbody\n",
        )
        sl = sk_mod.SkillLoader(self.tmp)
        sl.load()
        sl = sk_mod.SkillLoader(self.tmp)
        sl.load()
        # Whitelist to alpha only.
        block = sl.get_index_block(enabled=["alpha"])
        self.assertIn("alpha", block)
        self.assertNotIn("beta", block)
        # Whitelist that matches no loaded skill -> empty block.
        self.assertEqual(sl.get_index_block(enabled=["nope"]), "")

    # -- _warn ----------------------------------------------------------------

    def test_warn_without_logger_is_noop(self):
        sl = sk_mod.SkillLoader(self.tmp, logger=None)
        sl._warn("anything")  # must not raise


if __name__ == "__main__":
    unittest.main()