import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_flow
from test_flow import flow


class NoninteractiveTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_flow.FlowTest()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.cli = self.fixture.cli
        self.repo = self.fixture.repo
        self.env = os.environ
        self.env.update(REX_FLOW_SHELL="bash", REX_SERVER="unix:///test")
        self.env.pop("REX_FLOW_FINITE", None)
        self.home = Path.home()
        self.policy = self.home / ".config/rex/flow-permissions"
        self.policy.parent.mkdir(parents=True)
        self.policy.write_text("bypass\n")
        self.codex_config = Path(self.env["CODEX_HOME"]) / "config.toml"
        self.codex_config.parent.mkdir()
        self.codex_config.write_text(f'[projects.{json.dumps(str(self.repo))}]\ntrust_level = "trusted"\n')
        self.claude_config = self.home / ".claude.json"
        self.claude_config.write_text(json.dumps({
            "projects": {str(self.repo): {"hasTrustDialogAccepted": True}},
        }))
        self.bin = self.fixture.base / "bin"
        self.bin.mkdir()
        for agent in ("codex", "claude", "dsh"):
            path = self.bin / agent
            path.write_text(f"#!{sys.executable}\n" + """
import json, os, sys
from pathlib import Path

agent = Path(sys.argv[0]).name
if sys.argv[-1] == "--help":
    if os.environ.get("NO_FINITE") != agent:
        print("Usage: codex exec [OPTIONS] [PROMPT] --dangerously-bypass-approvals-and-sandbox"
              if agent == "codex" else "--print --session-id --dangerously-skip-permissions")
    sys.exit(0)
print(json.dumps([os.getcwd(), sys.stdin.read(), *sys.argv[1:]]))
sys.exit(int(os.environ.get("FAKE_EXIT", 0)))
""")
            path.chmod(0o700)
        self.fixture.stack.enter_context(patch.object(flow.shutil, "which",
                                                      side_effect=lambda exe: str(self.bin / exe)))

    def attempt(self, name):
        return flow.Project().task(name)["attempts"][-1]

    def close(self):
        self.fixture.tabs.clear()

    def execute_provider(self, run, code=0, *, env=None, cwd=None):
        command = self.fixture.commands[run["block"]]
        result = subprocess.run(command, cwd=cwd or run["cwd"],
                                env=dict(self.env, FAKE_EXIT=str(code), **(env or {})), input="unexpected input",
                                text=True, capture_output=True, timeout=10)
        return result

    def run_provider(self, run, code=0):
        result = self.execute_provider(run, code)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(flow.runtime.exit_status(run), code)
        cwd, stdin, *args = json.loads(result.stdout)
        self.assertEqual((cwd, stdin), (run["cwd"], ""))
        self.fixture.tabs.pop(run["block"])
        return args

    def ready(self, worker, content="change"):
        self.fixture.commit(Path(worker["cwd"]), "feature", content)
        sha = flow.head(worker["cwd"])
        Path(worker["output"]).write_text(f"READY {sha}\nVerified worker changes.\n")
        return sha

    def verdict(self, review, sha, word):
        data = f"{word} {sha}\nIndependent findings and checks.\n"
        Path(review["output"]).write_text(data)
        return data

    def test_finite_reviewer_and_legacy_worker_in_both_directions(self):
        for worker_agent, reviewer_agent, native in (
                ("codex", "claude", "--print"), ("claude", "codex", "exec")):
            if reviewer_agent == "codex" and sys.version_info < (3, 11):
                continue
            with self.subTest(reviewer=reviewer_agent):
                name = f"{reviewer_agent}-review"
                self.cli("spawn", name, worker_agent, "Implement feature")
                worker = self.attempt(name)
                self.assertNotIn("finite", worker)
                sha = self.ready(worker, name)
                self.close()
                original = self.claude_config.read_bytes(), self.codex_config.read_bytes()
                with patch.dict(self.env, REX_FLOW_FINITE="1"):
                    self.cli("review", name, "--agent", reviewer_agent)
                review = self.attempt(name)
                self.assertIs(review["finite"], True)
                data = self.verdict(review, sha, "APPROVED")
                with self.assertRaisesRegex(flow.Error, "Missing, negative or stale review"):
                    self.cli("merge", name)
                args = self.run_provider(review)
                self.assertEqual(args[:3], [native, flow.BYPASS_FLAGS[reviewer_agent], "--"])
                self.assertIn("Independently inspect git diff", args[-1])
                self.assertEqual(Path(review["output"]).read_text(), data)
                self.assertEqual((self.claude_config.read_bytes(), self.codex_config.read_bytes()), original)
                self.cli("merge", name)
                self.assertEqual(flow.git(self.repo, "show", "HEAD:feature"), name)

    @unittest.skipUnless(sys.version_info >= (3, 11), "Codex preflight uses tomllib")
    def test_same_task_corrections_in_both_directions(self):
        for agent, reviewer in (("codex", "claude"), ("claude", "codex")):
            with self.subTest(worker=agent), patch.dict(self.env, REX_FLOW_FINITE="1"):
                name = f"{agent}-fix"
                self.cli("spawn", name, agent, "Implement feature")
                worker = self.attempt(name)
                sha = self.ready(worker, name)
                notes = Path(worker["output"]).parent
                handoff = Path(worker["output"]).read_bytes()
                self.fixture.status[worker["block"]] = [dict(app=agent, state="done")]
                with self.assertRaisesRegex(flow.Error, "successful exit"):
                    self.cli("review", name)
                with self.assertRaisesRegex(flow.Error, "Follow-up cannot type"):
                    self.cli("followup", name, "--note", "Keep the draft")
                args = self.run_provider(worker)
                if agent == "claude":
                    self.assertEqual(args[2:5], ["--session-id", worker["session_id"], "--"])
                else:
                    self.assertEqual(args[:3], ["exec", flow.BYPASS_FLAGS["codex"], "--"])
                self.cli("review", name)
                review = self.attempt(name)
                self.assertEqual(review["agent"], reviewer)
                feedback = self.verdict(review, sha, "CHANGES")
                self.run_provider(review)
                with self.assertRaisesRegex(flow.Error, "--fresh"):
                    self.cli("resume", name)
                self.assertEqual(Path(worker["output"]).read_bytes(), handoff)
                self.cli("resume", name, "--fresh")
                correction = self.attempt(name)
                self.assertEqual(Path(correction["output"]).parent, notes)
                self.assertEqual((notes / "feedback.md").read_text(), feedback)
                self.assertEqual((notes / "previous-3.md").read_bytes(), handoff)
                new_sha = self.ready(correction, f"{name} corrected")
                self.assertNotEqual(new_sha, sha)
                self.assertNotIn("--resume", self.run_provider(correction)[:-1])
                self.cli("review", name)
                final_review = self.attempt(name)
                self.assertEqual(final_review["agent"], reviewer)
                self.verdict(final_review, new_sha, "APPROVED")
                self.run_provider(final_review)
                self.cli("merge", name)
                self.assertEqual(flow.git(self.repo, "show", "HEAD:feature"), f"{name} corrected")
                self.assertEqual(self.fixture.typed, [])

    def test_rejected_preflight_keeps_queue_and_retry_evidence(self):
        self.env.update(REX_FLOW_FINITE="1", NO_FINITE="claude")
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaisesRegex(flow.Error, "still queued"):
            self.cli("spawn", "retry", "claude", "Implement feature")
        self.assertIn("required finite CLI options", err.getvalue())
        project = flow.Project()
        self.assertEqual(project.task("retry")["state"], "queued")
        self.assertEqual(project.task("retry")["attempts"], [])
        self.assertFalse(project.work(project.task("retry")).exists())
        self.env.pop("NO_FINITE")
        trusted = self.claude_config.read_bytes()
        config = json.loads(trusted)
        config["projects"][str(project.work(project.task("retry")))] = {"hasTrustDialogAccepted": 1}
        self.claude_config.write_text(json.dumps(config))
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaisesRegex(flow.Error, "still queued"):
            self.cli("run", "--task", "retry")
        self.assertIn("existing claude trust", err.getvalue())
        self.assertFalse(project.work(project.task("retry")).exists())
        self.claude_config.write_bytes(trusted)
        self.cli("run", "--task", "retry")
        worker = self.attempt("retry")
        self.ready(worker)
        self.close()
        handoff = Path(worker["output"]).read_bytes()
        self.claude_config.write_text('{"projects":{}}')
        with self.assertRaisesRegex(flow.Error, "existing claude trust"):
            self.cli("resume", "retry", "--fresh")
        self.assertEqual(flow.Project().task("retry")["attempts"], [worker])
        self.assertEqual(Path(worker["output"]).read_bytes(), handoff)

    def test_failed_reviewer_cannot_supply_approval_or_feedback(self):
        self.cli("spawn", "result", "codex", "Implement feature")
        worker = self.attempt("result")
        sha = self.ready(worker)
        self.close()
        self.env["REX_FLOW_FINITE"] = "1"
        self.cli("review", "result")
        review = self.attempt("result")
        self.verdict(review, sha, "APPROVED")
        self.run_provider(review, 3)
        with self.assertRaisesRegex(flow.Error, "Missing, negative or stale review"):
            self.cli("merge", "result")
        self.verdict(review, sha, "CHANGES")
        self.env["NO_FINITE"] = "claude"
        with self.assertRaisesRegex(flow.Error, "required finite CLI options"):
            self.cli("review", "result")
        self.assertEqual(self.attempt("result"), review)
        self.assertTrue(Path(review["output"]).read_text().startswith("CHANGES "))
        with patch.dict(self.env, REX_FLOW_FINITE=""), contextlib.redirect_stderr(io.StringIO()) as warning:
            self.cli("resume", "result", "--fresh")
        self.assertIn("reviewer exit or report could not be verified", warning.getvalue())
        self.assertFalse(Path(worker["output"]).with_name("feedback.md").exists())

    def test_finite_launch_reuses_a_verified_handoff_without_fork(self):
        self.cli("spawn", "previous", "claude", "Implement feature")
        worker = self.attempt("previous")
        sha = self.ready(worker)
        self.assertEqual(self.fixture.agent_row("previous")["context"], "fork")
        self.close()
        with patch.dict(self.env, REX_FLOW_FINITE="1"):
            self.cli("spawn", "reuse", "claude", "Read prior evidence", "--reuse-from", "previous")
        run = self.attempt("reuse")
        self.assertEqual((run["decision"]["source"], run["decision"]["mode"]), ("previous", "handoff"))
        self.assertNotIn("--fork-session", self.run_provider(run)[:-1])
        continuity = Path(run["output"]).with_name("continuity.md")
        self.assertIn(f"READY {sha}\nVerified worker changes.", continuity.read_text())

    def test_false_receipts_cannot_make_worker_evidence_reusable(self):
        self.env["REX_FLOW_FINITE"] = "1"
        self.cli("spawn", "worker", "claude", "Implement feature")
        worker = self.attempt("worker")
        self.ready(worker)
        path = Path(worker["exit_file"])
        valid = f"exit {path.name} 0\n"
        def row():
            return self.fixture.agent_row("worker")
        self.assertFalse(row()["available"])
        for contents in ("0\n", valid.replace("claude", "codex"), valid + "\n"):
            path.write_text(contents)
            path.chmod(0o600)
            self.assertFalse(row()["available"])
        path.unlink()
        elsewhere = path.with_name("elsewhere")
        elsewhere.write_text(valid)
        elsewhere.chmod(0o600)
        path.symlink_to(elsewhere)
        self.assertFalse(row()["available"])
        path.unlink()
        project = flow.Project()
        project.task("worker")["attempts"][0]["exit_file"] = str(elsewhere)
        project.save()
        self.assertFalse(row()["available"])
        project.task("worker")["attempts"][0]["exit_file"] = str(path)
        project.save()
        path.write_text(valid)
        path.chmod(0o600)
        self.run_provider(worker, 7)
        self.assertFalse(row()["available"])
        with self.assertRaisesRegex(flow.Error, "successful exit"):
            self.cli("review", "worker")
        self.cli("resume", "worker", "--fresh")
        next_worker = self.attempt("worker")
        self.ready(next_worker, "verified recovery")
        self.run_provider(next_worker)
        self.assertTrue(row()["available"])

    def test_actual_launch_error_stays_uncertain(self):
        self.env["REX_FLOW_FINITE"] = "1"
        self.fixture.fail_launch = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("spawn", "uncertain", "claude", "Check")
        task = flow.Project().task("uncertain")
        self.assertEqual(task["state"], "launch-uncertain")
        self.assertIs(task["attempts"][0]["finite"], True)
        with self.assertRaisesRegex(flow.Error, "--checked"):
            self.cli("resume", "uncertain", "--fresh")
        self.assertEqual(len(flow.Project().task("uncertain")["attempts"]), 1)
        self.fixture.fail_launch = False
        self.cli("resume", "uncertain", "--checked", "--fresh")
        resumed = flow.Project().task("uncertain")
        self.assertEqual(len(resumed["attempts"]), 2)
        self.assertIs(resumed["attempts"][0]["checked_absent"], True)

    def test_changed_launch_directory_or_configuration_exits_before_provider(self):
        self.env["REX_FLOW_FINITE"] = "1"
        self.cli("spawn", "paths", "claude", "Check")
        run = self.attempt("paths")
        for kwargs in ({"cwd": self.repo}, {"env": {"CLAUDE_CONFIG_DIR": str(self.fixture.base)}}):
            with self.subTest(kwargs=kwargs):
                result = self.execute_provider(run, **kwargs)
                self.assertEqual((result.returncode, result.stdout), (125, ""))
                self.assertEqual(flow.runtime.exit_status(run), 125)

    def test_default_and_incompatible_modes(self):
        self.policy.write_text("default\n")
        self.env.update(REX_FLOW_FINITE="1", NO_FINITE="claude")
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaisesRegex(flow.Error, "still queued"):
            self.cli("spawn", "plain", "claude", "Check")
        self.assertIn("existing explicit unattended permission policy", err.getvalue())
        self.cli("run", "--task", "plain", "--tab")
        tab = self.attempt("plain")
        self.assertNotIn("finite", tab)
        self.assertEqual(self.fixture.tabs[tab["block"]][1:3],
                         ("--add-dir", str(Path(tab["output"]).parent)))
        self.cli("spawn", "deep", "deepseek", "Check")
        self.assertNotIn("finite", self.attempt("deep"))
        self.cli("council", "start", "discussion", "Discuss", "--agent", "claude")
        council = flow.Project().councils["discussion"]
        self.assertEqual(len(council["members"]), 4)
        for (member,) in council["members"].values():
            self.assertNotIn("finite", member)
            self.assertNotIn("--print", self.fixture.tabs[member["block"]])
        self.policy.write_text("bypass\n")
        self.env["REX_SERVER"] = "ssh://test"
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaisesRegex(flow.Error, "still queued"):
            self.cli("spawn", "remote", "claude", "Check")
        self.assertIn("require a local Rex server", err.getvalue())
        self.env["REX_SERVER"] = "unix:///test"
        self.policy.write_text("default\n")
        self.env.pop("REX_FLOW_FINITE")
        self.cli("spawn", "legacy", "claude", "Check")
        legacy = self.attempt("legacy")
        self.assertNotIn("finite", legacy)
        self.assertTrue(flow.runtime.report_ready(legacy))
        self.assertNotIn("--print", self.fixture.tabs[legacy["block"]])


if __name__ == "__main__":
    unittest.main()
