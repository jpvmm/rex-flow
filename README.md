# Rex Flow

Run Claude Code and Codex side by side in [Rex](https://www.superlogical.com/rex). Describe the work in one conversation. Each task gets its own tab, Git branch, worktree and handoff. The other provider can review the exact commit before you merge it locally.

> Use Rex to have Claude fix the login redirect and Codex update the help page. Ask each to verify their change, then cross-review both. Leave the changes on their branches.

Follow up with “Which tasks are blocked?” or “Merge just the login fix.” The coordinator handles the CLI. It checks status when asked or while working on a task. There is no background scheduler.

## Install on macOS

Use a local Rex session with Python 3.9+, recent Git with `git merge-tree --write-tree --quiet`, and the signed-in `codex` and `claude` CLIs on PATH. Both providers are needed for cross-review.

```sh
git clone https://github.com/jpvmm/rex-flow.git ~/rex-flow
python3 ~/rex-flow/rex-orchestrator/scripts/flow.py setup
```

Setup links the launcher to `~/.local/bin/rex-flow` and the eight skills into `~/.agents/skills` and `~/.claude/skills`. Keep the clone in place. Setup refuses to replace conflicting files. Start a new conversation from a clean Git checkout with at least one commit.

Optional: use `setup --with-pstack` to install the independent [pstack port](https://github.com/mbokinala/pstack) globally for providers missing the poteto-mode skill. This installs the full bundle via npm and needs Node.js 22+ and npx. Without it, workers receive explicit testing and evidence instructions.

## Start a conversation

In Codex, invoke `$rex-orchestrator`. In Claude Code, use `/rex-orchestrator`. Or simply ask the agent to coordinate a task in Rex. For optional shortcuts, add this line once to your Rex `init.lua` and choose **Reload Config** in Rex. Adjust the path if you cloned elsewhere.

```lua
dofile(os.getenv("HOME") .. "/rex-flow/rex-flow.lua")
```

| Shortcut | Action |
| --- | --- |
| Cmd+N | Replace the default New Session shortcut with a folder picker starting at home |
| Ctrl+Cmd+N | Choose a folder and start a new Codex coordinator session |
| Ctrl+Cmd+O | Open a Codex coordinator tab in the current directory |

Choose a folder to go deeper or select **Open session here** to start. The command palette also offers **Rex: Talk to Claude** and **Rex Flow: Open Project Dashboard**. The Lua file uses the providers' existing permission settings.

## How work moves

1. The [coordinator](rex-orchestrator/SKILL.md) turns the goal into tasks. Each worker starts from the current committed HEAD on a unique `rex/<id>` branch. A new plan launches only its own ready tasks.
2. Workers record verification in a handoff. Closing a tab does not mark a task complete. Resume starts a fresh conversation from the existing worktree and notes.
3. A reviewer checks a separate detached checkout. Local merge requires an explicit request, a clean target and worktrees, matching commit IDs in the handoff and approval, and a successful conflict check. Rerun integration tests after merging.
4. Tasks with dependencies wait until their prerequisites are merged. Ask the coordinator to launch the next wave. It never pushes or publishes changes as part of integration.

The optional skills are `rex-auto`, `rex-spawn`, `rex-parallel`, `rex-status`, `rex-resume`, `rex-review` and `rex-merge`. For troubleshooting, run `~/.local/bin/rex-flow doctor` inside a Rex project terminal. Use `status --offline` if the Rex socket is unavailable. Inspect existing tabs before retrying a launch with an uncertain result.

## Local data and tests

Task plans, prompts, reports and worktrees live under `$XDG_DATA_HOME/rex-flow` (default `~/.local/share/rex-flow`), keyed by the repository's common Git directory. Keep secrets out of prompts. Worktrees share Git history and credentials and are not security sandboxes. Branches and worktrees are retained after a merge. Use the original checkout and branch for dispatch and integration.

Run `python3 -B -m unittest discover -s tests -v` from this clone. Tests use disposable Git repositories and simulated Rex tabs. They do not start paid agent sessions.
