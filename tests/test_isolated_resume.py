import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import test_flow

flow = test_flow.flow


class IsolatedResumeTest(unittest.TestCase):
    cli = test_flow.FlowTest.cli
    commit = test_flow.FlowTest.commit
    index_codex = test_flow.FlowTest.index_codex
    reviewed = test_flow.FlowTest.reviewed
    settle = test_flow.FlowTest.settle

    def setUp(self):
        test_flow.FlowTest.setUp(self)
        self.closed = set()
        for key in ("REX_FLOW_FINITE", "REX_SERVER"):
            os.environ.pop(key, None)

    def rex(self, *args):
        reply = test_flow.FlowTest.rex(self, *args)
        if args[:2] == ("block", "ls"):
            return "\n".join(block for block in reply.splitlines() if block not in self.closed)
        if args[:2] == ("api", "call") and args[-2] == "session.list_blocks":
            return json.dumps(dict(blocks=[row for row in json.loads(reply)["blocks"]
                                           if row["block_id"] not in self.closed]))
        return reply

    def task(self):
        return flow.Project().task("api")

    def quiet(self, run):
        self.status[run["block"]] = [dict(app=run["agent"], state="done")]

    def snapshot(self):
        project = flow.Project()
        return (
            project.file.read_bytes(),
            flow.git(self.repo, "worktree", "list", "--porcelain"),
            flow.git(self.repo, "for-each-ref", "refs/heads"),
            {p: p.read_bytes() for p in (project.home / "api").rglob("*") if p.is_file()},
            dict(self.tabs), dict(self.screens), list(self.typed),
        )

    def refused(self, reason, *flags):
        before = self.snapshot()
        with self.assertRaisesRegex((flow.Error, ValueError), reason):
            self.cli("resume", "api", "--isolated", *flags)
        self.assertEqual(self.snapshot(), before)

    def report(self, run, filename, contents):
        path = Path(run["output"]).with_name(filename)
        path.write_text(contents)
        return path

    def test_two_isolations_preserve_history_and_allow_a_new_review_and_merge(self):
        self.exercise_history("codex")

    def exercise_history(self, provider):
        sha, report = self.reviewed("api", "CHANGES", agent=provider)
        original = self.task()
        first_worker, first_reviewer = original["attempts"]
        if provider == "codex":
            parent = self.index_codex("api")
        else:
            parent = first_worker["session_id"]
        self.screens[first_worker["block"]] = "Original worker output\n› unsent worker draft"
        self.screens[first_reviewer["block"]] = "Original reviewer output\n❯ unsent reviewer draft"
        self.closed.add(first_reviewer["block"])
        original_handoff = Path(first_worker["output"]).read_bytes()
        saved = {}
        branches = {original["branch"]}

        for number in (2, 3):
            task = self.task()
            previous = flow.worker_context.last_worker(task)
            old_notes = Path(previous["output"]).parent
            saved.update({p: p.read_bytes() for p in old_notes.iterdir() if p.is_file()})
            saved.update({p: p.read_bytes() for p in report.parent.iterdir() if p.is_file()})
            feedback = report.read_bytes()
            handoff = Path(previous["output"]).read_bytes()
            if number == 3:
                self.closed.add(previous["block"])
            typed = list(self.typed)
            with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}):
                self.assertIn("isolated", self.cli("resume", "api", "--isolated"))
            revised = self.task()
            worker = revised["attempts"][-1]
            work = Path(worker["cwd"])
            notes = Path(worker["output"]).parent
            self.assertEqual(revised["attempts"][:-1], task["attempts"])
            self.assertEqual((revised["id"], revised["base"], worker["agent"]),
                             ("api", original["base"], provider))
            self.assertEqual(worker["launch_mode"], "background")
            self.assertEqual(worker["requested_permissions"], "default")
            self.assertIn(worker["block"], self.background)
            self.assertNotIn(revised["branch"], branches)
            branches.add(revised["branch"])
            self.assertEqual(flow.git(work, "branch", "--show-current"), revised["branch"])
            self.assertEqual(flow.git(Path(previous["cwd"]), "branch", "--show-current"), task["branch"])
            self.assertEqual(flow.head(work), sha)
            self.assertEqual(work.parent.parent, flow.Project().home / "api")
            self.assertEqual(notes.stat().st_mode & 0o777, 0o700)
            self.assertEqual((notes / "previous-handoff.md").read_bytes(), handoff)
            self.assertEqual((notes / "feedback.md").read_bytes(), feedback)
            argv = self.tabs[worker["block"]]
            self.assertIn(str(notes), argv[-1])
            self.assertNotIn(parent, argv)
            self.assertNotIn("--resume", argv)
            self.assertNotIn("resume", argv)
            self.assertNotIn("review", revised)
            self.assertEqual(self.typed, typed)
            with self.assertRaisesRegex(flow.Error, "completed review is required"):
                self.cli("merge", "api")

            sha = self.commit(work, "api.py", f"v{number}")
            self.report(worker, "handoff.md", f"READY {sha}\nPassed correction {number}.\n")
            self.quiet(worker)
            with self.assertRaisesRegex(flow.Error, f"{number - 1} recorded reviewer attempts"):
                self.cli("review", "api", "--max-reviews", str(number - 1))
            self.cli("review", "api", "--max-reviews", str(number))
            reviewer = self.task()["attempts"][-1]
            report = Path(reviewer["output"])
            self.assertIn(f"git diff {original['base']}..{sha}", self.tabs[reviewer["block"]][-1])
            self.assertEqual(Path(reviewer["cwd"]).parent.parent, work.parent)
            self.assertEqual((report.parent / "handoff.md").read_bytes(), Path(worker["output"]).read_bytes())
            result = "CHANGES" if number == 2 else "APPROVED"
            report.write_text(f"{result} {sha}\nIndependent review {number}.\n")
            self.quiet(reviewer)
            if number == 2:
                self.screens[reviewer["block"]] = "Second reviewer output\n❯ draft intact"

        history = self.task()["attempts"]
        self.assertIn("unsent worker draft", self.cli("logs", first_worker["launch_id"]))
        self.assertIn("draft intact", self.cli("logs", history[3]["launch_id"]))
        show = self.cli("show", "api")
        for fragment in ("Findings and checks.", "Independent review 2.", "Independent review 3."):
            self.assertIn(fragment, show)
        self.assertEqual(Path(first_worker["output"]).read_bytes(), original_handoff)
        self.assertEqual({p: p.read_bytes() for p in saved}, saved)
        self.assertEqual(flow.head(self.repo), original["base"])
        self.cli("merge", "api")
        self.assertEqual(self.task()["state"], "merged")
        self.assertEqual(self.task()["attempts"], history)
        self.assertEqual((self.repo / "api.py").read_text(), "v3")
        self.assertEqual(self.typed, [])
        self.assertEqual(self.shown, [])

    def test_two_isolations_with_a_claude_worker(self):
        self.exercise_history("claude")

    def test_explicit_note_requires_ready_and_checks_any_current_review(self):
        sha, report = self.reviewed("api", "APPROVED")
        self.refused("verified CHANGES or an explicit --note")
        report.write_text(f"APPROVED {sha}\n")
        self.refused("no verified verdict", "--note", "Add another check")
        report.write_text(f"APPROVED {sha}\nApproved after checks.\n")
        handoff = Path(self.task()["attempts"][0]["output"])
        handoff.write_text(f"READY {sha}\nChanged after review.\n")
        self.refused("Handoff changed after review", "--note", "Add another check")
        handoff.write_bytes(report.with_name("handoff.md").read_bytes())
        self.cli("resume", "api", "--isolated", "--note", "Add another check")
        worker = self.task()["attempts"][-1]
        self.assertIn("Add another check", self.tabs[worker["block"]][-1])
        self.assertFalse(Path(worker["output"]).with_name("feedback.md").exists())
        self.assertNotIn("review", self.task())
        self.refused("Expected READY", "--note", "Wait for the new result")
        self.report(worker, "handoff.md", f"READY {sha}\nChecked the explicit note.")
        self.quiet(worker)
        self.refused("verified CHANGES or an explicit --note")
        self.cli("resume", "api", "--isolated", "--note", "One more explicit correction")
        self.assertIn("One more explicit correction", self.tabs[self.task()["attempts"][-1]["block"]][-1])

    def test_isolated_worker_cannot_use_an_earlier_attempts_exit_receipt(self):
        self.reviewed("api", "CHANGES")
        old_worker = self.task()["attempts"][0]
        self.cli("resume", "api", "--isolated")
        project = flow.Project()
        worker = project.task("api")["attempts"][-1]
        sha = self.commit(Path(worker["cwd"]), "api.py", "v2")
        self.report(worker, "handoff.md", f"READY {sha}\nPassed checks again.")
        receipt = worker["exit_file"]
        worker["exit_file"] = old_worker["exit_file"]
        Path(worker["exit_file"]).write_text("0\n")
        project.save()
        self.quiet(worker)
        self.refused("Exit receipt does not belong", "--note", "Check this")
        before = self.snapshot()
        with self.assertRaisesRegex(flow.Error, "Exit receipt does not belong"):
            self.cli("review", "api")
        self.assertEqual(self.snapshot(), before)
        worker["exit_file"] = receipt
        project.save()
        self.cli("review", "api")
        self.assertEqual(self.task()["review"]["sha"], sha)

    def test_refusals_preserve_attempts_terminals_worktrees_and_evidence(self):
        _, report = self.reviewed("api", "CHANGES")
        project = flow.Project()
        task = project.task("api")
        worker, reviewer = task["attempts"]
        dirty = Path(worker["cwd"]) / "untracked"
        dirty.write_text("uncommitted")
        self.refused("Commit or set aside changes")
        dirty.unlink()
        work = Path(worker["cwd"])
        moved = work.with_name("moved")
        flow.git(self.repo, "worktree", "move", str(work), str(moved))
        work.symlink_to(moved, target_is_directory=True)
        self.refused("Cannot verify the linked checkout")
        work.unlink()
        flow.git(self.repo, "worktree", "move", str(moved), str(work))
        original = report.read_bytes()
        report.unlink()
        report.symlink_to(report.with_name("handoff.md"))
        self.refused("Aliased evidence path")
        report.unlink()
        report.write_bytes(original)
        handoff = Path(worker["output"])
        handoff.rename(handoff.with_suffix(".original"))
        os.link(handoff.with_suffix(".original"), handoff)
        self.refused("Aliased evidence path")
        handoff.with_suffix(".original").unlink()

        for state in ("queued", "merged", "launch-uncertain"):
            with self.subTest(state=state):
                task["state"] = state
                project.save()
                self.refused("completed task")
        task["state"] = "reviewing"
        for key in ("pending_handoff", "preparing_review"):
            task[key] = "pending"
            project.save()
            self.refused("pending launch or transfer")
            del task[key]
        for state in ("reserved", "ambiguous", "withdrawn"):
            worker["followups"] = [dict(id="uncertain", state=state)]
            project.save()
            self.refused("unconfirmed|uncertain follow-up")
        del worker["followups"]
        block = worker.pop("block")
        project.save()
        self.refused("earlier launch")
        worker["block"] = block
        project.save()

        for rows, reason in (
                ([], "no codex status record"),
                ([dict(app="codex", state="working")], "codex is working"),
                ([dict(app="codex", state="blocked")], "codex is blocked"),
                ([dict(app="codex", state="unknown")], "codex is unknown"),
                ([dict(app="codex", state="idle"), dict(app="npm", id="build", state="working")],
                 "child build is working")):
            self.status[block] = rows
            self.refused(reason)
        self.quiet(worker)
        self.status[reviewer["block"]].append(dict(app="npm", id="tests", state="blocked"))
        self.refused("child tests is blocked")
        self.quiet(reviewer)
        for flags in (("--tab",), ("--agent", "claude"), ("--fresh",), ("--checked",)):
            self.refused("background placement", *flags)
        with self.assertRaisesRegex(flow.Error, "IDs must start"):
            self.cli("resume", "../api", "--isolated")
        self.cli("spawn", "other", "codex", "Keep working")
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE": "1"}):
            self.refused("Concurrency limit reached")

    def test_delivered_followup_does_not_require_retyping_findings(self):
        _, report = self.reviewed("api", "CHANGES")
        with patch.object(flow, "FOLLOWUP_WAIT", 5):
            self.assertIn("received", self.cli("followup", "api"))
        previous = self.task()["attempts"][0]
        typed = list(self.typed)
        self.quiet(previous)
        self.screens[previous["block"]] = "› draft after the previous delivery"
        self.cli("resume", "api", "--isolated")
        current = self.task()["attempts"][-1]
        self.assertEqual(Path(current["output"]).with_name("feedback.md").read_bytes(), report.read_bytes())
        self.assertEqual(self.task()["attempts"][0], previous)
        self.assertEqual(self.typed, typed)
        self.assertIn("draft after the previous delivery", self.cli("logs", previous["launch_id"]))

    def test_final_admission_rechecks_evidence_and_cleans_unused_checkout(self):
        _, report = self.reviewed("api", "CHANGES")
        before = self.snapshot()
        transport = self.rex
        reads = 0

        def changed(*args):
            nonlocal reads
            if args[:2] == ("block", "ls"):
                reads += 1
                if reads == 2:
                    report.write_bytes(report.read_bytes() + b"Changed during admission.")
            return transport(*args)

        with patch.object(flow, "rex", side_effect=changed):
            with self.assertRaisesRegex(flow.Error, "evidence changed during isolated resume"):
                self.cli("resume", "api", "--isolated")
        self.assertEqual(reads, 2)
        report.write_bytes(before[3][report])
        self.assertEqual(self.snapshot(), before)

    def test_verified_changes_survive_isolated_recovery(self):
        for recovery in ("fresh", "checked", "handoff"):
            with self.subTest(recovery=recovery):
                _, report = self.reviewed(recovery, "CHANGES")
                if recovery == "handoff":
                    self.cli("resume", recovery, "--isolated")
                    task = flow.Project().task(recovery)
                    worker = task["attempts"][-1]
                    sha = self.commit(Path(worker["cwd"]), "api.py", "v2")
                    self.report(worker, "handoff.md", f"READY {sha}\nChecked the first correction.")
                    self.tabs.clear()
                    self.cli("review", recovery)
                    report = Path(flow.Project().task(recovery)["review"]["file"])
                    report.write_text(f"CHANGES {sha}\nFindings on the first correction.")
                task = flow.Project().task(recovery)
                handoff = Path(task["attempts"][-2]["output"])
                original = {p: p.read_bytes() for p in (handoff, report)}
                self.tabs.clear()
                if recovery == "checked":
                    with patch.object(self, "fail_launch", True), self.assertRaisesRegex(flow.Error, "timeout"):
                        self.cli("resume", recovery, "--isolated")
                else:
                    self.cli("resume", recovery, "--isolated")
                work = Path(flow.Project().task(recovery)["attempts"][-1]["cwd"])
                (work / "api.py").write_text("Correction in progress.")
                self.tabs.clear()
                if recovery == "handoff":
                    self.cli("handoff", recovery)
                else:
                    self.cli("resume", recovery, "--" + recovery)
                revised = flow.Project().task(recovery)
                worker = revised["attempts"][-1]
                notes = Path(worker["output"]).parent
                self.assertEqual((notes / "feedback.md").read_bytes(), original[report])
                self.assertEqual(revised["attempts"][:len(task["attempts"])], task["attempts"])
                self.assertEqual({p: p.read_bytes() for p in original}, original)
                self.assertEqual((work / "api.py").read_text(), "Correction in progress.")
                self.assertNotIn("review", revised)
                if recovery == "handoff":
                    self.assertIn("## Review feedback\n" + report.read_text(), Path(worker["handoff"]).read_text())

    def test_isolated_recovery_omits_tampered_or_stale_findings(self):
        for damage, reason in (
                ("handoff", "copy of the reviewed handoff"), ("copy", "copy of the reviewed handoff"),
                ("report", "does not match verified CHANGES"), ("receipt", "worker has no successful exit"),
                ("provider", "reviewer is not the other known provider"), ("head", "moved from the reviewed commit")):
            with self.subTest(damage=damage):
                _, report = self.reviewed(damage, "CHANGES")
                self.tabs.clear()
                self.cli("resume", damage, "--isolated")
                self.tabs.clear()
                project = flow.Project()
                worker, reviewer, isolated = project.task(damage)["attempts"]
                notes = Path(isolated["output"]).parent
                feedback = report.read_bytes()
                if damage == "handoff":
                    handoff = Path(worker["output"])
                    handoff.write_bytes(handoff.read_bytes() + b"\nChanged.")
                elif damage == "copy":
                    (notes / "previous-handoff.md").write_bytes(b"Changed.")
                elif damage == "report":
                    report.write_bytes(feedback + b"\nChanged.")
                elif damage == "receipt":
                    Path(worker["exit_file"]).write_text("1\n")
                elif damage == "provider":
                    reviewer["agent"] = worker["agent"]
                    project.save()
                else:
                    self.commit(Path(isolated["cwd"]), "api.py", "Advanced.")
                with contextlib.redirect_stderr(io.StringIO()) as warning:
                    self.cli("handoff", damage)
                self.assertIn("Review feedback omitted.", warning.getvalue())
                self.assertIn(reason, warning.getvalue())
                replacement = flow.Project().task(damage)["attempts"][-1]
                self.assertIn("## Review feedback\n(none)", Path(replacement["handoff"]).read_text())
                self.assertFalse((notes / "feedback.md").exists())
                self.assertEqual((notes / "previous-feedback-4.md").read_bytes(), feedback)

    def test_finite_opt_in_uses_existing_permissions_and_trust(self):
        _, report = self.reviewed("api", "CHANGES")
        with patch.dict(os.environ, {"REX_FLOW_FINITE": "1"}):
            self.refused("existing explicit unattended permission policy")
            permissions = Path.home() / ".config/rex/flow-permissions"
            permissions.parent.mkdir(parents=True)
            permissions.write_text("bypass\n")
            if sys.version_info < (3, 11):
                self.refused(r"Checking Codex trust for finite attempts requires Python 3\.11\+")
                return
            self.refused("Cannot verify existing codex trust")
            config = Path(os.environ["CODEX_HOME"]) / "config.toml"
            config.parent.mkdir()
            trust = f'[projects.{json.dumps(str(self.repo))}]\ntrust_level = "trusted"\n'
            config.write_text(trust)
            command = flow.command

            def local_cli_help(*args, **kwargs):
                if args[0] == "/bin/codex":
                    self.assertEqual(args[1:], ("exec", "--help"))
                    return f"codex exec {flow.BYPASS_FLAGS['codex']}"
                return command(*args, **kwargs)

            with patch.object(flow, "command", side_effect=local_cli_help):
                self.assertIn("finite background", self.cli("resume", "api", "--isolated"))
        worker = self.task()["attempts"][-1]
        self.assertIs(worker["finite"], True)
        self.assertEqual(worker["requested_permissions"], "bypass")
        argv = self.commands[worker["block"]]
        self.assertIn("/bin/codex", argv)
        self.assertIn(flow.BYPASS_FLAGS["codex"], argv)
        self.assertEqual(config.read_text(), trust)
        self.assertEqual(permissions.read_text(), "bypass\n")
        Path(worker["exit_file"]).write_text("1\n")
        self.tabs.clear()
        self.cli("resume", "api", "--fresh")
        self.assertEqual(Path(worker["output"]).with_name("feedback.md").read_bytes(), report.read_bytes())

    def test_uncertain_launch_keeps_both_checkouts_and_prevents_a_second_launch(self):
        _, report = self.reviewed("api", "CHANGES")
        previous = self.task()
        requests = []

        def transport(*args):
            if args[:2] == ("api", "call") and args[-2] == "session.new_block":
                requests.append(args[-1]["idempotency_key"])
            return self.rex(*args)

        self.fail_launch = True
        with patch.object(flow, "rex", side_effect=transport), self.assertRaisesRegex(flow.Error, "timeout"):
            self.cli("resume", "api", "--isolated")
        revised = self.task()
        self.assertEqual(revised["state"], "launch-uncertain")
        self.assertEqual(revised["attempts"][:-1], previous["attempts"])
        self.assertNotIn("block", revised["attempts"][-1])
        self.assertEqual(requests, [revised["attempts"][-1]["launch_id"]])
        self.assertEqual(len(self.tabs), 2)
        notes = Path(revised["attempts"][-1]["output"]).parent
        self.assertEqual((notes / "feedback.md").read_bytes(), report.read_bytes())
        self.fail_launch = False
        self.refused("pending launch or transfer")
        with self.assertRaisesRegex(flow.Error, "unrecorded terminal"):
            self.cli("resume", "api")
        self.assertEqual(len(self.tabs), 2)
