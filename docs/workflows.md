# Delegation and project memory

[Home](../README.md) · [Sessions and Agents](operations.md) · [Review a change](reviews.md) · [Try it](testing.md)

Ask the coordinator in the language you use every day. The coordinator runs the commands and keeps project notes in English.

> Fix the login redirect. Have a second agent update the help page only if the two changes can be tested independently. Keep the API contract intact. Stop after one review of each change.

## Adaptive delegation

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

The Orchestrator is the coordinator for the current conversation. `rex-flow auto 'GOAL'` opens a **new** coordinator tab. In a conversation that already has an Orchestrator, just give it the next goal.

## Standing defaults

Every coordinator follows the same defaults from the [coordinator skill](../rex-orchestrator/SKILL.md#standing-defaults). You do not need to repeat them. It plans and verifies each item, checks native Rex features first, briefs every role with references and acceptance criteria and runs useful independent work in parallel. It prefers a lower-cost capable implementer and a strong reviewer on a different model and provider, without guessing prices. It handles low-risk issues itself and groups high-risk decisions. Your explicit choices and tighter limits win.

## Choose the right form of reuse

Before assigning a task, the coordinator compares worker goals, changed files, progress and available context. Ask “Why did you choose this worker?” to see the decision.

| Situation | Ask the coordinator | Operation |
| --- | --- | --- |
| Worker is busy on this task | “Check its progress and wait.” | Inspect the current attempt. |
| Same task and open idle worker | “Send the test failure to the original worker.” | One guarded [follow-up](reviews.md#send-work-back-to-the-same-agent) on the same terminal. It may refuse. |
| Same task after all its earlier terminals have closed | “Resume the login fix from its notes and current checkout.” | `resume login` reopens an identifiable conversation when possible. `--fresh` starts a new conversation on the same task. |
| Related task needing prior knowledge | “Use the login worker’s context to investigate logout.” | `spawn logout codex 'Investigate logout' --reuse-from login` creates a separate task. The source must match the provider. |
| New task needing the other change’s code | “Wait until login is merged before starting the form.” | Declare `after` in a plan. |
| Independent perspective | “Start a fresh worker.” | `spawn docs claude 'Update help' --fresh` gets the project notes and its own brief. |
| Same task with another provider | “Have Codex take over Claude’s unfinished work.” | [Hand off the checkout](#switch-providers) and review the result again. |

New tasks keep separate terminals, branches and worktrees. A finished worker can share knowledge before a merge. A task that needs the actual code waits for integration through `after`. The launcher checks the worker's handoff against its commit and excludes pending transfers, incomplete work and unresolved reviews. An approved worker is reusable only while its handoff is byte-for-byte the one the reviewer received. Ready work that nobody reviewed can still share knowledge. Its context is marked unreviewed and `agents --json` reports `reviewed: false`.

A fork can inherit private conversation context within the same provider. The launcher uses a dedicated Claude session ID or looks up a unique Codex CLI thread ID for the exact worker checkout, launch time and brief prefix in the local index. It never selects the latest chat. Missing or incompatible indexes fall back to notes. If the provider has deleted a session, the coordinator can retry with `resume ID --fresh` once the failed tab closes.

For inspection, `rex-flow agents --json` lists managed workers. In `status --json`, each task's decision reflects the latest worker attempt. Earlier decisions remain in the attempt history. In a plan, `reuse_from` accepts a task ID or `null` for fresh context. Include a brief `reason`. Direct CLI calls that omit the choice use a unique same-provider match on a named file or a direct dependency, otherwise they start fresh.

### Plan independent work

The coordinator can assess two independent deliverables with `rex-flow decide --json --scope src/api tests/api --scope src/form tests/form`. A path already assigned to an unfinished task prompts the coordinator to inspect that task.

Use `--files` on a single worker or `files` in a plan to declare write paths. The launcher rejects overlaps within a plan unless dependencies order the tasks. It includes those paths in worker and reviewer briefs. These declarations do not change filesystem permissions. Existing plans without file lists remain compatible.

This example assumes a committed checkout with a login service, a help page and a form. The first two tasks can start together. The form waits for the login code to merge.

```json
{
  "tasks": [
    {
      "id": "login",
      "agent": "codex",
      "goal": "Fix the login redirect and add a regression test.",
      "files": ["src/auth", "tests/auth"],
      "reuse_from": null,
      "reason": "Start from the current committed implementation."
    },
    {
      "id": "help",
      "agent": "claude",
      "goal": "Document the existing account recovery flow.",
      "files": ["docs/recovery.md"],
      "reuse_from": null,
      "reason": "The recovery page can be checked independently."
    },
    {
      "id": "form",
      "agent": "codex",
      "goal": "Use the corrected redirect in the login form.",
      "files": ["src/form", "tests/form"],
      "after": ["login"],
      "reuse_from": "login",
      "reason": "Use the verified redirect work after integration."
    }
  ]
}
```

Save this as `plan.json` **outside** the checkout. Replace the path below with yours. Both previews validate the input without starting agents or saving a plan.

```sh
rex-flow parallel /path/to/plan.json --dry-run
rex-flow spawn login codex 'Fix the redirect' --files src/auth tests/auth --fresh --dry-run
```

The first preview shows `login` and `help` with fresh context and no prerequisites. The `form` row shows `context pending login` and `after login`. The second preview shows just `login`. To dispatch, choose **one** command and remove `--dry-run`. A new plan starts only its own ready tasks. Each new worker gets a separate `rex/<id>` branch from the current committed HEAD.

When dependencies are still pending, an automatic choice is shown as `decided when ready`. If a saved choice becomes unavailable, `run` starts the other ready tasks, names the ones left queued and returns a nonzero exit code. The coordinator can revise just the affected task with `run --task ID --fresh` or `run --task ID --reuse-from SOURCE`.

## Project memory

> Remember that we use Postgres for transactional writes. Add a load test to the backlog.

Start a new Codex or Claude Orchestrator in the same Git project to pick up where you left off. Before greeting you, the coordinator reads the shared notes, up to three recent checkpoints and up to five recent task IDs with `rex-flow memory show --coordinator`. It waits for your goal before continuing. Choose a saved Codex conversation in **Ctrl+Cmd+O** when you need its full history.

After meaningful progress the coordinator saves a short English summary of the verified work, remaining issues and next step with `rex-flow memory checkpoint`. This depends on the coordinator saving the summary during the task. Closing a tab cannot recover unsaved progress. Existing projects can use their notes and task IDs immediately, even before the first checkpoint. Rex Flow does not import private chat transcripts.

The startup view reports how many older checkpoints it omitted and where to find the full log. The coordinator checks earlier entries when needed and keeps unresolved blockers in the backlog so that progress in other conversations cannot hide them.

### What crosses conversations

| Local file | Purpose |
| --- | --- |
| `.rex/project.md` | Goals, users and constraints |
| `.rex/architecture.md` | Components, dependencies and data flow |
| `.rex/decisions.md` | Accepted choices and rationale |
| `.rex/conventions.md` | Coding conventions and verified checks |
| `.rex/backlog.md` | Follow-ups and blockers |
| `.rex/handoffs/coordinator.md` | Local checkpoint log, excluded from worker and council snapshots |

The coordinator records confirmed facts and accepted decisions separately from checkpoints. Workers and reviewers receive the five shared sections at launch. A council uses one snapshot for all four roles, including members started later. To update an active worker, send a specific [follow-up](reviews.md#send-work-back-to-the-same-agent). Its original snapshot stays in place.

| Command | Effect |
| --- | --- |
| `rex-flow memory show` | Read the shared sections without creating files. |
| `rex-flow memory show --coordinator` | Include recent checkpoints, task IDs and the project revision. |
| `rex-flow memory init` | Create missing sections while preserving existing notes. |
| `rex-flow memory add decisions 'Keep redirects server-side.'` | Add a confirmed one-line decision. An exact duplicate is skipped. |
| `rex-flow memory add backlog 'Check the mobile redirect.'` | Record an unresolved item that should survive the three-checkpoint window. |
| `rex-flow memory checkpoint 'Login fixed. Mobile check pending.'` | Append one short handoff for the next coordinator. Accepts one printable line up to 1,000 characters, also on standard input. |

Keep notes in English. Mark superseded decisions and completed backlog items explicitly. Never save credentials, transcripts or unaccepted council recommendations. The coordinator treats saved context as evidence to check against current files and task state. Any action still needs a current request.

The generated `.rex/.gitignore` excludes only the managed notes, handoffs, proposals and itself. Keep secrets out of these files. Agents receive the notes as context. Running tabs retain their original snapshot. Reading status or memory and previewing tasks leave the project untouched.

### Recover a missing memory checkout

The first memory write or dispatch normally creates `.rex/` in the main Git checkout. You can initialize notes before the first commit. Linked worktrees can read those notes. Keep shared writes in the main checkout and task work on its registered branch.

1. Run `rex-flow memory show --coordinator` in the intended project and verify the folder. If the previous location is temporarily unavailable, reconnect it first.
2. If the old checkout still exists, preserve its private notes **before** removing it. Resolve any conflict with notes already in the main checkout. The repair command refuses to replace a live owner.
3. If the recorded checkout has disappeared, run `rex-flow memory repair` from the main checkout. Verify with `rex-flow memory show --coordinator`. Repair reconnects the project to local notes and creates missing sections. Deleted notes require a backup.
4. Check `rex-flow status --offline --json`. Repair leaves the registered task checkout, branch and history unchanged. It cannot recreate a deleted task worktree.

Previously registered task worktrees can still run, resume, review and merge on their saved branch. They read the registered notebook without moving it. Projects with tasks that predate memory initialize the notebook in the main checkout. Bare repositories keep their existing memory checkout or use the previously registered task checkout. First-time setup without a registered checkout and repairs require a non-bare main checkout.

## Switch providers

> Pass the login task from Claude to Codex. Keep the changes and finish the failing test.

The coordinator switches providers on the same Rex Flow task. The next agent gets the existing checkout, uncommitted changes, project memory, prior evidence, review feedback and next steps. The transfer record lives under `.rex/handoffs/<id>/`. It includes changed paths and worker reports. Private chat history stays with the original provider. The new work needs a fresh review before merging.

If a previous terminal is open, the request stays pending until that terminal closes and the coordinator retries. Ask “Continue the handoff” after saving progress and exiting the old agent. You can also cancel a pending transfer. The coordinator never closes live tabs automatically.

Without `--to`, Codex hands off to Claude, and Claude or DeepSeek hands off to Codex. Choose `--to deepseek` for a [headless worker](operations.md#optional-deepseek-provider).

For example, `rex-flow handoff login --to codex --note 'Verify mobile redirects'` requests a transfer. `rex-flow handoff login --cancel` withdraws a pending transfer. That is separate from releasing an [unconfirmed follow-up](reviews.md#unconfirmed-delivery).

## Ask a council

> Ask the council whether to split the billing service. Give me one recommendation before writing any code.

Four independent agents inspect the same commit and memory in separate detached worktrees. Codex covers architecture and security. Claude challenges assumptions and looks for a simpler solution. You can request one provider for all roles. Each role uses the selected Rex Flow permission mode and your provider usage allowance.

The coordinator checks for four complete reports, verifies the checkouts and reconciles the findings into one proposal in `.rex/councils/<id>/proposal.md`. Ask “What did the council decide?” to retrieve it. A proposal stays separate from accepted decisions until you approve it. Council members are instructed to leave the code untouched. Git worktrees do not enforce read-only access.

The coordinator starts a council once with `council start ID 'QUESTION'`. With limited capacity, `council continue ID` starts missing roles when slots become available. It preserves completed reports. The coordinator uses `council collect ID` to inspect the four reports, then passes one proposal on standard input to `council conclude ID`. If the reports changed, collect and reassess them first.

## Local state

Task plans, prompts, reports and worktrees live under `$XDG_DATA_HOME/rex-flow` (default `~/.local/share/rex-flow`), keyed by the repository's common Git directory. Keep secrets out of prompts. Worktrees share Git history and credentials. They provide no security isolation. Branches and worktrees are retained after a merge. Use the registered task checkout and branch for dispatch and integration.

The [coordinator skill](../rex-orchestrator/SKILL.md) also supports the shortcuts [auto](../shortcuts/rex-auto/SKILL.md), [spawn](../shortcuts/rex-spawn/SKILL.md), [parallel](../shortcuts/rex-parallel/SKILL.md), [status](../shortcuts/rex-status/SKILL.md), [resume](../shortcuts/rex-resume/SKILL.md), [review](../shortcuts/rex-review/SKILL.md) and [merge](../shortcuts/rex-merge/SKILL.md). A follow-up is part of the coordinator workflow and has its own CLI subcommand.

[Back to Rex Flow](../README.md)
