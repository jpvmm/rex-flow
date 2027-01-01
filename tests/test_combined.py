import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "scripts/test-combined.py"


class CombinedTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="combined test ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.repo = self.home / "source checkout"
        self.tmp = self.home / "temp space"
        self.repo.mkdir()
        self.tmp.mkdir()
        self.env = dict(PATH=os.environ["PATH"], HOME=str(self.home), TMPDIR=str(self.tmp),
                        GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="")
        self.git("init", "--template=", "-b", "main")
        self.base = self.commit("shared file", "base")

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", *args],
            env=self.env, cwd=self.repo, text=True,
        ).strip()

    def commit(self, name, content):
        (self.repo / name).write_text(content)
        self.git("add", name)
        self.git("commit", "-q", "-m", content)
        return self.git("rev-parse", "HEAD")

    def invoke(self, *argv, code=0, cwd=None, **extra_env):
        result = subprocess.run([sys.executable, "-B", TOOL, *argv], cwd=cwd or self.repo,
                                env={**self.env, **extra_env}, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
        self.assertEqual(list(self.tmp.iterdir()), [])
        return result

    def test_pass_alone_fail_together(self):
        self.git("checkout", "-qb", "left")
        left = self.commit("one", "left")
        self.git("checkout", "-qb", "right", "main")
        right = self.commit("two", "right")
        check = """
from pathlib import Path
import subprocess, sys
print(subprocess.check_output(['git', 'rev-parse', 'HEAD^{tree}'], text=True).strip())
if Path('one').exists() and Path('two').exists():
    print(subprocess.check_output(['git', 'rev-parse', 'HEAD^1^2', 'HEAD^2'], text=True).strip())
    sys.exit(17)
"""
        for branch in ("left", "right"):
            result = self.invoke("--base", "main", branch, "--", sys.executable, "-c", check)
            self.assertIn("tree " + self.git("rev-parse", branch + "^{tree}"), result.stdout)
            self.assertIn("tests passed (exit 0)", result.stdout)

        result = self.invoke("--json", "--base", self.base, "right", "left", "--",
                             sys.executable, "-c", check, code=1)
        report = json.loads(result.stdout)
        self.assertEqual(report["inputs"], [{"ref": self.base, "commit": self.base},
                                            {"ref": "right", "commit": right},
                                            {"ref": "left", "commit": left}])
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["test_exit"], 17)
        self.assertEqual(result.stderr.splitlines(), [report["tree"], right, left])

    def test_conflict_skips_test_and_names_file(self):
        self.git("checkout", "-qb", "first")
        self.commit("shared file", "first")
        self.git("checkout", "-qb", "second", "main")
        self.commit("shared file", "second")
        marker = self.home / "ran"
        result = self.invoke("--json", "--base", "main", "first", "second", "--",
                             sys.executable, "-c", "import sys; open(sys.argv[1], 'w')", marker, code=3)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "conflict")
        self.assertEqual(report["ref"], "second")
        self.assertEqual(report["conflicts"], ["shared file"])
        self.assertIsNone(report["tree"])
        self.assertIsNone(report["test_exit"])
        self.assertFalse(marker.exists())

    def test_dirty_linked_checkout_and_credentials_are_isolated(self):
        self.git("checkout", "-qb", "topic")
        self.commit("topic file", "committed")
        linked = self.home / "other checkout"
        self.git("worktree", "add", "-q", "--detach", str(linked))
        (linked / "shared file").write_text("staged")
        self.git("-C", str(linked), "add", "shared file")
        (linked / "shared file").write_text("dirty")
        (linked / "untracked").write_text("private")
        (self.repo / "shared file").write_text("other dirty work")
        hooks = self.repo / ".git/hooks"
        hooks.mkdir()
        for name in ("post-checkout", "pre-merge-commit", "post-merge", "reference-transaction"):
            hook = hooks / name
            hook.write_text(f'#!/bin/sh\ntouch "{self.home}/hook ran"\nexit 1\n')
            hook.chmod(0o755)
        (self.home / ".gitconfig").write_text(f'[core]\n hooksPath = "{hooks}"\n')

        def snapshot():
            return {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

        check = """
import os, subprocess, sys
from pathlib import Path
assert Path('shared file').read_text() == 'base'
assert Path('topic file').read_text() == 'committed'
assert not Path('untracked').exists()
assert Path('.git').is_dir() and not Path('.git/objects/info/alternates').exists()
assert not subprocess.check_output(['git', 'remote'])
assert not subprocess.check_output(['git', 'branch', '--show-current'])
assert not {'API_TOKEN', 'SSH_AUTH_SOCK', 'GIT_DIR', 'GIT_INDEX_FILE'} & os.environ.keys()
assert not (Path.home() / '.gitconfig').exists()
Path('shared file').write_text('test edit')
subprocess.check_call(['git', 'add', '.'])
subprocess.check_call(['git', 'branch', 'test-branch'])
print(sys.argv[1:])
"""
        literal = ["two words", "", "$(echo expanded)", ";", "*", "--json", "--"]
        before = snapshot()
        result = self.invoke("--base", "main", "HEAD", "--", sys.executable, "-c", check, *literal,
                             cwd=linked, API_TOKEN="fake", SSH_AUTH_SOCK="fake", GIT_DIR="bad",
                             GIT_INDEX_FILE=str(self.repo / ".git/index"))
        self.assertIn(str(literal), result.stdout)
        self.assertEqual(snapshot(), before)

    def test_missing_blob_never_contacts_promisor_remote(self):
        blob = self.git("rev-parse", "HEAD:shared file")
        git_dir = self.repo / ".git"
        (git_dir / "objects" / blob[:2] / blob[2:]).unlink()
        with (git_dir / "config").open("a") as config:
            config.write('[remote "origin"]\n url = trap::fixture\n promisor = true\n')
        helper = self.home / "git-remote-trap"
        helper.write_text('#!/bin/sh\ntouch "$0.ran"\nexit 1\n')
        helper.chmod(0o755)
        result = self.invoke("--json", "--base", "main", "HEAD", "--", sys.executable, "-V",
                             PATH=str(self.home) + os.pathsep + self.env["PATH"], code=2)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "error")
        self.assertIn(blob, report["error"])
        self.assertIsNone(report["test_exit"])
        self.assertFalse((self.home / "git-remote-trap.ran").exists())

    def test_pack_leaves_source_object_directory_untouched(self):
        (self.repo / "binary").write_bytes(bytes(range(256)) * 1024)
        self.git("add", "binary")
        self.git("commit", "-qm", "binary data")
        packs = self.repo / ".git/objects/pack"
        # A temporary pack renamed out of the source still changes the directory mtime.
        os.utime(packs, (1, 1))
        before = packs.stat().st_mtime_ns
        self.invoke("--base", self.base, "HEAD", "--", "git", "fsck", "--full")
        self.assertEqual(packs.stat().st_mtime_ns, before)

    def test_command_can_clone_local_fixtures_only(self):
        check = """
import os, subprocess
subprocess.check_call(['git', 'clone', '--bare', '.', 'fixture.git'])
assert os.environ['GIT_ALLOW_PROTOCOL'] == 'file'
"""
        self.invoke("--base", "main", "HEAD", "--", sys.executable, "-c", check)

    def test_report_escapes_refs_outside_stdout_encoding(self):
        self.git("branch", "日本")
        result = self.invoke("--base", "main", "日本", "--", "git", "status", "--short",
                             PYTHONIOENCODING="ascii:strict")
        self.assertIn(r"ref \u65e5\u672c " + self.base, result.stdout)
        self.assertIn("tests passed (exit 0)", result.stdout)

    def test_rejects_ambiguous_invalid_and_missing_inputs(self):
        self.git("tag", "main")
        self.git("tag", "blob", self.git("rev-parse", "HEAD:shared file"))
        with (self.repo / ".git/config").open("a") as config:
            config.write("[core]\n warnAmbiguousRefs = false\n")
        marker = self.home / "ran"
        command = ["--", sys.executable, "-c", "import sys; open(sys.argv[1], 'w')", marker]
        for ref in ("main", "missing", "HEAD~0", "HEAD:shared file", "blob",
                    "--bad", "--help", "--base=HEAD", "--json", "-"):
            with self.subTest(ref=ref):
                self.invoke("--base", "HEAD", "HEAD", ref, *command, code=2)
                self.assertFalse(marker.exists())
        self.invoke("--base", "main", "HEAD", *command, code=2)
        self.invoke("--base", "HEAD", *command, code=2)
        self.invoke("--base", "HEAD", "HEAD", code=2)
        self.invoke("--base", "HEAD", "HEAD", "--", code=2)
        self.assertFalse(marker.exists())
        self.invoke("--base", "refs/heads/main", "refs/tags/main", *command)
        self.assertTrue(marker.exists())

    def test_refuses_temp_directory_inside_source(self):
        result = self.invoke("--base", "main", "HEAD", "--", sys.executable, "-V",
                             TMPDIR=str(self.repo), code=2)
        self.assertIn("TMPDIR outside Git repositories", result.stderr)

    def test_command_launch_error_reports_tree_and_cleans_up(self):
        result = self.invoke("--json", "--base", "HEAD", "main", "--", "./missing", code=2)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "error")
        self.assertIn("./missing", report["error"])
        self.assertEqual(report["tree"], self.git("rev-parse", "HEAD^{tree}"))
        self.assertIsNone(report["test_exit"])


if __name__ == "__main__":
    unittest.main()
