# Rex Flow

Run Claude Code and Codex side by side in [Rex](https://www.superlogical.com/rex). Describe the work in one conversation. The coordinator can handle a small fix directly or delegate it. Each delegated task gets a background terminal, Git branch, worktree and handoff. The other provider can review the exact commit before you merge it locally.

> Use Rex to have Claude fix the login redirect and Codex update the help page. Ask each to verify their change, then cross-review both. Leave the changes on their branches.

Follow up with “Which tasks are blocked?” or “Merge just the login fix.” The coordinator handles the CLI. It checks status when asked or while working on a task. There is no background scheduler.

### Updates in open conversations

Before each project task or follow-up, the coordinator checks the installed Rex Orchestrator and seven shortcut skills. It loads the instructions on first use and whenever their contents change. In a Git project, it checks a separate revision for project notes, coordinator checkpoints and recent task IDs. Each chat reads the project context on first use and again when that revision changes.

Coordinators opened before this change receive a refresh notice on their next `doctor`, `status --json` or `agents --json` check. Idle tabs and running workers keep their current instructions. Refresh reads local files and reports the project revision without printing private notes. It never pulls from GitHub or injects messages into other tabs.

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
| Ctrl+Cmd+O | Choose a Rex session, then a Codex conversation |
| Ctrl+Cmd+B | Show or reopen the Agents panel beside the focused terminal in a Git project |

Choose a folder to go deeper or select **Open session here** to start. For a new project, choose **Create new folder…**, enter a name and press **Create and open session**. Both shortcuts start the session inside the new folder. Escape returns to the picker. Existing folders are never overwritten. This creates an empty directory, so initialize Git and make an initial commit before dispatching worktree tasks.

**Ctrl+Cmd+O** lists existing Rex sessions with the current one first. The next picker uses the selected session’s focused local terminal directory, shown at the top. Choose **Open tab** to switch to a running Codex, **Start a new Orchestrator** to start fresh, or a saved conversation to resume it by ID. Escape cancels either picker without opening a tab or changing sessions.

The history list uses the local Codex index and skips archived chats and subagents. Dates and short IDs distinguish conversations with the same title. If Rex reports the conversation ID of a running tab, it appears only once. Older tabs may appear separately from saved conversations. Choose **Open tab** to reuse one. Resuming preserves the conversation without sending a new prompt. If the index is unavailable, **Browse with Codex** opens the provider’s own picker.

The command palette also offers **Rex: Talk to Claude** and **Rex Flow: Open Project Dashboard**.

### Background agents

New coordinators opened with Rex Flow inside a Git checkout get an **Agents** split on the right. Workers, reviewers, handoffs and council members start in detached Rex terminals by default. They keep the same working directory, provider options and verification rules as a visible launch. Existing tabs stay where they are. Ask “Show my agents here” to add or reuse the monitor in an existing conversation.

With the optional shortcuts installed, focus the coordinator and press **Ctrl+Cmd+B** or choose **Rex Flow: Show Agents** in the command palette. This reopens the panel after **Q** and restores the layout after zooming. **Cmd+Shift+Enter** only toggles zoom.

| Key | Effect |
|---|---|
| ↑ / ↓ | Select an agent |
| Enter | Show a detached terminal below the monitor or focus an existing pane |
| Esc | Hide the selected terminal from the monitor that attached it |
| L | Inspect a snapshot of terminal output. Use Esc to return |
| R | Confirm a new attempt for the latest closed worker or reviewer. A review started here is always a new one |
| X | Confirm stopping a managed background terminal |
| H | Toggle history, including older completions |
| Q | Close the monitor and leave the agents running |

**Return focus to the monitor before pressing Esc.** To show the terminal again, select its **Background** row and press **Enter**. Press **H** first if the row is archived. A **Closed** row has no live terminal to show. Closing a worker pane ends its process. Hiding it keeps the process alive. A terminal may contain private material. Output is displayed on demand and excluded from the activity history.

The panel scopes Rex Flow terminals to this project and Rex session. It also lists native Claude background sessions and Codex child threads from this checkout and known worktrees, including sessions started outside Rex. Native entries are read-only. The Claude adapter uses the restricted local agents CLI. The Codex adapter checks the local read-only thread index and bounded lifecycle records. Missing or incompatible provider metadata can limit discovery. An open conversation alone does not prove the agent is working.

Rex events wake the monitor. It also checks managed state about every four seconds and native sources about every ten seconds. After five minutes, completed entries move into history. When nothing is active, the panel shows recent completions. A private per-session history stores up to 256 changes in agent metadata. A completion or an exit never counts as approval. If a provider has no status after 25 seconds, inspect its terminal for startup or permission prompts.

The launcher admits up to four active managed attempts per project by default. Set `REX_FLOW_MAX_ACTIVE` to a number from 1 to 128 to adjust this dispatch limit. Starting, blocked and unknown attempts occupy slots. Completed and established idle sessions can stay open. A follow-up to an idle worker holds a slot until receipt is confirmed or withdrawn. Ask the coordinator to run the next wave or continue the council as capacity frees up. Native sessions have their own lifecycle.

For explicit CLI use, `--background` and `--tab` select placement for spawn, parallel, run, resume, review, handoff and council start or continue. A follow-up uses the worker's existing terminal. Queued work retains its original mode. Use `monitor --json` or the `activity` field of `status --json` for a snapshot. Offline status does not contact providers. The commands `attach`, `detach`, `logs` and `stop` take a task ID, a council member such as `design:critic`, or a launch ID. Attach and detach use the current terminal or an explicit `--anchor BLOCK`. Stop requires `--confirm LAUNCH_ID`. Use `monitor --beside BLOCK` to add the monitor to an existing coordinator.

### Agent permissions

By default, Rex Flow uses each provider's configured permissions. Coordinators, workers, reviewers, council members and handoffs all read the local file `~/.config/rex/flow-permissions` at launch. Setup leaves this file alone. Use `rex-flow doctor` to check the current mode.

The optional value `bypass` passes `--dangerously-skip-permissions` to Claude Code and `--dangerously-bypass-approvals-and-sandbox` to Codex. This allows agents to run commands without the usual approval prompts and disables the Codex sandbox. Use only in an independently isolated environment. Set the file to `default` or remove it to restore provider settings for future launches. Running tabs keep their existing permissions.

If an agent still asks for approval, check the affected conversation. In Codex, use `/permissions` to see or change the current preset. Rex Flow's `status --offline --json` reports `configured_permissions` for future launches and `requested_permissions` for recorded attempts. Older attempts may lack this field. Provider and host policies determine the effective permissions.

Both CLIs can ask whether you trust a new repository before a session starts. This is separate from command approval. In bypass mode, Rex Flow sends the absolute paths for reports in the brief and omits the extra directory that would trigger a separate Claude Code trust prompt for every notes folder.

## Work through conversation

Ask the coordinator in the language you use every day. The coordinator runs the commands and keeps project notes in English.

### Adaptive delegation

The coordinator checks the project and existing work before choosing how to proceed. It weighs complexity, regression risk, specialist knowledge, additional context, token cost and the time saved by parallel work. You can say “Do this yourself”, “Keep costs down”, “Continue with the login worker” or “Get a fresh perspective”.

| Strategy | Typical choice | Example |
| --- | --- | --- |
| Direct | Questions, plans and small, low-risk changes that fit the conversation | Fix a typo and check the rendered text. |
| Reuse | Continue a task or use relevant verified context in a separate worktree | Investigate another failure in a previously traced callback. |
| Delegate | One isolated owner for a substantial change, specialist work or overlapping edits | Fix token expiry and add a regression test. |
| Parallel | Independent deliverables with separate write paths and enough benefit to justify additional workers | Build an API and a form against an agreed contract. |
| Council | An explicit debate or a complex, high-impact design choice | Compare two incompatible data migration designs before committing to either. |

Direct edits stay in the coordinator's checkout for inspection. High-risk implementation favors one owner and an independent review. A cost-conscious request avoids automatic councils and parallel dispatch. It can also keep a bounded, low-risk change in the coordinator. Explicit workflow requests take precedence.

The coordinator supplies its assessment to `rex-flow decide --json`. This read-only command returns the strategy, reason, action, expected new agents and review recommendation. The coordinator carries it out using the existing workflows. Cost is a qualitative estimate. Rex Flow does not measure provider billing.

For example, `decide --json --scope src/api tests/api --scope src/form tests/form` describes two independent deliverables. A path already assigned to an unfinished task prompts the coordinator to inspect that task. Use `--files` on a single worker or `files` on each entry in a parallel plan to declare write paths. Validation rejects overlapping paths within a plan unless tasks are ordered by dependencies. The launcher includes the paths in worker and reviewer briefs. Filesystem permissions stay unchanged. Plans without `files` remain compatible.

### Choosing a worker

> Fix the remaining login redirect bug. Then add a keyboard shortcut to the dashboard.

Before assigning each task, the coordinator checks the project's workers, including their goals, changed files, progress and available context. It can continue an active login task, reuse an earlier authentication investigation or start fresh for unrelated dashboard work. You can request a fresh conversation at any time. Ask “Why did you choose this worker?” to see the decision.

| Situation | What happens |
| --- | --- |
| Same task | The coordinator checks the original terminal. After it closes, it can resume the conversation in the existing checkout or start fresh with the task notes. |
| Related new task | The coordinator selects a finished worker from the same provider. The new worker forks its conversation when identifiable and receives a copy of its handoff. If no conversation ID is available, only the handoff and changed paths carry over. |
| Independent work | A fresh worker starts with the project memory and its own brief. Reviewers and council members always start independently. |

New tasks keep separate terminals, branches and worktrees. A finished worker can share knowledge before a merge. A task that needs the actual code waits for integration through `after`. The launcher checks the worker's handoff against its commit and excludes pending transfers, incomplete work and unresolved reviews. An approved worker is reusable only while its handoff is byte-for-byte the one the reviewer received. Ready work that nobody reviewed can still share knowledge. Its context is marked unreviewed and `agents --json` reports `reviewed: false`.

A fork can inherit private conversation context within the same provider. The launcher uses a dedicated Claude session ID or looks up a unique Codex CLI thread ID for the exact worker checkout, launch time and brief prefix in the local index. It never selects the latest chat. Missing or incompatible indexes fall back to notes. If the provider has deleted a session, the coordinator can retry with `resume ID --fresh` once the failed tab closes.

For inspection, `rex-flow agents --json` lists managed workers. In `status --json`, each task's decision reflects the latest worker attempt. Earlier decisions remain in the attempt history. In a plan, `reuse_from` accepts a task ID or `null` for fresh context. Include a brief `reason`. Direct CLI calls that omit the choice use a unique same-provider match on a named file or a direct dependency, otherwise they start fresh.

When dependencies are still pending, an automatic choice is shown as `decided when ready`. If a saved choice becomes unavailable, `run` starts the other ready tasks, names the ones left queued and returns a nonzero exit code. The coordinator can revise just the affected task with `run --task ID --fresh` or `run --task ID --reuse-from SOURCE`.

### Project memory

> Remember that we use Postgres for transactional writes. Add a load test to the backlog.

Start a new Codex or Claude Orchestrator in the same Git project to pick up where you left off. Before greeting you, the coordinator reads the shared notes, up to three recent checkpoints and the latest task IDs with `rex-flow memory show --coordinator`. It waits for your goal before continuing. Choose a saved Codex conversation in **Ctrl+Cmd+O** when you need its full history.

After meaningful progress the coordinator saves a short English summary of the verified work, remaining issues and next step with `rex-flow memory checkpoint`. This depends on the coordinator saving the summary during the task. Closing a tab cannot recover unsaved progress. Existing projects can use their notes and task IDs immediately, even before the first checkpoint. Rex Flow does not import private chat transcripts.

The startup view reports how many older checkpoints it omitted and where to find the full log. The coordinator checks earlier entries when needed and keeps unresolved blockers in the backlog so that progress in other conversations cannot hide them.

The coordinator records confirmed facts and accepted decisions separately. Each worker and reviewer gets a fresh snapshot of the five shared sections at launch. The first dispatch or memory update creates `.rex/` in the main Git checkout. A linked worktree can read shared notes. The coordinator runs writes from the main checkout, even before the project's first commit.

If a previous version saved memory in a linked worktree, preserve its private notes before removing that worktree. If the saved checkout has already disappeared, `rex-flow memory repair` in the main checkout reconnects local memory and keeps existing notes. Deleted files require a backup. Repair leaves task branches and checkouts unchanged.

Previously registered task worktrees can still run, resume, review and merge on their saved branch. They read the registered notebook without moving it. Projects with tasks that predate memory initialize the notebook in the main checkout. Bare repositories keep their existing memory checkout or use the previously registered task checkout. First-time setup without a registered checkout and repairs require a non-bare main checkout.

| Local file | Purpose |
| --- | --- |
| `.rex/project.md` | Goals, users and constraints |
| `.rex/architecture.md` | Components, dependencies and data flow |
| `.rex/decisions.md` | Accepted choices and rationale |
| `.rex/conventions.md` | Coding conventions and verified checks |
| `.rex/backlog.md` | Follow-ups and blockers |
| `.rex/handoffs/coordinator.md` | Local checkpoint log, excluded from worker and council snapshots |

The generated `.rex/.gitignore` excludes only the managed notes, handoffs, proposals and itself. Keep secrets out of these files. Agents receive the notes as context. Running tabs retain their original snapshot. Reading status or memory and previewing tasks leave the project untouched.

### Agent council

> Ask the council whether to split the billing service. Give me one recommendation before writing any code.

Four independent agents inspect the same commit and memory in separate detached worktrees. Codex covers architecture and security. Claude challenges assumptions and looks for a simpler solution. You can request one provider for all roles. Each tab uses the selected Rex Flow permission mode and your provider usage allowance.

The coordinator checks for four complete reports, verifies the checkouts and reconciles the findings into one proposal in `.rex/councils/<id>/proposal.md`. Ask “What did the council decide?” to retrieve it. A proposal stays separate from accepted decisions until you approve it. Council members are instructed to leave the code untouched. Git worktrees do not enforce read-only access.

### Agent handoff

> Pass the login task from Claude to Codex. Keep the changes and finish the failing test.

The coordinator switches providers on the same Rex Flow task. The next agent gets the existing checkout, uncommitted changes, project memory, prior evidence, review feedback and next steps. The transfer record lives under `.rex/handoffs/<id>/`. It includes changed paths and worker reports. Private chat history stays with the original provider. The new work needs a fresh review before merging.

If a previous terminal is open, the request stays pending until that terminal closes and the coordinator retries. Ask “Continue the handoff” after saving progress and exiting the old agent. You can also cancel a pending transfer. The coordinator never closes live tabs automatically.

## How work moves

1. The [coordinator](rex-orchestrator/SKILL.md) turns the goal into tasks. Each worker starts from the current committed HEAD on a unique `rex/<id>` branch. A new plan launches only its own ready tasks.
2. Workers record verification in a handoff. Closing a tab does not mark a task complete. Resume keeps the task's worktree and notes.
3. A reviewer checks a separate detached checkout. The review records the commit and a SHA-256 digest of the handoff bytes copied for the reviewer. A handoff or review counts only with valid UTF-8 and visible text below its first line. A reused handoff reaches the next worker byte for byte. Local merge requires an explicit request, a clean target and worktrees, matching commit IDs in the handoff and approval, an unchanged handoff and a successful conflict check. Rerun integration tests after merging.
4. Tasks with dependencies wait until their prerequisites are merged. Ask the coordinator to launch the next wave. It never pushes or publishes changes as part of integration.

### Review loop

> Send the review findings back to the login worker, then review the fix.

Reviewer and worker terminals can stay open through the loop. Nothing is closed to make room.

| Request | What the launcher does |
| --- | --- |
| `review ID` again for the same commit and handoff | Reports the existing review if its evidence is intact. Starts nothing. If the reviewer's handoff copy or an approved review checkout was changed, it starts a replacement review instead. `--new` asks for another review of the same evidence. |
| `review ID` after a new commit or an edited handoff | Starts one new review. Every open earlier reviewer must have a complete verdict for the commit it reviewed and an idle or done provider with no working, blocked, failed or unknown child. A reviewer whose process exited but whose terminal is still open is held to the same verdict and child checks. An older record that does not say which commit it reviewed blocks until its terminal is closed. A refusal names the attempt, launch ID, block, session and reason. |
| `followup ID` | Copies the completed review to a new `followup-N-review.md` in the worker's notes and types one line pointing to it into the worker's own terminal. `--note` adds instructions, saved as `followup-N.md`. |
| `merge ID` or reuse after the handoff changed | Refused until a new review covers the current handoff. Approvals recorded before this check also need a new review. A reviewing task with no review record is treated as unapproved. New merges record the handoff digest, so later reuse is checked byte for byte. Tasks merged earlier keep their text-based record. |

A follow-up types nothing unless Rex identifies the calling terminal and it is not the worker's, the latest worker attempt is the only live owner of the task checkout and branch, the pane's foreground process is that provider in that checkout with a real process ID, the provider reports idle or done with no contrary child, and a dispatch slot is free. Status alone cannot prove an empty prompt, so the launcher then reads the last lines of the terminal screen. A capture that Rex does not confirm as reaching the end of the screen is refused. It needs one prompt line (`❯` for Claude Code, `›` for Codex) with nothing after it, inside the provider's known composer layout, with the line above and the line below both present in the capture. For Claude Code that is a rule directly above and below the prompt and up to three recognized footer lines. For Codex it is a blank line on each side and exactly one recognized footer line. A footer line counts only if every ` · ` separated part is a known status item, so a confirmation question on that line is refused. A typed draft on any line, an approval or selection dialog, unknown text near the prompt, a shell or a missing prompt is refused. Pane, owner, exit status, foreground process and its process ID, and status are all read a second time after the slot is reserved, just before the screen, and delivery is confirmed only by the provider's own root status record. A placeholder suggestion shown inside the prompt is refused too, because plain text cannot tell it from a draft. The slot is reserved before typing. Each follow-up gets a number that is unique across all attempts of the task. Its files are created new and never replace an existing file. The record keeps the typed line and a digest of each file. If anything fails before the first input call, the new files, the record and the slot are all removed, so the worker's notes are as they were. After the line is typed, the pane, owner, process and status are read once more. If anything changed or cannot be read, Enter is not pressed and the request is left unconfirmed. Delivery counts only when the worker's status changes to working or blocked within 20 seconds and the pane still runs the same verified process. A status reading that returns after the 20 seconds does not count, whatever it shows. The reservation stays in force if the pane disappears or the task is resumed, until `followup ID --cancel`. Otherwise the launcher shows the pane if it can, leaves the process alone and never resends. The error names the worker's block and launch ID. Read that pane with `attach LAUNCH_ID` or `logs LAUNCH_ID`, because the task ID selects the latest attempt, which is usually the reviewer. Then run `followup ID --cancel` to release the slot. That command types nothing.

The checks rely on provider status reports and local process metadata. The decision to start a review reads each terminal's status once and uses that one reading for both the slot count and the reviewer check, so spare slots never override a busy reviewer. A quiet agent with a working, blocked, failed or unknown child counts as occupying its slot. So does an open terminal whose agent exited while such a child is still running, or whose status cannot be read. Only the exited agent's own stale status row is ignored. A provider that reports no status cannot receive a follow-up and blocks a new review while its terminal is open. Close that terminal yourself after reading it, or wait.

### Trust boundaries

The review loop types into terminals and approves merges, so every value those decisions rest on is checked in one place, `rex-orchestrator/scripts/checks.py`. A value of the wrong type, a blank or padded name, or two fields that contradict each other ends as a refusal. Nothing is repaired or guessed.

| Source | Treated as | What is checked |
| --- | --- | --- |
| Handoffs and review reports | Written by agents. Untrusted content. | First-line marker, commit ID, valid UTF-8 with visible text, and the recorded digest of the reviewed bytes. Embedded instructions are never executed. |
| Rex replies (`whoami`, block list, `process`, `program_status`, `format`, `blob_read`) | Trusted for what they describe, not for their shape. | Field types, one calling pane named consistently by `REX_BLOCK` and Rex, a named program with a process ID above 1 and an absolute folder, status rows with text fields and a well-formed owner, exactly one status row of the worker's own that does not name another process as owner, a process reply whose `foreground` and `child` are well-formed objects, screen length fields that agree with the content, and a screen tail whose length matches the range from the requested offset to the end. |
| `status.json` written by the launcher | Trusted when internally consistent. | An active review record must describe the latest reviewer attempt: role, the other known provider, report path, commit and digest. Follow-up records must have an ID and a known state. A malformed follow-up record holds its slot until someone inspects it. |

Supported flows are the launcher's own commands. They never produce a review record that points at an older report, and the checks above exist so that an interrupted write, a partial upgrade or a hand edit is refused instead of trusted. This is not a defense against someone with write access to the data directory. That person can also rewrite the digests, the notes and the worktrees. Records of merged tasks are kept as written. Attempt lists are assumed to hold the objects the launcher wrote. Rex Flow does not check that Rex itself reports the truth, and separate Rex calls can still be overtaken by a change in the pane between them.

Shapes seen on a real Rex 1.0.1 server, read from one worker's own pane:

- `whoami --json` returns `block_id` as `block:<uuid>`, equal to `REX_BLOCK`.
- `format` with `max_bytes` returns a whole screen as `content`, `total` and `eof: true`, where `total` is the UTF-8 byte length of `content`. It returns a longer screen as `content`, `id` and `total` only. Input needs one of these two replies. A reply with content alone, or with null fields, proves no end of screen and is refused. Reading logs for display stays permissive.
- `process` returns `foreground` and `child` objects with `pid`, `name`, `path` and, for the foreground, `cwd`.
- `program_status` returns one row without `id` for the agent, with `state`, `app`, `effective_app`, `updated_at` and `owner.pid`. Only a row whose `id` is absent or null is the agent's own. A nonempty text or positive number marks a child. An empty or zero `id` is neither, so the reply is refused.
- The block list names each terminal once. A listing that repeats a block ID names no single owner and is refused before the launcher looks anything up in it.

- `blob_read` from a byte offset inside a character replaces each dangling continuation byte with U+FFFD, which adds two bytes apiece. Starting after the first byte of a three-byte character returned 5670 bytes for an expected 5666. Starting after its second byte returned 5667 for 5665.

The tail check therefore accepts the exact length, or two extra bytes for each of up to three leading U+FFFD characters at a nonzero offset. One byte short is a truncated reply and is refused. The three-character case, inside a four-byte character, follows from the same rule and was not measured. If Rex behaves differently, follow-ups to long screens are refused. They are not sent on weaker evidence.

Shapes that Rex is not expected to produce are still refused, because a wrong guess types into a terminal: two status rows of the worker's own, an owner that differs from the foreground process, a `child` that is text, a short tail marked as the end, a terminal listed twice, an `id` of zero, or a `block_id` that is a list. The tests simulate them. Their presence in the tests is not a claim that Rex sends them.

The checks are not atomic. Each is a separate Rex call, so these gaps remain:

- Between the screen capture and `send`, and between `send` and Enter, the person or the agent can type in the pane. The process and status are rechecked before Enter. The screen is not.
- Process identity is a name, a folder and a process ID. A process ID can be reused, and Rex gives no start time to rule that out.
- The owner check applies only when the status row names an owner. A row without one is accepted on provider name alone.
- After Enter, receipt means the worker's single status row left idle while the same process stayed in the foreground. It does not prove the agent read the whole message.

The optional skills are `rex-auto`, `rex-spawn`, `rex-parallel`, `rex-status`, `rex-resume`, `rex-review` and `rex-merge`. For troubleshooting, run `~/.local/bin/rex-flow doctor` inside a Rex project terminal. Use `status --offline` if the Rex socket is unavailable. Inspect existing terminals before retrying a launch with an uncertain result.

Some agent shells lose the terminal's environment. Rex Flow checks `REX_BLOCK`, `REX_SESSION` and the location reported by Rex first. Without a location, it looks for a single session named after the Git root with a local Codex or Claude process running in that exact directory. It checks process metadata without reading terminal contents. If zero or multiple sessions match, dispatch stops and `doctor` reports an unresolved target. An explicit target that no longer exists also stops dispatch.

A detached launch has a persisted unique label and an idempotency key. After a timeout the launcher checks the session for a matching block. If the outcome remains uncertain, inspect all terminals including detached blocks before using `--checked`. A checked retry preserves a known resume ID or retries the original fork if its source still matches. Use `--fresh` to continue from notes instead.

A background process records its exit status without waiting for input. A visible Codex tab waits for Return on failure. The coordinator can also see the exit code in task or council status. After an ordinary worker crash, the coordinator can resume an identifiable conversation. A nonzero exit on a fork or resume falls back to notes on the next attempt to avoid repeatedly reopening a failing session. Codex receives report paths in the brief and may ask for permission to write notes outside the checkout when using provider defaults.

## Local data and tests

Task plans, prompts, reports and worktrees live under `$XDG_DATA_HOME/rex-flow` (default `~/.local/share/rex-flow`), keyed by the repository's common Git directory. Keep secrets out of prompts. Worktrees share Git history and credentials and are not security sandboxes. Branches and worktrees are retained after a merge. Use the original checkout and branch for dispatch and integration.

Run `python3 -B -m unittest discover -s tests -v` from this clone. Tests use disposable Git repositories and simulated Rex tabs. They do not start paid agent sessions.
