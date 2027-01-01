"""Freeze the stored tasks and offline status JSON of Rex Flow v0.2.0.

Provenance: STORED and NOTES come from tag v0.2.0 (commit facdec96dbfe), whose own CLI ran spawn, followup,
handoff, review and parallel in a disposable repository with simulated Rex terminals. Only the paths were
replaced, by $STATE and $REPO. IDs, commits and digests belong to that repository. The tests need no tag.
Edit the frozen values only for a deliberate compatibility break. Added fields need no change here."""
import hashlib
import json
import os
from pathlib import Path
from string import Template
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_flow  # Import the module. A FlowTest name here would make unittest run its tests again.

flow = test_flow.flow

# auth: the follow-up was interrupted before its receipt check, then a handoff was requested.
# api: the follow-up on the review was typed, but its receipt was never confirmed.
STORED = r'''{
"tasks": {
 "auth": {
  "id": "auth", "agent": "claude", "goal": "Repair sign in", "after": [], "state": "dispatched",
  "attempts": [{
   "agent": "claude", "role": "worker", "cwd": "$STATE/auth/code", "output": "$STATE/auth/notes/handoff.md",
   "pstack": null, "started": 1798757494,
   "decision": {"mode": "fresh", "source": null, "reason": "No clear match among available workers."},
   "session_id": "18c65551-4234-4d10-a26a-aa07012595b7",
   "launch_id": "9ce9ac97feef490084516c1c838d1145", "rex_session": "original-pane", "launch_mode": "background",
   "label": "RF auth worker 9ce9ac97feef490084516c1c838d1145 · close stops agent",
   "exit_file": "$STATE/auth/notes/.rex-exit-9ce9ac97feef490084516c1c838d1145",
   "requested_permissions": "default", "block": "pane-0",
   "followups": [{
    "id": "3ad031da5dc540f385097827f1fdf4c0", "number": 1, "state": "reserved", "at": 1798757764,
    "digest": "c7ca23165cf55d08a4a19feb3f3a981e78290b5bdbd60530ceae18a6910df1ff",
    "message": "Rex follow-up 1 · auth: read $STATE/auth/notes/followup-1.md. Address it on rex/auth in this checkout, verify, commit your own work, then rewrite $STATE/auth/notes/handoff.md with first line READY and the new full git rev-parse HEAD, followed by checks and outcomes.",
    "files": {"followup-1.md": "33ddbc411ab631a6ca542cd3544a7a2d27aadf2cbcf8b1d9a6de7cc9bde75b97"}}]}],
  "launch_mode": "background", "base": "5a6c71e15de0b91c33723fe199ab3a27aecad948", "branch": "rex/auth",
  "decision": {"mode": "fresh", "source": null, "reason": "No clear match among available workers."},
  "pending_handoff": {"to": "codex", "note": "Test offline."}},
 "api": {
  "id": "api", "agent": "codex", "goal": "Add endpoint", "after": [], "state": "reviewing",
  "attempts": [{
   "agent": "codex", "role": "worker", "cwd": "$STATE/api/code", "output": "$STATE/api/notes/handoff.md",
   "pstack": null, "started": 1798757584,
   "decision": {"mode": "fresh", "source": null, "reason": "No clear match among available workers."},
   "launch_id": "d973b5aed50c4eea846da305c5f4f505", "rex_session": "original-pane", "launch_mode": "background",
   "label": "RF api worker d973b5aed50c4eea846da305c5f4f505 · close stops agent",
   "exit_file": "$STATE/api/notes/.rex-exit-d973b5aed50c4eea846da305c5f4f505",
   "requested_permissions": "default", "block": "pane-1",
   "followups": [{
    "id": "a98885359dda41948fd4f331226144d7", "number": 1, "state": "ambiguous", "at": 1798757764,
    "digest": "8ee80f315e1a71b55331fe8d9f0f5bea1fa493b9418fc311e7adddcbd06c70bf",
    "message": "Rex follow-up 1 · api: read $STATE/api/notes/followup-1-review.md. Address it on rex/api in this checkout, verify, commit your own work, then rewrite $STATE/api/notes/handoff.md with first line READY and the new full git rev-parse HEAD, followed by checks and outcomes.",
    "files": {"followup-1-review.md": "0f9985ef09b4e54b8c6c52ca452a331f4bebc83b57301daeee8f698d12f19ed5"}}]}, {
   "agent": "claude", "role": "reviewer", "cwd": "$STATE/api/review-2-nmbaewi6/code",
   "output": "$STATE/api/review-2-nmbaewi6/notes/review.md", "pstack": null, "started": 1798757674,
   "review_sha": "9a167ffcffc075806a42de9b93f4ab2361db6eb9",
   "handoff_sha256": "ace9ccca703a09b3758fa2b7c289f249abc0d9ce40f6c326b7da02e70cb8d6bf",
   "launch_id": "a1d152c401a74b34bc60229693e9f242", "rex_session": "original-pane", "launch_mode": "background",
   "label": "RF api reviewer a1d152c401a74b34bc60229693e9f242 · close stops agent",
   "exit_file": "$STATE/api/review-2-nmbaewi6/notes/.rex-exit-a1d152c401a74b34bc60229693e9f242",
   "requested_permissions": "default", "block": "pane-2"}],
  "launch_mode": "background", "base": "5a6c71e15de0b91c33723fe199ab3a27aecad948", "branch": "rex/api",
  "decision": {"mode": "fresh", "source": null, "reason": "No clear match among available workers."},
  "review": {
   "sha": "9a167ffcffc075806a42de9b93f4ab2361db6eb9", "file": "$STATE/api/review-2-nmbaewi6/notes/review.md",
   "agent": "claude", "handoff_sha256": "ace9ccca703a09b3758fa2b7c289f249abc0d9ce40f6c326b7da02e70cb8d6bf"}},
 "docs": {
  "id": "docs", "agent": "codex", "goal": "Describe the endpoint", "after": ["api"], "state": "queued",
  "attempts": [], "launch_mode": "background"}},
"councils": {}, "root": "$REPO", "branch": "main", "memory_root": "$REPO"
}
'''
REVIEW = "CHANGES 9a167ffcffc075806a42de9b93f4ab2361db6eb9"
NOTES = {
    "auth/notes/followup-1.md": "Cover expired tokens.\n",
    "api/notes/handoff.md": "READY 9a167ffcffc075806a42de9b93f4ab2361db6eb9\nPassed checks.",
    "api/notes/followup-1-review.md": REVIEW + "\nFindings and checks.",
    "api/review-2-nmbaewi6/notes/review.md": REVIEW + "\nFindings and checks.",
}
# What offline status adds to each stored task.
REPORTED = {
    "auth": dict(pane="unknown", waiting=[], evidence="", exit_code=None, requested_permissions="default",
                 provider="claude"),
    "api": dict(pane="unknown", waiting=[], evidence=REVIEW, exit_code=None, requested_permissions="default",
                provider="claude"),
    "docs": dict(pane="unknown", waiting=["api"], evidence="", exit_code=None, requested_permissions=None,
                 provider="codex"),
}


def frozen_part(actual, frozen):
    """Drop fields the frozen value does not have, at any depth, so only lost or changed ones differ."""
    if isinstance(actual, dict) and isinstance(frozen, dict):
        return {key: frozen_part(actual[key], value) for key, value in frozen.items() if key in actual}
    if isinstance(actual, list) and isinstance(frozen, list) and len(actual) == len(frozen):
        return [frozen_part(*pair) for pair in zip(actual, frozen)]
    return actual


class CompatibilityTest(unittest.TestCase):
    rex, cli, commit = test_flow.FlowTest.rex, test_flow.FlowTest.cli, test_flow.FlowTest.commit

    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for key in [key for key in os.environ if key.startswith("GIT_")]:
            del os.environ[key]
        test_flow.FlowTest.setUp(self)
        key = hashlib.sha256(os.fsencode(self.repo / ".git")).hexdigest()[:16]
        self.state = self.base / "local data/rex-flow" / key
        for name, text in NOTES.items():
            path = self.state / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        paths = dict(STATE=self.state, REPO=self.repo)
        self.stored = Template(STORED).substitute({key: json.dumps(str(path))[1:-1] for key, path in paths.items()})
        (self.state / "status.json").write_text(self.stored)

    def files(self):
        return {str(path): path.read_bytes() for path in self.base.rglob("*")
                if path.is_file() and path.name != ".lock" and ".git" not in path.parts}

    def test_offline_status_json_keeps_every_v0_2_0_field(self):
        stored = json.loads(self.stored)
        expected = dict(stored, tasks=[dict(task, **REPORTED[name]) for name, task in stored["tasks"].items()],
                        councils=[], skills={}, configured_permissions="default", directory=str(self.state),
                        warning=None)
        status = json.loads(self.cli("status", "--offline", "--json"))
        self.assertEqual(frozen_part(status, expected), expected)
        flow.rex.assert_not_called()

    def test_inspection_neither_replays_nor_releases_nor_loses_pending_work(self):
        before = self.files()
        idle = {"pane-0": ("claude", "claude-code"), "pane-1": ("codex", "codex"), "pane-2": ("claude", "claude-code")}
        self.status = {pane: [dict(app=app, state="idle")] for pane, (_, app) in idle.items()}
        # Idle terminals invite a resend or a receipt. Closed ones are what a pending handoff waits for.
        for tabs in ({pane: (cli,) for pane, (cli, _) in idle.items()}, {}):
            with self.subTest(terminals=list(tabs)):
                self.tabs = dict(tabs)
                self.assertIn("handoff pending → codex", self.cli("status", "--offline"))
                for words in ("status --offline --json", "status", "status --json", "agents --offline --json",
                              "agents --json", "monitor --json", "show auth", "show api"):
                    self.cli(*words.split())
                    self.assertEqual(self.files(), before, words)
                self.assertEqual((self.typed, self.shown, self.tabs), ([], [], tabs))
                # Each of the two reservations still holds one of the 16 slots.
                self.assertEqual(flow.Project().free_slots(), 14)
                for task in ("auth", "api"):
                    with self.assertRaisesRegex(flow.Error, "no confirmed receipt"):
                        self.cli("followup", task, "--note", "Another.")
                with self.assertRaisesRegex(flow.Error, "Finish the pending handoff"):
                    self.cli("resume", "auth")
                self.assertEqual(self.files(), before)
