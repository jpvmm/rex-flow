"""Install the skill bundle without the repository docs and read it back as a coordinator does."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rex-orchestrator/scripts"))
import flow

# Each rule lists terms one installed paragraph or bullet must state together.
RULES = (
    ("plan", "verification"), ("native", "simplest"), ("brief", "references", "acceptance"),
    ("already named", "label", "tabs"), ("one owner", "capacity"), ("different model and harness", "prices"),
    ("push", "publish", "trust", "transfer", "explicit authorization"), ("transfer", "user asks", "authorizes"),
    ("merging", "explicit", "stopping"), ("flow-permissions", "unchanged"), ("session label", "existing terminals"),
    ("questions", "plans", "decisions", "read-only", "without editing"), ("done", "direct work"),
    ("independent review", "different model and harness", "self-review", "never"),
    ("direct or solo", "gap"), ("requires independent review", "delegate", "from the start"),
    ("replacements", "three", "fourth"), ("limit", "`review`", "replacement", "`show id`", "status"),
    ("third round", "reproducer", "rationale", "not approval"), ("resume", "confirmed closed"),
    ("cancel", "never send", "empty"),
    ("leave completed attempts open", "do not ask", "housekeeping"),
    ("stop id --confirm launch_id", "explicit user request", "that attempt"),
    ("rex_flow_finite=1", "trusted", "already authorized", "permissions and trust", "never retry a launch automatically"),
    ("resume id --isolated", "ready", "verified changes", "quiet", "review count"),
    ("isolated path when eligible", "unconfirmed", "never resend", "clear a draft"),
    ("economical", "reviewer", "different model and harness", "explicit"),
    ("`doctor`", "flow-models.json", "worker", "reviewer", "coordinator", "council", "effort"),
    ("mismatch", "before", "dispatch"), ("requested_model", "requested_effort", "not proof", "provider name"),
    ("invalid", "error", "never", "fall back"), ("edit", "flow-models.json", "only", "asks"),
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
        paragraphs = output.lower().splitlines()
        for terms in RULES:
            self.assertTrue(any(all(term in line for term in terms) for line in paragraphs), terms)
        self.assertIn("Unchanged", self.run_flow(launcher, "refresh", "--since", revision))
        with (self.bundle / "rex-orchestrator/SKILL.md").open("a") as skill:
            skill.write("\nNewly installed rule.\n")
        self.assertIn("Newly installed rule.", self.run_flow(launcher, "refresh", "--since", revision))

    def test_skills_need_no_repository_files_and_their_commands_parse(self):
        actions = next(a for a in flow.parser()._actions if a.dest == "action").choices
        options = set(re.findall(r"\"(--[\w-]+)\"", "".join(
            p.read_text() for p in (ROOT / "rex-orchestrator/scripts").glob("*.py"))))
        values = {"ID": "x", "BLOCK": "b", "LAUNCH_ID": "l", "FILE": "f", "REVISION": "r", "PATH": "p",
                  "SECTION": "decisions", "PROVIDER": "codex", "COMMAND": "status", "...": "text"}
        skills = [ROOT / "rex-orchestrator/SKILL.md", *ROOT.glob("shortcuts/*/SKILL.md")]
        self.assertEqual(len(skills), 1 + len(flow.ALIASES))
        parsed = 0
        for path in skills:
            text = path.read_text()
            self.assertNotRegex(text, r"\]\(|\bdocs/|\.md#", path)
            for span in re.findall(r"`([^`\n]+)`", text):
                for option in re.findall(r"--[a-z][a-z-]*", span):
                    self.assertIn(option, options | {"--help"}, f"{path}: {option}")
                words = shlex.split(span.removeprefix("rex-flow "))
                # A bare command name is prose. With arguments, the real parser must accept it.
                if len(words) < 2 or words[0] not in actions:
                    continue
                argv = [values.get(w, w.split("|")[0]) for w in words]
                with self.subTest(command=span), contextlib.redirect_stderr(io.StringIO()):
                    flow.parser().parse_args(argv)
                    parsed += 1
        self.assertGreater(parsed, 10)

    def test_model_guide_is_linked_and_its_example_fits_the_contract(self):
        self.assertIn("](docs/models.md)", (ROOT / "README.md").read_text())
        examples = re.findall(r"```json\n(.*?)```", (ROOT / "docs/models.md").read_text(), re.S)
        self.assertEqual(len(examples), 1)
        config = json.loads(examples[0])
        self.assertTrue(config)
        self.assertLessEqual(set(config), {"codex", "claude"})
        for roles in config.values():
            self.assertLessEqual(set(roles), {"worker", "reviewer", "coordinator", "council"})
            for choice in roles.values():
                self.assertLessEqual(set(choice), {"model", "effort"})
                self.assertRegex(choice["model"], r"^your-[a-z-]+-id$")
                self.assertIn(choice.get("effort", "low"), ("low", "medium", "high"))

    def test_shortcuts_point_at_guidance_the_coordinator_skill_has(self):
        skill = (ROOT / "rex-orchestrator/SKILL.md").read_text()
        for path in ROOT.glob("shortcuts/*/SKILL.md"):
            for name in re.findall(r"\*\*([^*]+)\*\*", path.read_text()):
                self.assertRegex(skill, rf"(?im)^## {name}\b|\*\*{name}\*\*", f"{path}: {name}")

    def test_installed_resume_shortcut_preserves_completed_attempts_and_unconfirmed_sends(self):
        self.run_flow(self.bundle / "rex-orchestrator/scripts/flow.py", "setup")
        for provider in (".agents", ".claude"):
            shortcut = (self.home / provider / "skills/rex-resume/SKILL.md").read_text().lower()
            self.assertIn("prefer `resume id --isolated`", shortcut)
            self.assertIn("leave completed terminals open", shortcut)
            self.assertIn("explicitly requests stopping that attempt", shortcut)
            self.assertIn("never retry an uncertain send, even after `--cancel`", shortcut)


if __name__ == "__main__":
    unittest.main()
