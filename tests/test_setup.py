import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILLS = (
    "rex-orchestrator", "rex-auto", "rex-merge", "rex-parallel",
    "rex-resume", "rex-review", "rex-spawn", "rex-status",
)


class SetupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        bundle = self.base / "bundle"
        shutil.copytree(ROOT / "rex-orchestrator", bundle / "rex-orchestrator")
        shutil.copytree(ROOT / "shortcuts", bundle / "shortcuts")
        self.script = bundle / "rex-orchestrator/scripts/flow.py"
        self.script.chmod(0o644)
        self.claude = self.home / ".claude/skills"
        self.codex = self.home / ".agents/skills"
        self.launcher = self.home / ".local/bin/rex-flow"
        self.trust = self.home / ".claude.json"
        self.trust.write_text('{"projects":{}}\n')
        self.trust.chmod(0o600)

    def setup_cli(self):
        return subprocess.run(
            [sys.executable, "-B", str(self.script), "setup"],
            env={**os.environ, "HOME": str(self.home)},
            capture_output=True, text=True,
        )

    def check_conflict(self, path):
        result = self.setup_cli()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn(str(path), result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        links = [self.launcher, *(self.codex / skill for skill in SKILLS)]
        self.assertEqual(sum(link.is_symlink() for link in links), 0)
        self.assertFalse((self.home / ".local").exists())
        self.assertFalse(self.codex.exists())
        self.assertEqual(stat.S_IMODE(self.script.stat().st_mode), 0o644)
        self.check_trust()

    def check_trust(self):
        self.assertEqual(self.trust.read_text(), '{"projects":{}}\n')
        self.assertEqual(stat.S_IMODE(self.trust.stat().st_mode), 0o600)

    def check_installed(self, in_place=None):
        result = self.setup_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Linked rex-flow", result.stdout)
        self.assertEqual(self.launcher.readlink(), self.script)
        self.assertEqual(stat.S_IMODE(self.script.stat().st_mode), 0o744)
        skills = self.script.parents[1]
        links = [self.launcher]
        for destination in (self.codex, self.claude):
            for name in SKILLS:
                source = skills if name == "rex-orchestrator" else skills.parent / "shortcuts" / name
                link = destination / name
                self.assertEqual(link.is_symlink(), link != in_place, link)
                self.assertEqual(link.resolve(), source)
                links.append(link)
        self.check_trust()
        return [link.lstat().st_ino for link in links]

    def test_regular_file_parent_preflight_and_retry(self):
        self.claude.parent.mkdir()
        self.claude.write_text("local data")
        self.check_conflict(self.claude)
        self.assertEqual(self.claude.read_text(), "local data")
        self.claude.rename(self.claude.with_suffix(".backup"))
        self.check_installed()

    def test_read_only_parent_preflight_and_retry(self):
        self.claude.mkdir(parents=True)
        sentinel = self.claude / "custom"
        sentinel.write_text("local data")
        self.claude.chmod(0o555)
        try:
            if os.access(self.claude, os.W_OK):
                self.skipTest("Requires a user denied write access by directory mode")
            self.check_conflict(self.claude)
            self.assertEqual(stat.S_IMODE(self.claude.stat().st_mode), 0o555)
        finally:
            self.claude.chmod(0o755)
        self.assertEqual(sentinel.read_text(), "local data")
        self.check_installed()

    def test_clean_setup_twice(self):
        self.assertEqual(self.check_installed(), self.check_installed())

    def test_complete_installation_can_be_checked_in_read_only_parent(self):
        installed = self.check_installed()
        self.claude.chmod(0o555)
        try:
            self.assertEqual(self.check_installed(), installed)
            self.assertEqual(stat.S_IMODE(self.claude.stat().st_mode), 0o555)
        finally:
            self.claude.chmod(0o755)

    def test_nonsearchable_parent_preflight(self):
        self.claude.mkdir(parents=True)
        self.claude.chmod(0o666)
        try:
            if os.access(self.claude, os.X_OK):
                self.skipTest("Requires a user denied search access by directory mode")
            self.check_conflict(self.claude)
        finally:
            self.claude.chmod(0o755)
        self.assertEqual(list(self.claude.iterdir()), [])

    def test_nearest_existing_parent_must_allow_creation(self):
        parent = self.claude.parent
        parent.mkdir(mode=0o555)
        try:
            if os.access(parent, os.W_OK):
                self.skipTest("Requires a user denied write access by directory mode")
            self.check_conflict(parent)
            self.assertFalse(self.claude.exists())
        finally:
            parent.chmod(0o755)

    def test_missing_source_preflight(self):
        source = self.script.parents[2] / "shortcuts/rex-status"
        source.rename(source.with_suffix(".backup"))
        self.check_conflict(source)

    def test_dangling_symlink_parent_is_preserved(self):
        self.claude.parent.mkdir()
        missing = self.base / "missing"
        self.claude.symlink_to(missing)
        self.check_conflict(self.claude)
        self.assertEqual(self.claude.readlink(), missing)
        self.assertFalse(missing.exists())

    def test_setup_preserves_orchestrator_in_place(self):
        bundle = self.script.parents[2]
        self.claude.mkdir(parents=True)
        for name in ("rex-orchestrator", "shortcuts"):
            (bundle / name).rename(self.claude / name)
        in_place = self.claude / "rex-orchestrator"
        self.script = in_place / "scripts/flow.py"
        inode = in_place.stat().st_ino
        self.assertEqual(self.check_installed(in_place), self.check_installed(in_place))
        self.assertEqual(in_place.stat().st_ino, inode)

    def test_shared_parent_can_point_to_earlier_planned_directory(self):
        self.claude.parent.mkdir()
        relative = Path("../.agents/skills")
        self.claude.symlink_to(relative)
        self.assertFalse(self.codex.exists())
        self.assertEqual(self.check_installed(), self.check_installed())
        self.assertEqual(self.claude.readlink(), relative)

    def test_shared_parent_cannot_point_through_an_unplanned_directory(self):
        self.claude.parent.mkdir()
        relative = Path("../missing/../.agents/skills")
        self.claude.symlink_to(relative)
        self.check_conflict(self.claude)
        self.assertEqual(self.claude.readlink(), relative)
        self.assertFalse((self.home / "missing").exists())

    def test_conflicting_target_symlinks_are_preserved(self):
        self.claude.mkdir(parents=True)
        for target in (self.base / "missing", self.trust, self.claude / "rex-status"):
            with self.subTest(target=target):
                link = self.claude / "rex-status"
                link.symlink_to(target)
                try:
                    result = self.setup_cli()
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn(str(link), result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertEqual(link.readlink(), target)
                    self.assertFalse(self.launcher.is_symlink())
                    self.assertEqual(stat.S_IMODE(self.script.stat().st_mode), 0o644)
                    self.check_trust()
                finally:
                    link.unlink()

    def test_symlinked_parents_share_links_and_preserve_existing_relative_link(self):
        shared = self.base / "shared"
        shared.mkdir()
        for directory in (self.codex, self.claude):
            directory.parent.mkdir()
            directory.symlink_to(shared, target_is_directory=True)
        link = shared / "rex-status"
        relative = Path("../bundle/shortcuts/rex-status")
        link.symlink_to(relative)
        inode = link.lstat().st_ino
        self.assertEqual(self.check_installed(), self.check_installed())
        self.assertEqual(link.readlink(), relative)
        self.assertEqual(link.lstat().st_ino, inode)
        for directory in (self.codex, self.claude):
            self.assertEqual(directory.readlink(), shared)
