"""Install a copy of the real bundle and run it as a user would, in separate processes.

test_flow.py covers setup and refresh logic in process with a simulated Rex. These checks import
nothing from the bundle, so they also cover the shebang, executable bit, links and real HOME lookup.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SHORTCUTS = ("rex-auto", "rex-merge", "rex-parallel", "rex-resume", "rex-review", "rex-spawn", "rex-status")
LINKS = {".local/bin/rex-flow": "rex-orchestrator/scripts/flow.py"}
for provider in (".agents", ".claude"):
    LINKS[f"{provider}/skills/rex-orchestrator"] = "rex-orchestrator"
    LINKS.update({f"{provider}/skills/{name}": f"shortcuts/{name}" for name in SHORTCUTS})


def snapshot(root):
    """Map every path to its mode and its link target or contents, without following links."""
    return {str(path.relative_to(root)): (
        path.lstat().st_mode,
        os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None,
    ) for path in root.rglob("*")}


class InstallationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.source = self.base / "my downloads" / "rex flow copy"
        for name in ("rex-orchestrator", "shortcuts"):
            shutil.copytree(ROOT / name, self.source / name, ignore=shutil.ignore_patterns("__pycache__"))
        self.script = self.source / "rex-orchestrator/scripts/flow.py"
        self.home = self.base / "home"
        self.elsewhere = self.base / "elsewhere"
        self.bin = self.base / "bin"
        for path in (self.home, self.elsewhere, self.bin):
            path.mkdir()
        # The only commands on PATH, so no installed provider, Rex or npx can start.
        (self.bin / "python3").symlink_to(sys.executable)
        (self.bin / "git").symlink_to(shutil.which("git"))

    def run_command(self, *args):
        # Apple's Python caches bytecode under HOME, which would hide what setup itself adds.
        # A TMPDIR inside a checkout would make refresh report that project's memory.
        env = {"HOME": str(self.home), "PATH": str(self.bin), "PYTHONDONTWRITEBYTECODE": "1",
               "GIT_CEILING_DIRECTORIES": str(self.base)}
        return subprocess.run([str(arg) for arg in args], cwd=self.elsewhere, encoding="utf-8", env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)

    def succeed(self, *args):
        result = self.run_command(*args)
        self.assertEqual((result.returncode, result.stderr), (0, ""), result.stdout)
        return result.stdout

    def setup_bundle(self):
        return self.succeed("python3", self.script, "setup")

    def write(self, name, text):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_setup_links_both_providers_and_launcher_refreshes_from_elsewhere(self):
        self.setup_bundle()
        links = {str(path.relative_to(self.home)): path.resolve()
                 for path in self.home.rglob("*") if not path.is_dir() or path.is_symlink()}
        self.assertEqual(links, {name: self.source / target for name, target in LINKS.items()})

        launcher = self.home / ".local/bin/rex-flow"
        output = self.succeed(launcher, "refresh")
        for skill in ("rex-orchestrator", *(f"shortcuts/{name}" for name in SHORTCUTS)):
            self.assertIn((self.source / skill / "SKILL.md").read_text(encoding="utf-8"), output)
        revision = output.splitlines()[0].split()[-1]
        self.assertEqual(self.succeed(launcher, "refresh", "--since", revision).splitlines(), [
            f"Rex Flow skills {revision}", "Unchanged. This revision covers only the installed skills."])

    def test_downloaded_source_without_executable_bit(self):
        self.script.chmod(0o644)
        self.setup_bundle()
        self.assertIn("End of Rex Flow skills", self.succeed(self.home / ".local/bin/rex-flow", "refresh"))

    def test_repeat_setup_preserves_user_files(self):
        self.write(".config/rex/flow-permissions", "bypass\n")
        self.write(".config/rex/init.lua", "-- my shortcuts\n")
        self.write(".local/bin/my-tool", "my tool\n")
        for provider in (".agents", ".claude"):
            self.write(f"{provider}/skills/my-skill/SKILL.md", "my skill\n")
        before = snapshot(self.home)
        self.setup_bundle()
        installed = snapshot(self.home)
        self.assertEqual({name: installed.get(name) for name in before}, before)
        self.assertEqual(installed.keys() - before.keys(), LINKS.keys())
        self.setup_bundle()
        self.assertEqual(snapshot(self.home), installed)

    def test_setup_refuses_conflicts_without_changing_home(self):
        other = self.base / "other skill"
        other.mkdir()
        # The moved clone leaves a dangling link, which Path.exists() reports as absent.
        for name, target in ((".local/bin/rex-flow", None), (".claude/skills/rex-status", other),
                             (".agents/skills/rex-auto", self.base / "moved clone")):
            with self.subTest(name=name):
                self.home = self.base / f"home {Path(name).name}"
                if target is None:
                    self.write(name, "my own launcher\n")
                else:
                    (self.home / name).parent.mkdir(parents=True)
                    (self.home / name).symlink_to(target)
                before = snapshot(self.home)
                result = self.run_command("python3", self.script, "setup")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"Will not replace an existing file: {self.home / name}", result.stderr)
                self.assertEqual(snapshot(self.home), before)


if __name__ == "__main__":
    unittest.main()
