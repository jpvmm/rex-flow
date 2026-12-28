"""Exercise the real CLI logic and Git, replacing only Rex transport and agent discovery."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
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
        self.commands = {}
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
        command = args[args.index("--") + 1:]
        self.commands[key] = command
        if command[0] == "/bin/zsh":
            self.assertIn("--shell=none", args)
            self.assertEqual(command[1:4], ("-ic", flow.CODEX_TAB, "rex-flow"))
            command = command[5:]
        else:
            self.assertIn("--interactive", args)
        self.tabs[key] = command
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
            self.assertEqual(argv[:-1], [provider, flag, "--"])
            self.assertIn("rex-orchestrator", argv[-1])
        self.cli("auto", "plan")
        self.cli("spawn", "login", "claude", "fix")
        self.finish("login", "login", "code")
        self.cli("council", "start", "design", "Which design?")
        tabs = list(self.tabs.values())
        self.tabs.clear()
        self.cli("handoff", "login")
        self.assertEqual(self.tabs["pane-0"][0], "/bin/codex")
        tabs.extend(self.tabs.values())
        self.tabs.clear()
        self.cli("resume", "login")
        tabs.extend(self.tabs.values())
        self.assertEqual(len(tabs), 9)
        for provider, flag, delimiter, prompt in tabs:
            self.assertEqual(flag, flags[provider])
            self.assertEqual(delimiter, "--")
            self.assertTrue(prompt)

    @unittest.skipUnless(Path("/bin/zsh").exists(), "Rex on macOS runs zsh")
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
        with patch.object(flow.shutil, "which", return_value=str(codex)):
            launch = flow.open_tab("original-pane", self.repo, "test", "codex", brief, self.base)
        command = self.commands["pane-0"]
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
        self.fail = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("handoff", "billing", "--note", "Test rounding.")
        self.fail = False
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
        self.fail = True
        with self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("council", "start", "design", "question")
        self.assertEqual(json.loads(self.cli("status", "--json"))["councils"][0]["uncertain"], ["architect"])
        self.fail = False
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
