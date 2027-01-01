# Sessions and the Agents panel

[Home](../README.md) · [Workflows](workflows.md) · [Reviews](reviews.md) · [Test the setup](testing.md)

Start with Rex **Activity** for live progress. Choose **Toggle Activity** to open it. Use the Orchestrator for project decisions and the optional **Agents** split for task controls and history.

| View | What it covers |
| --- | --- |
| Rex **Activity** | Live status reported by programs in Rex terminals, including reported blockers. Coverage depends on what the program reports and what the client shows. Use **Agents** to identify a specific detached Rex Flow attempt or inspect a terminal with missing status. Work outside Rex has no Rex terminal status. |
| **Agents** split | Managed workers, reviewers, and council members for this project and Rex session, including detached terminals. Show or hide a managed terminal, inspect output for a blocker, or retry an eligible closed worker or reviewer. The panel keeps recent activity history and shows a read-only snapshot of discoverable external agents. |
| **Project Dashboard** (`rex-flow board`) | Project tasks, dependencies, council progress, and saved handoff or review evidence. Live terminal presence includes detached managed work when Rex is available. Use the project commands for actions such as `attach`, `resume`, and `review`. Press Enter to refresh. |

A **session** groups tabs, and a tab can contain several terminal **panes**. Showing or hiding a detached terminal changes its placement and keeps its process and conversation. A Rex status or exit does not establish message receipt or approval. Check project evidence through the Orchestrator.

## Installation and updates

Follow [Install on macOS](../README.md#install-on-macos) first. Setup links `~/.local/bin/rex-flow` to the launcher and the Orchestrator plus seven shortcut skills into both `~/.agents/skills` and `~/.claude/skills`. A conflicting file stops setup. Check where the existing link points before changing it. The examples use `rex-flow` for brevity. If `~/.local/bin` is outside your PATH, use `~/.local/bin/rex-flow`.

To include the optional [pstack port](https://github.com/mbokinala/pstack), run `python3 ~/rex-flow/rex-orchestrator/scripts/flow.py setup --with-pstack`. This needs Node.js 22+ and npx. It installs the full bundle globally for providers missing the poteto-mode skill. Without it, workers receive explicit testing and evidence instructions.

On each machine that runs Rex Flow, find the active launcher with `command -v rex-flow`, or check `~/.local/bin/rex-flow` if it is outside your PATH. Follow the launcher link to its checkout and check the Git status there. Stop if the checkout, its Git state, or the intended update target is unclear. Preserve local changes and commits before updating.

A clean branch checkout with a known upstream can use `git pull --ff-only`. To update a pinned detached checkout, verify the intended tag or commit and check out its full commit ID in detached mode. For tagged releases, see [Install a pinned tag](../RELEASING.md#install-a-pinned-tag).

Choose **Reload Config** after changing the Lua bindings. The next CLI invocation uses the installed Python files.

### Bash and Zsh

Run `~/.local/bin/rex-flow shell` to print the executable selected for new Rex Flow terminals. The same path appears in `doctor`. The launcher reads `REX_FLOW_SHELL` first, then `SHELL`. When both are empty it checks the account’s login shell. If the default shell is unsupported, it tries `/bin/zsh` and then `/bin/bash`. An invalid explicit override stops the launch.

To try Bash from a project terminal without changing your account settings, run these commands in the same shell.

```sh
export REX_FLOW_SHELL=/bin/bash
~/.local/bin/rex-flow shell
~/.local/bin/rex-flow chat codex
```

Use `unset REX_FLOW_SHELL` to return to automatic selection. The override accepts `bash`, `zsh` or an absolute executable path such as `/opt/homebrew/bin/bash`. It applies to processes that inherit it. Keyboard shortcuts use the Rex server’s environment. Exporting a variable inside one pane does not update an already running server. Plain shell sessions opened with **Cmd+N** keep Rex’s normal shell.

Rex Flow launches interactive, non-login shells with `-ic` for shortcuts, restored conversations, the Agents panel, workers, reviewers and councils. Put PATH and nvm initialization in `~/.bashrc` for Bash or `~/.zshrc` for Zsh. If Bash only finds your tools in a login terminal, check whether the setup lives exclusively in `~/.bash_profile`. Keep startup files from changing the working directory. A detached worker exits with code 125 if the shell leaves its assigned checkout.

To check the same startup environment without starting an agent, run the following command from a Rex terminal.

```sh
"$(~/.local/bin/rex-flow shell)" -ic 'command -v codex; command -v claude'
```

### Already in a conversation

> Refresh the installed Rex Flow instructions and project memory. Tell me what changed and keep the current task.

Before each project task or follow-up, the coordinator checks the installed Rex Orchestrator and seven shortcut skills. It loads the instructions on first use and whenever their contents change. In a Git project, it checks a separate revision for project notes, coordinator checkpoints and recent task IDs. Each chat reads the project context on first use and again when that revision changes.

The coordinator uses `rex-flow refresh` for the first read and `refresh --since REVISION` after it has loaded that skill revision. “Unchanged” refers to the installed skills. A new or unknown project revision still calls for `memory show --coordinator`. After context loss, read both again in full.

Older chats can discover updated instructions through `doctor`, `status --json` or `agents --json`. Refresh reads local files and reports a revision without printing private notes. It does not pull from GitHub, inject messages into other terminals or restart running agents. Workers keep the brief and memory snapshot they received at launch.

## Choose a session and conversation

Install the [optional shortcuts](../README.md#optional-rex-shortcuts) to use the following keys.

- **Cmd+N** opens a shell session. **Ctrl+Cmd+N** opens a new session with a Codex Orchestrator. Both pickers start at `~`. Select a folder to descend, **↑ Up one level** to go back, or **Show hidden folders** to browse hidden directories.
- Select **Open session here** or **Create new folder…**. Enter a single folder name and choose **Create and open session**. An existing folder is never overwritten. Escape returns from the name prompt to the picker. A new folder starts empty. Initialize Git and make a first commit before dispatching workers.
- **Ctrl+Cmd+O** lists Rex sessions with the current one first. The second picker shows the focused local terminal’s folder in the selected session. Check the folder before choosing a conversation. Escape cancels either picker without switching sessions.

| Choice | What opens |
| --- | --- |
| **Open tab** | Focuses a matching running Codex terminal. |
| **Start a new Orchestrator** | Starts a new conversation. A Git project supplies [shared context](workflows.md#project-memory). |
| Saved conversation | Resumes the selected Codex conversation by ID in a new tab without injecting a prompt. Use the timestamp and short ID to distinguish similar titles. |
| **Browse with Codex** | Uses the provider’s picker when the local history index is unavailable. |

The picker skips archived conversations and subagents. It matches a running terminal to a saved chat when Rex reports the conversation ID. An older terminal can appear separately. If the wrong project is shown, focus a local terminal in the intended folder and open the picker again.

For Claude, use **Rex: Talk to Claude** in the command palette or run `rex-flow chat claude` from the project folder. **Rex Flow: Open Project Dashboard** opens the interactive CLI board, a separate view from the live Agents split.

## Show, hide and reopen Agents

Rex Flow tries to open Agents to the right of a new coordinator when it can identify a visible Rex terminal in a Git checkout. An empty project folder may need Git initialization first. In an existing chat, ask “Show my agents here.” You can also focus your project terminal and press **Ctrl+Cmd+B** or choose **Rex Flow: Show Agents**. The action reuses a matching panel and restores the split after zoom. **Cmd+Shift+Enter** only toggles zoom.

Press these keys **with the Agents pane focused**. Letter case matters for `r` and `R`.

| Key | Action |
| --- | --- |
| ↑ / ↓ or `k` / `j` | Select an agent. |
| Enter | Show a background terminal below the monitor or focus its existing pane. |
| Esc | In output view, return to the list. In the list, hide the selected background terminal attached from this monitor. |
| `l` or `L` | Inspect a snapshot of the selected terminal’s recent output. |
| `r` | Refresh managed state and rescan for external agents. |
| `R` (Shift+R) | Request another attempt for the latest confirmed closed worker or reviewer. Resuming a reviewer requests a new review. |
| `x` or `X` | Request termination of the selected managed background process. |
| `h` or `H` | Toggle history, including older completions. |
| `q` or `Q` | Close the panel and leave agents running. |

In output view, any key returns to the list. For resume and stop, confirm with **Y** or **y** while the same agent is selected. Any other key cancels. To put a worker back in the background, **return focus to Agents**, select that row and press **Esc**. To show it again, select its **Background** row and press **Enter**. Press **H** first if it is archived. Closing the worker’s own pane ends its process. A **Closed** row has no live terminal to show. Use **R** for an eligible retry.

### What the panel can see

The panel looks for Claude background sessions and Codex child threads in this checkout and known worktrees, including work started outside Rex. It scans when the panel opens and when you press `r`. External rows and discovery warnings reflect the last scan. The scan runs alongside managed updates. Use the original provider to control external agents. Missing or incompatible provider metadata can limit discovery.

Rex events wake the monitor. A managed-state check about every four seconds also covers missed events and changes to local records. After five minutes, completed entries move into history. When nothing is active, the panel shows recent completions. A private per-session history stores up to 256 changes in agent metadata. If a background provider shows **Inspect** after 25 seconds without status, open its terminal to check for startup or permission prompts.

Run `rex-flow monitor --json` or read the `activity` field of `rex-flow status --json` for a fresh snapshot, including external discovery. `rex-flow status --offline --json` reads saved state without contacting providers. `rex-flow agents --json` lists managed worker context for reuse and excludes external sessions and reviewer rows.

### Identify the exact worker

> Show the original login worker in this session. Use its launch ID and leave it running.

A task ID selects its **latest attempt** for `logs`, `attach`, `detach` and `stop`. After review, that can be the reviewer. Use a specific launch ID or block ID from `status --json` to select the worker. Use `design:critic` for a council member. Terminal output can contain secrets. The panel displays it on demand and excludes it from activity history.

```sh
rex-flow status --json
rex-flow logs LAUNCH_ID
rex-flow attach LAUNCH_ID --anchor "$REX_BLOCK"
rex-flow detach LAUNCH_ID --anchor "$REX_BLOCK"
```

Replace `LAUNCH_ID` with the actual ID. Run the last two commands from the same visible coordinating pane. Use `monitor --beside BLOCK` to open the monitor beside a specific pane. Only an explicit `stop TARGET --confirm LAUNCH_ID` stops a managed background process through the CLI.

## Capacity and queued work

Rex Flow defaults to four active managed attempts per project. Set `REX_FLOW_MAX_ACTIVE` to an integer from 1 to 128 in the launching environment to change the limit. A slot tracks activity across managed attempts, including council members. Counting visible tabs gives the wrong answer.

- Starting, working, blocked and uncertain attempts hold capacity. A newly launched worker reporting idle has a 15-second startup grace period.
- A live provider needs a single quiet status of its own and quiet children to release a slot. A working, blocked, failed or unknown child keeps it occupied. When the provider exits but its terminal remains open, the launcher still checks surviving children.
- An [unconfirmed follow-up](reviews.md#unconfirmed-delivery) holds a reservation even if its pane disappears. Native sessions are outside the managed limit.
- Ask “Which tasks can run now? Start the next ready wave.” The coordinator uses `run` for queued work and `council continue ID` for missing council reports. The monitor never dispatches a wave on its own.

For `spawn`, `parallel`, `run`, `resume`, `review`, `handoff` and `council start` or `continue`, use `--background` to request a detached terminal or `--tab` for a visible tab. Queued work retains its placement. A follow-up targets an existing worker.

## Optional DeepSeek provider

With the [Rex shortcuts](../README.md#optional-rex-shortcuts) loaded, press **Ctrl+Shift+Cmd+D** or choose **New Tab: DeepSeek**. The new tab runs `dsh tui --new` in the focused terminal’s working directory. It uses the provider and model selected in your local TUI profile. This interactive session runs independently of managed workers.

Check `dsh tui --help` in your chosen shell first. The shortcut requires a compatible TUI profile with `--new` support. If you only have the headless CLI, you can still use the managed roles below. Rex Flow does not install a TUI or copy credentials.

Use the official `@deepseek-ai/dsh` executable on PATH. Check `dsh headless --help` for `--permission-mode`, `--approval-policy` and `--add-dir`. Configure credentials for the headless profile in the launch environment, for example through `DEEPSEEK_API_KEY`. Keep secrets out of goals, notes and plans. The shipped headless profile ignores GUI sign-ins. `rex-flow doctor` checks executable discovery only. Setup leaves DeepSeek optional.

Choose DeepSeek explicitly. These examples are separate requests.

```sh
rex-flow spawn login deepseek 'Fix the redirect and test it'
rex-flow review api --agent deepseek
rex-flow handoff parser --to deepseek
rex-flow council start storage 'Which storage model fits?' --agent deepseek
```

Use `"agent": "deepseek"` in a parallel plan or `decide --agent deepseek` for delegation advice. Claude and Codex remain the interactive hosts for `chat` and `auto`. Each DeepSeek attempt runs `dsh headless` once in its checkout, even in a visible tab. Check `status --offline --json` and `show ID` for exit errors and reports. For DeepSeek tasks, `exit_code` is null until a result is recorded. A zero exit code and the required report are both necessary. A tool denial can still end in exit zero.

The monitor shows a live DeepSeek block as `working` until the launcher records an exit, even without a program status row. This indicates an open attempt and cannot distinguish progress from a stall. A recorded nonzero exit shows `error`. New attempts store the exit record beside the checkout and notes, outside both default write grants. A missing record cannot authorize review or approval.

After the terminal closes, use `rex-flow resume login --note 'Address the review findings'`. DeepSeek starts a fresh session using the checkout and notes. It has no interactive `followup`. Related tasks can reuse a verified DeepSeek handoff. Rex Flow never looks up a DeepSeek conversation or forks one.

## Agent permissions

By default, Rex Flow uses the configured permissions of Claude and Codex. Coordinators, workers, reviewers, council members and handoffs all read the local file `~/.config/rex/flow-permissions` at launch. Setup leaves this file alone. Use `rex-flow doctor` to check the current mode.

The optional value `bypass` passes `--dangerously-skip-permissions` to Claude Code and `--dangerously-bypass-approvals-and-sandbox` to Codex. This allows agents to run commands without the usual approval prompts and disables the Codex sandbox. Use only in an independently isolated environment. Set the file to `default` or remove it to restore provider settings for future launches. Running tabs keep their existing permissions.

For DeepSeek, `default` selects `workspace-write`. Each run adds its own notes directory. Implementation workers also receive the repository's physical Git common directory so they can commit from linked worktrees. This grants access to shared refs, hooks and configuration. Use trusted tasks and inspect metadata changes before running host Git commands. Reviewers and council members receive no extra Git grant. The `bypass` setting selects `danger-full-access`, which disables sandboxing in the shipped profile. Both modes pass `--approval-policy never` to deny operations that require a human decision. Rex Flow never retries with broader permissions.

If an agent still asks for approval, check the affected conversation. In Codex, use `/permissions` to see or change the current preset. Rex Flow's `status --offline --json` reports `configured_permissions` for future launches and `requested_permissions` for recorded attempts. Older attempts may lack this field. Provider and host policies determine the effective permissions.

Use `rex-flow terminal claude`, `rex-flow terminal codex` or `rex-flow terminal deepseek` to open a standalone session with the same permission preference as the coordinator. The DeepSeek shortcut uses this command. In bypass mode it sets `DSH_PERMISSION_MODE=danger-full-access` for the TUI process only. The TUI profile must support this variable. Direct launches outside Rex Flow keep the provider’s own settings.

### Repository trust

Project trust can activate repository settings and code. Enable `bypass` only for repositories you trust. At launch Rex Flow verifies the Git main checkout and, for a linked worktree, its registration and path back to that checkout. It requests trust for those exact roots only. Claude can name the main checkout even when a worker runs in a linked worktree. Rex Flow passes report paths in the brief and leaves notes directories out of the trust list.

* [Claude Code](https://code.claude.com/docs/en/changelog) 2.1.358 uses `projects[canonicalPath].hasTrustDialogAccepted` in `~/.claude.json`. Rex Flow locks the update and saves the previous file as `~/.claude.json.bak-<timestamp>` before replacing it. Keep these backups private and remove older copies when no longer needed. The entries persist after returning to `default`. To revoke them, close Claude and remove the corresponding acceptance fields from the file.
* Codex 0.180 receives a `-c` override for this invocation. This overrides even an explicit untrusted entry for the same project during this invocation. Rex Flow leaves `config.toml` and separate hook approvals alone. Codex marks this option deprecated. Check compatibility after upgrading.
* DeepSeek uses the headless permission settings above. It receives no project trust override.

Expect normal provider prompts in `default` mode. In `bypass`, Rex Flow skips automatic trust outside a verified Git checkout, for home or its ancestors, and for unsupported Git layouts. It skips Claude updates for a custom `CLAUDE_CONFIG_DIR`, unsafe settings files or detected write conflicts. Other tools should respect the Claude lock. An editor that ignores it can race the final replacement. Provider onboarding, host restrictions and separate approval prompts still apply. Rex Flow never answers prompts for you.

## Troubleshooting

| Symptom | Check first |
| --- | --- |
| Agents will not reopen | Focus a local project terminal, verify Git recognizes the folder and retry **Ctrl+Cmd+B**. A different pane already named Agents needs inspection. |
| An agent seems missing | Check the selected project and Rex session, toggle history and inspect `status --json`. Check native provider discovery warnings. |
| The launcher cannot find the session | Run `rex-flow doctor` in the original project terminal. A reachable server can still have an unresolved target. |
| The Rex socket is unavailable | Use `status --offline --json` and `show ID` for saved records. Live terminal state is unknown. |
| A review or follow-up is blocked | Read the named attempt and reason. Follow the [review recovery steps](reviews.md#when-a-review-cannot-start). |
| A new chat forgot earlier work | Check the folder, then read `memory show --coordinator`. See [memory recovery](workflows.md#recover-a-missing-memory-checkout). |

Some agent shells lose the terminal's environment. Rex Flow checks `REX_BLOCK`, `REX_SESSION` and the location reported by Rex first. Without a location, it looks for a single session named after the Git root with a local Codex or Claude process running in that exact directory. It checks process metadata without reading terminal contents. If zero or multiple sessions match, dispatch stops and `doctor` reports an unresolved target. An explicit target that no longer exists also stops dispatch.

A detached launch has a persisted unique label and an idempotency key. After a timeout the launcher checks the session for a matching block. If the outcome remains uncertain, inspect all terminals including detached blocks before using `--checked`. A checked retry preserves a known resume ID or retries the original fork if its source still matches. Use `--fresh` to continue from notes instead.

A background process records its exit status without waiting for input. A visible Codex tab waits for Return on failure. The coordinator can also see the exit code in task or council status. After an ordinary worker crash, the coordinator can resume an identifiable conversation. A nonzero exit on a fork or resume falls back to notes on the next attempt to avoid repeatedly reopening a failing session. Codex receives report paths in the brief and may ask for permission to write notes outside the checkout when using provider defaults.

[Back to Rex Flow](../README.md)
