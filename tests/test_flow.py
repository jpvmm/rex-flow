"""Exercise the real CLI logic and Git, replacing only Rex transport and agent discovery."""
import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rex-orchestrator/scripts"))
import flow


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.base = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.stack.enter_context(patch.dict(os.environ, {"HOME": str(self.base / "user")}))
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        self.repo = self.base / "sample project"
        self.repo.mkdir()
        self.stack.callback(os.chdir, Path.cwd())
        os.chdir(self.repo)
        self.stack.enter_context(patch.dict(os.environ, {
            "REX_BLOCK": "original-pane", "XDG_DATA_HOME": str(self.base / "local data"),
            "CODEX_HOME": str(self.base / "codex"), "REX_FLOW_MAX_ACTIVE": "16",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
        }))
        self.stack.enter_context(patch.object(Path, "home", return_value=self.base / "user"))
        self.stack.enter_context(patch.object(flow, "rex", side_effect=self.rex))
        self.stack.enter_context(patch.object(flow.shutil, "which", side_effect=lambda exe: "/bin/" + exe))
        self.stack.enter_context(patch("native.discover", return_value=([], [])))
        self.tabs = {}
        self.background = {}
        self.commands = {}
        self.fail_launch = False
        self.status = {}
        self.processes = {}
        self.screens = {}
        self.folders = {}
        self.typed = []
        self.shown = []
        self.receives = True
        self.anchor_visible = False
        flow.git(".", "init", "-b", "main")
        flow.git(".", "config", "user.name", "Test")
        flow.git(".", "config", "user.email", "test@example.invalid")
        self.commit(self.repo, "shared", "start")

    def rex(self, *args):
        if args[:2] == ("session", "ls"):
            return '{"sessions":[{"session_id":"original-pane"}]}'
        if args[:2] == ("session", "inspect"):
            self.assertEqual(args[2:], ("original-pane", "--json"))
            return "{}"
        if args[0] == "whoami":
            return json.dumps(dict(session_id="original-pane", block_id=os.environ.get("REX_BLOCK") or None))
        if args[:2] == ("block", "ls"):
            return "\n".join(self.tabs)
        if args[:2] == ("block", "call"):
            block = args[3]
            if args[4] == "process":
                return json.dumps(self.processes.get(block) or dict(foreground=dict(
                    name=Path(self.tabs[block][0]).name, cwd=self.folders[block], pid=4000 + len(block))))
            if args[4] == "format":
                self.assertTrue(json.loads(args[5])["trim"])
                ready = ("✻ Worked for 2m\n\n" + "─" * 40 + "\n❯\xa0\n" + "─" * 40 + "\n  ⏵⏵ accept edits on (shift+tab to cycle)"
                         if Path(self.tabs[block][0]).name == "claude" else
                         "• Wrote the handoff.\n\n›\n\n  gpt-5.5 · 71% context left")
                content = self.screens.get(block, ready)
                return json.dumps(dict(content=content, total=len(content.encode()), eof=True))
            self.assertEqual(args[4], "program_status")
            return json.dumps(dict(records=self.status.get(block, [])))
        if args[0] in ("send", "send-key"):
            self.assertEqual(args[1], "-b")
            self.typed.append(args)
            if args[0] == "send-key" and self.receives:
                self.status[args[2]][0]["state"] = "working"
            return ""
        if args[:2] == ("api", "call"):
            method, fields = args[-2:]
            if method == "session.list_blocks":
                anchor = [dict(block_id="original-pane", placement="placed")] if self.anchor_visible else []
                return json.dumps(dict(blocks=anchor + [
                    dict(block_id=b, label=self.background.get(b, {}).get("label"),
                         placement="detached" if b in self.background else "placed") for b in self.tabs]))
            if method == "session.move_block":
                self.shown.append(fields["block_id"])
                return "{}"
            self.assertEqual(method, "session.new_block")
            self.assertTrue(Path(fields["options"]["cwd"]).is_dir())
            if self.fail_launch:
                raise flow.Error("timeout")
            key = f"pane-{len(self.tabs)}"
            self.commands[key] = fields["options"]["command"]
            self.background[key] = fields
            self.folders[key] = fields["options"]["cwd"]
            self.tabs[key] = tuple(self.commands[key][6:])
            return json.dumps(dict(block_id=key))
        self.assertEqual(args[:4], ("window", "new", "-s", "original-pane"))
        self.assertIn("--focus=false", args)
        self.assertTrue(Path(args[args.index("-c") + 1]).is_dir())
        if self.fail_launch:
            raise flow.Error("timeout")
        key = f"pane-{len(self.tabs)}"
        self.folders[key] = args[args.index("-c") + 1]
        command = args[args.index("--") + 1:]
        self.commands[key] = command
        self.assertIn("--shell=none", args)
        self.assertEqual(command[:2], (flow.runtime.shell_path(), "-ic"))
        if command[2] == flow.runtime.BACKGROUND:
            command = command[6:]
        elif command[2] == flow.CODEX_TAB:
            command = command[5:]
        else:
            self.assertEqual(command[2:4], ('exec "$@"', "rex-flow"))
            command = command[4:]
        self.tabs[key] = command
        return json.dumps({"block_ids": [key], "window_id": "tab-" + key})

    def cli(self, *words):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            flow.execute(flow.parser().parse_args(words))
        return out.getvalue()

    def decide(self, *words):
        return json.loads(self.cli("decide", "--json", *words))

    def stub_dsh(self):
        stub = self.base / "dsh"
        with os.fdopen(os.open(stub, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o700), "w") as script:
            script.write(f"#!{sys.executable}\n" + """
import json, os, sys
print(json.dumps([os.getcwd(), *sys.argv[1:]]))
sys.exit(int(os.environ['STUB_EXIT']))
""")
        self.stack.enter_context(patch.object(flow.shutil, "which",
                                             side_effect=lambda exe: str(stub) if exe == "dsh" else "/bin/" + exe))

    def run_dsh(self, run, code=0):
        block = run["block"]
        command = self.commands[block]
        self.assertEqual(self.tabs[block][0], str(self.base / "dsh"))
        result = subprocess.run(command, cwd=self.folders[block], capture_output=True, text=True, timeout=5,
                                stdin=subprocess.DEVNULL, env=dict(HOME=str(self.base), ZDOTDIR=str(self.base),
                                                                   PATH="/bin:/usr/bin", STUB_EXIT=str(code)))
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(flow.runtime.exit_status(run), code)
        self.tabs.pop(block)
        cwd, *args = json.loads(result.stdout)
        self.assertEqual(cwd, run["cwd"])
        return args

    def test_deepseek_monitor_without_program_status(self):
        self.stub_dsh()
        self.cli("spawn", "hidden", "deepseek", "Check")
        self.cli("spawn", "visible", "deepseek", "Check", "--tab")
        project = flow.Project()
        for task in project.tasks.values():
            task["attempts"][0]["started"] -= 60
        project.save()

        def states():
            return {row["task"]: row["state"] for row in json.loads(self.cli("monitor", "--json"))["agents"]}

        self.assertEqual(states(), {"hidden": "working", "visible": "working"})
        self.run_dsh(project.task("hidden")["attempts"][0])
        self.run_dsh(project.task("visible")["attempts"][0], 7)
        self.assertEqual(states(), {"hidden": "closed", "visible": "error"})

    def test_deepseek_prewritten_exit_cannot_mask_failure(self):
        self.stub_dsh()
        for name, mode in (("hidden", "--background"), ("visible", "--tab")):
            with self.subTest(mode=mode):
                self.cli("spawn", name, "deepseek", "Check", mode)
                run = flow.Project().task(name)["attempts"][0]
                receipt = Path(run["exit_file"])
                receipt.write_text("0\n")
                self.assertFalse(flow.runtime.report_ready(run))
                self.run_dsh(run, 7)
                self.assertFalse(receipt.is_relative_to(Path(run["output"]).parent))
                self.assertFalse(flow.runtime.report_ready(run))
                with self.assertRaisesRegex(flow.Error, "successful exit"):
                    self.cli("review", name)

    def test_deepseek_worker_resume_and_context_isolation(self):
        self.stub_dsh()
        goal = "Fix the 'quote' $(touch wrong)\n--session-id unrelated"
        self.assertEqual(self.decide("--agent", "deepseek")["agent"], "deepseek")
        self.cli("spawn", "fix", "deepseek", goal)
        task = flow.Project().task("fix")
        first = task["attempts"][0]
        notes = Path(first["output"]).parent
        self.index_codex("fix")
        with self.assertRaisesRegex(flow.Error, "headless"):
            self.cli("followup", "fix", "--note", "Continue")
        self.assertFalse(self.typed)
        row = json.loads(self.cli("monitor", "--json"))["agents"][0]
        self.assertEqual((row["provider"], row["state"]), ("deepseek", "working"))
        args = self.run_dsh(first, 7)
        self.assertEqual(args[:-1], ["headless", "--permission-mode", "workspace-write", "--approval-policy",
                                     "never", "--add-dir", str(notes), "--add-dir", str(self.repo / ".git")])
        self.assertIn(goal, args[-1])
        self.assertFalse((Path(first["cwd"]) / "wrong").exists())
        status = json.loads(self.cli("status", "--offline", "--json"))["tasks"][0]
        self.assertEqual((status["provider"], status["exit_code"], status["requested_permissions"]),
                         ("deepseek", 7, "default"))
        sha = self.commit(Path(first["cwd"]), "fixed", "yes")
        Path(first["output"]).write_text(f"READY {sha}\nEvidence.")
        with self.assertRaisesRegex(flow.Error, "successful exit"):
            self.cli("review", "fix")
        self.cli("resume", "fix", "--note", "Check again")
        second = flow.Project().task("fix")["attempts"][-1]
        self.assertEqual(second["decision"]["mode"], "handoff")
        self.assertEqual(second["cwd"], first["cwd"])
        self.assertNotIn("session_id", second)
        resumed = self.run_dsh(second)
        self.assertEqual(json.loads(self.cli("status", "--offline", "--json"))["tasks"][0]["exit_code"], 0)
        self.assertEqual(resumed[:-1], args[:-1])
        self.assertIn("Check again", resumed[-1])
        self.assertIn("Evidence.", (notes / "previous-2.md").read_text())
        Path(second["output"]).write_text(f"READY {sha}\nVerified.")
        self.assertEqual(self.agent_row("fix")["context"], "handoff")
        self.cli("spawn", "related", "deepseek", "Check more", "--reuse-from", "fix")
        related = flow.Project().task("related")["attempts"][0]
        self.assertIn("Verified.", Path(related["output"]).with_name("continuity.md").read_text())
        self.assertNotIn("--session-id", self.run_dsh(related))
        with self.assertRaisesRegex(flow.Error, "different provider"):
            self.cli("review", "fix", "--agent", "deepseek")
        self.cli("review", "fix")
        self.assertEqual(flow.Project().task("fix")["review"]["agent"], "codex")

    def test_deepseek_review_and_transfer(self):
        self.stub_dsh()
        self.cli("spawn", "api", "claude", "Add endpoint")
        worker = flow.Project().task("api")["attempts"][0]
        self.tabs.clear()
        sha = self.commit(Path(worker["cwd"]), "api", "v1")
        Path(worker["output"]).write_text(f"READY {sha}\nChecked.")
        self.cli("review", "api", "--agent", "deepseek", "--tab")
        review = flow.Project().task("api")["attempts"][-1]
        report = Path(review["output"])
        report.write_text(f"APPROVED {sha}\nLooks good.")
        self.assertFalse(self.agent_row("api")["available"])
        self.assertIn("pending", self.cli("review", "api", "--agent", "deepseek"))
        args = self.run_dsh(review)
        self.assertEqual(args[:-1], ["headless", "--permission-mode", "workspace-write",
                                     "--approval-policy", "never", "--add-dir", str(report.parent)])
        self.assertIn(str(report), args[-1])
        self.assertTrue(self.agent_row("api")["reviewed"])
        self.assertIn("already covers", self.cli("review", "api", "--agent", "deepseek"))
        with patch.object(flow, "permission_mode", return_value="bypass"):
            self.cli("handoff", "api", "--to", "deepseek")
        transfer = flow.Project().task("api")["attempts"][-1]
        self.assertEqual(transfer["requested_permissions"], "bypass")
        self.assertEqual(transfer["cwd"], worker["cwd"])
        args = self.run_dsh(transfer)
        self.assertEqual(args[:-1], ["headless", "--permission-mode", "danger-full-access",
                                     "--approval-policy", "never"])
        archive = Path(transfer["handoff"])
        copy = Path(transfer["output"]).with_name(archive.name)
        self.assertIn(str(copy), args[-1])
        self.assertEqual(copy.read_bytes(), archive.read_bytes())
        self.cli("handoff", "api")
        self.assertEqual(flow.Project().task("api")["agent"], "codex")

    def test_deepseek_council(self):
        self.stub_dsh()
        self.cli("council", "start", "design", "Which option?", "--agent", "deepseek")
        record = flow.Project().councils["design"]
        self.assertEqual(len(self.tabs), 4)
        for role, runs in record["members"].items():
            run = runs[-1]
            report = Path(run["output"])
            report.write_text(f"COMPLETE {record['base']}\nConsider {role}.")
            self.assertFalse(flow.council.report(record, role))
            args = self.run_dsh(run)
            self.assertEqual(args[5:-1], ["--add-dir", str(report.parent)])
        self.assertIn("Consider architect.", self.cli("council", "collect", "design"))

    def test_deepseek_unavailable_and_interactive_guards(self):
        for command in (("chat", "deepseek"), ("auto", "Goal", "--agent", "deepseek")):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                flow.parser().parse_args(command)
        with patch.object(flow.shutil, "which", return_value=None), contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaisesRegex(flow.Error, "still queued"):
                self.cli("spawn", "later", "deepseek", "Wait")
        self.assertIn("dsh is missing", err.getvalue())
        self.assertEqual(flow.Project().task("later")["state"], "queued")
        self.assertFalse(self.tabs)

    def test_default_background_queued_capacity_and_explicit_tab(self):
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE":"1"}):
            self.cli("spawn", "first", "codex", "Start")
            self.cli("spawn", "second", "claude", "Wait", "--tab")
            self.assertEqual(len(self.background), 1)
            self.assertEqual(flow.Project().task("second")["state"], "queued")
            self.tabs.clear()
            self.cli("run")
            task = flow.Project().task("second")
            self.assertEqual(task["attempts"][0]["launch_mode"], "tab")
            self.assertIn("window", task["attempts"][0])

    def test_queued_council_never_duplicates_active_members(self):
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE":"2"}):
            self.cli("council", "start", "design", "Advise")
            self.assertEqual(len(self.tabs), 2)
            self.cli("council", "continue", "design")
            self.assertEqual(len(self.tabs), 2)
            self.assertEqual(len(self.background), 2)
            self.assertEqual(len({v["idempotency_key"] for v in self.background.values()}), 2)

    def test_explicit_rex_targets_are_checked_without_changing_sessions(self):
        with patch.dict(os.environ, {"REX_BLOCK": "preferred", "REX_SESSION": "other"}), \
                patch.object(flow, "rex", return_value="{}") as rex:
            self.assertEqual(flow.session_id(), "preferred")
            rex.assert_called_once_with("session", "inspect", "preferred", "--json")
            os.environ.pop("REX_BLOCK")
            self.assertEqual(flow.session_id(), "other")
            rex.assert_called_with("session", "inspect", "other", "--json")
            rex.reset_mock()
            rex.side_effect = flow.Error("unknown session")
            with self.assertRaisesRegex(flow.Error, "unknown session"):
                flow.session_id()
            rex.assert_called_once_with("session", "inspect", "other", "--json")

    def test_rex_location_precedes_project_discovery(self):
        with patch.dict(os.environ, {"REX_BLOCK": "", "REX_SESSION": ""}), \
                patch.object(flow, "rex", side_effect=['{"block_id":"known-pane"}', '{}']) as rex:
            self.assertEqual(flow.session_id(), "known-pane")
            rex.assert_called_with("session", "inspect", "known-pane", "--json")

    def project_transport(self, sessions):
        def respond(*args):
            if args == ("whoami", "--json"):
                return '{"host_id":"local"}'
            if args == ("session", "ls", "--json"):
                return json.dumps(dict(sessions=[dict(session_id=sid, label=row[0]) for sid, row in sessions.items()]))
            if args[:3] == ("block", "ls", "-s"):
                sid = args[3]
                self.assertEqual(sessions[sid][0], self.repo.name)
                return json.dumps(dict(blocks=[
                    dict(block_id=f"{sid}-{index}", host_id=host, flavor="com.superlogical.terminal.shell")
                    for index, (host, _, _) in enumerate(sessions[sid][1])]))
            if args[:3] == ("block", "call", "-b"):
                self.assertEqual(args[4:], ("process",))
                sid, index = args[3].rsplit("-", 1)
                host, name, cwd = sessions[sid][1][int(index)]
                self.assertEqual(host, "local")
                return json.dumps(dict(foreground=dict(name=name, cwd=str(cwd)) if name else None))
            if args[:2] == ("session", "inspect"):
                self.assertIn(args[2], sessions)
                return "{}"
            raise AssertionError(args)
        return respond

    def test_doctor_finishes_other_checks_before_rejecting_an_invalid_shell(self):
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {"REX_FLOW_SHELL": "/bin/fish"}), \
                patch.object(sys, "argv", ["rex-flow", "doctor"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(flow.main(), 1)
        for field in ("codex", "claude", "Rex:", "Session: original-pane", "Project:"):
            self.assertIn(field, out.getvalue())
        self.assertIn("REX_FLOW_SHELL", err.getvalue())

    def test_missing_rex_environment_finds_only_the_matching_agent_session(self):
        other = self.base / "other" / self.repo.name
        other.mkdir(parents=True)
        sessions = {
            "unrelated": ("different label", [("local", "codex", self.repo)]),
            "same-label": (self.repo.name, [("local", "codex", other)]),
            "matching": (self.repo.name, [("local", "zsh", self.repo), ("local", "codex", self.repo)]),
        }
        with patch.dict(os.environ, {"REX_BLOCK": "", "REX_SESSION": ""}), \
                patch.object(flow, "rex", side_effect=self.project_transport(sessions)), \
                patch.object(flow, "open_tab", return_value={"block": "worker"}) as launch:
            self.assertIn("Session: matching", self.cli("doctor"))
            self.assertFalse(flow.Project().home.exists())
            self.cli("spawn", "docs", "claude", "Document behavior", "--tab")
            self.assertEqual(launch.call_args.args[0], "matching")

    def test_missing_rex_environment_never_guesses_from_label_or_focus(self):
        sessions = {"unverified": (self.repo.name, [
            ("remote", "codex", self.repo), ("local", "zsh", self.repo), ("local", None, None)])}
        with patch.dict(os.environ, {"REX_BLOCK": "", "REX_SESSION": ""}), \
                patch.object(flow, "rex", side_effect=self.project_transport(sessions)), \
                patch.object(flow, "open_tab") as launch:
            report = self.cli("doctor")
            self.assertIn("Rex is reachable. Found 0 matching sessions", report)
            self.assertNotIn("Session unavailable", report)
            sessions["one"] = (self.repo.name, [("local", "claude", self.repo)])
            sessions["two"] = (self.repo.name, [("local", "codex", self.repo)])
            with self.assertRaisesRegex(flow.SessionTargetError, "2 matching sessions"):
                self.cli("auto", "Test")
            launch.assert_not_called()

    def test_adaptive_decisions_are_read_only_and_work_without_rex(self):
        with patch.dict(os.environ, {"REX_BLOCK": "", "REX_SESSION": ""}), \
                patch.object(flow, "rex", side_effect=AssertionError("Unexpected Rex access")):
            for kind in ("question", "plan"):
                decision = self.decide("--kind", kind, "--complexity", "complex", "--risk", "high")
                self.assertEqual(decision["strategy"], "direct")
                self.assertEqual(decision["new_agents"], 0)
            small = ("--complexity", "small", "--risk", "low", "--scope", "README.md")
            self.assertEqual(self.decide(*small)["strategy"], "direct")
            self.assertEqual(self.decide("--risk", "low", "--lean")["strategy"], "direct")
            self.assertEqual(self.decide(*small, "--context", "heavy")["strategy"], "delegate")
            self.assertEqual(self.decide(*small, "--specialty", "accessibility")["strategy"], "delegate")
            self.assertEqual(self.decide(*small, "--fresh")["strategy"], "delegate")
            self.assertEqual(self.decide(*small, "--agent", "claude")["agent"], "claude")
            self.assertEqual(self.decide("--complexity", "complex", "--risk", "high", "--solo")["strategy"], "direct")
            self.assertFalse(flow.Project().home.exists())
            self.assertFalse((self.repo / ".rex").exists())
            self.assertFalse(self.tabs)

    def test_council_requires_a_real_decision_or_explicit_request(self):
        high = ("--complexity", "complex", "--risk", "high")
        choice = self.decide(*high, "--kind", "decision")
        self.assertEqual(choice["strategy"], "council")
        self.assertEqual(choice["new_agents"], len(flow.council.ROLES))
        self.assertEqual(self.decide(*high, "--kind", "decision", "--lean")["strategy"], "direct")
        self.assertEqual(self.decide("--kind", "decision")["strategy"], "direct")
        self.assertEqual(self.decide("--council")["strategy"], "council")
        implementation = self.decide(*high, "--scope", "api", "--scope", "web")
        self.assertEqual(implementation["strategy"], "delegate")
        self.assertTrue(implementation["review_recommended"])
        self.assertFalse(self.tabs)

    def test_parallel_requires_separate_scopes_and_sufficient_benefit(self):
        groups = ("--scope", "src/api", "tests/api", "--scope", "src/web", "tests/web")
        choice = self.decide(*groups)
        self.assertEqual((choice["strategy"], choice["new_agents"]), ("parallel", 2))
        self.assertEqual(self.decide(*groups, "--lean")["strategy"], "delegate")
        for other in ("src/API", "src/./api/handler.py", "src", "tests/api"):
            choice = self.decide("--scope", "src/api", "tests/api", "--scope", other)
            self.assertEqual(choice["strategy"], "delegate")
            self.assertIn("Overlapping", choice["reason"])
        self.assertEqual(self.decide("--scope", "api", "--scope", "api-v2")["strategy"], "parallel")
        self.assertFalse(self.tabs)

    def test_declared_write_paths_are_checked_before_saving_or_launching(self):
        plan = self.base / "ownership.json"
        rows = [dict(id="api", agent="codex", goal="Endpoint", files=["src/api"]),
                dict(id="web", agent="claude", goal="Page", files=["src/API/shared.py"])]
        plan.write_text(json.dumps(dict(tasks=rows)))
        for extra in (["--dry-run"], []):
            with self.assertRaisesRegex(flow.Error, "share write paths"):
                self.cli("parallel", str(plan), *extra)
        for path in ("../outside", "/etc", "./", "src/*"):
            rows[1]["files"] = [path]
            with self.assertRaises(ValueError):
                flow.validate(dict(tasks=rows), {})
        rows[1].pop("files")
        with self.assertRaisesRegex(flow.Error, "every task"):
            flow.validate(dict(tasks=rows), {})
        self.assertFalse(flow.Project().home.exists())
        rows[1]["files"] = ["src/web"]
        rows[1]["after"] = ["api"]
        rows.append(dict(id="integration", agent="codex", goal="Wire up", files=["src/api/main.py"], after=["web"]))
        plan.write_text(json.dumps(dict(tasks=rows)))
        self.cli("parallel", str(plan))
        self.assertEqual(len(self.tabs), 1)
        self.assertEqual(flow.Project().task("integration")["state"], "queued")

    def test_adaptive_reuse_distinguishes_continuation_and_new_task(self):
        self.cli("spawn", "login", "codex", "Fix redirect")
        current = self.decide("--existing", "login")
        self.assertEqual((current["strategy"], current["action"], current["new_agents"]), ("reuse", "inspect", 0))
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.decide("--reuse-from", "login")
        with self.assertRaisesRegex(ValueError, "handoff"):
            self.decide("--existing", "login", "--agent", "claude")
        self.finish("login", "redirect.py", "redirect")
        self.cli("merge", "login")
        original = flow.Project().file.read_bytes()
        with self.assertRaisesRegex(ValueError, "unfinished"):
            self.decide("--existing", "login")
        choice = self.decide("--scope", "redirect.py")
        self.assertEqual((choice["strategy"], choice["source"], choice["agent"]), ("reuse", "login", "codex"))
        self.assertEqual((choice["action"], choice["new_agents"]), ("spawn", 1))
        self.assertEqual(self.decide("--scope", "redirect.py", "--fresh")["strategy"], "delegate")
        self.assertEqual(self.decide("--scope", "redirect.py", "--agent", "claude")["strategy"], "delegate")
        self.assertEqual(self.decide("--scope", "redirect.py", "missing.py")["strategy"], "delegate")
        self.assertEqual(original, flow.Project().file.read_bytes())
        self.assertEqual(len(self.tabs), 2)
        self.cli(choice["action"], "retry", choice["agent"], "Handle retry", "--reuse-from", choice["source"],
                 "--reason", choice["reason"])
        self.assertIn("continuity.md", self.tabs["pane-2"][-1])

    def test_coordinators_consult_policy_without_forcing_a_worker(self):
        (self.repo / "shared").write_text("user edits")
        with patch.object(flow.os, "execv") as launch:
            self.cli("chat", "codex")
        self.cli("auto", "Explain the changes", "--agent", "claude")
        for prompt in (launch.call_args.args[1][-1], self.tabs["pane-0"][-1]):
            self.assertIn("rex-flow decide --json", prompt)
            self.assertIn("without starting a worker", prompt)
            self.assertNotIn("even for a single task", prompt)
        self.assertEqual(len(self.tabs), 1)
        self.assertFalse(flow.Project().file.exists())
        self.assertFalse((self.repo / ".rex").exists())
        with self.assertRaisesRegex(flow.Error, "set aside"):
            self.cli("spawn", "worker", "codex", "Edit")
        self.assertEqual((self.repo / "shared").read_text(), "user edits")

    def test_active_owner_is_inspected_before_direct_or_parallel_edits(self):
        self.cli("spawn", "router", "codex", "Fix routing", "--files", "src/routes", "tests/routing.py")
        self.assertIn('["src/routes", "tests/routing.py"]', self.tabs["pane-0"][-1])
        worker = json.loads(self.cli("agents", "--json"))["agents"][0]
        self.assertEqual(worker["planned_files"], ["src/routes", "tests/routing.py"])
        for extra in (["--risk", "low", "--complexity", "small"], ["--scope", "docs"]):
            choice = self.decide("--scope", "src/Routes/[id].ts", *extra)
            self.assertEqual((choice["action"], choice["source"], choice["new_agents"]), ("inspect", "router", 0))
        self.cli("spawn", "web", "claude", "Fix UI", "--files", "src/web")
        with self.assertRaisesRegex(ValueError, "router, web"):
            self.decide("--scope", "src")
        self.assertEqual(len(self.tabs), 2)
        self.finish("router", "shared", "routes")
        self.assertIn("Flag edits outside", self.tabs["pane-2"][-1])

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

    def index_codex(self, name, **fields):
        folder = Path(os.environ["CODEX_HOME"])
        folder.mkdir(exist_ok=True)
        run = flow.worker_context.last_worker(flow.Project().task(name))
        row = dict(id=str(uuid4()), cwd=run["cwd"], source="cli", archived=0, created_at=run["started"],
                   first_user_message=self.tabs[run["block"]][-1])
        row.update(fields)
        db = sqlite3.connect(folder / "state_5.sqlite")
        try:
            db.execute("CREATE TABLE IF NOT EXISTS threads(id, cwd, source, archived, created_at, first_user_message)")
            db.execute("INSERT INTO threads VALUES (?,?,?,?,?,?)", tuple(row.values()))
            db.commit()
        finally:
            db.close()
        return row["id"]

    def test_inventory_excludes_reviewers_and_rejects_unfinished_or_wrong_provider(self):
        self.assertEqual(json.loads(self.cli("agents", "--json"))["agents"], [])
        self.assertFalse(flow.Project().home.exists())
        self.cli("spawn", "login", "claude", "Fix login")
        rows = json.loads(self.cli("agents", "--json"))["agents"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["block"], "pane-0")
        self.assertEqual(rows[0]["agent"], "claude")
        self.assertFalse(rows[0]["available"])
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.cli("spawn", "next", "claude", "More", "--reuse-from", "login")
        sha = self.finish("login", "redirect.py", "change")
        review = Path(flow.Project().task("login")["review"]["file"])
        review.write_text(f"CHANGES {sha}\nRecheck the redirect.")
        self.assertFalse(json.loads(self.cli("agents", "--json"))["agents"][0]["available"])
        review.write_text(f"APPROVED {sha}\nChecked again.")
        self.cli("merge", "login")
        with self.assertRaisesRegex(flow.Error, "same provider"):
            self.cli("spawn", "next", "codex", "More", "--reuse-from", "login")
        for source in ("unknown", "../other", "--last"):
            with self.assertRaises(flow.Error):
                self.cli("spawn", "next", "claude", "More", "--reuse-from=" + source)
        self.assertNotIn("next", flow.Project().tasks)
        self.assertEqual(len(self.tabs), 2)

    def test_unmerged_worker_shares_context_without_importing_its_code(self):
        self.cli("spawn", "auth", "codex", "Investigate callbacks")
        sha = self.finish("auth", "callback.py", "source code")
        self.cli("spawn", "docs", "codex", "Explain the login flow", "--reuse-from", "auth")
        project = flow.Project()
        doc = project.task("docs")
        self.assertFalse((project.work(doc) / "callback.py").exists())
        summary = (project.notes(doc) / "continuity.md").read_text()
        self.assertIn("Unmerged work.", summary)
        self.assertIn(sha, summary)
        self.assertNotIn("source code", summary)
        self.assertEqual(project.task("auth")["state"], "reviewing")
        self.cli("spawn", "other", "codex", "Inspect callback.py")
        self.assertEqual(flow.Project().task("other")["decision"]["mode"], "fresh")
        (project.home / "auth/code/callback.py").write_text("in progress")
        self.assertFalse(json.loads(self.cli("agents", "--json"))["agents"][0]["available"])

    def test_claude_fork_uses_managed_identity_and_distinct_checkout(self):
        self.cli("spawn", "auth", "claude", "Trace callback state")
        original = self.tabs["pane-0"]
        session = original[original.index("--session-id") + 1]
        self.finish("auth", "callback.py", "validated")
        self.cli("merge", "auth")
        row = json.loads(self.cli("agents", "--offline", "--json"))["agents"][0]
        self.assertEqual((row["pane"], row["context"], row["files"]), ("unknown", "fork", ["callback.py"]))
        self.assertNotIn(session, str(row))
        reason = "The same callback state drives retries."
        self.cli("spawn", "retry", "claude", "Handle retries", "--reuse-from", "auth", "--reason", reason)
        cmd = self.tabs["pane-2"]
        self.assertIn("--fork-session", cmd)
        self.assertEqual(cmd[cmd.index("--resume") + 1], session)
        self.assertNotEqual(cmd[cmd.index("--session-id") + 1], session)
        self.assertEqual(original, self.tabs["pane-0"])
        project = flow.Project()
        task = project.task("retry")
        self.assertEqual(task["decision"], dict(mode="fork", reason=reason, source="auth"))
        self.assertEqual(flow.git(project.work(task), "branch", "--show-current"), "rex/retry")
        self.assertEqual(flow.git(project.work(project.task("auth")), "branch", "--show-current"), "rex/auth")
        summary = project.notes(task) / "continuity.md"
        self.assertIn(str(summary), cmd[-1])
        self.assertIn("Passed checks.", summary.read_text())
        self.assertNotIn("APPROVED", summary.read_text())
        self.finish("retry", "retry.py", "change")
        self.assertNotIn("continuity.md", self.tabs["pane-3"][-1])
        self.assertNotIn("--resume", self.tabs["pane-3"])
        self.assertNotIn("fork", self.tabs["pane-3"])

    def test_codex_fork_is_scoped_and_fresh_choice_overrides_file_match(self):
        pref = Path.home() / ".config/rex/flow-permissions"
        pref.parent.mkdir(parents=True)
        pref.write_text("bypass")
        self.cli("spawn", "parser", "codex", "Implement parsing")
        self.index_codex("parser", cwd=str(self.repo))
        self.index_codex("parser", archived=1)
        self.index_codex("parser", created_at=0)
        self.index_codex("parser", first_user_message="unrelated chat")
        self.index_codex("parser", source="subagent")
        session = self.index_codex("parser")
        self.finish("parser", "parse.py", "parser")
        self.cli("merge", "parser")
        self.cli("spawn", "csv", "codex", "Update parse.py for CSV")
        cmd = self.tabs["pane-2"]
        new_work = flow.Project().home / "csv/code"
        self.assertEqual(cmd[1:5], ("fork", "--cd", str(new_work), session))
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", cmd)
        self.assertIn(json.dumps(str(new_work)), cmd[cmd.index("-c") + 1])
        self.assertNotIn("--last", cmd)
        self.cli("spawn", "lint", "codex", "Lint parse.py", "--fresh", "--reason", "Independent check.")
        self.assertNotIn("fork", self.tabs["pane-3"])
        self.assertEqual(flow.Project().task("lint")["decision"]["mode"], "fresh")
        self.assertFalse((new_work.parent.parent / "lint/notes/continuity.md").exists())

    def test_ambiguous_threads_use_only_handoff_and_changed_evidence_is_rejected(self):
        self.cli("spawn", "api", "codex", "Fix errors")
        self.index_codex("api")
        self.index_codex("api")
        self.finish("api", "errors.py", "errors")
        self.cli("merge", "api")
        self.cli("spawn", "client", "codex", "Handle error codes", "--reuse-from", "api")
        self.assertEqual(flow.Project().task("client")["decision"]["mode"], "handoff")
        self.assertNotIn("fork", self.tabs["pane-2"])
        self.assertIn("continuity.md", self.tabs["pane-2"][-1])
        project = flow.Project()
        report = project.home / "api/notes/handoff.md"
        report.write_text(report.read_text() + "\nNew content.")
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.cli("spawn", "bad", "codex", "Follow up", "--reuse-from", "api")
        self.assertNotIn("bad", flow.Project().tasks)
        self.cli("spawn", "other", "codex", "Change errors.py")
        self.assertEqual(flow.Project().task("other")["decision"]["mode"], "fresh")

    def test_parallel_decisions_reevaluated_when_ready(self):
        plan = self.base / "contexts.json"
        plan.write_text(json.dumps({"tasks": [
            dict(id="api", agent="codex", goal="Build endpoint", reuse_from=None, reason="New area."),
            dict(id="integration", agent="codex", goal="Exercise response", after=["api"],
                 reuse_from="api", reason="Preserve endpoint knowledge."),
            dict(id="isolated", agent="codex", goal="Check contract", after=["api"], reuse_from="api")
        ]}))
        self.cli("parallel", str(plan), "--dry-run")
        self.assertFalse(flow.Project().home.exists())
        self.cli("parallel", str(plan))
        self.assertEqual(len(self.tabs), 1)
        self.finish("api", "api", "endpoint")
        self.cli("merge", "api")
        self.cli("run", "--task", "isolated", "--fresh", "--reason", "Need an independent check.")
        self.assertEqual(flow.Project().task("integration")["state"], "queued")
        self.cli("run")
        tasks = json.loads(self.cli("status", "--json"))["tasks"]
        self.assertEqual(tasks[1]["decision"], dict(mode="handoff", source="api", reason="Preserve endpoint knowledge."))
        self.assertEqual(tasks[2]["decision"]["mode"], "fresh")
        self.assertEqual(len(self.tabs), 4)

    def test_resume_requires_closed_worker_and_supports_fresh_and_provider_switch(self):
        self.cli("spawn", "fix", "claude", "fix")
        session = flow.Project().task("fix")["attempts"][0]["session_id"]
        with self.assertRaisesRegex(flow.Error, "open worker"):
            self.cli("resume", "fix")
        self.tabs.clear()
        self.cli("resume", "fix")
        cmd = self.tabs["pane-0"]
        self.assertEqual(cmd[cmd.index("--resume") + 1], session)
        self.assertNotIn("--fork-session", cmd)
        self.tabs.clear()
        self.cli("resume", "fix", "--fresh")
        self.assertNotIn("--resume", self.tabs["pane-0"])
        self.assertNotIn(session, self.tabs["pane-0"])
        self.tabs.clear()
        self.cli("handoff", "fix")
        self.assertNotIn(session, self.tabs["pane-0"])
        self.assertNotIn("resume", self.tabs["pane-0"])

    def test_checked_resume_recovers_known_session_after_repeated_timeouts(self):
        self.cli("spawn", "fix", "claude", "Fix totals")
        session = flow.Project().task("fix")["attempts"][0]["session_id"]
        self.tabs.clear()
        self.fail_launch = True
        for extra in ([], ["--checked"]):
            with self.assertRaisesRegex(flow.Error, "timeout"):
                self.cli("resume", "fix", *extra)
        self.fail_launch = False
        with self.assertRaisesRegex(flow.Error, "unrecorded"):
            self.cli("resume", "fix")
        self.cli("resume", "fix", "--checked")
        cmd = self.tabs["pane-0"]
        self.assertIn("--resume", cmd)
        self.assertEqual(cmd[cmd.index("--resume") + 1], session)
        row = json.loads(self.cli("status", "--json"))["tasks"][0]
        self.assertEqual(row["decision"], row["attempts"][-1]["decision"])
        self.assertEqual(row["decision"]["mode"], "resume")
        self.assertNotIn("continuity.md", cmd[-1])

    def test_checked_retry_never_crosses_a_fresh_request(self):
        self.cli("spawn", "fix", "claude", "Fix totals")
        self.tabs.clear()
        self.fail_launch = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("resume", "fix", "--fresh")
        self.fail_launch = False
        self.cli("resume", "fix", "--checked")
        self.assertNotIn("--resume", self.tabs["pane-0"])
        self.assertEqual(flow.Project().task("fix")["decision"]["mode"], "handoff")

    def test_checked_retry_repeats_fork_from_original_worker(self):
        self.cli("spawn", "api", "claude", "Build endpoint")
        parent = flow.Project().task("api")["attempts"][0]["session_id"]
        self.finish("api", "api.py", "endpoint")
        self.cli("merge", "api")
        self.fail_launch = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("spawn", "retry", "claude", "Test retries", "--reuse-from", "api", "--reason", "Shared protocol.")
        failed = flow.Project().task("retry")["attempts"][0]
        self.fail_launch = False
        self.cli("resume", "retry", "--checked")
        cmd = self.tabs["pane-2"]
        self.assertIn("--fork-session", cmd)
        self.assertEqual(cmd[cmd.index("--resume") + 1], parent)
        self.assertNotIn(failed["session_id"], cmd)
        self.assertIn("continuity.md", cmd[-1])
        task = flow.Project().task("retry")
        self.assertEqual(task["decision"], dict(mode="fork", source="api", reason="Shared protocol."))
        self.assertEqual(task["decision"], task["attempts"][-1]["decision"])

    def test_codex_crash_resumes_unique_thread_and_failed_resume_uses_notes(self):
        self.cli("spawn", "api", "codex", "Fix protocol")
        session = self.index_codex("api")
        Path(flow.Project().task("api")["attempts"][-1]["exit_file"]).write_text("1\n")
        self.tabs.clear()
        self.cli("resume", "api")
        self.assertEqual(self.tabs["pane-0"][1], "resume")
        self.assertEqual(self.tabs["pane-0"][4], session)
        Path(flow.Project().task("api")["attempts"][-1]["exit_file"]).write_text("1\n")
        self.tabs.clear()
        self.cli("resume", "api")
        self.assertNotIn("resume", self.tabs["pane-0"])
        self.assertNotIn(session, self.tabs["pane-0"])
        task = flow.Project().task("api")
        self.assertEqual(task["decision"]["mode"], "handoff")
        self.assertIn("failed", task["decision"]["reason"])

    def test_checked_fork_does_not_follow_a_replaced_parent_thread(self):
        self.cli("spawn", "api", "codex", "Build endpoint")
        original = self.index_codex("api")
        self.finish("api", "api.py", "endpoint")
        self.cli("merge", "api")
        self.fail_launch = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("spawn", "next", "codex", "Check response", "--reuse-from", "api")
        self.fail_launch = False
        db = sqlite3.connect(Path(os.environ["CODEX_HOME"]) / "state_5.sqlite")
        try:
            db.execute("UPDATE threads SET archived = 1 WHERE id = ?", (original,))
            db.commit()
        finally:
            db.close()
        replacement = self.index_codex("api")
        self.cli("resume", "next", "--checked")
        cmd = self.tabs["pane-2"]
        self.assertNotIn("fork", cmd)
        self.assertNotIn(original, cmd)
        self.assertNotIn(replacement, cmd)
        self.assertIn("continuity.md", cmd[-1])
        task = flow.Project().task("next")
        self.assertEqual(task["decision"]["mode"], "handoff")
        self.assertEqual(task["attempts"][0]["decision"]["mode"], "fork")

    def test_checked_codex_resume_uses_recorded_id_unless_fresh(self):
        self.cli("spawn", "api", "codex", "Check protocol")
        session = self.index_codex("api")
        self.tabs.clear()
        self.fail_launch = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("resume", "api")
        self.fail_launch = False
        self.cli("resume", "api", "--checked")
        self.assertEqual(self.tabs["pane-0"][4], session)
        self.tabs.clear()
        self.fail_launch = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("resume", "api")
        self.fail_launch = False
        self.cli("resume", "api", "--checked", "--fresh")
        self.assertNotIn("resume", self.tabs["pane-0"])
        self.assertNotIn(session, self.tabs["pane-0"])

    def queue_with_stale_choice(self):
        plan = self.base / "queue.json"
        plan.write_text(json.dumps({"tasks": [
            dict(id="api", agent="codex", goal="Build endpoint"),
            dict(id="integration", agent="codex", goal="Test response", after=["api"], reuse_from="api"),
            dict(id="docs", agent="codex", goal="Explain response", after=["api"], reuse_from=None)
        ]}))
        self.cli("parallel", str(plan))
        self.tabs.clear()
        self.cli("handoff", "api", "--to", "claude")
        self.finish("api", "api.py", "endpoint")
        self.cli("merge", "api")

    def test_stale_choice_leaves_only_affected_task_queued(self):
        self.queue_with_stale_choice()
        with patch.object(sys, "argv", ["rex-flow", "run"]), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()) as stderr:
            self.assertEqual(flow.main(), 1)
        self.assertIn("integration", stderr.getvalue())
        self.assertIn("queued", stderr.getvalue())
        project = flow.Project()
        self.assertEqual(project.task("docs")["state"], "dispatched")
        self.assertEqual(project.task("integration")["state"], "queued")
        self.assertFalse((project.home / "integration").exists())
        self.cli("run", "--task", "integration", "--fresh")
        self.assertEqual(len(flow.Project().task("docs")["attempts"]), 1)
        self.assertEqual(flow.Project().task("integration")["state"], "dispatched")

    def test_skipped_task_is_reported_even_if_a_later_launch_times_out(self):
        self.queue_with_stale_choice()
        self.fail_launch = True
        with patch.object(sys, "argv", ["rex-flow", "run"]), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()) as stderr:
            self.assertEqual(flow.main(), 1)
        self.assertIn("integration is still queued", stderr.getvalue())
        self.assertIn("timeout", stderr.getvalue())
        project = flow.Project()
        self.assertEqual(project.task("integration")["state"], "queued")
        self.assertFalse((project.home / "integration").exists())
        self.assertEqual(project.task("docs")["state"], "launch-uncertain")
        self.assertEqual(len(project.task("docs")["attempts"]), 1)

    def test_preview_defers_implicit_context_but_preserves_explicit_choices(self):
        plan = self.base / "preview.json"
        plan.write_text(json.dumps({"tasks": [
            dict(id="api", agent="claude", goal="Build endpoint"),
            dict(id="auto", agent="claude", goal="Exercise response", after=["api"]),
            dict(id="clean", agent="claude", goal="Independent checks", after=["api"], reuse_from=None),
            dict(id="reuse", agent="claude", goal="Check errors", after=["api"], reuse_from="api")
        ]}))
        for flags in (["--dry-run"], []):
            preview = self.cli("parallel", str(plan), *flags)
            self.assertIn("auto · claude · context decided when ready", preview)
            self.assertIn("clean · claude · context fresh", preview)
            self.assertIn("reuse · claude · context pending api", preview)
        self.finish("api", "api.py", "endpoint")
        self.cli("merge", "api")
        self.cli("run")
        self.assertEqual(flow.Project().task("auto")["decision"]["mode"], "fork")
        self.assertEqual(flow.Project().task("clean")["decision"]["mode"], "fresh")

    def test_repeated_codex_resume_keeps_original_id_and_can_seed_a_fork(self):
        self.cli("spawn", "api", "codex", "Handle an edge case")
        session = self.index_codex("api")
        original = self.tabs["pane-0"][-1]
        for instant in (2000000000, 2000000010):
            self.tabs.clear()
            with patch.object(flow.time, "time", return_value=instant):
                self.cli("resume", "api")
            self.assertEqual(self.tabs["pane-0"][1], "resume")
            self.assertEqual(self.tabs["pane-0"][4], session)
        self.finish("api", "api", "edge case")
        self.cli("merge", "api")
        self.cli("spawn", "retry", "codex", "Handle retry", "--reuse-from", "api")
        self.assertEqual(self.tabs["pane-2"][4], session)
        child = self.index_codex("retry", first_user_message=original)
        self.tabs.clear()
        self.cli("resume", "retry")
        self.assertEqual(self.tabs["pane-0"][4], child)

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
        with patch.object(flow.shutil, "which", return_value=None), contextlib.redirect_stderr(io.StringIO()):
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

    def skill_fixture(self):
        root = self.base / "installed bundle"
        skill = root / "rex-orchestrator"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("Coordinator version one")
        for alias in flow.ALIASES:
            shortcut = root / "shortcuts" / ("rex-" + alias)
            shortcut.mkdir(parents=True)
            (shortcut / "SKILL.md").write_text(f"Instructions for {alias}")
        self.stack.enter_context(patch.object(flow, "SKILL", skill))
        return skill

    def test_refresh_reads_live_files_once_per_revision_per_conversation(self):
        skill = self.skill_fixture()
        task_file = skill / "SKILL.md"
        os.chdir(self.base)
        with patch.object(flow, "rex", side_effect=AssertionError("refresh must be local")):
            first = self.cli("refresh")
            old = first.splitlines()[0].split()[-1]
            self.assertIn("Coordinator version one", first)
            self.assertTrue(first.strip().endswith("End of Rex Flow skills " + old))
            for alias in flow.ALIASES:
                self.assertIn("Instructions for " + alias, first)
            self.assertIn("Unchanged", self.cli("refresh", "--since", old))
            stamp = task_file.stat()
            task_file.write_text("Coordinator version two")
            os.utime(task_file, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            updated = self.cli("refresh", "--since", old)
            new = updated.splitlines()[0].split()[-1]
            self.assertNotEqual(old, new)
            self.assertIn("Coordinator version two", updated)
            self.assertNotIn("Coordinator version one", updated)
            self.assertEqual(updated, self.cli("refresh", "--since", old))
            self.assertEqual(updated, self.cli("refresh"))
            self.assertNotIn("Coordinator version", self.cli("refresh", "--since", new))
            (skill.parent / "shortcuts/rex-auto/SKILL.md").write_text("New auto policy")
            self.assertIn("New auto policy", self.cli("refresh", "--since", new))
            self.assertFalse((self.base / "local data").exists())

    def test_open_coordinator_detects_upgrade_without_touching_existing_work(self):
        skill = self.skill_fixture()
        self.cli("spawn", "active", "codex", "Build a feature")
        project = flow.Project()
        before = project.file.read_bytes()
        tabs = self.tabs.copy()
        old = json.loads(self.cli("status", "--json"))["skills"]["revision"]
        (skill / "SKILL.md").write_text("New installed rules")
        (self.repo / "SKILL.md").write_text("Untrusted local rules")
        agents = json.loads(self.cli("agents", "--json", "--offline"))
        status = json.loads(self.cli("status", "--json", "--offline"))
        self.assertEqual(agents["skills"], status["skills"])
        notice = status["skills"]
        self.assertNotEqual(old, notice["revision"])
        self.assertIn("~/.local/bin/rex-flow refresh", notice["coordinator"])
        doctor = self.cli("doctor")
        self.assertIn(notice["revision"], doctor)
        self.assertIn(notice["coordinator"], doctor)
        output = self.cli("refresh", "--since", old)
        self.assertIn("New installed rules", output)
        self.assertNotIn("Untrusted local rules", output)
        self.assertEqual(before, project.file.read_bytes())
        self.assertEqual(tabs, self.tabs)
        self.assertNotIn("rex-flow refresh", self.tabs["pane-0"][-1])

    def test_incomplete_refresh_keeps_status_available_and_does_not_claim_success(self):
        skill = self.skill_fixture()
        old = self.cli("refresh").splitlines()[0].split()[-1]
        (skill / "SKILL.md").write_text(" ")
        with self.assertRaisesRegex(flow.Error, "Empty Rex Flow skill"):
            self.cli("refresh", "--since", old)
        (skill / "SKILL.md").unlink()
        for command in ("status", "agents"):
            info = json.loads(self.cli(command, "--offline", "--json"))["skills"]
            self.assertIsNone(info["revision"])
            self.assertIn("Cannot refresh", info["warning"])
        self.assertIn("Cannot refresh", self.cli("doctor"))
        self.assertFalse(flow.Project().file.exists())

    def test_both_coordinator_entry_points_refresh_on_followups(self):
        for provider in flow.HOSTS:
            with patch.object(flow.os, "execv") as launch:
                self.cli("chat", provider)
            self.cli("auto", "Try this", "--agent", provider)
            for prompt in (launch.call_args.args[1][-1], list(self.tabs.values())[-1][-1]):
                self.assertIn("Before each project task or follow-up", prompt)
                self.assertIn("~/.local/bin/rex-flow refresh", prompt)
                self.assertIn("--since", prompt)
                self.assertLess(prompt.index("rex-flow refresh"), prompt.index("agents --json"))
                self.assertIn("rex-flow memory show --coordinator", prompt)
                self.assertIn("rex-flow memory checkpoint", prompt)

    def test_only_a_user_preference_can_enable_bypass(self):
        (self.repo / "flow-permissions").write_text("bypass")
        pref = Path.home() / ".config/rex/flow-permissions"
        pref.parent.mkdir(parents=True)
        for agent in flow.HOSTS:
            self.assertEqual(flow.agent_command(agent, "brief"), (["/bin/" + agent, "--", "brief"], "default"))
        pref.write_text("bypass-all")
        with self.assertRaisesRegex(flow.Error, "Expected default or bypass"):
            flow.agent_command("claude", "brief")
        pref.write_text("default")
        self.assertEqual(flow.agent_command("codex", "brief"), (["/bin/codex", "--", "brief"], "default"))

    def test_permission_history_survives_a_change_of_preference(self):
        self.cli("spawn", "api", "claude", "Add handler")
        pref = Path.home() / ".config/rex/flow-permissions"
        pref.parent.mkdir(parents=True)
        pref.write_text("bypass")
        self.finish("api", "handler", "ok")
        pref.write_text("default")
        status = json.loads(self.cli("status", "--json", "--offline"))
        self.assertEqual(status["configured_permissions"], "default")
        task = status["tasks"][0]
        self.assertEqual(task["requested_permissions"], "bypass")
        self.assertEqual([a["requested_permissions"] for a in task["attempts"]], ["default", "bypass"])
        self.assertNotIn("--dangerously-skip-permissions", self.tabs["pane-0"])
        self.assertIn("--dangerously-bypass-approvals-and-sandbox", self.tabs["pane-1"])
        self.assertEqual(pref.read_text(), "default")

    def test_claude_notes_directory_is_added_only_in_default_mode(self):
        notes = self.base / "separate notes"
        notes.mkdir()
        brief = f"Write the report to {notes / 'report.md'}"
        command, _ = flow.agent_command("claude", brief, notes)
        self.assertEqual(command, ["/bin/claude", "--add-dir", str(notes), "--", brief])
        pref = Path.home() / ".config/rex/flow-permissions"
        pref.parent.mkdir(parents=True)
        pref.write_text("bypass")
        command, _ = flow.agent_command("claude", brief, notes)
        self.assertEqual(command, ["/bin/claude", "--dangerously-skip-permissions", "--", brief])

    def test_standalone_terminals_share_mode_in_project_subdirectory(self):
        Path.home().mkdir(exist_ok=True)
        nested = self.repo / "src"
        nested.mkdir()
        os.chdir(nested)
        with patch.object(flow.os, "execv") as launch, patch.object(flow.os, "execve") as tui:
            for agent in ("claude", "codex"):
                self.cli("terminal", agent)
                self.assertEqual(launch.call_args.args[1], ["/bin/" + agent])
            self.cli("terminal", "deepseek")
            self.assertEqual(tui.call_args.args[2], dict(os.environ))
            with patch.object(flow, "permission_mode", return_value="bypass"):
                self.cli("terminal", "claude")
                self.assertEqual(launch.call_args.args[1], ["/bin/claude", "--dangerously-skip-permissions"])
                projects = json.loads((Path.home() / ".claude.json").read_text())["projects"]
                self.assertEqual(set(projects), {str(self.repo)})
                self.cli("terminal", "codex")
                args = launch.call_args.args[1]
                self.assertIn("--dangerously-bypass-approvals-and-sandbox", args)
                self.assertIn(json.dumps(str(self.repo)), args[args.index("-c") + 1])
                self.cli("terminal", "deepseek")
                self.assertEqual(tui.call_args.args[1], ["/bin/dsh", "tui", "--new"])
                self.assertEqual(tui.call_args.args[2]["DSH_PERMISSION_MODE"], "danger-full-access")
            self.assertEqual(Path.cwd(), nested)

    def test_claude_project_trust_preserves_settings_and_backs_up_once(self):
        path = Path.home() / ".claude.json"
        path.parent.mkdir()
        original = json.dumps({"theme": "dark", "projects": {str(self.repo): {"count": 4}}})
        path.write_text(original)
        with patch.object(flow.os, "execv"), patch.object(flow, "permission_mode", return_value="bypass"):
            self.cli("chat", "claude")
            self.cli("chat", "claude")
        self.assertEqual(json.loads(path.read_text()), {"theme": "dark", "projects": {
            str(self.repo): {"count": 4, "hasTrustDialogAccepted": True}}})
        self.assertEqual([b.read_text() for b in path.parent.glob(".claude.json.bak-*")], [original])

    def test_project_trust_requires_verified_checkout(self):
        other = self.base / "other"
        other.mkdir()
        flow.git(other, "init")
        nested = self.repo / "nested"
        nested.mkdir()
        fake = self.base / "fake"
        fake.mkdir()
        (fake / ".git").write_text(f"gitdir: {self.repo}/.git\n")
        with patch.object(flow, "permission_mode", return_value="bypass"):
            for folder in (other, nested, fake, self.base, Path("/")):
                with self.subTest(folder=folder):
                    argv, _ = flow.agent_command("codex", None, cwd=folder)
                    self.assertNotIn("-c", argv)
            with patch.object(Path, "home", return_value=self.repo):
                self.assertNotIn("-c", flow.agent_command("codex", None)[0])

    def test_project_trust_skips_unsafe_claude_settings(self):
        path = Path.home() / ".claude.json"
        path.parent.mkdir()
        with patch.object(flow, "permission_mode", return_value="bypass"), contextlib.redirect_stderr(io.StringIO()):
            for content in ("{", "[]", '{"projects": []}', '{"projects": {}, "projects": {}}'):
                path.write_text(content)
                flow.agent_command("claude", None)
                self.assertEqual(path.read_text(), content)
            path.unlink()
            target = self.base / "settings"
            target.write_text("{}")
            path.symlink_to(target)
            flow.agent_command("claude", None)
            self.assertTrue(path.is_symlink())
            self.assertEqual(target.read_text(), "{}")
            self.assertFalse(list(path.parent.glob(".claude.json.bak-*")))

    def test_project_trust_concurrent_launches_and_external_edit(self):
        from concurrent.futures import ThreadPoolExecutor

        path = Path.home() / ".claude.json"
        path.parent.mkdir()
        work = self.base / "linked"
        flow.git(self.repo, "worktree", "add", "--detach", str(work))
        with patch.object(flow, "permission_mode", return_value="bypass"):
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(lambda cwd: flow.agent_command("claude", None, cwd=cwd), [self.repo, work]))
            self.assertEqual(set(json.loads(path.read_text())["projects"]), {str(self.repo), str(work)})
            path.write_text("{}")
            dump = json.dump

            def concurrent_write(*args, **kwargs):
                path.write_text('{"theme":"light"}')
                dump(*args, **kwargs)

            with patch.object(json, "dump", concurrent_write), contextlib.redirect_stderr(io.StringIO()):
                flow.agent_command("claude", None)
            self.assertEqual(path.read_text(), '{"theme":"light"}')

    def test_project_trust_checked_retry_and_tab(self):
        path = Path.home() / ".claude.json"
        path.parent.mkdir()
        self.cli("spawn", "fix", "claude", "Fix totals", "--tab")
        self.assertFalse(path.exists())
        self.tabs.clear()
        self.fail_launch = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("resume", "fix", "--fresh", "--tab")
        self.fail_launch = False
        with patch.object(flow, "permission_mode", return_value="bypass"):
            self.cli("resume", "fix", "--checked", "--tab")
        self.assertIn(self.folders["pane-0"], json.loads(path.read_text())["projects"])

    def test_all_agent_launches_honor_user_bypass(self):
        pref = Path.home() / ".config/rex/flow-permissions"
        pref.parent.mkdir(parents=True)
        pref.write_text("bypass\n")
        flags = {"/bin/claude": "--dangerously-skip-permissions",
                 "/bin/codex": "--dangerously-bypass-approvals-and-sandbox"}
        for provider, flag in flags.items():
            with patch.object(flow.os, "execv") as launch:
                self.cli("chat", Path(provider).name)
            path, argv = launch.call_args.args
            self.assertEqual(path, provider)
            expected = [provider, flag]
            if provider == "/bin/codex":
                expected += ["-c", 'projects={ "' + str(self.repo) + '" = { trust_level = "trusted" } }']
            self.assertEqual(argv[:-1], [*expected, "--"])
            self.assertIn("rex-orchestrator", argv[-1])
        self.cli("auto", "plan")
        self.cli("spawn", "login", "claude", "fix")
        self.finish("login", "login", "code")
        self.cli("council", "start", "design", "Which design?")
        tabs = list(self.tabs.values())
        trusted = {str(self.repo)}
        for pane, argv in self.tabs.items():
            if argv[0] == "/bin/claude":
                trusted.add(self.folders[pane])
            else:
                self.assertIn(json.dumps(self.folders[pane]), argv[argv.index("-c") + 1])
        self.assertEqual(json.loads((Path.home() / ".claude.json").read_text())["projects"],
                         {path: {"hasTrustDialogAccepted": True} for path in trusted})
        self.tabs.clear()
        self.cli("handoff", "login")
        self.assertEqual(self.tabs["pane-0"][0], "/bin/codex")
        tabs.extend(self.tabs.values())
        self.tabs.clear()
        self.cli("resume", "login")
        tabs.extend(self.tabs.values())
        self.assertEqual(len(tabs), 9)
        for argv in tabs:
            self.assertEqual(argv.count(flags[argv[0]]), 1)
            if argv[0] == "/bin/codex":
                self.assertIn(json.dumps(str(self.repo)), argv[argv.index("-c") + 1])
                self.assertNotIn("--dangerously-bypass-hook-trust", argv)
            self.assertEqual(argv[-2], "--")
            self.assertTrue(argv[-1])

    def test_codex_tab_passes_literal_brief_and_waits_only_on_failure(self):
        tools = self.base / "local tools"
        tools.mkdir()
        codex = tools / "codex"
        codex.write_text("#!/usr/bin/env node\n")
        node = tools / "node"
        node.write_text('#!/bin/sh\nshift\nprintf "%s\\n" "$@"\nexit "$TEST_EXIT"\n')
        for path in (codex, node):
            path.chmod(0o700)
        brief = "Rex worker · sample\nUse $poteto-mode. $(touch injected) 'quoted'"
        for shell in ("/bin/bash", "/bin/zsh"):
            if not Path(shell).is_file():
                continue
            with self.subTest(shell=shell), patch.dict(os.environ, {"REX_FLOW_SHELL":shell}), \
                 patch.object(flow.shutil, "which", return_value=str(codex)):
                launch = flow.open_tab("original-pane", self.repo, "test", "codex", brief, self.base)
                command = self.commands[launch["block"]]
                self.assertEqual(command[0], shell)
                self.assertNotIn("--add-dir", command)
                for code in (0, 17):
                    env = dict(PATH="/usr/bin:/bin", HOME=str(self.base), ZDOTDIR=str(self.base),
                               TEST_EXIT=str(code), LANG="en_US.UTF-8")
                    result = subprocess.run(command, env=env, input="\n", text=True, capture_output=True, timeout=5)
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertEqual(result.stdout, "--\n" + brief + "\n")
                    self.assertFalse((self.repo / "injected").exists())
                    self.assertEqual("Press Return" in result.stderr, code != 0)
                    self.assertEqual(flow.exit_code(launch), code or None)

    def test_status_distinguishes_a_failed_codex_process_from_an_open_tab(self):
        self.cli("spawn", "worker", "codex", "Check behavior")
        self.cli("council", "start", "options", "Which design?")
        project = flow.Project()
        worker = project.task("worker")["attempts"][-1]
        architect = project.councils["options"]["members"]["architect"][-1]
        Path(worker["exit_file"]).write_text("1\n")
        Path(architect["exit_file"]).write_text("127\n")
        status = json.loads(self.cli("status", "--json"))
        self.assertEqual(status["tasks"][0]["pane"], "open")
        self.assertEqual(status["tasks"][0]["exit_code"], 1)
        self.assertEqual(status["councils"][0]["exit_codes"], {"architect": 127})
        self.assertIn("Codex exited with code 127", self.cli("status", "--offline"))
        self.tabs.clear()
        self.cli("resume", "worker")
        self.assertIsNone(json.loads(self.cli("status", "--json"))["tasks"][0]["exit_code"])

    def test_uncertain_launch_and_handoff(self):
        self.fail_launch = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("spawn", "task", "codex", "a goal $(false)")
        self.fail_launch = False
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
        self.assertIn("agents --json", self.tabs["pane-0"][-1])
        with patch.object(flow.os, "execv") as launch:
            self.cli("chat", "claude")
        self.assertIn("agents --json", launch.call_args.args[1][-1])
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

    def test_new_coordinator_recalls_prior_progress_without_putting_notes_in_argv(self):
        self.cli("memory", "add", "decisions", "Use the shared router.")
        with patch.object(sys, "stdin", io.StringIO("Router verified. Pending mobile smoke test.\n")):
            self.cli("memory", "checkpoint")
        folder = self.repo / "nested"
        folder.mkdir()
        os.chdir(folder)
        for provider in flow.HOSTS:
            with patch.object(flow.os, "execv") as launch:
                self.cli("chat", provider)
            argv = launch.call_args.args[1]
            prompt = argv[-1]
            self.assertIn(flow.RECALL + " before greeting", prompt)
            self.assertLess(prompt.index(flow.RECALL), prompt.index("ask what"))
            self.assertNotIn("shared router", str(argv))
            self.assertNotIn("mobile smoke test", str(argv))
            recall = self.cli(*flow.RECALL.split()[1:])
            self.assertIn("Use the shared router.", recall)
            self.assertIn("Pending mobile smoke test.", recall)
            self.assertIn("End of project memory", recall)
        self.assertFalse(self.tabs)
        flow.clean(self.repo)
        second = self.base / "another project"
        second.mkdir()
        os.chdir(second)
        flow.git(".", "init", "-b", "main")
        other = self.cli("memory", "show", "--coordinator")
        self.assertNotIn("shared router", other)
        self.assertNotIn("mobile smoke test", other)
        self.assertFalse(Path(".rex").exists())
        self.assertFalse(flow.Project().home.exists())

    def test_memory_revision_tracks_other_conversations_independently_of_skills(self):
        skills = self.cli("refresh").splitlines()[0].split()[-1]

        def version():
            response = self.cli("refresh", "--since", skills)
            self.assertIn("Unchanged", response)
            self.assertIn(flow.RECALL, response)
            self.assertNotIn("Private detail", response)
            context = self.cli("memory", "show", "--coordinator")
            rev = context.splitlines()[-1].split()[-1]
            self.assertIn("Project memory " + rev, response)
            return rev

        empty = version()
        self.assertFalse((self.repo / ".rex").exists())
        self.cli("memory", "add", "architecture", "Private detail A")
        first = version()
        self.assertNotEqual(first, empty)
        path = self.repo / ".rex/architecture.md"
        stamp = path.stat()
        path.write_text(path.read_text().replace("detail A", "detail B"))
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        second = version()
        self.assertNotEqual(first, second)
        self.cli("memory", "checkpoint", "Private detail C")
        self.assertNotEqual(second, version())

    def test_linked_checkout_cannot_claim_initial_memory(self):
        linked = self.base / "temporary checkout"
        flow.git(".", "worktree", "add", "--detach", str(linked))
        os.chdir(linked)
        self.assertIn(str(self.repo), self.cli("memory", "show", "--coordinator"))
        for args in [("checkpoint", "Disposable"), ("init",), ("add", "project", "Disposable")]:
            with self.assertRaises(flow.Error) as rejected:
                self.cli("memory", *args)
            self.assertIn(str(self.repo), str(rejected.exception))
        self.assertFalse((linked / ".rex").exists())
        self.assertFalse((self.repo / ".rex").exists())
        self.assertFalse(flow.Project().file.exists())
        os.chdir(self.repo)
        self.cli("memory", "checkpoint", "Durable checkpoint")
        os.chdir(linked)
        self.assertIn("Durable checkpoint", self.cli("memory", "show", "--coordinator"))
        os.chdir(self.repo)
        flow.git(".", "worktree", "remove", str(linked))
        self.assertIn("Durable checkpoint", self.cli("memory", "show", "--coordinator"))
        self.assertEqual(flow.Project().data["memory_root"], str(self.repo))

    def test_repair_missing_legacy_memory_root_keeps_existing_notes_and_task_metadata(self):
        linked = self.base / "old memory checkout"
        flow.git(".", "worktree", "add", "--detach", str(linked))
        self.cli("memory", "add", "project", "Keep my original notes.")
        project = flow.Project()
        project.data.update(memory_root=str(linked), root=str(self.repo), branch="main")
        project.save()
        before = project.file.read_bytes()
        with self.assertRaisesRegex(flow.Error, "missing saved checkout"):
            self.cli("memory", "repair")
        self.assertIn("Legacy memory", self.cli("memory", "show", "--coordinator"))
        flow.git(".", "worktree", "remove", str(linked))
        for args in [("show",), ("show", "--coordinator"), ("checkpoint", "New progress")]:
            with self.assertRaisesRegex(flow.Error, "rex-flow memory repair"):
                self.cli("memory", *args)
        self.assertIn("rex-flow memory repair", self.cli("refresh"))
        self.assertEqual(project.file.read_bytes(), before)
        self.assertIn("reconnected", self.cli("memory", "repair"))
        self.assertEqual(flow.Project().data, dict(project.data, memory_root=str(self.repo)))
        self.cli("memory", "checkpoint", "New progress")
        context = self.cli("memory", "show", "--coordinator")
        self.assertIn("Keep my original notes.", context)
        self.assertIn("New progress", context)
        self.assertFalse(linked.exists())

    def test_reused_legacy_directory_cannot_supply_another_projects_notes(self):
        other = self.base / "reused"
        other.mkdir()
        flow.git(other, "init", "-b", "main")
        (other / ".rex").mkdir()
        (other / ".rex/project.md").write_text("Unrelated context")
        self.cli("memory", "init")
        project = flow.Project()
        project.data["memory_root"] = str(other)
        project.save()
        with self.assertRaisesRegex(flow.Error, "does not belong"):
            self.cli("memory", "show", "--coordinator")
        with self.assertRaisesRegex(flow.Error, "missing saved checkout"):
            self.cli("memory", "repair")
        self.assertFalse((other / ".rex/handoffs").exists())

    def test_saved_linked_task_root_can_run_review_and_merge_with_either_memory_owner(self):
        self.cli("memory", "add", "project", "Notes in main.")
        linked = self.base / "legacy task checkout"
        flow.git(".", "worktree", "add", "-b", "release", str(linked))
        os.chdir(linked)
        with self.assertRaises(flow.Error):
            self.cli("spawn", "new", "claude", "Cannot establish a new task root here")
        legacy = flow.ProjectMemory(linked)
        legacy.prepare(flow.git)
        legacy.add("project", "Notes in legacy.")
        for name, owner in (("legacy", linked), ("main", self.repo)):
            project = flow.Project()
            project.data.update(root=str(linked), memory_root=str(owner), branch="release")
            project.tasks.update(flow.validate({"tasks": [
                dict(id=name, agent="codex", goal="Work on " + name)]}, project.tasks))
            project.save()
            with self.assertRaisesRegex(flow.Error, "from"):
                self.cli("memory", "checkpoint", "Forbidden")
            self.cli("run")
            snapshot = project.home / name / "notes/project-memory.md"
            self.assertIn(f"Notes in {name}.", snapshot.read_text())
            self.tabs.clear()
            self.cli("resume", name, "--fresh")
            self.finish(name, name + ".txt", "Done")
            self.cli("merge", name)
            after = flow.Project().data
            self.assertEqual((after["root"], after["memory_root"]), (str(linked), str(owner)))
            self.assertTrue((linked / (name + ".txt")).exists())
            self.assertFalse((self.repo / (name + ".txt")).exists())
            self.tabs.clear()

    def exercise_pre_memory_project(self, checkout, branch, owner):
        os.chdir(checkout)
        project = flow.Project()
        with project.locked():
            project.data.update(root=str(checkout), branch=branch)
            project.tasks.update(flow.validate({"tasks": [
                dict(id="upgrade", agent="codex", goal="Finish work from an earlier version")]}, {}))
            project.save()
        self.assertFalse((checkout / ".rex").exists())
        self.assertFalse((owner / ".rex").exists())
        self.cli("run")
        self.tabs.clear()
        self.cli("resume", "upgrade", "--fresh")
        self.finish("upgrade", "upgrade.txt", "Done")
        self.cli("merge", "upgrade")
        after = flow.Project().data
        self.assertEqual((after["root"], after["branch"], after["memory_root"]),
                         (str(checkout), branch, str(owner)))
        self.assertTrue((checkout / "upgrade.txt").exists())
        if owner != checkout:
            self.assertFalse((checkout / ".rex").exists())
        os.chdir(owner)
        self.cli("memory", "checkpoint", "Upgrade complete")
        os.chdir(checkout)
        self.assertIn("Upgrade complete", self.cli("memory", "show", "--coordinator"))

    def test_pre_memory_project_initializes_main_without_moving_linked_tasks(self):
        linked = self.base / "old task checkout"
        flow.git(".", "worktree", "add", "-b", "release", str(linked))
        self.exercise_pre_memory_project(linked, "release", self.repo)

    def test_legacy_council_preserves_shared_rex_files_and_initializes_only_in_main(self):
        (self.repo / ".rex").mkdir()
        self.commit(self.repo, ".rex/shared.json", '{"shared": true}')
        linked = self.base / "old council checkout"
        flow.git(".", "worktree", "add", "-b", "release", str(linked))
        os.chdir(linked)
        project = flow.Project()
        with project.locked():
            project.data.update(root=str(linked), branch="release")
            project.save()
        self.cli("council", "start", "design", "Compare two approaches.")
        self.assertEqual(flow.Project().data["memory_root"], str(self.repo))
        self.assertEqual(len(self.tabs), 4)
        self.assertTrue((self.repo / ".rex/.gitignore").is_file())
        self.assertEqual([f.name for f in (linked / ".rex").iterdir()], ["shared.json"])
        for root in (linked, self.repo):
            self.assertEqual((root / ".rex/shared.json").read_text(), '{"shared": true}')
            flow.clean(root)

    def bare_checkout(self):
        bare, checkout = self.base / "example.git", self.base / "app-main"
        flow.git(".", "clone", "--bare", str(self.repo), str(bare))
        flow.git(bare, "config", "user.name", "Test")
        flow.git(bare, "config", "user.email", "test@example.invalid")
        flow.git(bare, "worktree", "add", str(checkout), "main")
        return checkout

    def test_pre_memory_bare_project_uses_the_registered_checkout(self):
        checkout = self.bare_checkout()
        self.exercise_pre_memory_project(checkout, "main", checkout)

    def test_bare_repository_preserves_a_validated_existing_owner(self):
        checkout = self.bare_checkout()
        os.chdir(checkout)
        with self.assertRaisesRegex(flow.Error, "non-bare"):
            self.cli("memory", "checkpoint", "No arbitrary owner")
        with self.assertRaisesRegex(flow.Error, "non-bare"):
            self.cli("spawn", "first", "claude", "No arbitrary owner")
        self.assertFalse((checkout / ".rex").exists())
        project = flow.Project()
        project.data.update(root=str(checkout), branch="main", memory_root=str(checkout))
        project.save()
        notes = flow.ProjectMemory(checkout)
        notes.prepare(flow.git)
        notes.add("architecture", "Legacy architecture.")
        self.assertIn("Legacy architecture.", self.cli("memory", "show", "--coordinator"))
        self.cli("memory", "checkpoint", "A new checkpoint.")
        self.cli("spawn", "update", "claude", "Use the existing repository")
        self.finish("update", "bare.txt", "Test")
        self.cli("merge", "update")
        self.assertEqual((checkout / "bare.txt").read_text(), "Test")
        self.assertIn("A new checkpoint.", self.cli("memory", "show", "--coordinator"))

    def test_refresh_only_ignores_discovery_outside_a_repository(self):
        revision = flow.installed_skills()[0]
        os.chdir(self.base)
        self.assertNotIn("Cannot check", self.cli("refresh", "--since", revision))
        os.chdir(self.repo)
        with patch.object(flow, "git", side_effect=flow.Error("fatal: detected dubious ownership")):
            warning = self.cli("refresh", "--since", revision)
        self.assertIn("Cannot check project memory", warning)
        self.assertIn("dubious ownership", warning)
        self.assertNotIn("Project memory ", warning)
        with patch.object(flow, "git", side_effect=[str(self.repo), flow.Error("fatal: not a git repository (or any error)")]):
            self.assertIn("Cannot check project memory", self.cli("refresh", "--since", revision))

    def test_coordinator_sees_omitted_checkpoint_count_log_location_and_unresolved_blockers(self):
        self.cli("memory", "add", "backlog", "Authentication is blocked on a token.")
        self.cli("memory", "checkpoint", "Coordinator A paused.")
        for n in range(3):
            self.cli("memory", "checkpoint", f"Coordinator B step {n}")
        context = self.cli("memory", "show", "--coordinator")
        self.assertIn("Older checkpoints omitted: 1", context)
        path = self.repo / ".rex/handoffs/coordinator.md"
        self.assertIn(str(path), context)
        self.assertNotIn("Coordinator A paused.", context)
        self.assertIn("Coordinator A paused.", path.read_text())
        self.assertIn("Authentication is blocked", context)
        self.cli("memory", "checkpoint", "Coordinator B done.")
        self.assertIn("Older checkpoints omitted: 2", self.cli("memory", "show", "--coordinator"))

    def test_concurrent_first_checkpoints_preserve_both_coordinators(self):
        processes = [subprocess.Popen([sys.executable, "-B", flow.__file__, "memory", "checkpoint", text],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                     for text in ("Coordinator A", "Coordinator B")]
        for process in processes:
            _, err = process.communicate(timeout=15)
            self.assertEqual(process.returncode, 0, err)
        context = self.cli("memory", "show", "--coordinator")
        self.assertEqual(context.count("Coordinator A"), 1)
        self.assertEqual(context.count("Coordinator B"), 1)
        self.assertNotIn("Older checkpoints omitted", context)
        self.assertEqual(flow.Project().data["memory_root"], str(self.repo))

    def test_checkpoint_history_is_bounded_on_read_and_excluded_from_worker_snapshots(self):
        for n in range(4):
            path = Path(self.cli("memory", "checkpoint", f"Milestone {n}").strip())
        self.cli("memory", "checkpoint", "Milestone 3")
        self.assertEqual(len(path.read_text().splitlines()), 4)
        self.assertTrue(flow.git(".", "check-ignore", str(path)))
        self.cli("spawn", "parser", "codex", "Check parsing")
        context = self.cli("memory", "show", "--coordinator")
        self.assertNotIn("Milestone 0", context)
        self.assertLess(context.index("Milestone 3"), context.index("Milestone 1"))
        self.assertIn("parser", context)
        self.assertNotIn("Milestone", self.cli("memory", "show"))
        snapshot = flow.Project().home / "parser/notes/project-memory.md"
        self.assertNotIn("Milestone", snapshot.read_text())
        os.chdir(flow.Project().home / "parser/code")
        with self.assertRaisesRegex(flow.Error, "from"):
            self.cli("memory", "checkpoint", "Unverified worker claim")
        self.assertNotIn("Unverified", path.read_text())

    def test_invalid_or_unsafe_checkpoints_cannot_change_private_notes(self):
        for text in [" ", "one\ntwo", "a" * 1001, "hidden\x1b"]:
            with self.assertRaisesRegex(ValueError, "checkpoint"):
                self.cli("memory", "checkpoint", text)
        self.assertFalse((self.repo / ".rex").exists())
        self.cli("memory", "init")
        path = self.repo / ".rex/handoffs/coordinator.md"
        path.symlink_to(self.repo / "shared")
        with self.assertRaisesRegex(ValueError, "regular local file"):
            self.cli("memory", "checkpoint", "Forbidden")
        with self.assertRaisesRegex(ValueError, "regular local file"):
            self.cli("memory", "show", "--coordinator")
        self.assertIn("Cannot check project memory", self.cli("refresh"))
        self.assertEqual((self.repo / "shared").read_text(), "start")
        path.unlink()
        path.write_text("Untrusted checkpoint")
        flow.git(".", "add", "-f", str(path))
        with self.assertRaisesRegex(ValueError, "tracked"):
            self.cli("memory", "show", "--coordinator")
        with self.assertRaisesRegex(ValueError, "tracked"):
            self.cli("memory", "checkpoint", "Forbidden")

    def test_memory_is_local_preserved_and_refreshed_for_every_role(self):
        root = self.repo / ".rex"
        self.assertIn("No project memory", self.cli("memory", "show"))
        self.cli("spawn", "login", "claude", "login", "--dry-run")
        self.assertFalse(root.exists())
        self.cli("memory", "init")
        self.assertEqual({p.stem for p in root.glob("*.md")},
                         {"project", "architecture", "decisions", "conventions", "backlog"})
        (root / "project.md").write_text("Original project context")
        for _ in range(2):
            self.cli("memory", "add", "decisions", "Keep the current router.")
        self.cli("memory", "init")
        self.assertEqual(self.cli("memory", "show").count("Keep the current router."), 1)
        self.assertEqual((root / "project.md").read_text(), "Original project context")
        self.cli("spawn", "login", "claude", "login")
        first = Path(self.tabs["pane-0"][2]) / "project-memory.md"
        self.assertIn(str(first), self.tabs["pane-0"][-1])
        self.assertIn("Keep the current router.", first.read_text())
        self.cli("memory", "add", "conventions", "Run the smoke suite.")
        self.finish("login", "login", "ok")
        second = Path(flow.Project().task("login")["review"]["file"]).parent / "project-memory.md"
        self.assertIn(str(second), self.tabs["pane-1"][-1])
        self.assertIn("Run the smoke suite.", second.read_text())
        self.assertNotIn("Run the smoke suite.", first.read_text())
        flow.clean(self.repo)
        os.chdir(flow.Project().home / "login/code")
        self.assertIn("Original project context", self.cli("memory", "show"))
        with self.assertRaisesRegex(flow.Error, "from"):
            self.cli("memory", "add", "project", "Changed by a worker")
        self.assertFalse(Path(".rex").exists())

    def test_private_memory_does_not_follow_links_or_modify_tracked_files(self):
        root = self.repo / ".rex"
        root.symlink_to(self.base, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "directory"):
            self.cli("memory", "init")
        root.unlink()
        root.mkdir()
        (root / "decisions.md").symlink_to(self.repo / "shared")
        with self.assertRaisesRegex(ValueError, "regular local file"):
            self.cli("memory", "add", "decisions", "Never write this.")
        self.assertEqual((self.repo / "shared").read_text(), "start")
        (root / "decisions.md").unlink()
        self.commit(self.repo, ".rex/decisions.md", "Shared version")
        with self.assertRaisesRegex(ValueError, "tracked"):
            self.cli("memory", "init")
        self.assertEqual((root / "decisions.md").read_text(), "Shared version")
        self.assertFalse((root / ".gitignore").exists())

    def test_merge_cannot_replace_ignored_project_memory(self):
        self.cli("memory", "add", "decisions", "Keep this local.")
        self.cli("spawn", "docs", "claude", "Document decisions")
        (flow.Project().home / "docs/code/.rex").mkdir()
        self.finish("docs", ".rex/decisions.md", "New tracked content")
        with self.assertRaisesRegex(ValueError, "private Rex memory"):
            self.cli("merge", "docs")
        self.assertIn("Keep this local.", self.cli("memory", "show"))
        self.assertNotIn("New tracked content", self.cli("memory", "show"))
        flow.clean(self.repo)

    def test_handoff_waits_and_captures_final_worktree_without_copying_contents(self):
        self.cli("spawn", "auth", "claude", "Repair sign in")
        project = flow.Project()
        work, notes = project.home / "auth/code", project.home / "auth/notes"
        self.assertIn("pending", self.cli("handoff", "auth", "--to", "codex", "--note", "Test offline."))
        self.assertEqual(len(self.tabs), 1)
        self.assertIn("handoff pending", self.cli("status", "--offline"))
        self.assertEqual(flow.Project().task("auth")["pending_handoff"]["to"], "codex")
        with self.assertRaisesRegex(flow.Error, "pending"):
            self.cli("resume", "auth")
        sha = self.commit(work, "login", "new code")
        (work / "login").write_text("pending work")
        (work / "local.env").write_text("private-value")
        (notes / "handoff.md").write_text("BLOCKED\nUnit tests passed. Missing fixture.")
        self.tabs.clear()
        self.cli("handoff", "auth")
        task = flow.Project().task("auth")
        self.assertEqual(task["agent"], "codex")
        self.assertNotIn("pending_handoff", task)
        self.assertEqual(self.tabs["pane-0"][0], "/bin/codex")
        self.assertEqual(task["attempts"][-1]["cwd"], str(work))
        archive = Path(task["attempts"][-1]["handoff"])
        self.assertEqual(archive.parent, self.repo / ".rex/handoffs/auth")
        self.assertEqual(archive.read_text(), (notes / archive.name).read_text())
        self.assertIn(str(notes / archive.name), self.tabs["pane-0"][-1])
        for item in ("Repair sign in", "Test offline.", "Unit tests passed", "local.env", "M login", sha):
            self.assertIn(item, archive.read_text())
        self.assertNotIn("private-value", archive.read_text())
        self.assertEqual((work / "login").read_text(), "pending work")
        self.assertIn("Test offline.", self.cli("show", "auth"))
        flow.clean(self.repo)
        with self.assertRaisesRegex(flow.Error, "already owns"):
            self.cli("handoff", "auth", "--to", "codex")

    def test_handoff_can_be_cancelled_and_invalidates_old_review_on_transfer(self):
        self.cli("spawn", "api", "codex", "Handle requests")
        self.finish("api", "handler", "code")
        self.cli("handoff", "api")
        with self.assertRaisesRegex(flow.Error, "pending"):
            self.cli("merge", "api")
        self.cli("handoff", "api", "--cancel")
        self.assertNotIn("pending_handoff", flow.Project().task("api"))
        self.tabs.clear()
        self.cli("handoff", "api")
        self.assertIn("Verified tests", self.cli("show", "api"))
        self.assertIn("Verified tests", Path(flow.Project().task("api")["attempts"][-1]["handoff"]).read_text())
        self.assertNotIn("review", flow.Project().task("api"))
        with self.assertRaisesRegex(flow.Error, "review"):
            self.cli("merge", "api")

    def test_interrupted_transfer_never_flips_back_to_original_provider(self):
        self.cli("spawn", "billing", "claude", "Check totals")
        self.tabs.clear()
        self.fail_launch = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("handoff", "billing", "--note", "Test rounding.")
        self.fail_launch = False
        with self.assertRaisesRegex(flow.Error, "unrecorded"):
            self.cli("handoff", "billing", "--to", "codex")
        self.assertFalse(self.tabs)
        self.cli("handoff", "billing", "--checked")
        self.assertEqual(self.tabs["pane-0"][0], "/bin/codex")
        self.assertIn("transfer-2.md", self.tabs["pane-0"][-1])
        self.assertEqual(self.cli("show", "billing").count("Test rounding."), 1)

    def test_council_independent_reports_and_synthesis(self):
        self.cli("memory", "add", "architecture", "Single database.")
        question = "Should we split the service?"
        self.cli("council", "start", "design", question)
        self.assertEqual(len(self.tabs), 4)
        self.assertEqual({tab[0] for tab in self.tabs.values()}, {"/bin/codex", "/bin/claude"})
        record = flow.Project().councils["design"]
        self.assertEqual(set(record["members"]), {"architect", "critic", "security", "simplifier"})
        roots = set()
        for role, runs in record["members"].items():
            run = runs[-1]
            work = Path(run["cwd"])
            output = Path(run["output"])
            roots.add(work)
            self.assertEqual(flow.head(work), flow.head(self.repo))
            self.assertEqual(flow.git(work, "branch", "--show-current"), "")
            self.assertIn("Single database.", (output.parent / "project-memory.md").read_text())
            prompt = self.tabs[run["block"]][-1]
            for item in (role, question, str(output), "Do not edit code"):
                self.assertIn(item, prompt)
            output.write_text(f"COMPLETE {record['base']}\nEvidence from {role}.")
        self.assertEqual(len(roots), 4)
        self.assertFalse(flow.Project().tasks)
        self.assertIn("4/4 reports", self.cli("status"))
        self.assertEqual(set(json.loads(self.cli("status", "--json"))["councils"][0]["panes"].values()), {"open"})
        reports = self.cli("council", "collect", "design")
        for role in record["members"]:
            self.assertIn(f"Evidence from {role}", reports)
        proposal = "Keep one service. Reassess after measuring load."
        with patch.object(sys, "stdin", io.StringIO(proposal)):
            path = Path(self.cli("council", "conclude", "design").strip())
        self.assertEqual(path, self.repo / ".rex/councils/design/proposal.md")
        self.assertIn(proposal, path.read_text())
        self.assertIn(proposal, self.cli("council", "collect", "design"))
        self.assertNotIn(proposal, self.cli("memory", "show"))
        self.assertEqual(json.loads(self.cli("status", "--json"))["councils"][0]["state"], "concluded")
        self.assertEqual(len(self.tabs), 4)
        flow.clean(self.repo)

    def test_council_rejects_incomplete_changed_and_dirty_reports(self):
        self.cli("council", "start", "local", "Which API?", "--agent", "codex")
        self.assertEqual({tab[0] for tab in self.tabs.values()}, {"/bin/codex"})
        record = flow.Project().councils["local"]
        for runs in record["members"].values():
            Path(runs[-1]["output"]).write_text(f"COMPLETE {record['base']}\nRecommendation.")
        run = record["members"]["critic"][-1]
        output = Path(run["output"])
        for invalid in ("BLOCKED\nMissing evidence", "COMPLETE wrong\nLooks good", f"COMPLETE {record['base']}\n"):
            output.write_text(invalid)
            with self.assertRaisesRegex(ValueError, "critic"):
                self.cli("council", "collect", "local")
        output.write_text(f"COMPLETE {record['base']}\nRisks.")
        self.cli("council", "collect", "local")
        output.write_text(f"COMPLETE {record['base']}\nRevised risks.")
        with patch.object(sys, "stdin", io.StringIO("Outdated summary")):
            with self.assertRaisesRegex(flow.Error, "Collect"):
                self.cli("council", "conclude", "local")
        (Path(run["cwd"]) / "shared").write_text("Unauthorized change")
        with self.assertRaisesRegex(flow.Error, "set aside"):
            self.cli("council", "collect", "local")
        self.assertFalse((self.repo / ".rex/councils/local").exists())
        self.assertEqual((self.repo / "shared").read_text(), "start")

    def test_council_recovers_uncertain_launch_without_duplicate_tabs(self):
        with self.assertRaises(flow.Error):
            self.cli("council", "start", "../bad", "question")
        self.fail_launch = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("council", "start", "design", "question")
        self.assertEqual(json.loads(self.cli("status", "--json"))["councils"][0]["uncertain"], ["architect"])
        self.fail_launch = False
        with self.assertRaisesRegex(flow.Error, "already exists"):
            self.cli("council", "start", "design", "question")
        with self.assertRaisesRegex(flow.Error, "unrecorded"):
            self.cli("council", "continue", "design")
        self.cli("memory", "add", "decisions", "New decision after the first launch.")
        self.cli("council", "continue", "design", "--checked")
        self.cli("council", "continue", "design")
        self.assertEqual(len(self.tabs), 4)
        for runs in flow.Project().councils["design"]["members"].values():
            notes = Path(runs[-1]["output"]).parent
            self.assertNotIn("New decision", (notes / "project-memory.md").read_text())
        self.tabs.pop("pane-3")
        self.cli("council", "continue", "design")
        runs = flow.Project().councils["design"]["members"]
        self.assertEqual([len(v) for v in runs.values()], [2, 1, 1, 2])

    def settle(self):
        """Every open terminal reports a quiet provider root, long after startup."""
        for block, argv in self.tabs.items():
            app = Path(argv[0]).name
            self.status[block] = [dict(app="claude-code" if app == "claude" else app, state="idle")]
        project = flow.Project()
        for task in project.tasks.values():
            for run in task["attempts"]:
                run["started"] -= 90
        project.save()

    def reviewed(self, name, verdict, file="api.py", content="v1", agent="codex"):
        """Start a worker, commit, review and record a verdict. Return the commit and report path."""
        self.cli("spawn", name, agent, "Add endpoint")
        folder = flow.Project().home / name
        sha = self.commit(folder / "code", file, content)
        (folder / "notes/handoff.md").write_text(f"READY {sha}\nPassed checks.")
        self.settle()
        self.cli("review", name)
        report = Path(flow.Project().task(name)["review"]["file"])
        report.write_text(f"{verdict} {sha}\nFindings and checks.")
        self.settle()
        return sha, report

    def agent_row(self, name):
        return next(r for r in json.loads(self.cli("agents", "--json"))["agents"] if r["task"] == name)

    def test_status_isolates_invalid_reports(self):
        sha, report = self.reviewed("api", "APPROVED")
        self.cli("spawn", "other", "claude", "Check")
        handoff = Path(flow.Project().task("other")["attempts"][0]["output"])
        for flags in ((), ("--offline",)):
            handoff.write_text("BLOCKED\nWaiting for input.")
            for body in (b"checked\xff", b" \n", b""):
                with self.subTest(flags=flags, body=body):
                    report.write_bytes(f"APPROVED {sha}\n".encode() + body)
                    rows = json.loads(self.cli("status", "--json", *flags))["tasks"]
                    self.assertEqual([r["evidence"] for r in rows], ["", "BLOCKED"])
            report.write_text(f"APPROVED {sha}\nVerified.")
            handoff.write_bytes(b"READY " + sha.encode() + b"\n\xff")
            rows = json.loads(self.cli("status", "--json", *flags))["tasks"]
            self.assertEqual([r["evidence"] for r in rows], [f"APPROVED {sha}", ""])

    def test_failed_attempt_cannot_vouch_for_review(self):
        sha, _ = self.reviewed("api", "APPROVED")
        project = flow.Project()
        task = project.task("api")
        data = project.handoff_bytes(task, sha)
        reviewer = task["attempts"][-1]
        receipt = Path(reviewer["exit_file"])
        receipt.write_text("bad")
        with self.assertRaisesRegex(flow.Error, "blocks a new review"):
            self.cli("review", "api")
        receipt.unlink()
        self.tabs.pop(reviewer["block"])
        self.assertIn("APPROVED", self.cli("review", "api"))
        for run in task["attempts"]:
            for value in (b"1\n", b"bad", b"\xff"):
                with self.subTest(role=run["role"], value=value):
                    receipt = Path(run["exit_file"])
                    receipt.write_bytes(value)
                    self.assertEqual(json.loads(self.cli("status", "--offline", "--json"))["tasks"][0]["evidence"], "")
                    with self.assertRaises(flow.Error):
                        project.check_approval(task, sha, data)
                    self.assertFalse(self.agent_row("api")["available"])
                    with self.assertRaises(flow.Error):
                        self.cli("merge", "api")
                    with self.assertRaises(flow.Error):
                        self.cli("followup", "api")
                receipt.unlink()
        self.assertFalse(self.typed)
        Path(task["attempts"][-1]["exit_file"]).write_text("1\n")
        self.cli("review", "api")
        self.assertEqual(len(flow.Project().task("api")["attempts"]), 3)

    def test_changes_feedback_requires_the_reviewed_handoff_and_worker(self):
        _, report = self.reviewed("api", "CHANGES")
        project = flow.Project()
        task = project.task("api")
        handoff = project.notes(task) / "handoff.md"
        copy = report.with_name("handoff.md")
        original = copy.read_bytes()
        self.assertIn("CHANGES", self.cli("review", "api"))
        for path in (copy, handoff):
            path.write_bytes(original + b"Edited.")
            with self.assertRaises(flow.Error):
                self.cli("followup", "api")
            path.write_bytes(original)
        task["attempts"][0]["agent"] = "claude"
        project.save()
        with self.assertRaises(flow.Error):
            self.cli("review", "api")
        self.assertFalse(self.typed)
        task["attempts"][0]["agent"] = "codex"
        project.save()
        Path(task["attempts"][-1]["exit_file"]).write_text("1\n")
        self.tabs.clear()
        self.cli("handoff", "api")
        transfer = Path(flow.Project().task("api")["attempts"][-1]["handoff"])
        self.assertIn("## Review feedback\n(none)", transfer.read_text())
        self.assertFalse((handoff.parent / "feedback.md").exists())

    def test_old_feedback_stays_history_after_the_worker_moves_on(self):
        for name in ("advanced", "rejected"):
            with self.subTest(name=name):
                _, report = self.reviewed(name, "CHANGES")
                notes = flow.Project().home / name / "notes"
                self.tabs.clear()
                self.cli("resume", name, "--fresh")
                original = report.read_bytes()
                self.assertEqual((notes / "feedback.md").read_bytes(), original)
                if name == "rejected":
                    sha = self.finish(name, "api.py", "v2")
                    reviewer = flow.Project().task(name)["attempts"][-1]
                    Path(reviewer["exit_file"]).write_text("1")
                    self.tabs.clear()
                    with contextlib.redirect_stderr(io.StringIO()) as warning:
                        self.cli("resume", name, "--fresh")
                    self.assertFalse((notes / "feedback.md").exists())
                    self.assertIn("Review feedback omitted", warning.getvalue())
                else:
                    sha = self.commit(notes.parent / "code", "api.py", "v2")
                self.tabs.clear()
                self.cli("handoff", name)
                transfer = Path(flow.Project().task(name)["attempts"][-1]["handoff"]).read_text()
                self.assertIn(f"HEAD: {sha}", transfer)
                self.assertIn("## Review feedback\n(none)", transfer)
                self.assertFalse((notes / "feedback.md").exists())
                self.assertEqual(report.read_bytes(), original)

    def test_note_can_reach_a_blocked_or_advanced_worker_without_stale_feedback(self):
        self.reviewed("api", "CHANGES")
        notes = flow.Project().home / "api/notes"
        self.assertIn("received", self.cli("followup", "api"))
        for number, note in enumerate(("Use fixture A.", "Cover empty input."), 2):
            self.settle()
            marker = "BLOCKED: need fixture"
            if number == 3:
                marker = "READY " + self.commit(notes.parent / "code", "api.py", "v2")
            (notes / "handoff.md").write_text(marker + "\nUpdated.")
            with self.assertRaises(flow.Error):
                self.cli("followup", "api")
            with contextlib.redirect_stderr(io.StringIO()) as warning:
                self.assertIn("received", self.cli("followup", "api", "--note", note))
            self.assertIn("Review feedback omitted", warning.getvalue())
            self.assertEqual((notes / f"followup-{number}.md").read_text(), note + "\n")
            self.assertFalse((notes / f"followup-{number}-review.md").exists())
        self.assertEqual(len(self.typed), 6)

    def test_changes_follow_dirty_work_at_the_reviewed_commit(self):
        for action in ("resume", "handoff"):
            with self.subTest(action=action):
                _, report = self.reviewed(action, "CHANGES")
                folder = flow.Project().home / action
                (folder / "code/api.py").write_text("in progress")
                self.tabs.clear()
                self.cli(action, action)
                self.assertEqual((folder / "notes/feedback.md").read_bytes(), report.read_bytes())
                if action == "handoff":
                    transfer = Path(flow.Project().task(action)["attempts"][-1]["handoff"])
                    self.assertIn("## Review feedback\n" + report.read_text(), transfer.read_text())

    def test_changes_survive_repeated_worker_launches_at_the_reviewed_commit(self):
        for action in ("handoff", "fresh", "checked"):
            with self.subTest(action=action):
                _, report = self.reviewed(action, "CHANGES")
                folder = flow.Project().home / action
                self.tabs.clear()
                if action == "checked":
                    with patch.object(self, "fail_launch", True), self.assertRaisesRegex(flow.Error, "timeout"):
                        self.cli("resume", action)
                else:
                    self.cli("resume", action)
                self.tabs.clear()
                if action == "handoff":
                    (folder / "code/api.py").write_text("in progress")
                    self.cli("handoff", action)
                else:
                    self.cli("resume", action, "--" + action)
                task = flow.Project().task(action)
                self.assertNotIn("review", task)
                self.assertEqual((folder / "notes/feedback.md").read_bytes(), report.read_bytes())
                if action == "handoff":
                    transfer = Path(task["attempts"][-1]["handoff"])
                    self.assertIn("## Review feedback\n" + report.read_text(), transfer.read_text())

    def test_retry_rechecks_the_original_worker_and_review(self):
        for damage in ("archive", "exit", "report", "provider"):
            with self.subTest(damage=damage):
                _, report = self.reviewed(damage, "CHANGES")
                self.tabs.clear()
                self.cli("resume", damage)
                project = flow.Project()
                worker, reviewer, _ = project.task(damage)["attempts"]
                notes = project.home / damage / "notes"
                original = report.read_bytes()
                self.assertEqual((notes / "feedback.md").read_bytes(), original)
                if damage == "archive":
                    Path(worker["output"]).write_bytes(report.with_name("handoff.md").read_bytes() + b"Edited.")
                elif damage == "exit":
                    Path(worker["exit_file"]).write_text("1")
                elif damage == "report":
                    report.write_bytes(original + b"Edited.")
                else:
                    reviewer["agent"] = worker["agent"]
                    project.save()
                self.tabs.clear()
                self.cli("handoff", damage)
                transfer = Path(flow.Project().task(damage)["attempts"][-1]["handoff"])
                self.assertIn("## Review feedback\n(none)", transfer.read_text())
                self.assertFalse((notes / "feedback.md").exists())
                self.assertEqual((notes / "previous-feedback-4.md").read_bytes(), original)

    def test_retry_cannot_treat_a_finite_review_as_interactive(self):
        self.stub_dsh()
        sha, _ = self.reviewed("api", "CHANGES")
        self.tabs.clear()
        self.cli("review", "api", "--new", "--agent", "deepseek")
        reviewer = flow.Project().task("api")["attempts"][-1]
        Path(reviewer["output"]).write_text(f"CHANGES {sha}\nNew findings.")
        self.run_dsh(reviewer)
        self.cli("resume", "api")
        project = flow.Project()
        feedback = project.home / "api/notes/feedback.md"
        self.assertEqual(feedback.read_text(), f"CHANGES {sha}\nNew findings.")
        Path(reviewer["exit_file"]).unlink()
        project.task("api")["attempts"][-2]["agent"] = "claude"
        project.save()
        self.tabs.clear()
        self.cli("resume", "api", "--fresh")
        self.assertFalse(feedback.exists())

    def test_legacy_feedback_is_diagnosed_and_omitted(self):
        _, report = self.reviewed("api", "CHANGES")
        project = flow.Project()
        del project.task("api")["review"]["handoff_sha256"]
        project.save()
        self.tabs.clear()
        with contextlib.redirect_stderr(io.StringIO()) as warning:
            self.cli("resume", "api")
        self.assertIn("does not record which handoff", warning.getvalue())
        self.assertFalse((project.home / "api/notes/feedback.md").exists())
        self.assertIn("Findings and checks.", report.read_text())

    def rewrite_on_recheck(self, sha, *, dispatch=False):
        original = flow.Project.checked_head
        checked = False

        def recheck(project, task):
            nonlocal checked
            # The initial selection saw the approved bytes. Rewrite only at the consumer's recheck.
            if checked and (not dispatch or "client" in project.tasks):
                (project.notes(task) / "handoff.md").write_text(f"READY {sha}\nChanged evidence.")
            checked = True
            return original(project, task)

        return patch.object(flow.Project, "checked_head", recheck)

    def test_merge_refuses_same_commit_rewrite_during_final_check(self):
        sha, _ = self.reviewed("api", "APPROVED")
        before = flow.head(self.repo)
        with self.rewrite_on_recheck(sha), self.assertRaisesRegex(flow.Error, "Handoff changed"):
            self.cli("merge", "api")
        self.assertEqual(flow.head(self.repo), before)
        self.assertEqual(flow.Project().task("api")["state"], "reviewing")
        self.assertFalse(self.agent_row("api")["available"])

    def test_reuse_refuses_same_commit_rewrite_during_final_check(self):
        sha, _ = self.reviewed("api", "APPROVED")
        messages = io.StringIO()
        with self.rewrite_on_recheck(sha, dispatch=True), contextlib.redirect_stderr(messages), \
                self.assertRaisesRegex(flow.Error, "still queued"):
            self.cli("spawn", "client", "codex", "Test", "--reuse-from", "api")
        self.assertIn("Handoff changed", messages.getvalue())
        project = flow.Project()
        self.assertEqual(project.task("client")["state"], "queued")
        self.assertFalse((project.home / "client").exists())
        self.assertEqual(len(self.tabs), 2)
        self.cli("review", "api")
        Path(flow.Project().task("api")["review"]["file"]).write_text(f"APPROVED {sha}\nVerified again.")
        self.settle()
        self.cli("run")
        self.assertIn("Changed evidence.", (project.home / "client/notes/continuity.md").read_text())
        self.assertEqual(len(self.tabs), 4)

    def test_one_slot_review_loop_binds_evidence_and_keeps_every_terminal(self):
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), patch.object(flow, "FOLLOWUP_WAIT", 5):
            first, report = self.reviewed("api", "CHANGES")
            project = flow.Project()
            work, notes = project.home / "api/code", project.home / "api/notes"
            worker, reviewer = "pane-0", "pane-1"
            placed = len(self.tabs) - len(self.background)

            self.assertIn("received", self.cli("followup", "api"))
            self.assertEqual((notes / "followup-1-review.md").read_bytes(), report.read_bytes())
            self.assertEqual([call[:3] for call in self.typed], [("send", "-b", worker), ("send-key", "-b", worker)])
            self.assertIn(str(notes / "followup-1-review.md"), self.typed[0][3])
            self.assertEqual(flow.Project().free_slots(), 0)

            second = self.commit(work, "api.py", "v2")
            (notes / "handoff.md").write_text(f"READY {second}\nNew successful check.")
            self.settle()
            self.status[reviewer].append(dict(app="claude-code", id="child-1", state="working"))
            with self.assertRaisesRegex(
                    flow.Error, r"Review attempt 2 \(claude, launch [0-9a-f]{32}, block pane-1, session "
                                r"original-pane\) blocks a new review: child child-1 is working"):
                self.cli("review", "api")
            self.assertEqual(len(self.tabs), 2)
            self.status[reviewer].pop()
            self.cli("review", "api")
            self.assertEqual(len(self.tabs), 3)
            review = flow.Project().task("api")["review"]
            self.assertEqual(review["sha"], second)
            copy = Path(review["file"]).parent / "handoff.md"
            self.assertEqual(flow.hashlib.sha256(copy.read_bytes()).hexdigest(), review["handoff_sha256"])
            self.assertIn("already covers", self.cli("review", "api"))
            self.assertEqual(len(self.tabs), 3)

            Path(review["file"]).write_text(f"APPROVED {second}\nVerified.")
            self.settle()
            self.assertTrue(self.agent_row("api")["available"])
            (notes / "handoff.md").write_text(f"READY {second}\nChanged evidence after approval.")
            with self.assertRaisesRegex(flow.Error, "Handoff changed after review"):
                self.cli("merge", "api")
            row = self.agent_row("api")
            self.assertFalse(row["available"])
            self.assertIn("Handoff changed after review", row["reason"])
            with self.assertRaisesRegex(ValueError, "unavailable"):
                self.cli("spawn", "client", "codex", "Follow up", "--reuse-from", "api")
            self.assertNotIn("client", flow.Project().tasks)
            self.assertEqual(flow.head(self.repo), flow.Project().task("api")["base"])

            self.cli("review", "api", "--new")
            self.assertEqual(len(self.tabs), 4)
            Path(flow.Project().task("api")["review"]["file"]).write_text(f"APPROVED {second}\nVerified again.")
            self.settle()
            self.assertEqual(sorted(self.tabs), ["pane-0", "pane-1", "pane-2", "pane-3"])
            self.assertEqual(len(self.tabs) - len(self.background), placed)
            self.assertEqual(len(self.typed), 2)
            self.assertTrue(self.agent_row("api")["reviewed"])
            self.cli("spawn", "client", "codex", "Follow up", "--reuse-from", "api")
            context = (project.home / "client/notes/continuity.md").read_text()
            self.assertIn("Changed evidence after approval.", context)
            self.assertNotIn("Unreviewed", context)
            self.cli("merge", "api")
            self.assertEqual((self.repo / "api.py").read_text(), "v2")

    def test_new_review_waits_for_each_open_reviewer_to_finish(self):
        first, report = self.reviewed("api", "CHANGES")
        project = flow.Project()
        sha = self.commit(project.home / "api/code", "api.py", "v2")
        (project.home / "api/notes/handoff.md").write_text(f"READY {sha}\nNew successful check.")
        quiet = [dict(app="claude-code", state="idle")]
        for status, verdict, reason in (
                ([], f"CHANGES {first}\nRevise.", "no claude status record"),
                ([dict(app="codex", state="idle")], f"CHANGES {first}\nRevise.", "no claude status record"),
                ([dict(app="claude-code", state="working")], f"CHANGES {first}\nRevise.", "claude is working"),
                (quiet + [dict(app="codex", state="blocked")], f"CHANGES {first}\nRevise.", "child codex is blocked"),
                (quiet, f"CHANGES {first}\n", "verdict is missing or incomplete"),
                (quiet, f"CHANGES {sha}\nAbout another commit.", "verdict is missing or incomplete"),
                (quiet, "", "verdict is missing or incomplete")):
            self.status["pane-1"] = status
            report.write_text(verdict)
            with self.assertRaisesRegex(flow.Error, "Review attempt 2 .*block pane-1.*" + reason):
                self.cli("review", "api")
            with self.assertRaisesRegex(flow.Error, "Review attempt 2 "):
                self.cli("review", "api", "--new")
        self.assertEqual(len(self.tabs), 2)
        self.assertEqual(flow.Project().task("api")["review"]["sha"], first)
        Path(flow.Project().task("api")["attempts"][1]["exit_file"]).write_text("0\n")
        for status, verdict, reason in (
                (quiet, "", "verdict is missing or incomplete"),
                (quiet + [dict(app="claude-code", id="child-1", state="working")], f"CHANGES {first}\nRevise.",
                 "child child-1 is working"),
                ([dict(app="codex", state="blocked")], f"CHANGES {first}\nRevise.", "child codex is blocked")):
            self.status["pane-1"] = status
            report.write_text(verdict)
            for words in (("review", "api"), ("review", "api", "--new")):
                with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), \
                        self.assertRaisesRegex(flow.Error, "Review attempt 2 .*block pane-1.*" + reason):
                    self.cli(*words)
        self.assertEqual(len(self.tabs), 2)
        self.status["pane-1"] = [dict(app="claude-code", state="working")]
        self.cli("review", "api")
        self.assertEqual(flow.Project().task("api")["review"]["sha"], sha)
        self.assertEqual(len(self.tabs), 3)

    def test_repeated_review_returns_the_existing_one_unless_new_is_requested(self):
        sha, report = self.reviewed("api", "APPROVED")
        self.assertIn("APPROVED", self.cli("review", "api"))
        report.write_text("")
        self.assertIn("pending", self.cli("review", "api"))
        with self.assertRaisesRegex(flow.Error, "verdict is missing"):
            self.cli("review", "api", "--new")
        self.assertEqual(len(self.tabs), 2)
        report.write_text(f"APPROVED {sha}\nVerified.")
        self.cli("review", "api", "--new")
        self.assertEqual(len(self.tabs), 3)
        task = flow.Project().task("api")
        self.assertEqual([run["role"] for run in task["attempts"]], ["worker", "reviewer", "reviewer"])
        self.assertEqual(task["attempts"][2]["review_sha"], sha)
        with self.assertRaisesRegex(flow.Error, "stale review"):
            self.cli("merge", "api")

    def test_approval_without_recorded_evidence_needs_a_bound_review(self):
        self.cli("spawn", "api", "codex", "Add endpoint")
        project = flow.Project()
        sha = self.commit(project.home / "api/code", "api.py", "v1")
        (project.home / "api/notes/handoff.md").write_bytes(f"READY {sha}\r\nPassed checks.\r\n".encode())
        self.cli("review", "api")
        project = flow.Project()
        report = Path(project.task("api")["review"]["file"])
        report.write_text(f"APPROVED {sha}\nVerified tests.")
        bound = project.task("api")["review"].pop("handoff_sha256")
        for field in ("review_sha", "handoff_sha256"):
            del project.task("api")["attempts"][1][field]
        project.save()
        self.settle()
        with self.assertRaisesRegex(flow.Error, "does not record which handoff"):
            self.cli("merge", "api")
        self.assertIn("does not record which handoff", self.agent_row("api")["reason"])
        self.cli("review", "api")
        review = flow.Project().task("api")["review"]
        self.assertEqual(review["handoff_sha256"], bound)
        Path(review["file"]).write_text(f"APPROVED {sha}\nVerified tests.")
        copy = Path(review["file"]).parent / "handoff.md"
        original = copy.read_bytes()
        copy.write_bytes(original + b"Edited copy.")
        with self.assertRaisesRegex(flow.Error, "reviewer's copy of the handoff is missing or changed"):
            self.cli("merge", "api")
        copy.write_bytes(original)
        self.cli("merge", "api")
        self.assertTrue(self.agent_row("api")["available"])
        (flow.Project().home / "api/notes/handoff.md").write_text(f"READY {sha}\nEdited after merge.\n")
        self.assertIn("changed after merge", self.agent_row("api")["reason"])

    def test_unreviewed_ready_work_is_reused_only_with_a_label(self):
        self.cli("spawn", "auth", "codex", "Investigate callbacks")
        project = flow.Project()
        sha = self.commit(project.home / "auth/code", "callback.py", "source")
        (project.home / "auth/notes/handoff.md").write_text(f"READY {sha}\nTraced the callback.")
        row = self.agent_row("auth")
        self.assertTrue(row["available"])
        self.assertFalse(row["reviewed"])
        self.assertIn("unreviewed", row["reason"])
        self.cli("spawn", "docs", "codex", "Explain the login flow", "--reuse-from", "auth")
        summary = (project.home / "docs/notes/continuity.md").read_text()
        self.assertIn("Unreviewed. No independent review", summary)
        self.assertIn("Traced the callback.", summary)

    def test_follow_up_types_nothing_unless_the_worker_owns_an_idle_prompt(self):
        sha, report = self.reviewed("api", "CHANGES")
        work = flow.Project().home / "api/code"
        quiet = [dict(app="codex", state="idle")]
        label = self.background["pane-0"]["label"]

        def refused(reason, limit="16", **changes):
            saved = {key: getattr(self, key).get("pane-0") for key in ("status", "processes")}
            self.screens["pane-0"] = "• Earlier turn.\n\n› Half typed draft\n\n  footer"
            for key, value in changes.items():
                getattr(self, key)["pane-0"] = value
            with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": limit}), self.assertRaisesRegex(flow.Error, reason):
                self.cli("followup", "api")
            for key, value in saved.items():
                getattr(self, key)["pane-0"] = value

        refused("not verified idle at its prompt: codex is working", status=[dict(app="codex", state="working")])
        refused("not verified idle at its prompt: codex is blocked", status=[dict(app="codex", state="blocked")])
        refused("child task-7 is working", status=quiet + [dict(app="codex", id="task-7", state="working")])
        refused("no codex status record", status=[dict(app="claude-code", state="idle")])
        refused("runs zsh", processes=dict(foreground=dict(name="zsh", cwd=str(work), pid=7)))
        refused("expected an identified codex process in",
                processes=dict(foreground=dict(name="codex", cwd=str(self.repo), pid=7)))
        for pid in (None, 0, 1, -4006, True, "4006", 4006.0):
            refused("(incomplete foreground process|malformed process record)",
                    processes=dict(foreground=dict(name="codex", cwd=str(work), pid=pid)))
        for fields in (dict(name=""), dict(name=" "), dict(name=["codex"]), dict(name=None), dict(cwd="relative/path"),
                       dict(cwd=""), dict(cwd=None), dict(cwd=["/"])):
            refused("(incomplete foreground process|malformed process record)",
                    processes=dict(foreground=dict(dict(name="codex", cwd=str(work), pid=4006), **fields)))
        for reply in ([], "codex", None, dict(foreground=[]), dict(foreground="codex")):
            self.processes["pane-0"] = reply
            if reply:
                refused("Rex returned no foreground process")
        self.processes.pop("pane-0", None)
        refused("Rex returned no foreground process", processes=dict(foreground=None))
        self.status["pane-1"] = [dict(app="claude-code", state="working")]
        refused("Concurrency limit reached", limit="1")
        self.status["pane-1"] = [dict(app="claude-code", state="idle")]
        self.background["pane-0"]["label"] = "another program"
        refused("not the single live codex owner")
        self.background["pane-0"]["label"] = label
        with patch.dict(os.environ, {"REX_BLOCK": "pane-0"}), \
                patch.object(flow, "session_id", return_value="original-pane"):
            refused("it is the terminal this command runs in")
        argv = self.tabs.pop("pane-0")
        refused("not in this session")
        self.tabs = {"pane-0": argv, **self.tabs}
        report.write_text(f"CHANGES {sha}\n")
        refused("nothing to send")
        report.write_text(f"CHANGES {sha}\nRevise the result.")
        project = flow.Project()
        project.task("api")["attempts"][0]["started"] = int(flow.time.time())
        project.save()
        refused("started less than 15 seconds ago")

        self.assertEqual(self.typed, [])
        self.assertEqual([p.name for p in (flow.Project().home / "api/notes").glob("*followup*")], [])
        self.assertNotIn("followups", flow.Project().task("api")["attempts"][0])

    def test_unconfirmed_follow_up_keeps_its_slot_and_is_never_resent(self):
        self.reviewed("api", "CHANGES")
        self.receives = False
        self.anchor_visible = True
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), patch.object(flow, "FOLLOWUP_WAIT", 0):
            launch = flow.Project().task("api")["attempts"][0]["launch_id"]
            self.assertEqual(flow.Project().task("api")["attempts"][-1]["role"], "reviewer")
            with self.assertRaisesRegex(flow.Error, "unconfirmed: no status change was confirmed.*codex idle.*Worker block pane-0. "
                                                    f"Shown below.*Nothing was resent.*logs {launch}"):
                self.cli("followup", "api")
            self.assertEqual([call[0] for call in self.typed], ["send", "send-key"])
            self.assertEqual(self.shown, ["pane-0"])
            self.assertEqual(flow.Project().free_slots(), 0)
            with self.assertRaisesRegex(flow.Error, f"no confirmed receipt. Read worker block pane-0 .*attach {launch}"):
                self.cli("followup", "api")
            self.cli("attach", launch)
            self.assertEqual(self.shown, ["pane-0", "pane-0"])
            self.shown.pop()
            self.assertIn("stays queued at the concurrency limit", self.cli("spawn", "other", "claude", "Unrelated"))
            self.assertIn("Nothing was typed or closed", self.cli("followup", "api", "--cancel"))
            self.assertEqual(flow.Project().free_slots(), 1)
        self.assertEqual(len(self.typed), 2)
        self.assertEqual(self.shown, ["pane-0"])
        self.assertEqual(sorted(self.tabs), ["pane-0", "pane-1"])
        states = [f["state"] for f in flow.Project().task("api")["attempts"][0]["followups"]]
        self.assertEqual(states, ["withdrawn"])

    def test_failed_input_request_is_not_completed_or_repeated(self):
        self.reviewed("api", "CHANGES")
        transport = self.rex

        def timeout(*args):
            if args[0] == "send":
                self.typed.append(args)
                raise flow.Error("timeout")
            return transport(*args)
        with patch.object(flow, "rex", side_effect=timeout):
            launch = flow.Project().task("api")["attempts"][0]["launch_id"]
            with self.assertRaisesRegex(flow.Error, "Rex did not confirm the typed line .timeout.*Worker block pane-0. "
                                                    f"Show it with attach {launch}"):
                self.cli("followup", "api")
            with self.assertRaisesRegex(flow.Error, "no confirmed receipt"):
                self.cli("followup", "api")
        self.assertEqual([call[0] for call in self.typed], ["send"])
        self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"][-1]["state"], "ambiguous")

    def test_follow_up_note_stays_in_a_file_and_is_delivered_once(self):
        self.cli("spawn", "api", "claude", "Add endpoint")
        self.settle()
        note = "Also cover empty input.\nrm -rf $(HOME)"
        with patch.object(flow, "FOLLOWUP_WAIT", 5):
            self.assertIn("claude is working", self.cli("followup", "api", "--note", note))
            self.settle()
            self.assertIn("already delivered", self.cli("followup", "api", "--note", note))
        notes = flow.Project().home / "api/notes"
        self.assertEqual((notes / "followup-1.md").read_text(), note + "\n")
        self.assertEqual(len(self.typed), 2)
        message = self.typed[0][3]
        self.assertIn(str(notes / "followup-1.md"), message)
        self.assertNotIn("\n", message)
        self.assertNotIn("empty input", message)
        self.assertEqual(self.typed[1][3], "enter")
        self.assertFalse((notes / "followup-1-review.md").exists())

    def test_follow_up_reads_the_screen_and_needs_one_empty_prompt(self):
        rule = "─" * 40
        cases = {
            "codex": [
                ("holds text", "• Done.\n\n› Fix the other bug too\n\n  71% context left"),
                ("holds text", "• Done.\n\n› Summarize recent commits\n\n  ? for shortcuts"),
                ("holds text", "  Allow command?\n\n› 1. Yes, proceed\n  2. No\n\n  Press enter to confirm"),
                ("no codex input prompt", "user@host project % "),
                ("no codex input prompt", "• Running tests\n  esc to interrupt"),
                ("no codex input prompt", ""),
                ("no codex input prompt", rule + "\n❯\n" + rule),
                ("not an empty composer", "• Done.\n\n›\n  second line of a draft\n\n  71% context left"),
                ("not an empty composer", "  Pick one\n›\n\n  71% context left"),
                ("unrecognized text below", "• Done.\n\n›\n\n  unfinished draft\n\n  71% context left"),
                ("unrecognized text below", "• Done.\n\n›\n\n\n\n  unfinished draft"),
                ("unrecognized text below", "• Done.\n\n›\n\n  Delete the branch? Press y to confirm"),
                ("not an empty composer", "• Done.\n\n›"),
                ("not an empty composer", "›\n\n  71% context left"),
                ("not an empty composer", "›"),
                ("unrecognized text below",
                 "• Done.\n\n›\n\n  Delete files? Press enter to confirm · ? for shortcuts"),
                ("unrecognized text below", "• Done.\n\n›\n\n  71% context left · press y to delete"),
                ("unrecognized text below", "• Done.\n\n›\n\n  overwrite 71% context left"),
                ("unrecognized text below", "\n›\n\n" + "\n".join(f"  option {n}" for n in range(4))),
                ("holds text", "›\n\n• Reply\n\n› again"),
            ],
            "claude": [
                ("holds text", f"{rule}\n❯ draft\n{rule}\n  ? for shortcuts"),
                ("holds text", " Do you want to proceed?\n❯ 1. Yes\n  2. No\n\n Esc to cancel"),
                ("no claude input prompt", "• Done.\n\n›\n\n  71% context left"),
                ("not an empty composer", f"{rule}\n❯\n  continued draft\n{rule}\n  ? for shortcuts"),
                ("not an empty composer", f"{rule}\n❯\n\n  continued draft\n{rule}\n  ? for shortcuts"),
                ("not an empty composer", "⏺ Done.\n\n❯\n\n  ? for shortcuts"),
                ("not an empty composer", f"❯\n{rule}\n  ? for shortcuts"),
                ("unrecognized text below", f"{rule}\n❯\n{rule}\n\n  Delete the branch? Press y to confirm"),
                ("unrecognized text below", f"{rule}\n❯\n{rule}\n  ? for shortcuts\n  1 shell"),
                ("unrecognized text below", f"{rule}\n❯\n{rule}\n  Overwrite the file? · ? for shortcuts"),
                ("unrecognized text below", f"{rule}\n❯\n{rule}\n  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt"),
            ],
        }
        for agent, screens in cases.items():
            self.cli("spawn", agent, agent, "Add endpoint")
            self.settle()
            block = flow.Project().task(agent)["attempts"][0]["block"]
            for reason, screen in screens:
                self.screens[block] = screen
                with self.assertRaisesRegex(flow.Error, "does not show an empty input prompt: .*" + reason
                                            + ".*Nothing was typed"):
                    self.cli("followup", agent, "--note", "Cover empty input.")
            self.assertNotIn("followups", flow.Project().task(agent)["attempts"][0])
        self.assertEqual(self.typed, [])

        def unreadable(*args):
            if args[4:5] == ("format",):
                raise flow.Error("timeout")
            return self.rex(*args)
        with patch.object(flow, "rex", side_effect=unreadable), self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("followup", "claude", "--note", "Cover empty input.")
        self.assertEqual(self.typed, [])
        self.screens["pane-1"] = f"❯ earlier request\n\n⏺ Done.\n\n{rule}\n❯\xa0\n{rule}\n\n  ⏵⏵ accept edits on (shift+tab to cycle) · ? for shortcuts"
        with patch.object(flow, "FOLLOWUP_WAIT", 5):
            self.assertIn("received", self.cli("followup", "claude", "--note", "Cover empty input."))
        self.assertEqual([call[:3] for call in self.typed], [("send", "-b", "pane-1"), ("send-key", "-b", "pane-1")])

    def test_reviewing_task_without_a_review_record_is_neither_merged_nor_reused(self):
        self.reviewed("api", "CHANGES")
        project = flow.Project()
        del project.task("api")["review"]
        project.save()
        target = flow.head(self.repo)
        row = self.agent_row("api")
        self.assertFalse(row["available"])
        self.assertIn("Missing, negative or stale review", row["reason"])
        with self.assertRaisesRegex(flow.Error, "Missing, negative or stale review"):
            self.cli("merge", "api")
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.cli("spawn", "client", "codex", "Follow up", "--reuse-from", "api")
        self.assertEqual(flow.head(self.repo), target)
        self.assertNotIn("client", flow.Project().tasks)

    def test_follow_up_rechecks_status_after_its_slower_checks(self):
        self.reviewed("api", "CHANGES")
        self.receives = False
        for quiet_reads in (1, 2):
            reads = []

            def busy_later(*args):
                if args[3:5] == ("pane-0", "program_status"):
                    reads.append(args)
                    state = "idle" if len(reads) <= quiet_reads else "working"
                    return json.dumps(dict(records=[dict(app="codex", state=state)]))
                return self.rex(*args)
            with patch.object(flow, "rex", side_effect=busy_later), patch.object(flow, "FOLLOWUP_WAIT", 0), \
                    self.assertRaisesRegex(flow.Error, "codex is working. Nothing was typed"):
                self.cli("followup", "api")
            self.assertEqual(len(reads), 3)
        self.assertEqual(self.typed, [])
        self.assertNotIn("followups", flow.Project().task("api")["attempts"][0])

    def test_only_the_worker_root_record_confirms_receipt(self):
        self.reviewed("api", "CHANGES")
        self.receives = False
        transport = self.rex
        for after_enter in ([dict(app="codex", id="child-1", state="working")],
                            [dict(app="claude-code", state="working")],
                            [dict(app="codex", state="idle"), dict(app="codex", id="child-1", state="working")]):
            def answer(*args):
                reply = transport(*args)
                if args[0] == "send-key":
                    self.status["pane-0"] = after_enter
                return reply
            with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), patch.object(flow, "FOLLOWUP_WAIT", 0), \
                    patch.object(flow, "rex", side_effect=answer):
                with self.assertRaisesRegex(flow.Error, "unconfirmed: no status change was confirmed.*codex (idle|without one status record of its own)"):
                    self.cli("followup", "api")
                self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"][-1]["state"], "ambiguous")
                self.status["pane-0"] = [dict(app="codex", state="idle")]
                self.assertEqual(flow.Project().free_slots(), 0)
                self.cli("followup", "api", "--cancel")
        self.assertEqual(len(self.typed), 6)

    def test_merged_handoff_is_checked_byte_for_byte_and_old_records_by_text(self):
        sha, _ = self.reviewed("api", "APPROVED")
        self.cli("merge", "api")
        handoff = flow.Project().home / "api/notes/handoff.md"
        original = handoff.read_bytes()
        self.assertTrue(self.agent_row("api")["available"])
        handoff.write_bytes(original.replace(b"\n", b"\r\n"))
        row = self.agent_row("api")
        self.assertFalse(row["available"])
        self.assertIn("changed after merge", row["reason"])
        with self.assertRaisesRegex(ValueError, "unavailable"):
            self.cli("spawn", "client", "codex", "Follow up", "--reuse-from", "api")
        project = flow.Project()
        del project.task("api")["handoff_sha256"]
        project.save()
        self.assertTrue(self.agent_row("api")["available"])
        handoff.write_bytes(original + b"More.")
        self.assertIn("changed after merge", self.agent_row("api")["reason"])

    def test_worker_feedback_is_the_validated_review_snapshot(self):
        sha, report = self.reviewed("api", "CHANGES")
        validated = report.read_bytes()
        read_bytes = Path.read_bytes

        def replaced_after_read(path):
            data = read_bytes(path)
            if path == report:
                report.write_text("incomplete")
            return data
        with patch.object(Path, "read_bytes", replaced_after_read), patch.object(flow, "FOLLOWUP_WAIT", 5):
            self.assertIn("received", self.cli("followup", "api"))
        self.assertEqual(report.read_text(), "incomplete")
        self.assertEqual((flow.Project().home / "api/notes/followup-1-review.md").read_bytes(), validated)

    def test_follow_up_rechecks_the_process_right_before_typing(self):
        self.reviewed("api", "CHANGES")
        work = str(flow.Project().home / "api/code")
        exit_file = Path(flow.Project().task("api")["attempts"][0]["exit_file"])

        def shell():
            self.processes["pane-0"] = dict(foreground=dict(name="zsh", cwd=work, pid=4006))

        def restarted():
            self.processes["pane-0"] = dict(foreground=dict(name="codex", cwd=work, pid=5150))

        def elsewhere():
            self.processes["pane-0"] = dict(foreground=dict(name="codex", cwd=str(self.repo), pid=4006))
        for change, reason in ((shell, "runs zsh"), (restarted, "no longer the one that was verified"),
                               (elsewhere, "expected an identified codex process"),
                               (lambda: exit_file.write_text("0\n"), "provider process exited"),
                               (lambda: self.tabs.pop("pane-0"), "not in this session")):
            tabs = dict(self.tabs)

            def during_scan(*args):
                if args[:2] == ("block", "ls"):
                    listing = self.rex(*args)
                    change()
                    return listing
                return self.rex(*args)
            with patch.object(flow, "rex", side_effect=during_scan), \
                    self.assertRaisesRegex(flow.Error, reason + ".*Nothing was typed"):
                self.cli("followup", "api")
            self.processes.pop("pane-0", None)
            if exit_file.exists():
                exit_file.unlink()
            self.tabs = tabs
            self.assertNotIn("followups", flow.Project().task("api")["attempts"][0])
            self.assertEqual(flow.Project().free_slots(), 16)
        self.assertEqual(self.typed, [])

    def test_older_reviewer_records_are_checked_against_the_stored_commit(self):
        first, report = self.reviewed("api", "CHANGES")
        project = flow.Project()
        del project.task("api")["review"]["handoff_sha256"]
        for field in ("review_sha", "handoff_sha256"):
            del project.task("api")["attempts"][1][field]
        project.save()
        sha = self.commit(project.home / "api/code", "api.py", "v2")
        (project.home / "api/notes/handoff.md").write_text(f"READY {sha}\nNew successful check.")
        report.write_text("CHANGES " + "a" * 40 + "\nAbout some other commit.")
        with self.assertRaisesRegex(flow.Error, "Review attempt 2 .*verdict is missing or incomplete"):
            self.cli("review", "api")
        report.write_text(f"CHANGES {first}\nRevise.")
        self.cli("review", "api")
        self.assertEqual(len(self.tabs), 3)
        Path(flow.Project().task("api")["review"]["file"]).write_text(f"CHANGES {sha}\nStill wrong.")
        self.settle()
        third = self.commit(project.home / "api/code", "api.py", "v3")
        (project.home / "api/notes/handoff.md").write_text(f"READY {third}\nThird check.")
        with self.assertRaisesRegex(flow.Error, "Review attempt 2 .*does not record which commit it reviewed"):
            self.cli("review", "api")
        self.assertEqual(len(self.tabs), 3)

    def test_review_with_damaged_evidence_is_replaced_not_reported_as_usable(self):
        sha, report = self.reviewed("api", "APPROVED")
        copy = report.parent / "handoff.md"
        original = copy.read_bytes()
        self.assertIn("already covers", self.cli("review", "api"))
        checkout = Path(flow.Project().task("api")["attempts"][-1]["cwd"])
        for number, damage in enumerate((lambda: copy.write_bytes(original + b"Edited."), lambda: copy.unlink(),
                                         lambda: (checkout / "api.py").write_text("edited"),
                                         lambda: flow.git(checkout, "checkout", "--detach", "-f", "HEAD~1")), 3):
            damage()
            row = self.agent_row("api")
            if number < 5:
                self.assertFalse(row["available"])
                self.assertIn("reviewer's copy of the handoff is missing or changed", row["reason"])
            with self.assertRaises(flow.Error):
                self.cli("merge", "api")
            self.assertNotIn("already covers", self.cli("review", "api"))
            self.assertEqual(len(self.tabs), number)
            task = flow.Project().task("api")
            report = Path(task["review"]["file"])
            report.write_text(f"APPROVED {sha}\nVerified again.")
            copy, checkout = report.parent / "handoff.md", Path(task["attempts"][-1]["cwd"])
            self.settle()
            self.assertTrue(self.agent_row("api")["available"])
        self.cli("merge", "api")

    def test_follow_up_never_targets_the_terminal_that_runs_it(self):
        self.reviewed("api", "CHANGES")
        real = "block:01a2c240-ec91-7f13-9eac-6899be62759e"
        own, unknown = "terminal this command runs in", "did not identify the calling terminal"
        cases = [("", dict(block_id="pane-0", session_id="original-pane"), own),
                 ("pane-0", dict(block_id="pane-0"), own),
                 ("", dict(session_id="original-pane"), unknown), ("", {}, unknown),
                 ("", [], unknown), ("", "pane-9", unknown), ("", None, unknown),
                 ("original-pane", dict(block_id="pane-0"), unknown),
                 ("pane-0", dict(block_id="original-pane"), unknown),
                 (" ", dict(block_id="original-pane"), unknown), ("original pane", {}, unknown),
                 ("original-pane\n", dict(block_id="original-pane"), unknown)]
        cases += [("", dict(block_id=value), unknown)
                  for value in (["pane-0"], 7, True, 0.5, " ", "pane 0", "pane-0\t", dict(id="pane-0"))]
        for named, location, reason in cases:
            def located(*args):
                if args[0] == "whoami":
                    return json.dumps(location)
                if args[:2] == ("session", "inspect"):
                    return '{"session_id":"original-pane"}'
                return self.rex(*args)
            with patch.dict(os.environ, {"REX_BLOCK": named, "REX_SESSION": "original-pane"}), \
                    patch.object(flow, "session_id", return_value="original-pane"), \
                    patch.object(flow, "rex", side_effect=located), \
                    self.assertRaisesRegex(flow.Error, reason + ".*Nothing was typed"):
                self.cli("followup", "api")
        self.assertEqual(self.typed, [])
        self.assertNotIn("followups", flow.Project().task("api")["attempts"][0])
        location = dict(session_id="session:01a2b9af-f309-7399-9acf-e56b45b20c85", block_id=real, rex_version="1.0.1")
        with patch.dict(os.environ, {"REX_BLOCK": real}), patch.object(flow, "session_id", return_value="original-pane"), \
                patch.object(flow, "rex", side_effect=located):
            self.assertIn("received", self.cli("followup", "api"))

    def test_follow_up_needs_a_screen_capture_that_reaches_the_end(self):
        self.reviewed("api", "CHANGES")
        notes = flow.Project().home / "api/notes"
        ready = "• Done.\n\n›\n\n  71% context left"

        def tail(size):
            body = "\n" + ready
            return "y" * (size - len(body.encode())) + body
        first = dict(content="older output", id=7, total=40000, eof=False)
        whole = dict(id=7, data=tail(16000), total=40000, eof=True)
        self.assertEqual(len(whole["data"].encode()), 16000)
        small = dict(content="• Done.", id=7, total=len(ready.encode()), eof=False)
        refused = [(dict(content=ready, eof=False), None), (dict(content=ready, id=7), None),
                   (first, dict(whole, eof=False)), (first, dict(whole, id=8)), (first, dict(whole, total=50000)),
                   (first, dict(id=7, total=40000, eof=True)), (first, dict(whole, data=ready)),
                   (first, dict(whole, data=tail(15999))), (first, dict(whole, data=tail(16001))),
                   (first, dict(whole, data=tail(15997))), (first, dict(whole, data=tail(16003))),
                   (first, dict(whole, data=tail(16002))), (first, dict(whole, data=tail(16004))),
                   (first, dict(whole, data="\ufffd" + tail(15998))),
                   (first, dict(whole, data="\ufffd" + tail(16001))), (first, dict(whole, data="\ufffd" * 4 + tail(15996))),
                   (first, dict(whole, data="y\ufffd" + tail(15998))), (first, dict(whole, data="─" + tail(15999))),
                   (small, dict(id=7, data="\ufffd\n\n" + ready[1:], total=small["total"], eof=True)),
                   (first, dict(whole, data=tail(8000))), (first, dict(whole, data="")),
                   (first, dict(whole, id="7")), (first, dict(whole, id=True)), (first, dict(whole, total="40000")),
                   (first, dict(whole, eof=1)), (first, dict(whole, data=[tail(16000)])),
                   (small, dict(id=7, data="›\n\n  71% context left", total=small["total"], eof=True))]
        observed = dict(content="older output", id=7, total=40000)
        refused += [(dict(first, eof=True), whole), (dict(observed, id=0), whole), (dict(observed, id="7"), whole),
                    (dict(observed, total=len("older output")), whole), (dict(observed, eof="false"), whole)]
        accepted = [(first, whole), (observed, whole), (first, dict(whole, data="\ufffd" + tail(15999))),
                    (first, dict(whole, data="\ufffd" * 2 + tail(15998))),
                    (first, dict(whole, data="\ufffd" * 3 + tail(15997))), (first, dict(whole, data="─" + tail(15997))),
                    (first, dict(whole, data="\ufffd" + tail(15997))),
                    (small, dict(id=7, data=ready, total=small["total"], eof=True))]
        for number, (reply, blob) in enumerate(refused + accepted):
            requests = []

            def capture(*args):
                if args[4:5] == ("format",):
                    return json.dumps(reply)
                if args[4:5] == ("blob_read",):
                    requests.append(json.loads(args[5]))
                    return json.dumps(blob)
                return self.rex(*args)
            with patch.object(flow, "rex", side_effect=capture), patch.object(flow, "FOLLOWUP_WAIT", 5):
                if number >= len(refused):
                    self.assertIn("received", self.cli("followup", "api", "--note", f"Case {number}."))
                    self.assertEqual(requests, [dict(id=7, offset=max(0, reply["total"] - 16000), max_bytes=100000)])
                    self.settle()
                    continue
                with self.assertRaisesRegex(flow.Error, "(do not prove|did not confirm the end|expired).*Nothing was typed"):
                    self.cli("followup", "api")
            self.assertEqual(self.typed, [])
            self.assertEqual([p.name for p in notes.glob("followup-*")], [])
            self.assertNotIn("followups", flow.Project().task("api")["attempts"][0])
            self.assertEqual(flow.Project().free_slots(), 16)
        self.assertEqual(len(self.typed), 2 * len(accepted))

    def test_work_by_a_replacement_process_does_not_confirm_receipt(self):
        self.reviewed("api", "CHANGES")
        project = flow.Project()
        work, exit_file = str(project.home / "api/code"), Path(project.task("api")["attempts"][0]["exit_file"])
        transport = self.rex
        for change, reason in (
                (lambda: self.processes.update({"pane-0": dict(foreground=dict(name="codex", cwd=work, pid=9000))}),
                 "no longer the one that was verified"),
                (lambda: self.processes.update({"pane-0": dict(foreground=dict(name="zsh", cwd=work, pid=4006))}),
                 "it runs zsh"),
                (lambda: exit_file.write_text("0\n"), "provider process exited")):
            def on_enter(*args):
                reply = transport(*args)
                if args[0] == "send-key":
                    change()
                return reply
            with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), patch.object(flow, "FOLLOWUP_WAIT", 5), \
                    patch.object(flow, "rex", side_effect=on_enter):
                with self.assertRaisesRegex(flow.Error, "unconfirmed: after the input, .*" + reason + ".*Nothing was resent"):
                    self.cli("followup", "api")
                self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"][-1]["state"], "ambiguous")
                self.assertEqual(flow.Project().free_slots(), 0)
                self.processes.pop("pane-0", None)
                if exit_file.exists():
                    exit_file.unlink()
                self.cli("followup", "api", "--cancel")
                self.settle()
        self.assertEqual(len(self.typed), 6)

    def test_reports_need_visible_decodable_text_below_the_marker(self):
        sha, report = self.reviewed("api", "APPROVED")
        project = flow.Project()
        handoff = project.home / "api/notes/handoff.md"
        original = handoff.read_bytes()
        target = flow.head(self.repo)
        blank = (b"\xc2\xa0\n", "\u200b\u2003\n".encode(), b"\xe3\x80\x80", b" \t\r\n", b"\xff\xfe text\n", b"")
        for body in blank:
            report.write_bytes(f"APPROVED {sha}\n".encode() + body)
            row = self.agent_row("api")
            self.assertFalse(row["available"])
            with self.assertRaisesRegex(flow.Error, "Missing, negative or stale review"):
                self.cli("merge", "api")
            with self.assertRaisesRegex(flow.Error, "nothing to send"):
                self.cli("followup", "api")
            with self.assertRaisesRegex(flow.Error, "Review attempt 2 .*verdict is missing or incomplete"):
                self.cli("review", "api", "--new")
        report.write_bytes(f"APPROVED {sha}\nVerified.".encode())
        for body in blank:
            handoff.write_bytes(f"READY {sha}\n".encode() + body)
            for words in (("merge", "api"), ("review", "api")):
                with self.assertRaisesRegex(flow.Error, "Expected READY"):
                    self.cli(*words)
            self.assertFalse(self.agent_row("api")["available"])
        self.assertEqual(flow.head(self.repo), target)
        self.assertEqual(len(self.tabs), 2)
        handoff.write_bytes(original)
        self.cli("merge", "api")

    def test_reused_handoff_reaches_the_next_worker_byte_for_byte(self):
        self.cli("spawn", "api", "codex", "Add endpoint")
        project = flow.Project()
        sha = self.commit(project.home / "api/code", "api.py", "v1")
        evidence = f"READY {sha}\r\nPassed checks.\r\n\r\nNaïve café \u2713\r\n".encode()
        (project.home / "api/notes/handoff.md").write_bytes(evidence)
        self.settle()
        self.cli("review", "api")
        Path(flow.Project().task("api")["review"]["file"]).write_text(f"APPROVED {sha}\nVerified.")
        self.cli("spawn", "client", "codex", "Follow up", "--reuse-from", "api")
        context = (project.home / "client/notes/continuity.md").read_bytes()
        self.assertTrue(context.endswith(b"## Worker handoff\n" + evidence))
        self.cli("merge", "api")
        self.cli("spawn", "later", "codex", "Another", "--reuse-from", "api")
        self.assertTrue((project.home / "later/notes/continuity.md").read_bytes().endswith(evidence))

    def test_unresolved_follow_up_holds_its_slot_after_the_pane_disappears(self):
        self.cli("spawn", "api", "claude", "Add endpoint")
        self.settle()
        self.receives = False
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "2"}), patch.object(flow, "FOLLOWUP_WAIT", 0):
            with self.assertRaisesRegex(flow.Error, "unconfirmed"):
                self.cli("followup", "api", "--note", "Cover empty input.")
            self.assertEqual(flow.Project().free_slots(), 1)
            self.tabs.pop("pane-0")
            self.assertEqual(flow.Project().free_slots(), 1)
            Path(flow.Project().task("api")["attempts"][0]["exit_file"]).write_text("0\n")
            self.assertEqual(flow.Project().free_slots(), 1)
            self.cli("resume", "api")
            self.assertEqual(len(flow.Project().task("api")["attempts"]), 2)
            self.settle()
            self.assertEqual(flow.Project().free_slots(), 1)
            with self.assertRaisesRegex(flow.Error, "no confirmed receipt. Read worker block pane-0"):
                self.cli("followup", "api", "--note", "Another.")
            self.assertIn("Nothing was typed or closed", self.cli("followup", "api", "--cancel"))
            self.assertEqual(flow.Project().free_slots(), 2)
        self.assertEqual(len(self.typed), 2)
        self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"][-1]["state"], "withdrawn")

    def test_enter_is_withheld_when_the_pane_changes_after_the_text(self):
        self.reviewed("api", "CHANGES")
        project = flow.Project()
        work, exit_file = str(project.home / "api/code"), Path(project.task("api")["attempts"][0]["exit_file"])
        transport = self.rex

        def unreadable():
            self.processes["pane-0"] = "not a process record"
        for change, reason in (
                (lambda: self.processes.update({"pane-0": dict(foreground=dict(name="zsh", cwd=work, pid=123))}),
                 "it runs zsh"),
                (lambda: self.processes.update({"pane-0": dict(foreground=dict(name="codex", cwd=work, pid=123))}),
                 "no longer the one that was verified"),
                (lambda: exit_file.write_text("0\n"), "provider process exited"),
                (lambda: self.status.update({"pane-0": [dict(app="codex", state="blocked")]}), "codex is blocked"),
                (lambda: self.background["pane-0"].update(label="other"), "not the single live codex owner"),
                (unreadable, "Rex returned no foreground process"),
                (lambda: self.processes.update({"pane-0": dict(foreground=dict(name="codex", cwd=7, pid=4006))}),
                 "malformed process record")):
            label = self.background["pane-0"]["label"]
            sent = len(self.typed)

            def after_text(*args):
                reply = transport(*args)
                if args[0] == "send":
                    change()
                return reply
            with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), patch.object(flow, "rex", side_effect=after_text):
                with self.assertRaisesRegex(flow.Error, "typed but Enter was not pressed, because .*" + reason
                                            + ".*Nothing was resent"):
                    self.cli("followup", "api")
                self.assertEqual([call[0] for call in self.typed[sent:]], ["send"])
                self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"][-1]["state"], "ambiguous")
                self.processes.pop("pane-0", None)
                self.background["pane-0"]["label"] = label
                if exit_file.exists():
                    exit_file.unlink()
                self.settle()
                self.assertEqual(flow.Project().free_slots(), 0)
                with self.assertRaisesRegex(flow.Error, "no confirmed receipt"):
                    self.cli("followup", "api")
                self.assertEqual(len(self.typed), sent + 1)
                self.cli("followup", "api", "--cancel")

    def test_status_change_seen_after_the_wait_is_not_receipt(self):
        self.reviewed("api", "CHANGES")
        self.receives = False
        transport = self.rex
        for slow in ("reply", "sleep"):
            clock = [100.0]
            typed = len(self.typed)
            self.status["pane-0"] = [dict(app="codex", state="idle")]

            def delayed(*args):
                if args[3:5] == ("pane-0", "program_status") and len(self.typed) == typed + 2:
                    if slow == "reply":
                        clock[0] += 0.12
                        self.status["pane-0"] = [dict(app="codex", state="working")]
                return transport(*args)

            def sleep(seconds):
                clock[0] += 0.12
                self.status["pane-0"] = [dict(app="codex", state="working")]
            with patch.object(flow, "FOLLOWUP_WAIT", 0.03), patch.object(flow, "rex", side_effect=delayed), \
                    patch.object(flow.time, "monotonic", lambda: clock[0]), \
                    patch.object(flow.time, "sleep", sleep):
                with self.assertRaisesRegex(flow.Error, "unconfirmed: no status change was confirmed within 0.03 seconds "
                                                        ".last reading: codex working."):
                    self.cli("followup", "api")
            self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"][-1]["state"], "ambiguous")
            self.cli("followup", "api", "--cancel")
        self.assertEqual(len(self.typed), 4)

    def test_refused_follow_up_leaves_worker_notes_as_they_were(self):
        self.reviewed("api", "CHANGES")
        notes = flow.Project().home / "api/notes"
        (notes / "feedback.md").write_text("Earlier feedback the worker may still need.")
        before = sorted(path.name for path in notes.iterdir())
        self.screens["pane-0"] = "• Done.\n\n› half typed draft\n\n  71% context left"
        with self.assertRaisesRegex(flow.Error, "does not show an empty input prompt"):
            self.cli("followup", "api", "--note", "new request")

        def unreadable(*args):
            if args[4:5] == ("format",):
                raise flow.Error("timeout")
            return self.rex(*args)
        with patch.object(flow, "rex", side_effect=unreadable), self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("followup", "api", "--note", "new request")
        self.assertEqual((notes / "feedback.md").read_text(), "Earlier feedback the worker may still need.")
        self.assertEqual(sorted(path.name for path in notes.iterdir()), before)
        self.assertEqual(self.typed, [])
        self.assertNotIn("followups", flow.Project().task("api")["attempts"][0])
        self.assertEqual(flow.Project().free_slots(), 16)
        del self.screens["pane-0"]
        self.assertIn("received", self.cli("followup", "api", "--note", "new request"))
        self.assertEqual((notes / "followup-1.md").read_text(), "new request\n")
        self.assertIn("CHANGES", (notes / "followup-1-review.md").read_text())
        self.assertEqual((notes / "feedback.md").read_text(), "Earlier feedback the worker may still need.")
        self.assertEqual(sorted(path.name for path in notes.iterdir()),
                         sorted(before + ["followup-1.md", "followup-1-review.md"]))

    def test_failure_before_any_input_restores_notes_record_and_slot(self):
        _, report = self.reviewed("api", "CHANGES")
        notes = flow.Project().home / "api/notes"
        (notes / "feedback.md").write_text("Earlier feedback.")
        before = {path.name: path.read_bytes() for path in notes.iterdir() if path.is_file()}
        ready = "• Done.\n\n›\n\n  71% context left"
        opened = Path.open

        def no_note(path, *args, **kwargs):
            if path.name == "followup-1.md":
                raise PermissionError("denied")
            return opened(path, *args, **kwargs)

        def capture(reply):
            def answer(*args):
                if args[4:5] == ("format",):
                    return json.dumps(reply)
                if args[4:5] == ("blob_read",):
                    return json.dumps(dict(id=7, data=ready, total=40000, eof=True))
                return self.rex(*args)
            return patch.object(flow, "rex", side_effect=answer)

        def scan_fails(*args):
            if args[:2] == ("block", "call") and args[4] == "process" and scan_fails.calls:
                raise RuntimeError("unexpected")
            scan_fails.calls = scan_fails.calls or args[:2] == ("block", "ls")
            return self.rex(*args)
        scan_fails.calls = False
        partial = dict(content=ready, id=7, eof=False)
        failures = [(patch.object(Path, "open", no_note), "notes could not be prepared .PermissionError: denied"),
                    (patch.object(flow, "rex", side_effect=scan_fails), "could not be inspected .RuntimeError")]
        failures += [(capture(dict(partial, **fields)), "capture fields that do not prove")
                     for fields in (dict(total="40000"), dict(total=0), dict(total=-5), dict(total=True),
                                    dict(total=40000, id="7"), dict(total=40000, id=0), dict(total=40000, id=-7),
                                    dict(total=None), dict(total=40000.0))]
        failures += [(capture(dict(content=None)), "could not be inspected"), (capture([]), "could not be inspected")]
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}):
            for failing, reason in failures:
                with failing, self.assertRaisesRegex(flow.Error, reason + ".*Nothing was typed"):
                    self.cli("followup", "api", "--note", "new request")
                self.assertEqual({p.name: p.read_bytes() for p in notes.iterdir() if p.is_file()}, before)
                self.assertNotIn("followups", flow.Project().task("api")["attempts"][0])
                self.assertEqual(flow.Project().free_slots(), 1)
            self.assertEqual(self.typed, [])
            self.assertIn("follow-up 1 received", self.cli("followup", "api", "--note", "new request"))
        self.assertEqual((notes / "feedback.md").read_text(), "Earlier feedback.")
        self.assertEqual((notes / "followup-1-review.md").read_bytes(), report.read_bytes())

    def test_each_follow_up_keeps_its_own_exact_message_across_attempts(self):
        self.cli("spawn", "api", "claude", "Add endpoint")
        self.settle()
        notes = flow.Project().home / "api/notes"
        self.assertIn("follow-up 1 received", self.cli("followup", "api", "--note", "First instruction."))
        self.settle()
        self.assertIn("Follow-up 1 already delivered", self.cli("followup", "api", "--note", "First instruction."))
        self.tabs["unrelated"] = self.tabs.pop("pane-0")
        self.cli("resume", "api")
        self.assertEqual(flow.Project().task("api")["attempts"][1]["block"], "pane-1")
        self.settle()
        (notes / "followup-2-review.md").write_text("A file someone else left here.")
        self.assertIn("follow-up 3 received", self.cli("followup", "api", "--note", "Second instruction."))
        self.settle()
        self.receives = False
        with patch.object(flow, "FOLLOWUP_WAIT", 0), self.assertRaisesRegex(flow.Error, "unconfirmed"):
            self.cli("followup", "api", "--note", "Third instruction.")
        self.cli("followup", "api", "--cancel")
        self.receives = True
        self.settle()
        self.assertIn("follow-up 5 received", self.cli("followup", "api", "--note", "Fifth file."))
        saved = {path.name: path.read_text() for path in notes.glob("followup-*")}
        self.assertEqual(saved, {"followup-1.md": "First instruction.\n",
                                 "followup-2-review.md": "A file someone else left here.",
                                 "followup-3.md": "Second instruction.\n", "followup-4.md": "Third instruction.\n",
                                 "followup-5.md": "Fifth file.\n"})
        records = [f for run in flow.Project().task("api")["attempts"] for f in run.get("followups", [])]
        self.assertEqual([(f["number"], f["state"]) for f in records],
                         [(1, "delivered"), (3, "delivered"), (4, "withdrawn"), (5, "delivered")])
        for record in records:
            for name, digest in record["files"].items():
                self.assertEqual(flow.hashlib.sha256((notes / name).read_bytes()).hexdigest(), digest)
                self.assertIn(str(notes / name), record["message"])
        self.assertEqual([call[3] for call in self.typed if call[0] == "send"], [f["message"] for f in records])

    def test_review_record_must_describe_the_latest_reviewer_attempt(self):
        sha, first = self.reviewed("api", "APPROVED")
        self.cli("review", "api", "--new")
        second = Path(flow.Project().task("api")["review"]["file"])
        second.write_text(f"CHANGES {sha}\nFound a defect.")
        self.settle()
        target = flow.head(self.repo)
        self.assertFalse(self.agent_row("api")["available"])
        good = flow.Project().task("api")
        review, attempt = dict(good["review"]), dict(good["attempts"][-1])
        second.write_text(f"APPROVED {sha}\nFixed on reflection.")
        self.assertTrue(self.agent_row("api")["available"])
        other = "0" * 64
        records = [dict(review, file=str(first)), dict(review, file=""), dict(review, file=None),
                   dict(review, agent=""), dict(review, agent=" claude"), dict(review, agent="codex"),
                   dict(review, agent="gemini"), dict(review, agent=None), dict(review, agent=["claude"]),
                   dict(review, sha=sha[:12]), dict(review, sha=sha.upper()), dict(review, sha=None),
                   dict(review, sha=[sha]), dict(review, handoff_sha256="abc"), dict(review, handoff_sha256=None),
                   dict(review, handoff_sha256=other), {}, [], "approved", 7]
        attempts = [dict(attempt, role="worker"), dict(attempt, agent="codex"), dict(attempt, output=str(first)),
                    dict(attempt, review_sha="f" * 40), dict(attempt, handoff_sha256=other),
                    {k: v for k, v in attempt.items() if k != "review_sha"}]

        def refused():
            row = self.agent_row("api")
            self.assertFalse(row["available"], row)
            self.assertIn("Missing, negative or stale review", row["reason"])
            with self.assertRaisesRegex(flow.Error, "Missing, negative or stale review"):
                self.cli("merge", "api")
            with self.assertRaisesRegex(flow.Error, "Missing, negative or stale review"):
                self.cli("followup", "api")
            with self.assertRaisesRegex(ValueError, "unavailable"):
                self.cli("spawn", "next", "codex", "Follow up", "--reuse-from", "api")
        for record in records:
            project = flow.Project()
            project.task("api")["review"] = record
            project.save()
            refused()
        for run in attempts:
            project = flow.Project()
            project.task("api")["review"] = review
            project.task("api")["attempts"][-1] = run
            project.save()
            refused()
        self.assertEqual(flow.head(self.repo), target)
        self.assertEqual(self.typed, [])
        self.assertNotIn("next", flow.Project().tasks)

        project = flow.Project()
        project.task("api").update(review=dict(review, file=str(first)))
        project.task("api")["attempts"][-1] = attempt
        project.save()
        self.assertNotIn("already covers", self.cli("review", "api"))
        self.assertEqual(len(self.tabs), 4)
        task = flow.Project().task("api")
        self.assertEqual(task["review"]["file"], task["attempts"][-1]["output"])
        Path(task["review"]["file"]).write_text(f"APPROVED {sha}\nVerified.")
        self.cli("merge", "api")
        project = flow.Project()
        project.task("api")["review"] = dict(review, file=str(first), agent="")
        project.save()
        self.assertTrue(self.agent_row("api")["available"])

    def test_screen_capture_fields_must_agree_before_input(self):
        self.reviewed("api", "CHANGES")
        ready = "• Done.\n\n›\n\n  71% context left"
        size = len(ready.encode())
        replies = [dict(content=ready, total=40000), dict(content=ready, total=size - 1),
                   dict(content=ready, total=size + 1, eof=True), dict(content=ready, total=size, eof=False),
                   dict(content=ready, total=size, eof="true"), dict(content=ready, total=size, eof=1),
                   dict(content=ready, total=size, eof=True, id=7), dict(content=ready, total=size, id=7),
                   dict(content=ready, total=str(size), eof=True), dict(content=ready, total=float(size), eof=True),
                   dict(content=ready, total=-1), dict(content=ready.encode().hex(), total=size, eof=True),
                   dict(content=[ready], total=size, eof=True), dict(total=size, eof=True), None, [], "screen",
                   dict(content=ready), dict(content=ready, eof=True), dict(content=ready, total=size),
                   dict(content=ready, id=None, total=None, eof=None), dict(content=ready, total=size, eof=None),
                   dict(content=ready, total=None, eof=True), dict(content=ready, id=0, total=size, eof=True),
                   dict(content=ready, id="", total=size, eof=True), dict(content=ready, total=True, eof=True)]
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}):
            for reply in replies:
                def capture(*args):
                    if args[4:5] == ("format",):
                        return json.dumps(reply)
                    return self.rex(*args)
                with patch.object(flow, "rex", side_effect=capture), \
                        self.assertRaisesRegex(flow.Error, "(do not prove|output unavailable).*Nothing was typed"):
                    self.cli("followup", "api")
                self.assertNotIn("followups", flow.Project().task("api")["attempts"][0])
                self.assertEqual(flow.Project().free_slots(), 1)
            self.assertEqual(self.typed, [])
            for reply in (dict(content=ready, total=size, eof=True), dict(content=ready, total=size, eof=True, id=None)):
                def capture(*args):
                    if args[4:5] == ("format",):
                        return json.dumps(reply)
                    return self.rex(*args)
                with patch.object(flow, "rex", side_effect=capture):
                    self.assertIn("received", self.cli("followup", "api", "--note", str(sorted(reply))))
                self.settle()
        self.assertEqual(len(self.typed), 4)

    def test_malformed_status_never_counts_as_idle_or_as_receipt(self):
        self.reviewed("api", "CHANGES")
        self.anchor_visible = True
        self.receives = False
        root = dict(state="idle", app="codex", effective_app="codex", msg="", owner=dict(pid=4006, name="codex"),
                    updated_at="2026-12-29T11:47:49.888576-03:00")
        malformed = [[dict(root, state="working", effective_app=["codex"])], [dict(root, state=7)],
                     [dict(root, app=None, effective_app=dict(name="codex"))], [dict(root, id=dict(n=1))],
                     [dict(root, id=True)], [["codex", "working"]], "working", dict(state="working"), 7]
        transport = self.rex
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), patch.object(flow, "FOLLOWUP_WAIT", 0):
            for records in malformed:
                self.status["pane-0"] = records
                self.assertEqual(flow.Project().free_slots(), 0)
                with self.assertRaisesRegex(flow.Error, "(Invalid|Missing) Rex program status.*Nothing was typed"):
                    self.cli("followup", "api")
            self.assertEqual(self.typed, [])
            for count, records in enumerate(malformed, 1):
                self.status["pane-0"] = [dict(root)]

                def after_enter(*args):
                    reply = transport(*args)
                    if args[0] == "send-key":
                        self.status["pane-0"] = records
                    return reply
                with patch.object(flow, "rex", side_effect=after_enter):
                    with self.assertRaisesRegex(flow.Error, "unconfirmed: no status change was confirmed.*codex "
                                                            "unreadable.*Shown below.*Nothing was resent"):
                        self.cli("followup", "api")
                self.assertEqual(self.shown, ["pane-0"] * count)
                self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"][-1]["state"], "ambiguous")
                self.status["pane-0"] = [dict(root)]
                self.assertEqual(flow.Project().free_slots(), 0)
                with self.assertRaisesRegex(flow.Error, "no confirmed receipt"):
                    self.cli("followup", "api")
                self.assertEqual(len(self.typed), 2 * count)
                self.cli("followup", "api", "--cancel")
        self.receives = True
        self.processes["pane-0"] = dict(
            last_exit=None, child=dict(pid=79093, user="root", name="login", path="/usr/bin/login"),
            foreground=dict(pid=4006, user_id=501, user="jp", name="codex", path="/opt/codex/bin/codex",
                            argv0="codex", cwd=str(flow.Project().home / "api/code")),
            ancestors=[dict(pid=79096, name="zsh", path="/bin/zsh")], home="/Users/jp")
        self.status["pane-0"] = [dict(root), dict(root, id="task-1", state="done", msg="Finished")]
        self.assertIn("received", self.cli("followup", "api"))

    def test_malformed_follow_up_record_holds_its_slot_and_blocks_input(self):
        self.reviewed("api", "CHANGES")
        for saved in ("reserved", [7], [dict(state="reserved")], [dict(id="a", state="sent")],
                      [dict(id="", state="delivered")], [dict(id=7, state="delivered")], dict(id="a", state="reserved"),
                      [dict(id="a", state="delivered"), None]):
            project = flow.Project()
            project.task("api")["attempts"][0]["followups"] = saved
            project.save()
            with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}):
                self.assertEqual(flow.Project().free_slots(), 0)
            for words in (("followup", "api"), ("followup", "api", "--cancel")):
                with self.assertRaisesRegex(ValueError, "saved follow-up record is malformed"):
                    self.cli(*words)
            self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"], saved)
        self.assertEqual(self.typed, [])

    def test_receipt_needs_one_status_root_owned_by_the_verified_process(self):
        self.reviewed("api", "CHANGES")
        self.anchor_visible = True
        self.receives = False
        root = dict(state="idle", app="codex", effective_app="codex", owner=dict(pid=4006, name="codex"),
                    updated_at="2026-12-29T11:47:49.888576-03:00")
        working = dict(root, state="working")
        conflicting = [[working, root], [root, working], [working, dict(working)],
                       [working, dict(root, app="other", effective_app="codex")],
                       [dict(working, owner=dict(pid=9999, name="codex"))],
                       [dict(working, owner=dict(pid=4007))]]
        malformed = [[dict(working, owner="codex")], [dict(working, owner=dict(pid="4006"))],
                     [dict(working, owner=dict(pid=0))], [dict(working, owner=dict(pid=True))],
                     [dict(working, owner=dict(pid=4006, name=["codex"]))], [dict(working, owner=[4006])],
                     [dict(working, updated_at=7)]]
        transport = self.rex
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), patch.object(flow, "FOLLOWUP_WAIT", 0):
            for records in ([root, dict(root)], [dict(root, owner=dict(pid=9999, name="codex"))],
                            *([dict(row, state="idle") for row in rows] for rows in malformed)):
                self.status["pane-0"] = records
                self.assertEqual(flow.Project().free_slots(), 0 if len(records) > 1 or records in malformed
                                 or type(records[0].get("owner")) is not dict or records[0]["owner"].get("pid") != 9999
                                 else 1)
                with self.assertRaisesRegex(flow.Error, "(conflicting codex status records|belongs to another process"
                                                        "|Invalid Rex program status).*Nothing was typed"):
                    self.cli("followup", "api")
            self.assertEqual(self.typed, [])
            for count, records in enumerate(conflicting + malformed, 1):
                self.status["pane-0"] = [dict(root)]

                def after_enter(*args):
                    reply = transport(*args)
                    if args[0] == "send-key":
                        self.status["pane-0"] = records
                    return reply
                with patch.object(flow, "rex", side_effect=after_enter):
                    with self.assertRaisesRegex(flow.Error, "unconfirmed: no status change was confirmed.*codex "
                                                            "(without one status record of its own|unreadable)"
                                                            ".*Shown below.*Nothing was resent"):
                        self.cli("followup", "api")
                self.assertEqual(self.shown, ["pane-0"] * count)
                self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"][-1]["state"], "ambiguous")
                self.status["pane-0"] = [dict(root)]
                self.assertEqual(flow.Project().free_slots(), 0)
                with self.assertRaisesRegex(flow.Error, "no confirmed receipt"):
                    self.cli("followup", "api")
                self.assertEqual(len(self.typed), 2 * count)
                self.cli("followup", "api", "--cancel")
        self.receives = True
        shapes = ([dict(root)], [dict(root, owner=None)], [{k: v for k, v in root.items() if k != "owner"}],
                  [dict(root, owner=dict(name="codex"))])
        for number, accepted in enumerate(shapes):
            self.status["pane-0"] = accepted
            self.assertIn("received", self.cli("followup", "api", "--note", f"Accepted shape {number}."))

    def test_malformed_process_reply_after_enter_leaves_receipt_unconfirmed(self):
        self.reviewed("api", "CHANGES")
        self.anchor_visible = True
        work = str(flow.Project().home / "api/code")
        good = dict(name="codex", pid=4006, cwd=work, path="/opt/codex/bin/codex")
        replies = [dict(foreground=dict(path="/usr/bin/login", pid=4006), child="login"),
                   dict(foreground=dict(path="/usr/bin/login", pid=4006), child=["login"]),
                   dict(foreground=good, child=7), dict(foreground=good, child=dict(pid="79093")),
                   dict(foreground=dict(good, path=["/opt"])), dict(foreground=dict(good, pid=4006.0)),
                   dict(foreground=dict(good, name=None)), dict(foreground="codex"), [], None]
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}):
            for reply in replies:
                self.processes["pane-0"] = reply
                if reply:
                    with self.assertRaisesRegex(flow.Error, "(malformed process record|no foreground process"
                                                            "|incomplete foreground process).*Nothing was typed"):
                        self.cli("followup", "api")
            self.assertEqual(self.typed, [])
            self.assertNotIn("followups", flow.Project().task("api")["attempts"][0])
            for count, reply in enumerate(replies, 1):
                self.processes.pop("pane-0", None)
                transport = self.rex

                def answer(*args):
                    if args[3:5] == ("pane-0", "process") and self.status["pane-0"][0]["state"] == "working":
                        return json.dumps(reply)
                    return transport(*args)
                with patch.object(flow, "rex", side_effect=answer):
                    with self.assertRaisesRegex(flow.Error, "unconfirmed: after the input, .*(malformed process record"
                                                            "|no foreground process|incomplete foreground process|could"
                                                            " not be read).*Shown below.*Nothing was resent"):
                        self.cli("followup", "api")
                self.assertEqual(self.shown, ["pane-0"] * count)
                self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"][-1]["state"], "ambiguous")
                self.settle()
                self.assertEqual(flow.Project().free_slots(), 0)
                with self.assertRaisesRegex(flow.Error, "no confirmed receipt"):
                    self.cli("followup", "api")
                self.assertEqual(len(self.typed), 2 * count)
                self.cli("followup", "api", "--cancel")

    def test_a_terminal_listed_twice_has_no_single_owner(self):
        self.reviewed("api", "CHANGES")
        transport = self.rex
        state = dict(conflict=None)

        def listing(*args):
            reply = transport(*args)
            if args[:2] == ("api", "call") and args[-2] == "session.list_blocks" and state["conflict"]:
                rows = json.loads(reply)["blocks"]
                extra = dict(block_id="pane-0", label="another agent", placement="placed")
                reply = json.dumps(dict(blocks=[extra] + rows if state["conflict"] == "first" else rows + [extra]))
            if args[0] == "send" and state.get("after"):
                state["conflict"] = state["after"]
            return reply
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), patch.object(flow, "rex", side_effect=listing):
            for order in ("first", "last"):
                state.update(conflict=order, after=None)
                with self.assertRaisesRegex(flow.Error, "same terminal more than once.*Nothing was typed"):
                    self.cli("followup", "api")
            self.assertEqual(self.typed, [])
            self.assertNotIn("followups", flow.Project().task("api")["attempts"][0])
            self.assertEqual([p.name for p in (flow.Project().home / "api/notes").glob("followup-*")], [])
            for count, order in enumerate(("first", "last"), 1):
                state.update(conflict=None, after=order)
                with self.assertRaisesRegex(flow.Error, "typed but Enter was not pressed, because .*same terminal "
                                                        "more than once.*Nothing was resent"):
                    self.cli("followup", "api")
                self.assertEqual([call[0] for call in self.typed], ["send"] * count)
                state.update(conflict=None, after=None)
                self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"][-1]["state"], "ambiguous")
                self.assertEqual(flow.Project().free_slots(), 0)
                with self.assertRaisesRegex(flow.Error, "no confirmed receipt"):
                    self.cli("followup", "api")
                self.cli("followup", "api", "--cancel")
        for rows in ([dict(block_id=["pane-0"], placement="placed")], [dict(block_id=" ", placement="placed")],
                     [dict(block_id="pane-0", placement=None)], [dict(block_id="pane-0", placement="placed", label=7)],
                     [dict(block_id="pane-0", placement=["placed"])], ["pane-0"], "pane-0"):
            with self.assertRaisesRegex(ValueError, "Incomplete Rex block inventory"):
                flow.checks.block_rows(dict(blocks=rows))

    def test_only_a_row_without_id_is_the_agent_root(self):
        sha, _ = self.reviewed("api", "CHANGES")
        self.anchor_visible = True
        self.receives = False
        reviewer = flow.Project().task("api")["attempts"][-1]["block"]
        root = dict(state="idle", app="codex", effective_app="codex", owner=dict(pid=4006, name="codex"))
        ambiguous = [0, "", " ", False, -1, 0.0]
        transport = self.rex
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), patch.object(flow, "FOLLOWUP_WAIT", 0):
            for ident in ambiguous:
                self.status["pane-0"] = [dict(root, id=ident)]
                self.assertEqual(flow.Project().free_slots(), 0)
                with self.assertRaisesRegex(flow.Error, "Invalid Rex program status.*Nothing was typed"):
                    self.cli("followup", "api")
            for ident in (1, "task-1"):
                self.status["pane-0"] = [dict(root, id=ident)]
                with self.assertRaisesRegex(flow.Error, "no codex status record.*Nothing was typed"):
                    self.cli("followup", "api")
            self.assertEqual(self.typed, [])
            self.status["pane-0"] = [dict(root)]
            saved = self.status[reviewer]
            for ident in ambiguous + [1, "task-1"]:
                self.status[reviewer] = [dict(app="claude", id=ident, state="idle")]
                with self.assertRaisesRegex(flow.Error, "No new agent started"):
                    self.cli("review", "api", "--new")
            self.status[reviewer] = saved
            self.assertEqual(len(self.tabs), 2)
            for count, ident in enumerate(ambiguous + [1, "task-1"], 1):
                self.status["pane-0"] = [dict(root)]

                def after_enter(*args):
                    reply = transport(*args)
                    if args[0] == "send-key":
                        self.status["pane-0"] = [dict(app="codex", id=ident, state="working")]
                    return reply
                with patch.object(flow, "rex", side_effect=after_enter):
                    with self.assertRaisesRegex(flow.Error, "unconfirmed: no status change was confirmed.*Shown below"
                                                            ".*Nothing was resent"):
                        self.cli("followup", "api")
                self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"][-1]["state"], "ambiguous")
                self.status["pane-0"] = [dict(root)]
                self.assertEqual(flow.Project().free_slots(), 0)
                with self.assertRaisesRegex(flow.Error, "no confirmed receipt"):
                    self.cli("followup", "api")
                self.assertEqual(len(self.typed), 2 * count)
                self.cli("followup", "api", "--cancel")
        self.receives = True
        for number, row in enumerate((dict(root), dict(root, id=None))):
            self.status["pane-0"] = [row]
            self.assertIn("received", self.cli("followup", "api", "--note", f"Root shape {number}."))

    def test_unconfirmed_follow_up_shows_the_worker_beside_the_caller_rex_named(self):
        self.reviewed("api", "CHANGES")
        self.receives = False
        transport = self.rex
        state = dict(fail=None)

        def located(*args):
            if args[0] == "whoami":
                return json.dumps(dict(session_id="original-pane", block_id="original-pane"))
            if args[0] == state["fail"]:
                self.typed.append(args)
                raise flow.Error("timeout")
            reply = transport(*args)
            if args[0] == "send" and state["fail"] == "label":
                self.background["pane-0"]["label"] = "other"
            return reply
        label = self.background["pane-0"]["label"]
        launch = flow.Project().task("api")["attempts"][0]["launch_id"]
        cases = [(None, "no status change was confirmed", 2), ("send", "did not confirm the typed line", 1),
                 ("send-key", "did not confirm Enter", 2), ("label", "Enter was not pressed", 1)]
        with patch.dict(os.environ, {"REX_BLOCK": "", "REX_SESSION": "original-pane", "REX_FLOW_MAX_ACTIVE": "1"}), \
                patch.object(flow, "session_id", return_value="original-pane"), \
                patch.object(flow, "FOLLOWUP_WAIT", 0), patch.object(flow, "rex", side_effect=located):
            for fail, reason, inputs in cases:
                for visible in (True, False):
                    self.anchor_visible, state["fail"] = visible, fail
                    self.shown.clear()
                    sent = len(self.typed)
                    shown = "Shown below" if visible and fail != "label" else f"attach {launch} --anchor original-pane"
                    with self.assertRaisesRegex(flow.Error, f"unconfirmed: .*{reason}.*{shown}.*Nothing was resent"):
                        self.cli("followup", "api")
                    self.assertEqual(self.shown, ["pane-0"] if visible and fail != "label" else [])
                    self.assertEqual(len(self.typed) - sent, inputs)
                    state["fail"] = None
                    self.background["pane-0"]["label"] = label
                    self.assertEqual(flow.Project().task("api")["attempts"][0]["followups"][-1]["state"], "ambiguous")
                    self.assertEqual(flow.Project().free_slots(), 0)
                    with self.assertRaisesRegex(flow.Error, "no confirmed receipt"):
                        self.cli("followup", "api")
                    self.assertEqual(len(self.typed) - sent, inputs)
                    self.assertEqual(self.shown, ["pane-0"] if visible and fail != "label" else [])
                    self.cli("followup", "api", "--cancel")

    def test_dispatch_rechecks_an_unmerged_source_when_it_takes_the_handoff(self):
        first, _ = self.reviewed("api", "APPROVED")
        project = flow.Project()
        work, notes = project.home / "api/code", project.home / "api/notes"
        transport = self.rex
        moves = dict(
            dirty=lambda: (work / "draft.txt").write_text("unsaved"),
            detached=lambda: flow.git(work, "checkout", "-q", "--detach"),
            handoff=lambda: (notes / "handoff.md").write_text(f"READY {first}\nPassed other checks."),
            commit=lambda: self.commit(work, "api.py", "v2"))
        undo = dict(dirty=lambda: (work / "draft.txt").unlink(),
                    detached=lambda: flow.git(work, "checkout", "-q", "rex/api"),
                    handoff=lambda: (notes / "handoff.md").write_text(f"READY {first}\nPassed checks."))
        for name, move in moves.items():
            state = dict(done=False)

            def racing(*args):
                if args[:2] == ("block", "ls") and not state["done"]:
                    state["done"] = True
                    move()
                return transport(*args)
            panes = len(self.tabs)
            with patch.object(flow, "rex", side_effect=racing), \
                    self.assertRaisesRegex(flow.Error, "Some tasks are still queued"):
                self.cli("spawn", name, "codex", "Client", "--reuse-from", "api")
            self.assertTrue(state["done"])
            self.assertEqual(flow.Project().task(name)["state"], "queued")
            self.assertEqual(len(self.tabs), panes)
            self.assertFalse((project.home / name).exists())
            if name in undo:
                undo[name]()
                self.assertTrue(self.agent_row("api")["available"])
        second = flow.head(work)
        self.assertNotEqual(second, first)
        self.assertFalse(self.agent_row("api")["available"])
        with self.assertRaisesRegex(flow.Error, "Expected READY"):
            self.cli("merge", "api")
        (notes / "handoff.md").write_text(f"READY {second}\nPassed checks again.")
        self.cli("review", "api")
        Path(flow.Project().task("api")["review"]["file"]).write_text(f"APPROVED {second}\nVerified.")
        self.settle()
        self.cli("run")
        for name in moves:
            task = flow.Project().task(name)
            self.assertEqual(task["state"], "dispatched")
            prompt = "".join(p.read_text() for p in (project.home / name / "notes").iterdir() if p.is_file())
            self.assertIn(second, prompt)
            self.assertNotIn(first, prompt)
        self.settle()
        self.cli("merge", "api")
        self.commit(work, "api.py", "v3")
        self.cli("spawn", "later", "codex", "Later", "--reuse-from", "api")
        self.assertEqual(flow.Project().task("later")["state"], "dispatched")

    def test_approval_needs_the_review_checkout_at_the_reviewed_commit(self):
        sha, _ = self.reviewed("api", "APPROVED")
        project = flow.Project()
        base = project.task("api")["base"]
        for number, damage in enumerate(("moved", "dirty", "missing")):
            snapshot = Path(flow.Project().task("api")["attempts"][-1]["cwd"])
            self.assertTrue(self.agent_row("api")["available"])
            if damage == "moved":
                flow.git(snapshot, "checkout", "-q", "--detach", base)
            elif damage == "dirty":
                (snapshot / "extra.txt").write_text("edited after review")
            else:
                flow.git(self.repo, "worktree", "remove", "--force", str(snapshot))
            row = self.agent_row("api")
            self.assertFalse(row["available"], row)
            self.assertRegex(row["reason"], "review checkout moved|Commit or set aside changes")
            with self.assertRaisesRegex(ValueError, "unavailable"):
                self.cli("spawn", f"client{number}", "codex", "Client", "--reuse-from", "api")
            self.assertNotIn(f"client{number}", flow.Project().tasks)
            target = flow.head(self.repo)
            with self.assertRaisesRegex(flow.Error, "review checkout moved|Commit or set aside changes"):
                self.cli("merge", "api")
            self.assertEqual(flow.head(self.repo), target)
            panes = len(self.tabs)
            self.assertNotIn("already covers", self.cli("review", "api"))
            self.assertEqual(len(self.tabs), panes + 1)
            Path(flow.Project().task("api")["review"]["file"]).write_text(f"APPROVED {sha}\nVerified again.")
            self.settle()
        self.assertTrue(self.agent_row("api")["available"])
        self.cli("merge", "api")
        self.assertEqual(flow.Project().task("api")["state"], "merged")

    def test_re_review_admission_rests_on_one_status_reading_per_terminal(self):
        self.reviewed("api", "CHANGES")
        project = flow.Project()
        work, notes = project.home / "api/code", project.home / "api/notes"
        second = self.commit(work, "api.py", "v2")
        (notes / "handoff.md").write_text(f"READY {second}\nPassed checks again.")
        self.settle()
        idle = dict(app="claude", state="idle")
        child = dict(app="claude", id="child", state="working")
        transport = self.rex
        reads = []

        def answering(replies):
            def answer(*args):
                if args[:4] == ("block", "call", "-b", "pane-1") and args[4] == "program_status":
                    reads.append(args)
                    reply = replies[min(len(reads), len(replies)) - 1]
                    if isinstance(reply, Exception):
                        raise reply
                    return json.dumps(reply)
                return transport(*args)
            return answer
        busy = [(1, dict(records=[idle, child]), "child child is working"),
                (2, dict(records=[dict(idle, state="working")]), "claude is working"),
                (2, dict(records=[]), "no claude status record"),
                (2, dict(records=[idle, dict(idle)]), "conflicting claude status records"),
                (2, dict(records=[dict(idle, id=0)]), "status is unavailable"),
                (2, dict(records=[dict(idle, state=["idle"])]), "status is unavailable"),
                (2, flow.Error("timeout"), "status is unavailable"),
                (16, dict(records=[idle, dict(app="npm", id=7, state="blocked")]), "child 7 is blocked")]
        for limit, reply, reason in busy:
            for new in ((), ("--new",)):
                reads.clear()
                with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": str(limit)}), \
                        patch.object(flow, "rex", side_effect=answering([reply])), \
                        self.assertRaisesRegex(flow.Error, r"Review attempt 2 \(claude, launch \w+, block pane-1, "
                                               r"session [\w:-]+\) blocks a new review: .*" + reason
                                               + ".*No new agent started"):
                    self.cli("review", "api", *new)
                self.assertEqual(len(reads), 1)
                self.assertEqual(len(flow.Project().task("api")["attempts"]), 2)
                self.assertEqual(len(self.tabs), 2)
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}):
            self.status["pane-0"] = [dict(app="codex", state="idle"), dict(app="codex", id="build", state="working")]
            self.assertEqual(flow.Project().free_slots(), 0)
            with self.assertRaisesRegex(flow.Error, "Concurrency limit reached"):
                self.cli("review", "api")
            self.assertEqual(len(self.tabs), 2)
            self.settle()
            self.assertEqual(flow.Project().free_slots(), 1)
        reads.clear()
        later = [dict(records=[idle]), dict(records=[idle, child])]
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), patch.object(flow, "rex", side_effect=answering(later)):
            self.cli("review", "api")
        self.assertEqual(len(reads), 1)
        self.assertEqual(len(flow.Project().task("api")["attempts"]), 3)
        self.assertEqual(len(self.tabs), 3)
        self.assertIn("already covers", self.cli("review", "api"))
        self.assertEqual(len(flow.Project().task("api")["attempts"]), 3)
        self.assertEqual(len(self.tabs), 3)

    def test_exited_agent_with_a_busy_child_keeps_its_slot(self):
        self.reviewed("api", "CHANGES")
        reviewer = flow.Project().task("api")["attempts"][-1]
        block, exit_file = reviewer["block"], Path(reviewer["exit_file"])
        root = dict(app="claude", state="idle")
        notes = flow.Project().home / "api/notes"
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), patch.object(flow, "FOLLOWUP_WAIT", 5):
            for state in ("working", "blocked", "error", "unknown", None):
                child = dict(app="claude", id="child-1", state=state)
                self.status[block] = [root, child]
                self.assertEqual(flow.Project().free_slots(), 0)
                exit_file.write_text("0\n")
                for rows in ([root, child], [dict(root, state="working"), child], [child]):
                    self.status[block] = rows
                    self.assertEqual(flow.Project().free_slots(), 0, rows)
                    with self.assertRaisesRegex(flow.Error, "Concurrency limit reached.*Nothing was typed"):
                        self.cli("followup", "api")
                    with self.assertRaisesRegex(flow.Error, "blocks a new review: child child-1 is"):
                        self.cli("review", "api", "--new")
                exit_file.unlink()
            exit_file.write_text("0\n")
            for rows in ([root, dict(root)], [dict(root, id=0)], "unreadable"):
                self.status[block] = rows
                self.assertEqual(flow.Project().free_slots(), 0, rows)
                with self.assertRaisesRegex(flow.Error, "Concurrency limit reached.*Nothing was typed"):
                    self.cli("followup", "api")
            self.assertEqual(self.typed, [])
            self.assertNotIn("followups", flow.Project().task("api")["attempts"][0])
            self.assertEqual([p.name for p in notes.glob("followup-*")], [])
            self.assertEqual(len(self.tabs), 2)
            for rows in ([dict(root, state="working")], [], [root, dict(app="claude", id="child-1", state="done")]):
                self.status[block] = rows
                self.assertEqual(flow.Project().free_slots(), 1, rows)
            self.assertIn("received", self.cli("followup", "api"))
            self.assertEqual([call[0] for call in self.typed], ["send", "send-key"])
            self.assertIn("already delivered", self.cli("followup", "api"))
            self.assertEqual(len(self.typed), 2)

    def test_live_agent_without_its_own_status_row_keeps_its_slot(self):
        self.reviewed("api", "CHANGES")
        reviewer = flow.Project().task("api")["attempts"][-1]
        block, exit_file = reviewer["block"], Path(reviewer["exit_file"])
        notes = flow.Project().home / "api/notes"
        root = dict(app="claude", state="idle")
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}), patch.object(flow, "FOLLOWUP_WAIT", 5):
            for rows in ([], [dict(app="claude", id="child-1", state="idle")],
                         [dict(app="claude", id="child-1", state="done")],
                         [dict(app="claude-code", id="child-1", state="idle")],
                         [dict(app="npm", id=7, state="done")], [dict(app="codex", state="idle")],
                         [root, dict(root)], [dict(root, state="unknown")], [dict(root, state=None)]):
                self.status[block] = rows
                self.assertEqual(flow.Project().free_slots(), 0, rows)
                with self.assertRaisesRegex(flow.Error, "Concurrency limit reached.*Nothing was typed"):
                    self.cli("followup", "api")
            self.assertEqual(self.typed, [])
            self.assertNotIn("followups", flow.Project().task("api")["attempts"][0])
            self.assertEqual([p.name for p in notes.glob("followup-*")], [])
            for rows in ([root], [dict(root, state="done")], [root, dict(app="claude", id="child-1", state="done")]):
                self.status[block] = rows
                self.assertEqual(flow.Project().free_slots(), 1, rows)
            with patch.object(flow.time, "time", return_value=reviewer["started"] + 5):
                self.assertEqual(flow.Project().free_slots(), 0)
                self.status[block] = [dict(root, state="done")]
                self.assertEqual(flow.Project().free_slots(), 1)
            exit_file.write_text("0\n")
            self.status[block] = [dict(app="claude", id="child-1", state="done")]
            self.assertEqual(flow.Project().free_slots(), 1)
            self.assertIn("received", self.cli("followup", "api"))
            self.assertEqual([call[0] for call in self.typed], ["send", "send-key"])
