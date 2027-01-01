import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rex-orchestrator/scripts"))
import flow
import monitor
import inventory


class MonitorTests(unittest.TestCase):
    def test_live_activity_changes_without_reopening_the_monitor(self):
        project = Mock()
        project.councils = {}
        project.tasks = {"build": {"id": "build", "attempts": [
            {"block": "old", "agent": "codex", "role": "worker"},
            {"block": "live", "agent": "claude", "role": "reviewer"},
        ]}}
        def snapshot():
            return flow.Project.monitored_agents(project, "this-session")

        with patch.object(flow, "rex") as rex:
            for state in ("working", "blocked", "idle", "done", "error"):
                rex.side_effect = [json.dumps({"blocks":[{"block_id":"live","placement":"placed"}]}), json.dumps({"records": [
                    {"state": state, "effective_app": "claude-code"},
                ]})]
                self.assertEqual(snapshot(), [monitor.Agent("build", "reviewer", "claude", state, "", "live", "live")])
                rex.assert_called_with("block", "call", "-b", "live", "program_status")
            rex.side_effect = ['{"blocks":[]}']
            self.assertEqual(snapshot(), [])
            rex.assert_called_with("api", "call", "-s", "this-session", "session.list_blocks", {})

    def test_open_does_not_mean_working(self):
        self.assertEqual(inventory.activity([], "codex")[0], "unknown")
        records = [{"app": "other", "state": "working"}]
        self.assertEqual(inventory.activity(records, "codex")[0], "unknown")
        records = [{"app": "codex", "state": "idle"},
                   {"app": "codex", "id": "old", "state": "working"}]
        self.assertEqual(inventory.activity(records, "codex")[0], "idle")

    def test_council_members_and_exact_panes_only(self):
        tasks = {"first": {"id": "first", "attempts": [
            {"block": "one", "agent": "claude", "role": "worker"},
            {"block": "one", "agent": "claude", "role": "worker"},
        ]}}
        councils = {"audit": {"id": "audit", "members": {
            "critic": [{"block": "two", "agent": "claude"}],
            "security": [{"block": "three", "agent": "codex"}],
            "architect": [{"block": "elsewhere", "agent": "codex"}],
            "simplifier": [],
        }}}
        states = {"one": "done", "two": "working", "three": "blocked"}
        def rex(*args):
            if args[0] == "api":
                return json.dumps({"blocks":[dict(block_id=b, placement="detached") for b in states]})
            provider = "codex" if args[3]=="three" else "claude"
            return json.dumps({"records":[dict(state=states[args[3]],app=provider)]})
        result = inventory.ordered(inventory.managed(Mock(tasks=tasks,councils=councils), "here", rex, flow.FAILURES))
        self.assertEqual([a.role for a in result], ["security", "critic", "worker"])

    def test_exit_code_and_missing_pane(self):
        project = Mock(councils={}, tasks={"build": {"id": "build", "attempts": [
            {"block": "one", "agent": "codex", "role": "worker"}]}})
        blocks = '{"blocks":[{"block_id":"one","placement":"placed"}]}'
        with patch.object(flow, "rex", side_effect=[blocks, blocks, flow.Error("closed")]), \
             patch.object(flow.runtime, "exit_status", side_effect=[9, None]):
            self.assertEqual(flow.Project.monitored_agents(project, "here")[0].state, "error")
            self.assertEqual(flow.Project.monitored_agents(project, "here")[0].state, "unknown")

    def test_attempts_sharing_a_block_use_one_status_reply_each_refresh(self):
        project = Mock(councils={}, tasks={"build": {"id": "build", "attempts": [
            {"block": "one", "launch_id": "first", "agent": "codex", "role": "worker"},
            {"block": "one", "launch_id": "second", "agent": "codex", "role": "worker"},
        ]}})
        blocks = '{"blocks":[{"block_id":"one","placement":"detached"}]}'
        with patch.object(flow, "rex", side_effect=[
            blocks, '{"records":[{"app":"codex","state":"working"}]}',
            blocks, flow.Error("status unavailable"),
            blocks, '{"records":[{"app":"codex","state":"blocked"}]}',
        ]) as rex:
            for state in ("working", "unknown", "blocked"):
                rows = flow.Project.monitored_agents(project, "here")
                self.assertEqual([(a.key, a.state, a.placement) for a in rows], [
                    ("second", state, "detached"), ("first", state, "detached"),
                ])
            self.assertEqual(rex.call_count, 6)

    def test_headless_exit_without_receipt_uses_rex_process(self):
        project = Mock(councils={}, tasks={"build": {"id": "build", "attempts": [
            {"block": "one", "agent": "deepseek", "role": "worker", "rex_session": "here"},
        ]}})
        blocks = '{"blocks":[{"block_id":"one","placement":"placed"}]}'
        for process, expected in [(None, "working"), ({"exit_code": 0}, "closed"),
                                  ({"exit_code": -1}, "error"), ({}, "unknown")]:
            with self.subTest(process=process), patch.object(flow, "rex", side_effect=[
                blocks, json.dumps({"last_exit": process}),
            ]) as rex:
                row, = flow.Project.monitored_agents(project, "here")
                self.assertEqual((row.placement, row.state), ("placed", expected))
                rex.assert_called_with("block", "call", "-b", "one", "process")

    def test_compact_and_wide_displays(self):
        agents = [monitor.Agent("build", "worker", "claude", "working", "10:11:12")] * 15
        for height, width in ((9, 24), (12, 40), (24, 80), (48, 120)):
            screen = Mock()
            screen.getmaxyx.return_value = height, width
            for content in (agents, [], None):
                screen.reset_mock()
                monitor.draw(screen, "project", content, 0, "10:11:13", {})
                for call in screen.addstr.call_args_list:
                    y, x, text, _ = call.args
                    self.assertLess(y, height)
                    self.assertLess(x+len(text), width)
                if content:
                    self.assertIn("Running", str(screen.addstr.call_args_list))
