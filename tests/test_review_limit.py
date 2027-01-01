import contextlib
import io
from pathlib import Path
import unittest
from unittest.mock import patch

import test_flow
from test_flow import flow


class ReviewLimitTest(unittest.TestCase):
    def setUp(self):
        self.fixture = test_flow.FlowTest()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.cli = self.fixture.cli

    def ready(self, name, contents):
        folder = flow.Project().home / name
        sha = self.fixture.commit(folder / "code", f"{name}.py", contents)
        (folder / "notes/handoff.md").write_text(f"READY {sha}\nPassed checks.")
        self.fixture.settle()
        return sha

    def approve(self, name, sha):
        report = Path(flow.Project().task(name)["review"]["file"])
        report.write_text(f"APPROVED {sha}\nVerified.")
        self.fixture.settle()
        return report

    def assert_at_limit(self, name, limit, count, *options):
        project = flow.Project()
        state = project.file.read_bytes()
        worktrees = flow.git(project.root, "worktree", "list", "--porcelain")
        launches = self.fixture.commands.copy()
        error = io.StringIO()
        with patch.object(flow.shutil, "which", return_value=None), patch(
                "sys.argv", ["rex-flow", "review", name, "--max-reviews", str(limit), *options]
        ), contextlib.redirect_stderr(error):
            self.assertEqual(flow.main(), 1)
        self.assertIn(f"{count} recorded reviewer attempts", error.getvalue())
        self.assertIn(f"limit {limit}", error.getvalue())
        self.assertIn(f"Use show {name} or status", error.getvalue())
        self.assertEqual(project.file.read_bytes(), state)
        self.assertEqual(flow.git(project.root, "worktree", "list", "--porcelain"), worktrees)
        self.assertEqual(self.fixture.commands, launches)

    def test_cap_blocks_dirty_replacement_but_preserves_lookup_and_legacy_dispatch(self):
        sha, _ = self.fixture.reviewed("api", "APPROVED")
        for _ in range(2):
            self.cli("review", "api", "--new", "--max-reviews", "3")
            report = self.approve("api", sha)
        project = flow.Project()
        state = project.file.read_bytes()
        for limit in ("3", "3", "0"):
            with self.subTest(limit=limit):
                self.assertIn("already covers", self.cli("review", "api", "--max-reviews", limit))
                self.assertEqual(project.file.read_bytes(), state)
        self.assert_at_limit("api", 3, 3, "--new")
        (report.parent.parent / "code/api.py").write_text("dirty checkout")
        self.assert_at_limit("api", 3, 3)
        self.assertIn("→ claude reviewer", self.cli("review", "api"))

    def test_changed_commit_keeps_count_and_other_task_has_its_own_budget(self):
        first, _ = self.fixture.reviewed("api", "APPROVED")
        second = self.ready("api", "v2")
        self.assertNotEqual(first, second)
        self.assert_at_limit("api", 1, 1)

        self.cli("spawn", "docs", "codex", "Update docs")
        self.ready("docs", "v1")
        self.assert_at_limit("docs", 0, 0)
        self.assertIn("→ claude reviewer", self.cli("review", "docs", "--max-reviews", "1"))

    def test_failed_and_uncertain_attempts_count_across_providers(self):
        self.cli("spawn", "api", "codex", "Add endpoint")
        self.ready("api", "v1")
        self.cli("review", "api", "--max-reviews", "2")
        failed = flow.Project().task("api")["attempts"][-1]
        Path(failed["exit_file"]).write_text("1\n")
        self.fixture.tabs.pop(failed["block"])
        self.fixture.fail_launch = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("review", "api", "--agent", "deepseek", "--max-reviews", "2")
        self.fixture.fail_launch = False
        self.assert_at_limit("api", 2, 2, "--checked", "--new")
        self.fixture.tabs.clear()
        self.assertIn("→ codex worker", self.cli("resume", "api", "--checked"))

    def test_review_limit_requires_a_non_negative_integer_and_is_review_only(self):
        for command, value in (("review", "-1"), ("review", "abc"), ("resume", "0")):
            with self.subTest(command=command, value=value), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    self.cli(command, "api", "--max-reviews", value)
                self.assertEqual(error.exception.code, 2)

    def test_launched_roles_keep_their_brief_headers_and_share_one_session_reminder(self):
        self.cli("spawn", "api", "codex", "Add endpoint", "--tab")
        self.ready("api", "v1")
        self.cli("review", "api")
        self.cli("council", "start", "design", "How should we design this?")
        briefs = {argv[-1].splitlines()[0]: argv[-1] for argv in self.fixture.tabs.values()}
        self.assertEqual(set(briefs), {
            "Rex worker · api", "Rex reviewer · api",
            "Rex council · architect · design", "Rex council · critic · design",
            "Rex council · security · design", "Rex council · simplifier · design",
        })
        for header, brief in briefs.items():
            with self.subTest(header=header):
                self.assertEqual(brief.count("already named for this project"), 1)
                self.assertIn("Preserve its name, tabs, and user settings.", brief)
