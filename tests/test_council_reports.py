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

    def assert_only_critic_incomplete(self):
        for mode in ((), ("--offline",)):
            with self.subTest(mode=mode):
                status = json.loads(self.cli("status", "--json", *mode))
                self.assertEqual(status["councils"][0]["ready"], ["architect", "security", "simplifier"])
                self.assertEqual(status["councils"][0]["pending"], ["critic"])
                self.assertEqual(status["councils"][0]["state"], "waiting")
                self.assertEqual(status["tasks"][0]["evidence"], f"APPROVED {self.sha}")
        with self.assertRaisesRegex(ValueError, "Missing completed critic report"):
            self.cli("council", "collect", "design")
        with patch.object(sys, "stdin", io.StringIO("Proposal")):
            with self.assertRaisesRegex(ValueError, "Missing completed critic report"):
                self.cli("council", "conclude", "design")
        self.assertFalse((self.repo / ".rex/councils/design").exists())

    def test_invalid_utf8_after_valid_marker_leaves_only_that_role_incomplete(self):
        marker, report = self.start()
        self.cli("council", "collect", "design")
        report.write_bytes(marker + b"\nRisks \xff.")
        self.assert_only_critic_incomplete()

    @unittest.skipIf(os.geteuid() == 0, "root can read any file")
    def test_unreadable_report_leaves_only_that_role_incomplete(self):
        _, report = self.start()
        self.cli("council", "collect", "design")
        report.chmod(0)
        self.assert_only_critic_incomplete()

    def test_valid_utf8_with_crlf_is_collected_and_concluded(self):
        marker, report = self.start()
        report.write_bytes(marker + "\r\nRisco médio.\r\n→ Adiar.\r\n".encode())
        self.assertIn("## Critic (claude)\n\nRisco médio.\n→ Adiar.\n\n##", self.cli("council", "collect", "design"))
        with patch.object(sys, "stdin", io.StringIO("Proposal")):
            proposal = Path(self.cli("council", "conclude", "design").strip())
        self.assertIn("Proposal", proposal.read_text())

    def test_linked_report_is_still_refused(self):
        _, report = self.start()
        report.rename(report.with_name("elsewhere.md"))
        report.symlink_to("elsewhere.md")
        with self.assertRaisesRegex(ValueError, "Expected a regular local file"):
            self.cli("council", "collect", "design")


if __name__ == "__main__":
    unittest.main()
