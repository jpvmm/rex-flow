# Test local branches together

Use `scripts/test-combined.py` to check whether committed changes work together before you integrate them. Run it from the source checkout with Python 3 and Git that supports `--no-lazy-fetch`. Keep the temporary directory outside Git repositories.

**Use only trusted repositories, refs, and commands.** The test runs with your OS permissions. It can access files, credentials on disk, and the network. The temporary repository provides no sandbox. Use an offline test command and keep secrets out of its arguments and output.

## Run a check

Supply a base, one or more refs in merge order, and a command after `--`. Replace the example branch names with yours.

```sh
python3 scripts/test-combined.py --base main topic-a topic-b -- python3 -B -m unittest discover -s tests
python3 scripts/test-combined.py --json --base HEAD refs/heads/topic-a -- git diff --check HEAD^1 HEAD
```

Use a local branch, tag, `HEAD`, or commit ID. If a branch and tag share a name, use `refs/heads/name` or `refs/tags/name`. The tool rejects ambiguous names, leading dashes, revision expressions such as `HEAD~1`, and the potentially multi-commit names `FETCH_HEAD` and `MERGE_HEAD`.

The tool pins all inputs to commit IDs and streams a binary pack into a fresh repository. Git writes the pack and its index there, so the source and temporary directory can use different filesystems. The source checkout, index, refs, config, and other worktrees stay unchanged. Uncommitted files never enter the copy.

During preparation, Git disables hooks, lazy fetches, and all transports. It checks out the base with a detached HEAD and merges each pinned commit in order with `--no-ff`. The first conflict stops the run before tests start. Use complete local history. Shallow repositories are unsupported. Allow space for the reachable history and checkout. The tool removes the copy on normal exit, including conflicts and test failures.

The command runs directly at the temporary repository root with closed standard input. Quote arguments for your own shell. The tool passes them through without shell expansion. It supplies a temporary home and temp directory and absolute entries from `PATH`. It omits inherited credentials and ignores global and system Git config. Only the test command gets `GIT_ALLOW_PROTOCOL=file`, so tests can clone local fixtures while Git network transports stay disabled.

## Read the result

The report lists the pinned inputs, base first. The tree ID identifies the combined files before the command changed anything. To repeat a check, use the reported commit IDs in the same order.

| Exit | Status | Meaning |
| --- | --- | --- |
| 0 | `passed` | The command exited successfully. |
| 1 | `failed` | The command failed. See `test_exit` for its return code. |
| 2 | `error` | Check the arguments, local objects, Git setup, or executable. |
| 3 | `conflict` | Resolve the reported paths separately. The command did not run. |

Place `--json` before `--base` to read one object on stdout. Test output goes to stderr. Argument syntax errors print usage on stderr and exit 2 without a report.

`inputs` contains ordered `ref` and `commit` pairs. `tree` and `test_exit` are null until available. A conflict includes the failing `ref` and a `conflicts` array of paths. Setup and launch failures include `error`.
