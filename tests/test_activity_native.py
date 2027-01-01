import contextlib
import io
import json
from pathlib import Path
from queue import Queue
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rex-orchestrator/scripts"))
import flow
import inventory
import monitor


class ActivityTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.placement, self.state = "detached", "working"
        self.run_info = dict(block="worker-block", launch_id="attempt", rex_session="session",
                             agent="codex", role="worker")

        class Project:
            root = home = directory
            councils = {}
            tasks = {"build": dict(id="build", attempts=[self.run_info])}
            load = Mock()
            activity = flow.Project.activity
            monitored_agents = flow.Project.monitored_agents

        self.project = Project()
        stack.enter_context(patch.object(flow, "rex", side_effect=self.rex))
        self.feed = monitor.Feed(self.project, "session", str(directory / "fake-rex"))
        stack.callback(self.feed.stop)

    def rex(self, *args):
        if args[:2] == ("session", "inspect"):
            return '{"session_id":"session"}'
        if args[-2] == "session.list_blocks":
            if self.placement == "unavailable":
                raise flow.Error("disconnected")
            return json.dumps({"blocks": [dict(block_id="worker-block", placement=self.placement)]
                               if self.placement else []})
        if args[:2] == ("block", "ls"):
            return ""
        if args[3:] == ("worker-block", "program_status"):
            return json.dumps({"records": [dict(app="codex", state=self.state)]})
        raise AssertionError(args)

    def wait_for(self, predicate, timeout=2):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            data = self.feed.data
            if predicate(data):
                return data
            time.sleep(0.01)
        self.fail(f"Expected Agents update. Last snapshot: {self.feed.data!r}")

    @staticmethod
    def external_row(state):
        return inventory.Agent("external", "worker", "claude", state, "", "native-id",
                               placement="native", origin="native", timestamp=time.time())

    def test_events_update_managed_rows_while_discovery_is_blocked(self):
        queue = Queue()
        process = MagicMock(stdout=iter(queue.get, None))
        process.__enter__.return_value = process
        process.poll.return_value = None
        process.terminate.side_effect = lambda: queue.put(None)
        entered, release = threading.Event(), threading.Event()

        def discover(_):
            if entered.is_set():
                return [], []
            entered.set()
            if not release.wait(8):
                raise TimeoutError
            return [self.external_row("working")], ["Codex inventory unavailable"]

        def emit(kind, **payload):
            queue.put(json.dumps(dict(payload=dict(event=dict(type=kind, payload=payload)))))

        with patch.object(monitor.subprocess, "Popen", return_value=process), \
             patch.object(inventory, "external", side_effect=discover) as scan:
            try:
                self.feed.start()
                self.assertTrue(entered.wait(2))
                self.wait_for(lambda d: d[0] and d[0][0].state == "working")
                self.placement, self.state = "placed", "blocked"
                emit("block_placed")
                rows, _, _, warning = self.wait_for(lambda d: d[0] and d[0][0].state == "blocked")
                self.assertEqual((rows[0].placement, warning), ("placed", "Checking native agents…"))
                release.set()
                self.wait_for(lambda d: d[3] == "Codex inventory unavailable")

                self.placement, self.state = "detached", "done"
                emit("block_event", name="program_status_changed")
                rows, _, _, warning = self.wait_for(lambda d: d[0] and any(r.state == "done" for r in d[0]))
                self.assertEqual({r.key: (r.state, r.placement) for r in rows}, {
                    "attempt": ("done", "detached"), "native-id": ("working", "native"),
                })
                self.assertEqual(warning, "Codex inventory unavailable")

                self.placement = None
                emit("block_closed")
                rows, _, _, _ = self.wait_for(lambda d: d[0] and any(r.state == "closed" for r in d[0]))
                closed = next(r for r in rows if r.key == "attempt")
                self.assertEqual((closed.placement, closed.block, closed.origin),
                                 ("closed", "worker-block", "managed"))
                self.assertGreater(closed.timestamp, 0)
                self.feed.refresh()
                rows, history, _, _ = self.wait_for(lambda d: d[3] == "" and bool(d[0]))
                self.assertEqual([r.key for r in rows], ["attempt"])
                self.assertEqual([(r.key, r.state, r.placement) for r in history],
                                 [("native-id", "unknown", "history")])
                self.assertEqual(scan.call_count, 2)
            finally:
                self.feed.stop()
                release.set()

    def test_fallback_updates_and_recovers_without_periodic_external_discovery(self):
        with patch.object(monitor.subprocess, "Popen", side_effect=OSError), \
             patch.object(inventory, "external", return_value=([self.external_row("working")], [])) as scan:
            try:
                self.feed.start()
                self.wait_for(lambda d: d[0] and len(d[0]) == 2)
                deadline = time.monotonic() + 10.5
                self.state = "idle"
                self.wait_for(lambda d: d[0] and any(r.state == "idle" for r in d[0]), timeout=6)
                self.placement = "unavailable"
                self.wait_for(lambda d: d[3] == "Rex unavailable", timeout=6)
                self.placement, self.state = "placed", "blocked"
                rows, _, _, warning = self.wait_for(lambda d: d[0] and d[0][0].state == "blocked", timeout=6)
                self.assertEqual([(r.key, r.placement, r.state) for r in rows], [
                    ("attempt", "placed", "blocked"), ("native-id", "native", "working"),
                ])
                self.assertEqual(warning, "")
                time.sleep(max(0, deadline - time.monotonic()))
                self.assertEqual(scan.call_count, 1)
            finally:
                self.feed.stop()

    def test_monitor_json_discovers_external_rows_on_each_request(self):
        with patch.object(flow, "Project", return_value=self.project), \
             patch.object(flow, "session_id", return_value="session"), \
             patch.object(inventory, "external", side_effect=[
                 ([self.external_row("blocked")], ["Codex inventory unavailable"]),
                 ([self.external_row("done")], []),
             ]):
            for state, warnings in [("blocked", ["Codex inventory unavailable"]), ("done", [])]:
                with contextlib.redirect_stdout(io.StringIO()) as stdout:
                    flow.execute(flow.parser().parse_args(["monitor", "--json"]))
                payload = json.loads(stdout.getvalue())
                self.assertEqual(payload["warnings"], warnings)
                self.assertEqual({r["origin"]: (r["placement"], r["state"]) for r in payload["agents"]}, {
                    "managed": ("detached", "working"), "native": ("native", state),
                })

    def test_panel_refresh_key_and_attach_use_distinct_paths(self):
        screen = Mock()
        screen.getmaxyx.return_value = (20, 100)
        self.project.__class__.act = Mock(return_value="Showing worker")

        def keys():
            self.wait_for(lambda d: d[0] and len(d[0]) == 2)
            yield -1
            yield 10
            yield ord("r")
            self.wait_for(lambda d: d[0] and any(r.state == "done" and r.origin == "native" for r in d[0]))
            yield ord("q")

        screen.getch.side_effect = keys()
        with patch.object(monitor, "Feed", return_value=self.feed), \
             patch.object(monitor.subprocess, "Popen", side_effect=OSError), \
             patch.object(monitor.curses, "wrapper", side_effect=lambda loop: loop(screen)), \
             patch.object(monitor.curses, "has_colors", return_value=False), \
             patch.object(monitor.curses, "curs_set"), patch.object(monitor.curses, "set_escdelay"), \
             patch.object(inventory, "external", side_effect=[
                 ([self.external_row("idle")], []), ([self.external_row("done")], []),
             ]) as scan:
            monitor.watch(self.project, "session", self.feed.executable, flow.FAILURES)
        session, action, row, _, confirmation = self.project.act.call_args.args
        self.assertEqual((session, action, row.key, confirmation), ("session", "attach", "attempt", "attempt"))
        self.assertEqual(scan.call_count, 2)
