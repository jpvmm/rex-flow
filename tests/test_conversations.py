import contextlib
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rex-orchestrator/scripts"))
import flow


class ConversationPickerTest(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.cwd = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.project = self.cwd / "My project"
        self.project.mkdir()
        stack.enter_context(patch.dict(os.environ, {"CODEX_HOME": str(self.cwd), "REX_BLOCK":"block:caller"}))
        self.session = "session:" + str(uuid4())
        self.chat = str(uuid4())
        self.db = stack.enter_context(contextlib.closing(sqlite3.connect(self.cwd / "state_5.sqlite")))
        self.db.execute("""CREATE TABLE threads (
          id TEXT, cwd TEXT, source TEXT, archived INTEGER, title TEXT,
          name TEXT, updated_at INTEGER, originator TEXT, thread_source TEXT)""")
        self.insert(self.chat, source="vscode", name="Planning")
        self.calls = []
        self.records = []
        self.process = dict(name="zsh", cwd=str(self.project), pid=100)
        self.pane = dict(block_id="block:target", label="shell", host_id="local",
                         flavor="com.superlogical.terminal.shell")
        self.view = dict(session_id=self.session, active_window_id="tab", windows=[
            dict(window_id="tab", label="Rex · codex", focused_block_id="block:target",
                 layers=[dict(blocks=[self.pane])])])
        stack.enter_context(patch.object(flow, "rex", side_effect=self.rex))

    def insert(self, uid, source="cli", archived=0, name=None, cwd=None):
        self.db.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?)",
                        (uid, str(cwd or self.project), source, archived, "Test", name, 123456, "codex-tui", "user"))
        self.db.commit()

    def rex(self, *args):
        if args == ("session", "inspect", self.session, "--json"):
            return json.dumps(self.view)
        if args == ("whoami", "--json"):
            return '{"host_id":"local"}'
        if args == ("block", "call", "-b", "block:target", "process"):
            return json.dumps({"foreground": self.process})
        if args == ("block", "call", "-b", "block:target", "program_resume_records"):
            return json.dumps({"records": self.records})
        self.calls.append(args)
        return "{}"

    def select(self, choice=None, cwd=None):
        args = ["conversations", self.session]
        if choice:
            args += ["--open", choice, "--directory", str(cwd or self.project)]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            flow.execute(flow.parser().parse_args(args))
        return json.loads(buf.getvalue()) if choice is None else None

    def test_listing_filters_other_projects_children_archives_and_invalid_ids(self):
        self.insert(str(uuid4()), source="subagent")
        self.insert(str(uuid4()), archived=1)
        self.insert(str(uuid4()), cwd=self.cwd)
        self.insert("--last")
        result = self.select()
        self.assertEqual(result["directory"], str(self.project))
        self.assertEqual([x["id"] for x in result["items"]], ["new", self.chat])
        self.assertEqual(result["items"][-1]["title"], "Planning")
        self.assertEqual(self.calls, [])

    def test_open_exact_selected_conversation_or_start_new(self):
        for selection in (self.chat, "new"):
            with patch.dict(os.environ, {"REX_FLOW_SHELL": "/bin/bash"}):
                self.select(selection)
            call = self.calls.pop()
            self.assertEqual(call[:-1], ("api", "call", "-s", self.session, "session.new_window"))
            options = call[-1]["layout"]["block"]["options"]
            self.assertEqual(options["cwd"], str(self.project))
            self.assertIs(options["login"], False)
            self.assertEqual(options["command"][:3], ["/bin/bash", "-ic", 'exec "$@"'])
            self.assertEqual(options["command"][5:], ["chat", "codex"] +
                             (["--resume", self.chat] if selection == self.chat else []))

    def test_switch_only_revalidates_pid_and_never_launches(self):
        self.process["name"] = "codex"
        key = self.select()["items"][0]["id"]
        self.select(key)
        self.assertEqual(self.calls.pop(), ("focus", "-s", self.session, "block:target"))
        self.process["pid"] = 200
        with self.assertRaises(ValueError):
            self.select(key)
        self.assertEqual(self.calls, [])

    def test_matching_open_conversation_is_focused_even_when_opened_after_selection(self):
        self.process["name"] = "codex"
        self.records.append(dict(chosen=True, program="codex", owner={"pid":100},
                                 command=["codex", "resume", self.chat, "never-echo-this"]))
        result = self.select()
        self.assertNotIn("never-echo-this", str(result))
        self.assertEqual(len(result["items"]), 2)
        self.assertEqual(result["items"][0]["title"], "Planning")
        self.select(self.chat)
        self.assertEqual(self.calls, [("focus", "-s", self.session, "block:target")])

    def test_stale_folder_missing_chat_and_remote_target_do_not_start_processes(self):
        with self.assertRaises(ValueError):
            self.select("new", self.cwd)
        with self.assertRaises(ValueError):
            self.select(str(uuid4()))
        self.pane["host_id"] = "remote"
        with self.assertRaises(ValueError):
            self.select("new")
        self.assertEqual(self.calls, [])

    def test_resumed_chat_keeps_permissions_without_injecting_a_prompt(self):
        with patch.object(flow, "coordinator_monitor") as monitor, patch.object(flow.os, "execv") as launch, \
             patch.object(flow, "permission_mode", return_value="bypass"), \
             patch.object(flow.shutil, "which", return_value="/bin/codex"), \
             patch.object(flow.Path, "cwd", return_value=self.project):
            flow.chat("codex", self.chat)
            monitor.assert_called_once_with("block:caller")
            launch.assert_called_once_with("/bin/codex", ["/bin/codex", "resume", self.chat, flow.BYPASS_FLAGS["codex"]])
            with self.assertRaises(flow.Error):
                flow.chat("codex", "--last")

    def test_unavailable_index_preserves_explicit_native_picker(self):
        self.db.execute("DROP TABLE threads")
        self.db.commit()
        self.assertEqual([i["id"] for i in self.select()["items"]], ["new", "picker"])
