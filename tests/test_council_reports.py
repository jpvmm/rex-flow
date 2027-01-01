import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import test_flow


class CouncilReportTest(unittest.TestCase):
    setUp = test_flow.FlowTest.setUp
    rex = test_flow.FlowTest.rex
    cli = test_flow.FlowTest.cli
    commit = test_flow.FlowTest.commit
    settle = test_flow.FlowTest.settle
    reviewed = test_flow.FlowTest.reviewed

    def start(self):
        """An approved task next to a council whose four members reported. Return the critic's marker and report."""
        self.sha, _ = self.reviewed("healthy", "APPROVED")
        self.cli("council", "start", "design", "Which design?")
        record = test_flow.flow.Project().councils["design"]
        for role, runs in record["members"].items():
            Path(runs[-1]["output"]).write_text(f"COMPLETE {record['base']}\nAdvice from {role}.")
        return f"COMPLETE {record['base']}".encode(), Path(record["members"]["critic"][-1]["output"])

    def assert_incomplete(self, refusal, pending=("critic",)):
        for mode, pane in ((), "closed"), (("--offline",), "unknown"):
            status = json.loads(self.cli("status", "--json", *mode))
            self.assertEqual(status["councils"][0]["ready"],
                             [role for role in ("architect", "critic", "security", "simplifier") if role not in pending])
            self.assertEqual(status["councils"][0]["pending"], list(pending))
            self.assertEqual(status["councils"][0]["panes"]["critic"], pane)
            self.assertEqual(status["councils"][0]["state"], "waiting")
            self.assertEqual(status["tasks"][0]["evidence"], f"APPROVED {self.sha}")
        for operation in "collect", "conclude":
            with patch.object(sys, "stdin", io.StringIO("Proposal")):
                with self.assertRaisesRegex((OSError, ValueError), refusal):
                    self.cli("council", operation, "design")
        self.assertFalse((self.repo / ".rex/councils/design").exists())

    def test_invalid_report_is_isolated_in_status_and_refused_everywhere_else(self):
        _, report = self.start()
        self.cli("council", "collect", "design")
        self.tabs.clear()
        before = test_flow.flow.Project().councils
        architect = Path(before["design"]["members"]["architect"][-1]["output"])
        valid = report.rename(report.with_name("elsewhere.md"))
        cases = {
            "invalid UTF-8": (lambda: report.write_bytes(valid.read_bytes() + b"\xff"), "Expected UTF-8"),
            "unreadable": (lambda: os.close(os.open(report, os.O_CREAT, 0)), "Permission denied"),
            "link to a valid report": (lambda: report.symlink_to(valid), "Expected a regular local file"),
            "dangling link": (lambda: report.symlink_to("absent.md"), "Expected a regular local file"),
            "hard link outside the council": (lambda: os.link(valid, report), "Expected a single hard link"),
            "hard link shared by two roles": (lambda: os.link(architect, report), "Expected a single hard link"),
            "directory": (report.mkdir, "Expected a regular local file"),
            "FIFO": (lambda: os.mkfifo(report), "Expected a regular local file"),
        }
        if os.geteuid() == 0:
            del cases["unreadable"]
        for name, (create, refusal) in cases.items():
            with self.subTest(name):
                create()
                try:
                    self.assert_incomplete(
                        refusal, ("architect", "critic") if name == "hard link shared by two roles" else ("critic",))
                    for checked in (), ("--checked",):
                        with self.assertRaisesRegex((OSError, ValueError), refusal):
                            self.cli("council", "continue", "design", *checked)
                    self.assertEqual(self.tabs, {})
                    self.assertEqual(test_flow.flow.Project().councils, before)
                finally:
                    report.rmdir() if name == "directory" else report.unlink()

    def test_missing_report_is_retried_once_its_terminal_closes(self):
        _, report = self.start()
        self.tabs.clear()
        report.unlink()
        self.assert_incomplete("Missing completed critic report")
        self.cli("council", "continue", "design")
        self.assertEqual(len(self.tabs), 1)
        members = test_flow.flow.Project().councils["design"]["members"]
        self.assertEqual({role: len(runs) for role, runs in members.items()},
                         {"architect": 1, "critic": 2, "security": 1, "simplifier": 1})

    def test_valid_utf8_with_crlf_is_collected_and_concluded(self):
        marker, report = self.start()
        report.write_bytes(marker + "\r\nRisco médio.\r\n→ Adiar.\r\n".encode())
        self.assertIn("## Critic (claude)\n\nRisco médio.\n→ Adiar.\n\n##", self.cli("council", "collect", "design"))
        with patch.object(sys, "stdin", io.StringIO("Proposal")):
            proposal = Path(self.cli("council", "conclude", "design").strip())
        self.assertIn("Proposal", proposal.read_text())


if __name__ == "__main__":
    unittest.main()
