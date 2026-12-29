import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rex-orchestrator/scripts"))
import controls
import flow
import inventory
import monitor
import runtime


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.home = Path(sandbox.name).resolve()
        self.run_info = dict(agent="claude", role="worker", cwd=str(self.home), started=int(time.time()))
        runtime.prepare(self.run_info, "session", "task", "worker", "background", self.home)
        self.run_info["block"] = "worker"
        self.project = Mock(councils={}, tasks={"task": dict(id="task", state="dispatched", attempts=[self.run_info])})
        self.anchor = dict(block_id="anchor", window_id="w", placement="placed", host_id="host")
        self.pane = dict(block_id="worker", label=self.run_info["label"], placement="detached", host_id="host")
        self.calls = []

    def rex(self, *args):
        if args[0] == "block":
            if args[1] == "ls":
                return "anchor\nworker"
            return '{"records":[]}'
        method, request = args[-2:]
        if method == "session.list_blocks":
            return json.dumps(dict(blocks=[self.anchor, self.pane]))
        self.calls.append((method, request))
        return '{"block_id":"worker"}'

    def test_detached_shell_cwd_permissions_and_literal_arguments(self):
        payload = "hello ' $(touch unexpected) $HOME"
        argv = ["/bin/sh", "-c", 'echo "$1"; exit 27', "test", payload]
        runtime.create(self.rex, self.run_info, argv)
        method, request = self.calls[0]
        self.assertEqual(method, "session.new_block")
        self.assertEqual(self.run_info["launch_id"], request["idempotency_key"])
        self.assertNotIn("window", self.run_info)
        if not Path("/bin/zsh").exists():
            return
        result = subprocess.run(request["options"]["command"], cwd=self.home,
                                env={"HOME": str(self.home), "ZDOTDIR": str(self.home), "PATH": "/usr/bin:/bin"},
                                stdin=subprocess.DEVNULL, text=True, capture_output=True, timeout=4)
        self.assertEqual(result.returncode, 27)
        self.assertEqual(result.stdout.strip(), payload)
        self.assertEqual(runtime.exit_status(self.run_info), 27)
        self.assertFalse((self.home/"unexpected").exists())
        self.assertEqual(Path(self.run_info["exit_file"]).stat().st_mode & 0o077, 0)

    def test_wrong_directory_never_executes(self):
        if not Path("/bin/zsh").exists():
            self.skipTest("requires zsh")
        runtime.create(self.rex, self.run_info, ["/usr/bin/touch", str(self.home/"wrong")])
        cmd = self.calls[0][1]["options"]["command"]
        result = subprocess.run(cmd, cwd=self.home.parent, env={"HOME":str(self.home)}, timeout=3)
        self.assertEqual(result.returncode, 125)
        self.assertFalse((self.home/"wrong").exists())

    def test_reconcile_by_unique_label_never_relaunches(self):
        self.run_info.pop("block")
        self.project.tasks["task"]["state"] = "launch-uncertain"
        runtime.reconcile(self.project, self.rex)
        self.assertEqual(self.run_info["block"], "worker")
        self.assertEqual(self.project.tasks["task"]["state"], "dispatched")
        self.assertEqual(self.calls, [])

    def test_control_requires_matching_identity_and_owner(self):
        def act(action, **kwargs):
            return controls.control(self.project, "session", self.rex, action, "task", "anchor", **kwargs)
        agent = inventory.managed(self.project, "session", self.rex, flow.FAILURES)[0]
        act("attach", expected=agent)
        self.assertEqual(self.calls[0][0], "session.move_block")
        self.pane.update(window_id="w", placement="placed")
        with self.assertRaisesRegex(ValueError, "changed"):
            act("stop", expected=agent, confirmed=agent.key)
        self.pane["window_id"] = "other"
        with self.assertRaisesRegex(ValueError, "original"):
            act("detach")
        self.pane["window_id"] = "w"
        act("detach")
        self.assertEqual(self.calls[-1][0], "session.detach_block")
        self.pane.update(placement="detached")
        with self.assertRaisesRegex(ValueError, "Confirm"):
            act("stop")
        self.pane["host_id"]="wrong"
        with self.assertRaisesRegex(ValueError, "changed"):
            act("stop", expected=agent, confirmed=agent.key)
        self.pane["host_id"]="host"
        self.pane["label"]="changed"
        with self.assertRaisesRegex(ValueError, "label"):
            act("stop", confirmed=agent.key)
        self.pane["label"]=self.run_info["label"]
        act("stop", expected=agent, confirmed=agent.key)
        self.assertEqual(self.calls[-1], ("block.close", {"block_id":"worker", "undoable":False}))

    def test_missing_status_deadline_and_capacity(self):
        self.run_info["started"] -= 60
        info = inventory.managed(self.project, "session", self.rex, flow.FAILURES)[0]
        self.assertEqual(info.state, "attention")
        with patch.dict(os.environ, {"REX_FLOW_MAX_ACTIVE":"1"}):
            self.assertEqual(runtime.capacity(self.project,self.rex,{"worker"},flow.FAILURES), 0)
            self.assertEqual(runtime.capacity(self.project,self.rex,set(),flow.FAILURES), 1)

    def test_history_bounded_and_no_terminal_content(self):
        path = self.home / "history"
        recent = monitor.Recent(path)
        agents = [inventory.Agent("task", "worker", "claude", "done", "", str(i)) for i in range(300)]
        recent.record(agents)
        restored = monitor.Recent(path)
        self.assertEqual(len(restored.entries),256)
        rows = list(restored.missing(agents[-1:]))
        self.assertEqual(len(rows),255)
        self.assertEqual(rows[0].origin,"history")
        self.assertNotIn("block", path.read_text())
        self.assertFalse(path.stat().st_mode & 0o077)
        before = path.stat().st_ino
        recent.record(agents)
        self.assertEqual(path.stat().st_ino, before)

    def test_only_lifecycle_events_trigger_refresh(self):
        for name, expected in [("program_status_changed",True),("clipboard_written",False),("child_exited",True)]:
            event=dict(type="block_event",payload=dict(name=name))
            self.assertEqual(monitor.relevant(json.dumps(dict(payload=dict(event=event)))), expected)
        self.assertFalse(monitor.relevant("bad data"))

    def test_monitor_resolves_the_selected_login_pane_before_loading_a_project(self):
        anchor = dict(self.anchor, block_id="block:test", flavor="com.superlogical.terminal.shell")
        login = dict(path="/usr/bin/login", pid=108, name="login")
        responses = [
            '{"session_id":"session"}', json.dumps({"blocks":[anchor]}), '{"host_id":"host"}',
            json.dumps(dict(foreground=login, child=login)), '{"block_ids":["panel"]}',
        ]
        record = b"p109\0R108\0ccodex\0\nfcwd\0n/tmp/Project with spaces\0\n"
        with patch.object(flow, "rex", side_effect=responses) as rex, \
             patch.object(runtime.subprocess, "check_output", return_value=record) as lsof, \
             patch.object(flow, "git", return_value=str(self.home)) as git, \
             patch.object(flow, "Project", side_effect=AssertionError("unrelated project")), \
             patch("builtins.print"):
            flow.execute(flow.parser().parse_args(["monitor", "--beside", "block:test"]))
        git.assert_called_once_with("/tmp/Project with spaces", "rev-parse", "--show-toplevel")
        command = lsof.call_args.args[0]
        self.assertEqual(command[command.index("-g")+1], "108")
        self.assertEqual(command[command.index("-u")+1], str(os.getuid()))
        split = rex.call_args.args
        self.assertEqual(split[split.index("-b")+1], "block:test")
        self.assertEqual(split[split.index("-c")+1], str(self.home))

    def test_login_never_guesses_between_processes_or_folders(self):
        login = dict(path="/usr/bin/login", pid=108, name="login")
        record = b"p109\0R108\0ccodex\0\nfcwd\0n/tmp/project\0\n"
        with patch.object(runtime.subprocess, "check_output") as lsof:
            for info in (dict(foreground=dict(login, cwd="/actual"), child=login),
                         dict(foreground=login, child=dict(login, pid=110))):
                self.assertEqual(runtime.foreground(info), info["foreground"])
            lsof.assert_not_called()
            for raw in (record*2, record.replace(b"R108", b"R110"), b"", b"p109"):
                lsof.return_value = raw
                self.assertEqual(runtime.foreground(dict(foreground=login, child=login)), login)
            lsof.side_effect = subprocess.TimeoutExpired("lsof", 2)
            self.assertEqual(runtime.foreground(dict(foreground=login, child=login)), login)

    def test_remote_monitor_anchor_never_uses_a_local_pid(self):
        anchor = dict(self.anchor, flavor="com.superlogical.terminal.shell")
        with patch.object(flow, "rex", return_value='{"host_id":"another"}') as rex:
            with self.assertRaisesRegex(flow.Error, "local project terminal"):
                flow.pane_root("block:test", anchor)
            rex.assert_called_once_with("whoami", "--json")

    def test_reuse_existing_side_pane(self):
        blocks = [dict(block_id="block:one",window_id="w",label="shell",placement="placed"),
                  dict(block_id="block:panel",window_id="w",label="Agents",placement="placed")]
        process = json.dumps(dict(foreground=dict(script=str(Path(flow.__file__).resolve()), cwd=str(self.home))))
        with patch.object(flow,"rex",side_effect=['{"session_id":"session"}',json.dumps({"blocks":blocks}),process]) as rex:
            self.assertEqual(flow.open_monitor(self.home,"block:one"), "block:panel")
            self.assertEqual(rex.call_count, 3)


    def test_response_shape_and_missing_provider_records(self):
        self.assertEqual(inventory.activity(None, "codex"), ("unknown", 0))
        self.assertEqual(inventory.records({"records": None}), [])
        for result in (None, {}, {"records": [None]}):
            with self.assertRaises(ValueError):
                inventory.records(result)
        with self.assertRaises(ValueError):
            controls.output(lambda *args: "{}", "block")
        with self.assertRaises(ValueError):
            runtime.blocks(lambda *args: "null", "session")

    def test_unrelated_deleted_session_does_not_break_reconciliation(self):
        self.run_info.pop("block")
        orphan = dict(self.run_info, rex_session="gone", label="old")
        self.project.tasks["orphan"] = dict(id="orphan", attempts=[orphan])
        runtime.reconcile(self.project, self.rex, [self.run_info])
        self.assertEqual(self.run_info["block"], "worker")
        rex = Mock(return_value=json.dumps({"sessions":[{"session_id":"session"}]}))
        runtime.reconcile(self.project, rex, [orphan], checked=True)
        rex.assert_called_once_with("session", "ls", "--json")
        self.assertNotIn("block", orphan)

    def test_status_updates_do_not_invalidate_confirmation(self):
        from dataclasses import replace
        current = inventory.managed(self.project,"session",self.rex,flow.FAILURES)[0]
        self.assertEqual(current.identity(),replace(current, state="working",timestamp=time.time()).identity())
        for key in ("key", "block", "host", "placement"):
            self.assertNotEqual(current.identity(),replace(current, **{key:"other"}).identity())

    def test_replacement_monitor_can_hide_stranded_split(self):
        self.run_info["attached_by"] = "removed"
        self.pane.update(placement="placed", window_id="w")
        controls.control(self.project, "session", self.rex, "detach", "task", "anchor")
        self.assertEqual(self.calls[-1][0],"session.detach_block")

    def test_two_monitors_preserve_history_and_observed_closure(self):
        a, b = [monitor.Recent(self.home / "events.json") for _ in range(2)]
        row = inventory.Agent("test", "worker", "codex", "closed", "", key="a", placement="closed")
        rows = [row]
        a.record(rows)
        self.assertFalse(rows[0].archived)
        b.record([inventory.Agent("second", "worker", "claude", "working", "", key="b")])
        restored = [row]
        a.record(restored)
        self.assertEqual(len(a.entries), 2)
        self.assertEqual(rows[0].timestamp,restored[0].timestamp)
        self.assertTrue(inventory.Agent("test", "worker", "claude","error", "", key="a",
                                        placement="closed", superseded=True).archived)
