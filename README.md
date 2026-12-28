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

Choose a folder to go deeper or select **Open session here** to start. For a new project, choose **Create new folder…**, enter a name and press **Create and open session**. Both shortcuts start the session inside the new folder. Escape returns to the picker. Existing folders are never overwritten. This creates an empty directory, so initialize Git and make an initial commit before dispatching worktree tasks.

The command palette also offers **Rex: Talk to Claude** and **Rex Flow: Open Project Dashboard**.

### Agent permissions

By default, Rex Flow uses each provider's configured permissions. Coordinators, workers, reviewers, council members and handoffs all read the local file `~/.config/rex/flow-permissions` at launch. Setup leaves this file alone. Use `rex-flow doctor` to check the current mode.

The optional value `bypass` passes `--dangerously-skip-permissions` to Claude Code and `--dangerously-bypass-approvals-and-sandbox` to Codex. This allows agents to run commands without the usual approval prompts and disables the Codex sandbox. Use only in an independently isolated environment. Set the file to `default` or remove it to restore provider settings for future launches. Running tabs keep their existing permissions.

If an agent still asks for approval, check the affected conversation. In Codex, use `/permissions` to see or change the current preset. Rex Flow's `status --offline --json` reports `configured_permissions` for future launches and `requested_permissions` for recorded attempts. Older attempts may lack this field. Provider and host policies determine the effective permissions.

Both CLIs can ask whether you trust a new repository before a session starts. This is separate from command approval. In bypass mode, Rex Flow sends the absolute paths for reports in the brief and omits the extra directory that would trigger a separate Claude Code trust prompt for every notes folder.

## Work through conversation

Ask the coordinator in the language you use every day. The coordinator runs the commands and keeps project notes in English.

### Project memory

> Remember that we use Postgres for transactional writes. Add a load test to the backlog.

The coordinator reads the project's notes before planning. It records confirmed facts and accepted decisions. Each worker and reviewer gets a fresh snapshot at launch. The first dispatch or explicit memory update creates `.rex/` in the original checkout. You can also initialize memory in a Git repository before the first commit.

| Local file | Purpose |
| --- | --- |
| `.rex/project.md` | Goals, users and constraints |
| `.rex/architecture.md` | Components, dependencies and data flow |
| `.rex/decisions.md` | Accepted choices and rationale |
| `.rex/conventions.md` | Coding conventions and verified checks |
| `.rex/backlog.md` | Follow-ups and blockers |

The generated `.rex/.gitignore` excludes only the managed notes, handoffs, proposals and itself. Keep secrets out of these files. Agents receive the notes as context. Running tabs retain their original snapshot. Reading status or memory and previewing tasks leave the project untouched.

### Agent council

> Ask the council whether to split the billing service. Give me one recommendation before writing any code.

Four independent tabs inspect the same commit and memory in separate detached worktrees. Codex covers architecture and security. Claude challenges assumptions and looks for a simpler solution. You can request one provider for all roles. Each tab uses the selected Rex Flow permission mode and your provider usage allowance.

The coordinator checks for four complete reports, verifies the checkouts and reconciles the findings into one proposal in `.rex/councils/<id>/proposal.md`. Ask “What did the council decide?” to retrieve it. A proposal stays separate from accepted decisions until you approve it. Council members are instructed to leave the code untouched. Git worktrees do not enforce read-only access.

### Agent handoff

> Pass the login task from Claude to Codex. Keep the changes and finish the failing test.

The coordinator switches providers on the same Rex Flow task. The next agent gets the existing checkout, uncommitted changes, project memory, prior evidence, review feedback and next steps. The transfer record lives under `.rex/handoffs/<id>/`. It includes changed paths and worker reports. Private chat history stays with the original provider. The new work needs a fresh review before merging.

If a previous tab is open, the request stays pending until that tab closes and the coordinator retries. Ask “Continue the handoff” after saving progress and exiting the old agent. You can also cancel a pending transfer. The coordinator never closes live tabs automatically.

## How work moves

1. The [coordinator](rex-orchestrator/SKILL.md) turns the goal into tasks. Each worker starts from the current committed HEAD on a unique `rex/<id>` branch. A new plan launches only its own ready tasks.
2. Workers record verification in a handoff. Closing a tab does not mark a task complete. Resume starts a fresh conversation from the existing worktree and notes.
3. A reviewer checks a separate detached checkout. Local merge requires an explicit request, a clean target and worktrees, matching commit IDs in the handoff and approval, and a successful conflict check. Rerun integration tests after merging.
4. Tasks with dependencies wait until their prerequisites are merged. Ask the coordinator to launch the next wave. It never pushes or publishes changes as part of integration.

The optional skills are `rex-auto`, `rex-spawn`, `rex-parallel`, `rex-status`, `rex-resume`, `rex-review` and `rex-merge`. For troubleshooting, run `~/.local/bin/rex-flow doctor` inside a Rex project terminal. Use `status --offline` if the Rex socket is unavailable. Inspect existing tabs before retrying a launch with an uncertain result.

If a Codex task exits with an error, its tab shows the message until you press Return. The coordinator can also see the exit code in task or council status. Ask it to retry the same role after closing the failed tab. Codex receives report paths in the brief and may ask for permission to write notes outside the checkout when using provider defaults.

## Local data and tests

Task plans, prompts, reports and worktrees live under `$XDG_DATA_HOME/rex-flow` (default `~/.local/share/rex-flow`), keyed by the repository's common Git directory. Keep secrets out of prompts. Worktrees share Git history and credentials and are not security sandboxes. Branches and worktrees are retained after a merge. Use the original checkout and branch for dispatch and integration.

Run `python3 -B -m unittest discover -s tests -v` from this clone. Tests use disposable Git repositories and simulated Rex tabs. They do not start paid agent sessions.
