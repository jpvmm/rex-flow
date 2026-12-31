"""Selected public CLI behavior from Rex Flow v0.2.0."""
from contextlib import redirect_stderr, redirect_stdout
import io
import os
import sys
import unittest
from unittest.mock import patch

import test_flow


class CliContractTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"PATH": os.environ.get("PATH", os.defpath)}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.sandbox = test_flow.FlowTest()
        self.addCleanup(self.sandbox.doCleanups)
        self.sandbox.setUp()

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["rex-flow", *args]), redirect_stdout(out), redirect_stderr(err):
            try:
                code = test_flow.flow.main()
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_spawn_preview_accepts_write_paths_and_fresh_context(self):
        code, out, err = self.cli("spawn", "login", "codex", "Fix the redirect",
                                  "--files", "src/auth", "tests/auth", "--fresh", "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertIn("login", out)
        self.assertIn("fresh", out)
        self.assertFalse(self.sandbox.tabs)

    def test_review_help_offers_reviewer_choice_and_repeat_review(self):
        code, out, err = self.cli("review", "--help")
        self.assertEqual(code, 0, err)
        self.assertIn("--agent", out.split())
        self.assertIn("--new", out.split())

    def test_merge_requires_a_task_id_and_rejects_changes_requested(self):
        before = test_flow.flow.head(self.sandbox.repo)
        self.sandbox.reviewed("login", "CHANGES")

        code, _, err = self.cli("merge")
        self.assertEqual(code, 2, err)
        self.assertIn("merge", err)

        code, _, err = self.cli("merge", "login")
        self.assertEqual(code, 1, err)
        self.assertIn("review", err.lower())
        self.assertEqual(test_flow.flow.head(self.sandbox.repo), before)
