# Rex Flow

Coordinate Claude Code and Codex from one conversation in [Rex](https://www.superlogical.com/rex). Describe the goal in your own language. The **Orchestrator** can handle it directly, continue with an existing worker, or give independent tasks to background agents.

> Have Claude fix the login redirect and add a regression test. Ask Codex to review the commit. If it needs changes, send the findings back to the same worker. Stop after two reviews and show me the result. Leave the branch unmerged.

```text
Rex session · project folder
┌─────────────────────────────────┬───────────────────────────┐
│ Orchestrator                    │ Agents                    │
│                                 │                           │
│ “What needs my attention?”      │ login · Claude · Idle     │
│ “Show me the review.”           │ login · Codex  · Working  │
│ “Use the same worker.”          │ docs  · Codex  · Done     │
└─────────────────────────────────┴───────────────────────────┘
                   │
                   ├── login  → rex/login  → worker checkout + review snapshot
                   └── docs   → rex/docs   → separate worker checkout
```

The layout above is illustrative. Workers and reviewers run in detached Rex terminals by default. You can inspect a terminal, hide it again, or close the Agents panel while work continues. The coordinator checks progress during a request or when you ask. Queued tasks need another dispatch when their dependencies or capacity change.

**[Try the calculator walkthrough](docs/testing.md)** · [Agents and shortcuts](docs/operations.md) · [Delegation and memory](docs/workflows.md) · [Reviews and follow-ups](docs/reviews.md)

## Install on macOS

Use a local Rex session with **Bash or Zsh**, Python 3.9 or newer, Git 2.38 or newer, and the signed-in `codex` and `claude` CLIs on your PATH. These are the default review partners. You can also [use DeepSeek](docs/operations.md#optional-deepseek-provider) for workers, reviews and councils with the optional `dsh` CLI.

`~/rex-flow` must not exist yet. If it does, stop and [check that install](docs/updating.md#1-check) instead.

```sh
git clone https://github.com/jpvmm/rex-flow.git ~/rex-flow &&
python3 -B ~/rex-flow/rex-orchestrator/scripts/flow.py setup
```

Setup links the launcher and eight skills for both providers. Keep this clone in place. Setup leaves existing conflicting files and permission settings alone. From a Rex terminal in your project, run `PYTHONDONTWRITEBYTECODE=1 ~/.local/bin/rex-flow doctor` to check the session and provider setup. To update or roll back, follow [the per-machine guide](docs/updating.md). See also [optional pstack support](docs/operations.md#installation-and-updates) and [refreshing an open conversation](docs/operations.md#already-in-a-conversation).

Check the selected shell with `PYTHONDONTWRITEBYTECODE=1 ~/.local/bin/rex-flow shell`. Rex Flow starts interactive shells, including the Bash 3.2 shipped with macOS. If you use nvm, make sure [your shell startup file](docs/operations.md#bash-and-zsh) puts Node and the provider CLIs on PATH.

### Optional Rex shortcuts

Add this line once to `~/.config/rex/init.lua`, adjusting the path if you cloned elsewhere. Choose **Reload Config** in Rex.

```lua
dofile(os.getenv("HOME") .. "/rex-flow/rex-flow.lua")
```

| Shortcut | What it does |
| --- | --- |
| **Cmd+N** | Replaces Rex’s new-session shortcut with a folder picker starting at home |
| **Ctrl+Cmd+N** | Picks or creates a folder and starts a Codex Orchestrator there |
| **Ctrl+Cmd+O** | Picks a Rex session, then an open, new or saved Codex conversation |
| **Ctrl+Cmd+B** | Shows or reopens Agents beside the focused project terminal |
| **Ctrl+Shift+Cmd+D** | Opens a fresh [DeepSeek terminal](docs/operations.md#optional-deepseek-provider) in the focused folder |

**Sessions on a remote host:** Rex for Mac runs shortcuts from the Mac's own `init.lua`, so keep the `dofile` line there. Install Rex Flow on the host too, with the same two setup commands. The shortcuts then run Rex Flow and browse folders on the machine that owns the focused session. The Mac loads the Lua. Each machine owns its clone, launcher and skills, so [check, update or roll back](docs/updating.md) one machine at a time.

To open Claude, choose **Rex: Talk to Claude** from the command palette. The pickers and palette actions come from [rex-flow.lua](rex-flow.lua).

## Start a conversation

With the shortcuts installed, press **Ctrl+Cmd+O** and choose a session, then **Start a new Orchestrator**. In an existing Codex or Claude Code conversation, ask the agent to coordinate the task with Rex Flow. You can also invoke `$rex-orchestrator` in Codex or `/rex-orchestrator` in Claude Code.

To start directly in a project terminal, run **one** of these commands.

```sh
~/.local/bin/rex-flow chat codex
~/.local/bin/rex-flow chat claude
```

Ask “Show my agents here” to add the panel. Delegated work starts from a clean Git checkout with a commit. If you picked an empty folder, ask the coordinator to initialize it and create the first commit.

### What to ask next

| Your request | Expected behavior |
| --- | --- |
| “Which workers can we reuse?” | Checks task goals, ownership, live terminals and verified handoffs before choosing. |
| “Send these findings to the same worker.” | `followup` sends a pointer to saved feedback after verifying the existing worker and its empty prompt. |
| “Review that again.” | The same commit and intact evidence return the existing review. Ask for **a new independent review** to force another attempt. |
| “Review the fix and leave earlier reviewers open.” | A new commit or changed report needs a new review. Earlier reviewers can stay open once their verdicts are complete and their processes and children are quiet. |
| “Where did we leave off?” | A new coordinator reads project notes, up to three recent checkpoints and recent task IDs. Choose a saved Codex chat for its full conversation. |
| “Merge the approved login change locally.” | Checks the reviewed commit, exact report bytes, working trees and conflicts. A local merge keeps branches and worktrees and does not push. |

**Keep the worker running.** In Agents, select a managed worker and press **Enter** to see its terminal. Return focus to Agents and press **Esc** to hide it. **Q** closes the panel. **Ctrl+Cmd+B** brings the panel back. Closing the worker’s own pane ends its process.

## Releases

Rex Flow uses [Semantic Versioning 2.0.0](RELEASING.md#choose-the-version). During initial development (`0.x`), a minor release can include breaking changes. Check the [release notes](https://github.com/jpvmm/rex-flow/releases) before upgrading, then follow [Updating and rollback](docs/updating.md).

## Guides

| Guide | Use it for |
| --- | --- |
| [Sessions, Agents and recovery](docs/operations.md) | Installation, permissions, tab selection, panel controls, capacity, missing terminals and interrupted launches |
| [Updating and rollback](docs/updating.md) | Per-machine version checks, holds, pinned updates and recovery |
| [Models and effort](docs/models.md) | Per-machine model choices for each role, checking what was requested, and reverting |
| [Delegation and project memory](docs/workflows.md) | Direct work, parallel plans, context reuse, provider transfers, councils, checkpoints and worktree recovery |
| [Reviews and follow-ups](docs/reviews.md) | Duplicate prevention, retries, delivery uncertainty, approval checks and local integration |
| [Testing Rex Flow](docs/testing.md) | A copyable live exercise, observable results, targeted regression tests and the full suite |
| [Validation details](docs/validation.md) | What the launcher checks before sending input or trusting review evidence, including remaining limits |
| [Coordinator skill](rex-orchestrator/SKILL.md) | The instructions shared by Claude Code and Codex |

Worktrees share Git history and credentials. Keep secrets out of prompts, reports and project notes. Review your [permission mode](docs/operations.md#agent-permissions) before starting workers.
