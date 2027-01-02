# Test Rex Flow

[Home](../README.md) · [Agents controls](operations.md#show-hide-and-reopen-agents) · [Review recovery](reviews.md#unconfirmed-delivery)

Choose the **live walkthrough** to watch agents work in Rex. Choose the [automated tests](#targeted-regression-tests) to reproduce timing, capacity and refusal cases without starting paid sessions. The walkthrough uses real Codex and Claude Code usage and creates local commits. No remote is needed.

## Live walkthrough

### 1. Create a disposable project

After [setup](../README.md#install-on-macos), press **Ctrl+Cmd+N**, choose a parent folder outside any existing Git repository, then **Create new folder…**. Name it `rex-flow-lab` and choose **Create and open session**. Use a fresh folder for each run. Check the folder and [permission mode](operations.md#agent-permissions) before delegating.

If you prefer a shell, the same exercise can start from a new temporary checkout in a local Rex terminal.

```sh
lab=$(mktemp -d "${TMPDIR:-/tmp}/rex-flow-lab.XXXXXXXX") &&
  cd "$lab" &&
  git init -b main &&
  git commit --allow-empty -m "Start Rex Flow lab" &&
  ~/.local/bin/rex-flow chat codex
```

If Git asks for an author identity, configure it for the disposable repository before the first commit.

### 2. Give the Orchestrator one goal

Copy this into the new coordinator. The review limit is part of the request.

```text
Run a Rex Flow exercise only in this new lab folder. If it is inside
another repository or contains unrelated work, stop and tell me.
If needed, initialize Git and create one empty initial commit.

1. Give Claude a fresh background task named calc. Implement add and
   subtract in calculator.py with standard-library unittest tests in
   test_calculator.py. Commit locally and record the test results.
2. Have Codex review calc. Wait for a complete verdict.
3. Request the same review again without forcing a new one. Compare
   the review launch IDs and tell me whether a duplicate started.
4. Once the original worker is idle, use followup to ask that same
   Claude worker to address any findings and add percent_of(value, rate)
   with a test that percent_of(200, 15) returns 30. Keep both terminals.
5. After a new commit and handoff, have Codex review the updated work
   once. Stop after at most two new review launches in total.
6. Report the worker block and launch IDs before and after the follow-up,
   both commit IDs, the review results and any remaining blockers.
   Save a coordinator checkpoint and mark unresolved blockers in backlog.

If the terminal is ambiguous or receipt is unconfirmed, stop and explain
what happened. Do not send input manually or retry automatically.
Do not merge, push, publish or close any agent.
```

### 3. Observe the run

Once Git is initialized, focus the coordinator and press **Ctrl+Cmd+B** if Agents is missing. The monitor and the coordinator share a tab. You can ask for a progress check if a step is still running.

| Check | Expected result |
| --- | --- |
| Isolation | The worker edits `rex/calc` in a separate checkout. The project’s main branch still has only the initial commit. |
| Background mode | Worker and reviewer appear as managed attempts. No extra visible tab is needed. |
| Duplicate review | Repeating the request for unchanged, intact evidence returns the same attempt and launch ID. |
| Follow-up | The worker block and launch ID stay the same. The second commit differs from the first. A receipt alone does not prove the new tests passed. |
| Second review | The corrected commit gets a distinct reviewer attempt when earlier reviewers are quiet. The first reviewer can stay open. |
| Stop condition | The coordinator reports the second verdict and stops, even if it says `CHANGES`. No automatic merge follows. |

On a managed worker row, press **Enter** to attach. Focus Agents again, select the same row and press **Esc** to hide the terminal. **Q** closes the monitor. **Ctrl+Cmd+B** reopens it. Avoid typing in the worker’s composer during this exercise.

A refusal can be the correct result. For example, a placeholder that looks like typed text prevents a follow-up. If the receipt is uncertain, inspect the **worker launch ID** in the error before releasing its reservation. See [unconfirmed delivery](reviews.md#unconfirmed-delivery).

### 4. Check memory across chats

After the coordinator confirms it saved a checkpoint, use **Ctrl+Cmd+O** to select the lab session and **Start a new Orchestrator**. Keep the existing conversation available. Choosing the old conversation would test Codex history instead of project memory.

> Where did we leave off in the calculator lab? Which worker owns the change, what did the last review cover, and what remains before a merge? Read the saved state only. Do not start work.

Expect the new coordinator to identify the task, check the latest evidence and report whether integration is still pending. It should not need the original transcript or start another worker. You can repeat the check with **Rex: Talk to Claude** in the same project.

### 5. Optional local integration

If the last review approved the current commit and exact handoff, you can explicitly ask for a local merge in this lab.

> Merge only calc locally if the approval is still valid. Run the calculator tests from the merged checkout. Report the commit and result. Do not push.

If the verdict is missing, stale or negative, leave the branch alone. Use the regression tests below to exercise changed reports without editing a live worker’s files. Merging retains worktrees and branches. A live project also has local state [outside the checkout](workflows.md#local-state).

## Manual regression: correct with tabs open

This uses real provider sessions. Run it only with a Rex Flow version where `rex-flow resume --help` lists `--isolated`. Start a fresh lab with the [shell commands in step 1](#1-create-a-disposable-project), which create the required initial commit. The folder picker alone does not initialize Git.

1. Tell the coordinator: “Spawn Claude task `calc` to implement `add` in `calculator.py` with a unittest and commit it. Have Codex review it once. Keep all terminals. Then wait for me.”
2. After both finish, select the **worker** row in Agents and press **Enter**. Type `unsent draft` without pressing Enter. Focus Agents, select the same row and press **Esc** to hide the pane.
3. Record `git rev-parse rex/calc` and the worker and reviewer block and launch IDs from the task’s attempts in `~/.local/bin/rex-flow status --json`.
4. Check that `calc` has a verified `READY` commit, a clean worker checkout, completed reports, quiet open agents and no unresolved delivery. Then tell the coordinator to run the command below once. Isolated correction needs current `CHANGES` or a concrete new note. This note covers either verdict.

   ```sh
   ~/.local/bin/rex-flow resume calc --isolated --note 'Add subtract with a unittest. Address any review findings.'
   ```

5. Before any second review, have the coordinator check `status --json` and `agents --json`. Only if the new worker is still busy, ask it to run this once, exactly as written, and show the refusal. Do not add a note or retry. If the worker has finished, skip this step and record the busy check as untested.

   ```sh
   ~/.local/bin/rex-flow resume calc --isolated
   ```

6. After a new `READY` handoff, check `status --json`, then ask for one Codex review of `calc`.

| Check | Expected result |
| --- | --- |
| New attempt | Task `calc` keeps its history and gains one background worker on a new branch and worktree. |
| Open terminals | The earlier blocks remain. Showing the old worker reveals the draft still unsent. |
| Earlier work | `rex/calc` still resolves to the recorded commit. |
| Resume while busy | The command without a note is refused and no extra worker starts. |
| Approval | The new commit has no approval until the new review returns one. |
| Review scope | The review covers `add` and `subtract` from the original base. It is the second reviewer attempt. |

If a condition is not met, record the refusal and wait or inspect the named terminal. Do not close agents or send the draft to force a pass.

## Targeted regression tests

Switch to the **Rex Flow source clone** for both test commands. These tests use disposable Git repositories and simulated Rex terminals. Neither command launches a provider.

```sh
python3 -B -m unittest discover -s tests -v \
  -k one_slot_review_loop \
  -k rewrite_during_final_check \
  -k repeated_review_returns \
  -k unconfirmed_follow_up_keeps \
  -k follow_up_note_stays \
  -k live_agent_without \
  -k new_coordinator_recalls \
  -k follow_up_types_nothing \
  -k concurrent_first_checkpoints
```

| Scenario | What the tests verify |
| --- | --- |
| One available slot | A busy child blocks another review. A quiet reviewer permits one new attempt without closing terminals. |
| Report rewritten during the last check | The target stays unchanged and the consumer stays queued until new approval. |
| Worker selection and receipt | Unsafe input is refused. Identical delivered feedback is skipped. Unconfirmed delivery keeps the reservation. |
| Project continuity | The startup brief asks for project context. Two concurrent first checkpoints survive. Separate repositories do not share notes. |

## DeepSeek without credentials

Run `python3 -B -m unittest discover -s tests -k deepseek -v`. These tests launch a temporary `dsh` executable through the Rex shell command. They check literal arguments, directory grants, failure status, notes on resume, context reuse, transfers, independent review and council reports. They use simulated Rex transport and make no model requests.

## Full suite

```sh
python3 -B -m unittest discover -s tests -v
```

Check that the runner actually discovered tests and finished with `OK`. The suite also covers session selection, monitor controls, provider discovery, linked worktrees, older Git layouts, missing memory roots and council snapshots. The automated suite cannot confirm how a live model follows instructions or how a new terminal layout renders. Use the live walkthrough for those checks.

[Back to Rex Flow](../README.md)
