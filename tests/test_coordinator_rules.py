"""Install the skill bundle without the repository docs and read it back as a coordinator does."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rex-orchestrator/scripts"))
import flow

RULES = (
    "with its verification", "Check native features first", "Brief every role", "one owner per path",
    "different model and harness", "Never guess prices", "Batch real high-risk decisions",
    "including direct work", "replacements included", "Never start a fourth automatically",
    "By the third round", "That is not approval", "confirmed closed", "never depend on it",
    "Preserve the session label", "Only on an explicit integration request",
    "only on an explicit user request", "flow-permissions` unchanged",
)


class InstalledCoordinatorRulesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.bundle = base / "bundle"
        for part in ("rex-orchestrator", "shortcuts"):
            shutil.copytree(ROOT / part, self.bundle / part,
                            ignore=shutil.ignore_patterns("__pycache__"))
        self.home = base / "home"
        self.home.mkdir()
        self.outside = base / "elsewhere"
        self.outside.mkdir()

    def run_flow(self, launcher, *args):
        env = dict(os.environ, HOME=str(self.home), GIT_CEILING_DIRECTORIES=str(self.outside.parent),
                   PYTHONDONTWRITEBYTECODE="1")
        env.pop("CLAUDE_CONFIG_DIR", None)
        return subprocess.run([sys.executable, str(launcher), *args], cwd=self.outside, env=env,
                              check=True, capture_output=True, text=True).stdout

    def test_installed_refresh_delivers_rules_and_later_edits(self):
        self.run_flow(self.bundle / "rex-orchestrator/scripts/flow.py", "setup")
        launcher = self.home / ".local/bin/rex-flow"
        output = self.run_flow(launcher, "refresh")
        revision = output.split()[3]
        for rule in RULES:
            self.assertIn(rule, output)
        self.assertIn("Unchanged", self.run_flow(launcher, "refresh", "--since", revision))
        with (self.bundle / "rex-orchestrator/SKILL.md").open("a") as skill:
            skill.write("\nNewly installed rule.\n")
        self.assertIn("Newly installed rule.", self.run_flow(launcher, "refresh", "--since", revision))

    def test_skills_need_no_repository_files_and_name_real_commands(self):
        commands = set(re.findall(r"add_parser\(\"([\w-]+)\"", Path(flow.__file__).read_text()))
        commands |= {"review", "resume", "handoff", "merge", "show", "logs", "attach", "detach", "stop"}
        options = set(re.findall(r"\"(--[\w-]+)\"", "".join(
            p.read_text() for p in (ROOT / "rex-orchestrator/scripts").glob("*.py"))))
        skills = [ROOT / "rex-orchestrator/SKILL.md", *ROOT.glob("shortcuts/*/SKILL.md")]
        self.assertEqual(len(skills), 1 + len(flow.ALIASES))
        for path in skills:
            text = path.read_text()
            self.assertNotRegex(text, r"\]\(|\bdocs/|\.md#", path)
            for name in re.findall(r"`rex-flow ([\w-]+)", text):
                self.assertIn(name, commands, path)
            for option in re.findall(r"--[a-z][a-z-]*", " ".join(re.findall(r"`[^`\n]*`", text))):
                self.assertIn(option, options | {"--help"}, f"{path}: {option}")

    def test_shortcuts_point_at_guidance_the_coordinator_skill_has(self):
        skill = (ROOT / "rex-orchestrator/SKILL.md").read_text()
        for path in ROOT.glob("shortcuts/*/SKILL.md"):
            for name in re.findall(r"\*\*([^*]+)\*\*", path.read_text()):
                self.assertRegex(skill, rf"(?im)^## {name}\b|\*\*{name}\*\*", f"{path}: {name}")


if __name__ == "__main__":
    unittest.main()
