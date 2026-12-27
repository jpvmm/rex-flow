"""Exercise the real CLI logic and Git, replacing only Rex transport and agent discovery."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rex-orchestrator/scripts"))
import flow


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.base = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.base / "sample project"
        self.repo.mkdir()
        self.stack.callback(os.chdir, Path.cwd())
        os.chdir(self.repo)
        self.stack.enter_context(patch.dict(os.environ, {
            "REX_BLOCK": "original-pane", "XDG_DATA_HOME": str(self.base / "local data"),
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
        }))
        self.stack.enter_context(patch.object(Path, "home", return_value=self.base / "user"))
        self.stack.enter_context(patch.object(flow, "rex", side_effect=self.rex))
        self.stack.enter_context(patch.object(flow.shutil, "which", side_effect=lambda exe: "/bin/" + exe))
        self.tabs = {}
        self.fail = False
        flow.git(".", "init", "-b", "main")
        flow.git(".", "config", "user.name", "Test")
        flow.git(".", "config", "user.email", "test@example.invalid")
        self.commit(self.repo, "shared", "start")

    def rex(self, *args):
        if args[:2] == ("session", "inspect"):
            self.assertEqual(args[2], "--json")
            return "{}"
        if args[:2] == ("block", "ls"):
            return "\n".join(self.tabs)
        self.assertEqual(args[:4], ("window", "new", "-s", "original-pane"))
        self.assertIn("--focus=false", args)
        self.assertTrue(Path(args[args.index("-c") + 1]).is_dir())
        if self.fail:
            raise flow.Error("timeout")
        key = f"pane-{len(self.tabs)}"
        self.tabs[key] = args[args.index("--") + 1:]
        return json.dumps({"block_ids": [key], "window_id": "tab-" + key})

    def cli(self, *words):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            flow.execute(flow.parser().parse_args(words))
        return out.getvalue()

    def commit(self, work, file, contents):
        (work / file).write_text(contents)
        flow.git(work, "add", file)
        flow.git(work, "commit", "-m", "Sample")
        return flow.head(work)

    def finish(self, name, file, content):
        folder = flow.Project().home / name
        sha = self.commit(folder / "code", file, content)
        (folder / "notes/handoff.md").write_text(f"READY {sha}\nPassed checks.")
        self.cli("review", name)
        review = Path(flow.Project().task(name)["review"]["file"])
        review.write_text(f"APPROVED {sha}\nVerified tests.")
        return sha

    def test_parallel_review_and_dependencies(self):
        plan = self.base / "plan.json"
        plan.write_text(json.dumps({"tasks": [
            dict(id="api", agent="codex", goal="Build API"),
            dict(id="ui", agent="claude", goal="Build UI"),
            dict(id="test", agent="codex", goal="Integrate", after=["api", "ui"])
        ]}))
        self.cli("parallel", str(plan), "--dry-run")
        self.assertFalse(flow.Project().home.exists())
        self.cli("parallel", str(plan))
        self.assertEqual(len(self.tabs), 2)
        self.finish("api", "api", "one")
        self.assertEqual(self.tabs["pane-2"][0], "/bin/claude")
        self.cli("merge", "api")
        self.cli("run")
        self.assertEqual(len(self.tabs), 3)
        self.finish("ui", "ui", "two")
        self.cli("merge", "ui")
        self.cli("run")
        work = flow.Project().home / "test/code"
        self.assertEqual((work / "api").read_text(), "one")
        self.assertEqual((work / "ui").read_text(), "two")
        self.assertEqual(json.loads(self.cli("status", "--json"))["tasks"][2]["pane"], "open")
        self.assertIn("Verified tests", self.cli("show", "api"))

    def test_conflict_and_stale_approval(self):
        self.cli("spawn", "auth", "claude", "fix")
        self.finish("auth", "shared", "worker")
        target = self.commit(self.repo, "shared", "different")
        with self.assertRaises(flow.Error):
            self.cli("merge", "auth")
        self.assertEqual(flow.head(self.repo), target)
        flow.clean(self.repo)
        folder = flow.Project().home / "auth"
        sha = self.commit(folder / "code", "shared", "updated")
        (folder / "notes/handoff.md").write_text(f"READY {sha}\nNew tests passed.")
        with self.assertRaisesRegex(flow.Error, "stale"):
            self.cli("merge", "auth")

    def test_changed_review_checkout_cannot_approve(self):
        target = flow.head(self.repo)
        self.cli("spawn", "login", "claude", "Fix login")
        self.finish("login", "login", "change")
        review = Path(flow.Project().task("login")["attempts"][-1]["cwd"])
        (review / "login").write_text("local adjustments")
        with self.assertRaisesRegex(flow.Error, "set aside"):
            self.cli("merge", "login")
        flow.git(review, "checkout", "--detach", "-f", target)
        with self.assertRaisesRegex(flow.Error, "review checkout moved"):
            self.cli("merge", "login")
        self.assertEqual(flow.head(self.repo), target)

    def test_new_dispatch_does_not_launch_unrelated_queued_work(self):
        with patch.object(flow.shutil, "which", return_value=None):
            with self.assertRaisesRegex(flow.Error, "still queued"):
                self.cli("spawn", "pending", "claude", "Waiting for Claude")
        self.assertFalse((flow.Project().home / "pending/code").exists())
        self.cli("spawn", "now", "codex", "New request")
        self.assertEqual(len(self.tabs), 1)
        self.assertEqual(flow.Project().task("pending")["state"], "queued")
        self.cli("run")
        self.assertEqual(len(self.tabs), 2)

    def test_dirty_target_does_not_persist_a_plan(self):
        (self.repo / "shared").write_text("work in progress")
        with self.assertRaisesRegex(flow.Error, "set aside"):
            self.cli("spawn", "dirty", "codex", "Fix this")
        self.assertFalse(flow.Project().file.exists())
        self.assertFalse(self.tabs)

    def test_setup_preserves_existing_skills(self):
        existing = flow.skill_dir("claude") / "rex-spawn"
        existing.mkdir(parents=True)
        (existing / "SKILL.md").write_text("local customizations")
        with self.assertRaisesRegex(flow.Error, "Will not replace"):
            self.cli("setup")
        self.assertEqual((existing / "SKILL.md").read_text(), "local customizations")
        self.assertFalse((flow.skill_dir("codex") / "rex-orchestrator").exists())

    def test_uncertain_launch_and_handoff(self):
        self.fail = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("spawn", "task", "codex", "a goal $(false)")
        self.fail = False
        self.cli("run")
        self.assertFalse(self.tabs)
        with self.assertRaisesRegex(flow.Error, "unrecorded"):
            self.cli("resume", "task")
        self.cli("resume", "task", "--checked")
        self.assertIn("$(false)", self.tabs["pane-0"][-1])
        with self.assertRaisesRegex(flow.Error, "open"):
            self.cli("resume", "task")
        self.tabs.clear()
        self.cli("resume", "task", "--agent", "claude")
        self.assertEqual(self.tabs["pane-0"][0], "/bin/claude")

    def test_skill_links_and_pstack(self):
        self.cli("setup")
        self.cli("setup")
        for agent in flow.HOSTS:
            dest = flow.skill_dir(agent)
            self.assertTrue((dest / "rex-auto/SKILL.md").is_file())
            (dest / "poteto-mode").mkdir()
            (dest / "poteto-mode/SKILL.md").touch()
        self.cli("spawn", "auth", "claude", "fix")
        self.assertIn("/poteto-mode", self.tabs["pane-0"][-1])
        self.finish("auth", "auth", "test")
        self.assertIn("$poteto-mode", self.tabs["pane-1"][-1])

    def test_invalid_plans(self):
        for name in ("../dir", "-switch", "x\n", "two words"):
            with self.assertRaises(flow.Error):
                self.cli("spawn", "--", name, "codex", "task")
        with self.assertRaisesRegex(flow.Error, "cycle"):
            flow.validate({"tasks": [dict(id="a", goal="one", agent="codex", after=["a"])]}, {})
        self.assertFalse(flow.Project().home.exists())

    def test_coordinator_plan_and_blocked_handoff(self):
        output = self.cli("auto", "build login")
        plan = Path(output.split("Plan location: ")[1].strip())
        self.assertIn(str(plan), self.tabs["pane-0"][-1])
        plan.write_text(json.dumps({"tasks": [dict(id="login", agent="claude", goal="login")]}))
        self.cli("parallel", plan.name)
        handoff = flow.Project().home / "login/notes/handoff.md"
        handoff.write_text("BLOCKED\nWaiting on a fixture.")
        self.tabs.clear()
        self.cli("resume", "login", "--agent", "codex")
        handoff.write_text("BLOCKED\nWaiting on a token.")
        report = self.cli("show", "login")
        self.assertIn("Waiting on a fixture.", report)
        self.assertIn("Waiting on a token.", report)
