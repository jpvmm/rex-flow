import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import test_flow
from test_flow import flow


class ModelLaunchTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_flow.FlowTest()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.cli = self.fixture.cli
        self.stack = self.fixture.stack
        self.env = dict(HOME=str(Path.home()), PATH="/usr/bin:/bin",
                        CODEX_HOME=os.environ["CODEX_HOME"], REX_FLOW_SHELL="bash")
        self.stack.enter_context(patch.dict(os.environ, self.env, REX_SERVER="unix:///fake"))
        os.environ.pop("REX_FLOW_FINITE", None)
        self.policy = Path.home() / ".config/rex/flow-models.json"
        self.policy.parent.mkdir(parents=True)
        self.bin = self.fixture.base / "fake providers"
        self.bin.mkdir()
        for agent in ("codex", "claude", "dsh"):
            stub = self.bin / agent
            stub.write_text(f"#!{sys.executable}\n" + """
import json
import os
import sys

if sys.argv[-1] == "--help":
    print("codex exec --dangerously-bypass-approvals-and-sandbox "
          "--print --dangerously-skip-permissions --session-id --model")
    if not os.environ.get("HIDE_EFFORT"):
        print("--effort")
else:
    print(json.dumps(sys.argv[1:]))
""")
            stub.chmod(0o700)
        self.stack.enter_context(patch.object(flow.shutil, "which", side_effect=lambda exe: str(self.bin / exe)))

    def configure(self):
        self.policy.write_text(json.dumps({
            "codex": {
                "worker": {"model": "code-work.1", "effort": "high"},
                "reviewer": {"model": "code-review", "effort": "medium"},
                "council": {"model": "code-advice", "effort": "low"},
                "coordinator": {"model": "code-chat", "effort": "medium"},
            },
            "claude": {
                "worker": {"model": "claude-work", "effort": "low"},
                "reviewer": {"model": "claude-review", "effort": "high"},
                "council": {"model": "claude-advice"},
                "coordinator": {"model": "claude-chat", "effort": "high"},
            },
        }))

    def latest(self, name):
        return flow.Project().task(name)["attempts"][-1]

    def delivered(self, argv, cwd):
        result = subprocess.run(argv, cwd=cwd, env=self.env, stdin=subprocess.DEVNULL,
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def cli_process(self, *args):
        return subprocess.run([sys.executable, "-B", flow.__file__, *args], cwd=self.fixture.repo,
                              env=dict(self.env, PATH=f"{self.bin}:/usr/bin:/bin"),
                              stdin=subprocess.DEVNULL, text=True, capture_output=True, timeout=5)

    def args_for(self, run, brief=None):
        args = self.delivered(self.fixture.commands[run["block"]], run["cwd"])
        if brief is None:
            notes = Path(run["output"]).parent
            brief = max(notes.glob("brief-*.md"), key=lambda path: int(path.stem.split("-")[1]))
        self.assertEqual(args[-2:], ["--", brief.read_text().removesuffix("\n")])
        return args[:-2]

    def test_background_and_tab_workers(self):
        self.configure()
        goal = """Keep line breaks.
Pass $(touch injected), "$HOME" and 'quotes' literally."""
        for mode in ("background", "tab"):
            for agent in ("codex", "claude"):
                with self.subTest(mode=mode, agent=agent):
                    name = f"{agent}-{mode}"
                    self.cli("spawn", name, agent, goal, f"--{mode}")
                    run = self.latest(name)
                    self.assertIn(goal, self.fixture.tabs[run["block"]][-1])
                    self.assertEqual(run["requested_permissions"], "default")
                    if agent == "codex":
                        expected = ["--model", "code-work.1", "-c", 'model_reasoning_effort="high"']
                    else:
                        expected = ["--add-dir", str(Path(run["output"]).parent),
                                    "--session-id", run["session_id"], "--model", "claude-work", "--effort", "low"]
                    self.assertEqual(self.args_for(run), expected)
                    self.assertFalse((Path(run["cwd"]) / "injected").exists())
        rows = json.loads(self.cli("status", "--json", "--offline"))["tasks"]
        self.assertEqual([(r["attempts"][0]["requested_model"], r["attempts"][0]["requested_effort"]) for r in rows],
                         [("code-work.1", "high"), ("claude-work", "low")] * 2)
        self.policy.with_name("flow-permissions").write_text("bypass\n")
        self.cli("spawn", "trusted", "codex", "Keep trust arguments")
        run = self.latest("trusted")
        projects = ", ".join(json.dumps(path) + ' = { trust_level = "trusted" }'
                             for path in (str(self.fixture.repo), run["cwd"]))
        self.assertEqual(self.args_for(run), [
            "--dangerously-bypass-approvals-and-sandbox", "-c", "projects={ " + projects + " }",
            "--model", "code-work.1", "-c", 'model_reasoning_effort="high"',
        ])
        self.assertEqual(run["requested_permissions"], "bypass")

    def test_resume_fork_review_and_provider_handoff(self):
        self.configure()
        for agent in ("codex", "claude"):
            with self.subTest(agent=agent):
                self.fixture.tabs.clear()
                self.cli("spawn", agent, agent, "Build feature")
                initial = self.latest(agent)
                parent = self.fixture.index_codex(agent) if agent == "codex" else initial["session_id"]
                self.fixture.tabs.clear()
                self.cli("resume", agent)
                run = self.latest(agent)
                notes = Path(run["output"]).parent
                if agent == "codex":
                    expected = ["resume", "--cd", run["cwd"], parent,
                                "--model", "code-work.1", "-c", 'model_reasoning_effort="high"']
                else:
                    expected = ["--add-dir", str(notes), "--resume", parent,
                                "--model", "claude-work", "--effort", "low"]
                self.assertEqual(self.args_for(run, notes / "brief-2.md"), expected)
                self.fixture.tabs.clear()
                self.fixture.finish(agent, f"{agent}.py", "verified")
                review = self.latest(agent)
                if agent == "codex":
                    expected = ["--add-dir", str(Path(review["output"]).parent),
                                "--model", "claude-review", "--effort", "high"]
                else:
                    expected = ["--model", "code-review", "-c", 'model_reasoning_effort="medium"']
                self.assertEqual(self.args_for(review, Path(review["output"]).parent / "brief-3.md"), expected)
                self.cli("merge", agent)
                fork = f"{agent}-fork"
                self.cli("spawn", fork, agent, "Build follow-on", "--reuse-from", agent)
                run = self.latest(fork)
                notes = Path(run["output"]).parent
                if agent == "codex":
                    expected = ["fork", "--cd", run["cwd"], parent,
                                "--model", "code-work.1", "-c", 'model_reasoning_effort="high"']
                else:
                    expected = ["--add-dir", str(notes), "--session-id", run["session_id"],
                                "--resume", parent, "--fork-session", "--model", "claude-work", "--effort", "low"]
                self.assertEqual(self.args_for(run), expected)
                self.fixture.tabs.clear()
                self.cli("handoff", fork)
                run = self.latest(fork)
                if agent == "codex":
                    expected = ["--add-dir", str(notes), "--session-id", run["session_id"],
                                "--model", "claude-work", "--effort", "low"]
                else:
                    expected = ["--model", "code-work.1", "-c", 'model_reasoning_effort="high"']
                self.assertEqual(self.args_for(run), expected)

    @unittest.skipUnless(sys.version_info >= (3, 11), "Codex finite trust uses tomllib")
    def test_finite_workers_and_reviewers_use_native_effort(self):
        self.configure()
        self.policy.with_name("flow-permissions").write_text("bypass\n")
        repo = str(self.fixture.repo)
        codex = Path(self.env["CODEX_HOME"]) / "config.toml"
        codex.parent.mkdir()
        codex.write_text(f'[projects.{json.dumps(repo)}]\ntrust_level = "trusted"\n')
        claude = Path.home() / ".claude.json"
        claude.write_text(json.dumps({"projects": {repo: {"hasTrustDialogAccepted": True}}}))
        before = codex.read_bytes(), claude.read_bytes()
        with patch.dict(os.environ, REX_FLOW_FINITE="1"):
            for agent in ("codex", "claude"):
                with self.subTest(agent=agent):
                    self.cli("spawn", agent, agent, "Bounded change")
                    worker = self.latest(agent)
                    if agent == "codex":
                        expected = ["exec", "--dangerously-bypass-approvals-and-sandbox",
                                    "--model", "code-work.1", "--effort", "high"]
                    else:
                        expected = ["--print", "--dangerously-skip-permissions",
                                    "--model", "claude-work", "--effort", "low", "--session-id", worker["session_id"]]
                    self.assertEqual(self.args_for(worker), expected)
                    self.fixture.tabs.clear()
                    self.fixture.finish(agent, f"{agent}.py", "verified")
                    review = self.latest(agent)
                    if agent == "codex":
                        expected = ["--print", "--dangerously-skip-permissions",
                                    "--model", "claude-review", "--effort", "high"]
                    else:
                        expected = ["exec", "--dangerously-bypass-approvals-and-sandbox",
                                    "--model", "code-review", "--effort", "medium"]
                    self.assertEqual(self.args_for(review, Path(review["output"]).parent / "brief-2.md"), expected)
                    self.fixture.tabs.clear()
        with patch.dict(os.environ, REX_FLOW_FINITE="1", HIDE_EFFORT="1"):
            with self.assertRaisesRegex(flow.Error, "Some tasks are still queued"):
                self.cli("spawn", "unsupported", "codex", "Requires native effort")
        task = flow.Project().task("unsupported")
        self.assertEqual((task["state"], task["attempts"]), ("queued", []))
        self.assertEqual((codex.read_bytes(), claude.read_bytes()), before)

    def test_council_uses_one_configuration_snapshot_and_rereads_on_continue(self):
        self.configure()
        original_rex = self.fixture.rex

        def change_config(*args):
            response = original_rex(*args)
            if args[-2] == "session.new_block":
                self.policy.write_text("invalid from first launch")
            return response

        with patch.object(flow, "rex", side_effect=change_config):
            self.cli("council", "start", "design", "Inspect the layout")
        project = flow.Project()
        members = json.loads(self.cli("status", "--json", "--offline"))["councils"][0]["members"]
        for role, runs in members.items():
            run = runs[0]
            notes = Path(run["output"]).parent
            if run["agent"] == "codex":
                expected = ["--model", "code-advice", "-c", 'model_reasoning_effort="low"']
                self.assertEqual(run["requested_effort"], "low")
            else:
                expected = ["--add-dir", str(notes), "--model", "claude-advice"]
                self.assertNotIn("requested_effort", run)
            self.assertEqual(run["requested_model"], "code-advice" if run["agent"] == "codex" else "claude-advice")
            self.assertEqual(self.args_for(run, notes / "brief.md"), expected, role)
        before = project.file.read_bytes()
        self.fixture.tabs.clear()
        with self.assertRaisesRegex(ValueError, "Invalid model configuration"):
            self.cli("council", "continue", "design")
        self.assertEqual(project.file.read_bytes(), before)
        self.policy.write_text('{"codex":{"council":{"model":"next-adviser"}}}')
        self.cli("council", "continue", "design")
        for role in ("architect", "security"):
            run = flow.Project().councils["design"]["members"][role][-1]
            self.assertEqual(self.args_for(run, Path(run["output"]).parent / "brief.md"), ["--model", "next-adviser"])
        run = flow.Project().councils["design"]["members"]["critic"][-1]
        self.assertEqual(self.args_for(run, Path(run["output"]).parent / "brief.md"),
                         ["--add-dir", str(Path(run["output"]).parent)])
        self.assertNotIn("requested_model", run)

    def test_chat_auto_and_doctor(self):
        self.configure()
        with patch.object(flow, "coordinator_monitor"):
            for agent, options in (
                ("codex", ["--model", "code-chat", "-c", 'model_reasoning_effort="medium"']),
                ("claude", ["--model", "claude-chat", "--effort", "high"]),
            ):
                with self.subTest(agent=agent):
                    result = self.cli_process("chat", agent)
                    self.assertEqual((result.returncode, result.stderr), (0, ""))
                    args = json.loads(result.stdout)
                    self.assertIn("Be my Rex coordinator", args[-1])
                    self.assertEqual(args[:-1], options + ["--"])
                    self.cli("auto", "Plan a change", "--agent", agent)
                    block = f"pane-{len(self.fixture.tabs) - 1}"
                    args = self.delivered(self.fixture.commands[block], self.fixture.repo)
                    extra = ["--add-dir", str(flow.Project().plans)] if agent == "claude" else []
                    self.assertEqual(args[:-1], extra + options + ["--"])
                    self.assertTrue(args[-1].endswith("\nGoal: Plan a change"))
            parent = str(uuid4())
            index = Path(self.env["CODEX_HOME"]) / "state_5.sqlite"
            index.parent.mkdir()
            db = sqlite3.connect(index)
            try:
                db.execute("CREATE TABLE threads (id, cwd, source, archived, title, updated_at)")
                db.execute("INSERT INTO threads VALUES (?, ?, 'cli', 0, 'Saved', 0)",
                           (parent, str(self.fixture.repo)))
                db.commit()
            finally:
                db.close()
            result = self.cli_process("chat", "codex", "--resume", parent)
            self.assertEqual((result.returncode, result.stderr), (0, ""))
            self.assertEqual(json.loads(result.stdout),
                             ["resume", parent, "--model", "code-chat", "-c", 'model_reasoning_effort="medium"'])
        doctor = self.cli("doctor")
        self.assertIn("reviewer requested model: code-review (effort medium)", doctor)
        self.assertIn("council requested model: claude-advice\n", doctor)

    def test_invalid_config_leaves_no_launch_state(self):
        invalid = [
            (b"[]", "provider keys"), (b'{"deepseek":{}}', "provider keys"),
            (b'{"codex":[]}', "role keys"), (b'{"codex":{"helper":{}}}', "role keys"),
            (b'{"codex":{"worker":null}}', "optional effort"),
            (b'{"codex":{"worker":{"extra":1}}}', "optional effort"),
            (b'{"codex":{"worker":{}}}', "worker.model"),
            (b'{"codex":{"worker":{"model":12}}}', "worker.model"),
            (b'{"codex":{"worker":{"model":"--config"}}}', "worker.model"),
            (b'{"codex":{"worker":{"model":"a b"}}}', "worker.model"),
            (b'{"codex":{"worker":{"model":"m","effort":null}}}', "worker.effort"),
            (b'{"codex":{"worker":{"model":"m","effort":"max"}}}', "worker.effort"),
            (b'{"codex":{},"codex":{}}', "duplicate"),
            (b'{"claude":{"worker":{},"worker":{}}}', "duplicate"),
            (b'{"codex":{"worker":{"model":"a","model":"b"}}}', "duplicate"),
            (b'{"codex":{"worker":{"model":"m","effort":"low","effort":"high"}}}', "duplicate"),
            (b"{", "Expecting"), (b"\xff", "utf-8"),
            (b" " * 65537, "exceeds"),
        ]
        project = flow.Project()
        for data, error in invalid:
            with self.subTest(error=error, data=data[:70]):
                self.policy.write_bytes(data)
                with self.assertRaisesRegex(ValueError, f"flow-models.json.*{error}"):
                    self.cli("spawn", "bad", "codex", "Fail without dispatch")
                self.assertFalse(project.home.exists())
                self.assertEqual(flow.git(self.fixture.repo, "branch", "--list"), "* main")
        self.policy.unlink()
        for special in ("directory", "fifo", "symlink"):
            with self.subTest(special=special):
                if special == "directory":
                    self.policy.mkdir()
                elif special == "fifo":
                    os.mkfifo(self.policy)
                else:
                    self.policy.symlink_to(self.policy.with_name("missing-target"))
                with self.assertRaisesRegex(ValueError, "Invalid model configuration.*flow-models.json"):
                    self.cli("spawn", "bad", "claude", "Fail without dispatch")
                self.assertFalse(project.home.exists())
                if special == "directory":
                    self.policy.rmdir()
                else:
                    self.policy.unlink()
        self.assertEqual(self.fixture.commands, {})

    def test_bad_config_preserves_history_and_blocks_managed_retries(self):
        self.cli("spawn", "old", "codex", "Run before configuration exists")
        run = self.latest("old")
        self.assertEqual(self.args_for(run), [])
        self.assertNotIn("requested_model", run)
        self.fixture.tabs.clear()
        project = flow.Project()
        before = project.file.read_bytes()
        self.policy.write_bytes(b"{")
        for args in (("resume", "old"), ("review", "old"), ("handoff", "old"),
                     ("auto", "Goal"), ("council", "start", "design", "Question"), ("chat", "codex")):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "Invalid model configuration"):
                self.cli(*args)
        self.assertEqual(project.file.read_bytes(), before)
        self.assertEqual(len(self.fixture.commands), 1)
        self.assertIn("old", self.cli("show", "old"))
        self.assertEqual(json.loads(self.cli("status", "--json", "--offline"))["tasks"][0]["attempts"], [run])
        self.assertIn("context fresh", self.cli("spawn", "preview", "codex", "Preview", "--dry-run"))
        rejected = self.cli_process("chat", "claude")
        self.assertEqual((rejected.returncode, rejected.stdout), (1, ""))
        self.assertIn("rex-flow: Invalid model configuration", rejected.stderr)
        direct = self.cli_process("terminal", "claude")
        self.assertEqual((direct.returncode, direct.stderr), (0, ""))
        self.assertEqual(json.loads(direct.stdout), [])
        self.cli("spawn", "deep", "deepseek", "Run with unchanged DeepSeek defaults")
        run = self.latest("deep")
        args = self.delivered(self.fixture.commands[run["block"]], run["cwd"])
        self.assertEqual(args[:5], ["headless", "--permission-mode", "workspace-write", "--approval-policy", "never"])
        self.assertNotIn("--model", args[:-1])
        self.assertNotIn("requested_model", run)

    def test_monitor_resume_reads_policy_once_per_action(self):
        session = "original-pane"
        for name, updated in (("changed", '{"codex":{"worker":{"model":"second"}}}'),
                              ("malformed", "{")):
            with self.subTest(policy=name):
                self.policy.write_text('{"codex":{"worker":{"model":"first"}}}')
                self.cli("spawn", name, "codex", "Resume from the monitor")
                project = flow.Project()

                def resume():
                    self.fixture.tabs.clear()
                    selected = next(row for row in flow.Project().monitored_agents(session)
                                    if row.task == name and not row.superseded)
                    return project.act(session, "resume", selected, None, None)

                with patch.object(flow.model_policy, "load", wraps=flow.model_policy.load) as load:
                    self.assertEqual(resume(), "Started a new attempt.")
                    self.assertEqual(self.args_for(self.latest(name)), ["--model", "first"])
                    self.assertEqual(load.call_count, 1)

                    self.policy.write_text(updated)
                    if name == "changed":
                        self.assertEqual(resume(), "Started a new attempt.")
                        self.assertEqual(self.args_for(self.latest(name)), ["--model", "second"])
                    else:
                        before = project.file.read_bytes()
                        with self.assertRaisesRegex(ValueError, "Invalid model configuration"):
                            resume()
                        self.assertEqual(project.file.read_bytes(), before)
                        self.assertEqual(self.fixture.tabs, {})
                    self.assertEqual(load.call_count, 2)
                self.fixture.tabs.clear()

    def test_checked_deepseek_handoff_ignores_malformed_model_policy(self):
        self.cli("spawn", "transfer", "codex", "Recover handoff")
        self.fixture.tabs.clear()
        self.fixture.fail_launch = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("handoff", "transfer", "--to", "deepseek")
        interrupted = self.latest("transfer")
        self.assertEqual(interrupted["agent"], "deepseek")
        self.assertIn("handoff", interrupted)
        self.assertNotIn("block", interrupted)

        self.fixture.fail_launch = False
        self.policy.write_text("{")
        self.cli("handoff", "transfer", "--checked")
        task = flow.Project().task("transfer")
        self.assertEqual(task["state"], "dispatched")
        previous, run = task["attempts"][-2:]
        self.assertTrue(previous["checked_absent"])
        self.assertEqual(run["handoff"], interrupted["handoff"])
        self.assertEqual(run["agent"], "deepseek")
        notes = Path(run["output"]).parent
        args = self.delivered(self.fixture.commands[run["block"]], run["cwd"])
        self.assertEqual(args, [
            "headless", "--permission-mode", "workspace-write", "--approval-policy", "never",
            "--add-dir", str(notes), "--add-dir", str(self.fixture.repo / ".git"),
            (notes / "brief-3.md").read_text().removesuffix("\n"),
        ])

    def test_parallel_and_queued_dispatch_validate_before_saving(self):
        plan = self.fixture.base / "mixed plan.json"
        plan.write_text(json.dumps({"tasks": [
            {"id": "first", "agent": "deepseek", "goal": "Start first"},
            {"id": "next", "agent": "codex", "goal": "Start second"},
        ]}))
        self.policy.write_text('{"claude":{"worker":{"model":"invalid value"}}}')
        with self.assertRaisesRegex(ValueError, "claude.worker.model"):
            self.cli("parallel", str(plan))
        project = flow.Project()
        self.assertFalse(project.home.exists())
        self.assertEqual(self.fixture.commands, {})
        self.policy.unlink()
        with patch.dict(os.environ, REX_FLOW_MAX_ACTIVE="1"):
            self.cli("parallel", str(plan))
        before = project.file.read_bytes()
        self.assertEqual(flow.Project().task("next")["state"], "queued")
        self.fixture.tabs.clear()
        self.policy.write_text("{")
        for args in (("run",), ("run", "--task", "next", "--fresh")):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "Invalid model configuration"):
                self.cli(*args)
        self.assertEqual(project.file.read_bytes(), before)
        self.assertFalse((project.home / "next").exists())
        self.policy.write_text('{"codex":{"worker":{"model":"new-worker"}}}')
        self.cli("run", "--task", "next", "--fresh")
        self.assertEqual(self.args_for(self.latest("next")), ["--model", "new-worker"])
