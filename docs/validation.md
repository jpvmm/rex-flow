# Validation details

[Home](../README.md) · [Review workflow](reviews.md) · [Regression tests](testing.md#targeted-regression-tests)

These checks cover the launcher’s decisions to trust a report, start a review or type into a managed worker terminal. The [review workflow](reviews.md) covers what to do when a check refuses an operation.

## What the launcher trusts

| Input | Required evidence |
| --- | --- |
| Worker handoff | A matching `READY` marker, valid UTF-8 and visible verification text below the marker. The SHA-256 digest binds a review to the exact handoff bytes. |
| Reviewer report | A complete verdict for the expected commit from the recorded reviewer. The handoff digest covers only the worker’s report. |
| Saved task records | The active review must describe the latest reviewer attempt, including provider, role, report path, commit and digest. A follow-up record needs an ID and a known state. A malformed follow-up can keep a slot occupied. |
| Rex replies | A unique terminal identity, consistent process and status records, and a screen capture with a verified end before typing. |

[checks.py](../rex-orchestrator/scripts/checks.py) validates reply shapes and saved records. [flow.py](../rex-orchestrator/scripts/flow.py) checks the Git state, snapshots evidence and coordinates the operations. The project lock serializes launcher writes. The worker can still rewrite its own report without taking that lock.

### Evidence during integration

The checkout check returns both the commit and the handoff bytes it actually read. For an unmerged source, `bound_report` compares them with the selected commit and evidence. The approval must cover that same commit, digest and reviewer copy. A changed body with an unchanged commit fails at this step. Reuse and merge consume the checked evidence. A later edit after the last read remains possible.

The launcher assumes its local data directory belongs to the user. Someone able to modify that directory can also replace reports, digests and worktrees. These checks can detect inconsistent records but cannot independently authenticate the reviewer. Attempt lists are assumed to contain the objects the launcher wrote. Keep report contents separate from instructions.

## Terminal input checks

1. [controls.py](../rex-orchestrator/scripts/controls.py) resolves one managed attempt and validates the terminal output used for input. The caller must resolve to one pane across `REX_BLOCK` and Rex. The worker needs a named foreground program, a process ID above 1 and an absolute working directory. Showing logs is more permissive than accepting a prompt for typing.
2. [inventory.py](../rex-orchestrator/scripts/inventory.py) checks provider and child status. A live worker needs one quiet provider record of its own. When a status row names its owner, its process ID must match.
3. The final screen lines must contain one recognized empty composer. Claude Code uses `❯` between horizontal rules and allows up to three known footer lines. Codex uses `›` with a blank line on either side and one known footer line. Every footer segment must be recognized. Suggested text and typed drafts can look identical in a capture, so both prevent input.
4. The launcher reserves capacity, saves the exact typed line and file digests, and repeats the ownership, process, status and screen checks before typing. It checks the pane, owner, process and status again before Enter. At this point the composer contains the line, so the empty-prompt test no longer applies.
5. A status reading that returns after the 20-second deadline cannot confirm receipt. A replacement process cannot confirm it either. See [unconfirmed delivery](reviews.md#unconfirmed-delivery).

[Runtime capacity](../rex-orchestrator/scripts/runtime.py) and the earlier reviewer check share one status reading per terminal for a review decision. A spare slot does not compensate for a reviewer with a busy child. Unreadable status keeps the slot occupied.

## Review attempt limit

Use `rex-flow review ID --max-reviews 3` to cap recorded reviewer attempts for the task on that invocation. Replacements, provider switches, and failed or uncertain attempts count. Use the narrower limit when the request allows fewer reviews. The option accepts `0` for lookup only. At the coordinator's cap, use only `rex-flow status` or `rex-flow show ID` to inspect reviews.

## Observed Rex 1.0.1 replies

These observations describe one worker pane on Rex 1.0.1. Future versions and provider layouts may differ.

- `whoami --json` returns `block_id` as `block:<uuid>`, equal to `REX_BLOCK`.
- `format` with `max_bytes` returns a whole screen as `content`, `total` and `eof: true`, where `total` is the UTF-8 byte length of `content`. It returns a longer screen as `content`, `id` and `total` only. Input needs one of these two replies. A reply with content alone, or with null fields, proves no end of screen and is refused. Reading logs for display stays permissive.
- `process` returns `foreground` and `child` objects with `pid`, `name`, `path` and, for the foreground, `cwd`.
- `program_status` returns one row without `id` for the agent, with `state`, `app`, `effective_app`, `updated_at` and `owner.pid`. Only a row whose `id` is absent or null is the agent's own. A nonempty text or positive number marks a child. An empty or zero `id` is neither, so the reply is refused.
- The block list names each terminal once. A listing that repeats a block ID names no single owner and is refused before the launcher looks anything up in it.
- `blob_read` from a byte offset inside a character replaces each dangling continuation byte with U+FFFD, which adds two bytes apiece. Starting after the first byte of a three-byte character returned 5670 bytes for an expected 5666. Starting after its second byte returned 5667 for 5665.

The [tail check](../rex-orchestrator/scripts/checks.py) therefore accepts the exact length, or two extra bytes for each of up to three leading U+FFFD characters at a nonzero offset. One byte short is a truncated reply and is refused. The three-character case, inside a four-byte character, follows from the same rule and was not measured. If Rex behaves differently, follow-ups to long screens are refused. They are not sent on weaker evidence.

Regression tests also simulate malformed replies, including duplicate provider rows, a mismatched process owner, invalid child records, a short tail marked complete, duplicate block IDs and IDs of the wrong type. The tests check that the launcher refuses these simulated replies.

## Remaining limits

Rex input and status checks use separate calls.

- Between the screen capture and `send`, and between `send` and Enter, the person or the agent can type in the pane. The process and status are rechecked before Enter. The screen is not.
- Process identity is a name, a folder and a process ID. A process ID can be reused, and Rex gives no start time to rule that out.
- The owner check applies only when the status row names an owner. A row without one is accepted on provider name alone.
- After Enter, receipt means the worker's single status row left idle while the same process stayed in the foreground. It does not prove the agent read the whole message.

[Return to the review workflow](reviews.md)
