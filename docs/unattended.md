# Finite unattended attempts

Set `REX_FLOW_FINITE=1` on an existing task launch command to run an eligible detached worker or reviewer as a finite process. Each command makes its own choice.

```sh
REX_FLOW_FINITE=1 rex-flow run --task login
REX_FLOW_FINITE=1 rex-flow review login
REX_FLOW_FINITE=1 rex-flow resume login --fresh
```

The pilot covers Codex and Claude on a local Rex server. Rex Flow uses `codex exec` or `claude --print` in its existing detached blocks. Explicit tabs, tasks saved with tab placement, standalone providers, coordinator chats, councils, and DeepSeek keep their usual launch behavior. Use `--background` to select detached placement for a task saved with tab placement.

## Eligibility

- Rex Flow must already have the explicit `bypass` permission policy. Finite launches carry the same permission flag as interactive launches under that policy. The policy grants the provider local access to the checkout and notes. See [agent permissions](operations.md#agent-permissions).
- The provider's local help must advertise the required finite mode and flags. Rex Flow also checks the physical Git checkout, linked worktree registration, and local access to the checkout and notes.
- The provider must already record trust for the canonical main checkout. A conflicting entry for the launch checkout causes a refusal. Claude trust is read from `~/.claude.json`. Custom Claude configuration directories are outside the pilot because `--print` skips the trust dialog. Codex trust is read from `config.toml` in its usual configuration directory or absolute `CODEX_HOME`. This check requires Python 3.11 or later for Codex.

If a check refuses the launch, unset `REX_FLOW_FINITE` and use the interactive provider under its existing permissions. Rex Flow keeps failed capability checks out of the attempt history. A queued task stays queued when its capability check fails. If the checkout has already been prepared and a later path check fails, inspect it and use `resume --fresh` once the path is usable. The checks read local settings before dispatch. Config edits after that check, provider sign-in, managed restrictions, and separate hook approvals can still affect startup.

## Review and recovery

The background process records a receipt for the specific attempt after the provider exits. Review, approval, and reuse require a valid receipt with exit code zero plus the existing full commit and handoff checks. A missing, invalid, or nonzero receipt makes that attempt's report ineligible. An idle or done status cannot stand in for a receipt. A receipt records process exit and still requires independent review before integration.

Use the existing logs and launch identity to inspect failures. Confirm closure before retrying. If a launch is uncertain, check for its block first and use `--checked` only after confirming it is closed or absent. Rex Flow never replays an uncertain launch automatically.

To correct a finite worker's result, run `resume ID --fresh` once the existing worker and reviewer blocks are closed. Use `--note` for additional instructions. The new attempt reads the original notes and any verified `CHANGES` feedback. Review the corrected commit in another independent attempt. `followup` cannot type into a finite worker. When a new task requests reuse, finite mode copies verified handoff evidence into its notes and starts a new conversation.

The receipt lives next to the attempt's checkout and notes. It ties a local process result to that attempt and assumes the local account and Rex Flow state are trusted. It does not authenticate output against another process with the same account's filesystem access. The mode starts one provider invocation. It does not impose a time limit or schedule another attempt.
