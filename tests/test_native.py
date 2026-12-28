import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rex-orchestrator/scripts"))
import native


class NativeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "project"
        self.work = self.home / "worktree"
        self.session = self.home / "sessions" / "rollout-child.jsonl"
        self.session.parent.mkdir()
        self.index = self.home / "state_5.sqlite"
        self.db = sqlite3.connect(self.index)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE threads(id, cwd, agent_role, agent_path, rollout_path, updated_at, archived);
            CREATE TABLE thread_spawn_edges(parent_thread_id, child_thread_id, status);
            INSERT INTO thread_spawn_edges VALUES ('parent', 'child', 'open');
        """)
        self.db.executemany("INSERT INTO threads VALUES (?,?,?,?,?,?,?)", [
            ("parent", str(self.root), None, None, None, 100, 0),
            ("child", str(self.work), "worker", "/root/teste", str(self.session), 300, 0)])
        self.db.commit()
        self.event("task_started")
        patches = [patch.dict(os.environ, {"CODEX_HOME": str(self.home), "CLAUDE_CONFIG_DIR": str(self.home)}),
                   patch.object(native.shutil, "which", return_value=sys.executable),
                   patch.object(native.subprocess, "run")]
        for mock in patches:
            self.run_cli = mock.start()
            self.addCleanup(mock.stop)
        self.claude = dict(kind="background", id="abcdefgh", sessionId="session1",
                           state="done", status="idle", startedAt=100000, updatedAt=120000,
                           cwd=str(self.root), name="sensitive title", prompt="sensitive goal")
        self.run_cli.return_value.stdout = json.dumps([self.claude])

    def event(self, kind):
        with self.session.open("a") as f:
            print(json.dumps(dict(type="event_msg", timestamp="2026-01-01T10:00:00.000Z",
                                  payload={"type": kind, "message": "sensitive output"})), file=f)

    def scan(self, excluded=()):
        return native.discover(self.root, [self.work, self.work], set(excluded))

    def test_open_edge_is_not_a_running_turn(self):
        for marker, state in (("task_complete", "done"), ("task_started", "working"),
                              ("turn_aborted", "idle"), ("turn_failed", "error")):
            self.event(marker)
            rows, warnings = self.scan()
            self.assertFalse(warnings)
            self.assertEqual(rows[0]["task"], "teste")
            self.assertEqual(rows[0]["state"], state)
            self.assertEqual(rows[1]["state"], "done")
            self.assertEqual(rows[1]["timestamp"], 120)
            self.assertNotIn("sensitive", json.dumps(rows))

    def test_narrow_scope_and_exact_provider_identity(self):
        self.run_cli.return_value.stdout = json.dumps([
            self.claude, self.claude, dict(self.claude, sessionId="other", kind="interactive"),
            dict(self.claude, sessionId="another", cwd=str(self.root)+"-other")])
        rows, _ = self.scan()
        self.assertEqual([r["native_id"] for r in rows], ["child", "session1"])
        self.assertEqual(self.run_cli.call_count, 2)
        for call, path in zip(self.run_cli.call_args_list, [self.root, self.work]):
            self.assertEqual(call.args[0][-2:], ["--cwd", str(path)])
            self.assertLessEqual(call.kwargs["timeout"], 2)
        self.assertEqual(self.scan(["session1", "child"])[0], [])
        self.assertEqual(self.scan(["abcdefgh", "child"])[0], [])
        self.assertEqual(native.discover(self.root, [], {"session1"})[0], [])
        self.db.execute("UPDATE threads SET cwd='elsewhere' WHERE id='parent'")
        self.db.commit()
        self.assertEqual(self.scan(["session1"])[0], [])

    def test_failures_are_scoped_and_sanitized(self):
        self.run_cli.side_effect = subprocess.TimeoutExpired("sensitive", 1)
        rows, warnings = self.scan()
        self.assertEqual([r["provider"] for r in rows], ["codex"])
        self.assertEqual(warnings, ["Claude inventory unavailable"])
        self.run_cli.side_effect = None
        self.db.execute("DROP TABLE thread_spawn_edges")
        self.db.commit()
        rows, warnings = self.scan()
        self.assertEqual([r["provider"] for r in rows], ["claude"])
        self.assertEqual(warnings, ["Codex inventory unavailable"])

    def test_untrusted_rollouts_are_not_followed(self):
        other = self.home / "outside.jsonl"
        self.session.rename(other)
        self.session.symlink_to(other)
        rows, warnings = self.scan()
        self.assertEqual(rows[0]["state"], "unknown")
        self.assertIn("Codex turn data incomplete", warnings)
        self.session.unlink()
        self.session.write_bytes(b"malformed\n")
        self.event("task_complete")
        with self.session.open("ab") as f:
            f.write(b'{"type":"event_msg"')
        self.assertEqual(self.scan()[0][0]["state"], "done")
        with self.session.open("ab") as f:
            f.write(b"x"*native.TAIL_BYTES)
        self.assertEqual(self.scan()[0][0]["state"], "done")

    def test_long_turn_and_stale_marker(self):
        self.event("task_started")
        with self.session.open("a") as out:
            out.write("x" * (native.TAIL_BYTES * 2) + "\n")
        self.assertEqual(self.scan()[0][0]["state"], "working")
        with self.session.open("a") as out:
            out.write("x" * (native.TAIL_BYTES * 2) + "\n")
        self.assertEqual(self.scan()[0][0]["state"], "working")
        os.utime(self.session, (1, 1))
        self.assertEqual(self.scan()[0][0]["state"], "unknown")
        self.event("task_complete")
        self.assertEqual(self.scan()[0][0]["state"], "done")

    def test_one_invalid_record_does_not_hide_other_agents(self):
        self.run_cli.return_value.stdout = json.dumps([{}, self.claude])
        result, warnings = self.scan()
        self.assertTrue(warnings)
        self.assertIn("session1",[a["native_id"] for a in result])

    def test_worktree_scan_rotates_after_timeout(self):
        import types
        executed = []
        def run(argv, **kwargs):
            executed.append(argv[-1])
            return types.SimpleNamespace(stdout="[]")
        self.run_cli.side_effect = run
        for _ in range(2):
            with patch.object(native.time, "monotonic", side_effect=[0, 0, 1, 4]):
                list(native._claude(["root", "work1", "work2"], set(), set()))
        self.assertEqual(executed, ["root", "work1", "root", "work2"])

    def test_worktree_discovery_and_schema_fallback(self):
        self.run_cli.return_value.stdout = json.dumps([
            dict(self.claude, cwd=str(self.work), state="running")])
        self.assertEqual(self.scan(["child"])[0][0]["state"], "working")
        self.run_cli.return_value.stdout = '{"sensitive": "data"}'
        self.assertEqual(self.scan(["child"]), ([], ["Claude inventory unavailable"]))

    def test_closed_edge_never_counts_as_running(self):
        self.db.execute("UPDATE thread_spawn_edges SET status='closed'")
        self.db.commit()
        rows, warnings = self.scan()
        self.assertEqual(rows[0]["state"], "unknown")
        self.assertTrue(warnings)

    def test_provider_fallback_from_noninteractive_rex_path(self):
        exe = self.home / ".local/bin/claude"
        exe.parent.mkdir(parents=True)
        exe.touch()
        with patch.object(native.shutil, "which", return_value=None), patch.object(Path, "home", return_value=self.home):
            self.scan()
        self.assertEqual(self.run_cli.call_args.args[0][0], str(exe))


if __name__ == "__main__":
    unittest.main()
