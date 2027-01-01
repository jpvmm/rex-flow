# Choose models for each role

You can set the model and effort that Rex Flow requests from Codex and Claude Code. This is optional. Without it, each CLI uses its own defaults.

## Configure a machine

Create `~/.config/rex/flow-models.json` on the machine that runs Rex Flow. Each machine has its own file, so configure a remote host on that host.

This example pairs an economical Codex implementer with a strong Claude reviewer. Replace the placeholders with model IDs or aliases that your CLIs accept.

```json
{
  "codex": {
    "worker": {"model": "your-economical-model-id", "effort": "medium"}
  },
  "claude": {
    "reviewer": {"model": "your-strong-model-id", "effort": "high"}
  }
}
```

Choose different models for the implementer and the reviewer. To cover Claude workers with Codex reviews, add `claude.worker` and `codex.reviewer`.

## Settings

The top-level keys are `codex` and `claude`. Each one accepts these roles, and every provider and role is optional.

| Role | Applies to |
| --- | --- |
| `worker` | Implementers |
| `reviewer` | Reviewers |
| `coordinator` | `rex-flow chat`, including resumed chats, and `rex-flow auto` |
| `council` | All council advisers on that provider |

Each role takes a required `model` and an optional `effort` of `low`, `medium`, or `high`.

- A configured role requests its `model` and `effort` when Rex Flow launches it.
- A role without `effort` keeps the CLI's default effort.
- An unset role keeps the CLI's default model and effort. Roles do not inherit from each other.

DeepSeek and `rex-flow terminal` do not use this file. Agents that are already running keep their settings.

Rex Flow rejects an invalid file or an unknown key with an error before the affected launch. It does not fall back to defaults. Fix the reported entry and retry.

## Check what was requested

From your project, run `~/.local/bin/rex-flow doctor` to see the configured choices. After a launch, `~/.local/bin/rex-flow status --json` shows `requested_model` and `requested_effort` for attempts that had them.

A requested model is not a verified one. Account access or provider settings can change what runs. When it matters, check the model inside the agent's session.

If you ask the coordinator for a model that differs from the file, it tells you about the mismatch. It edits the file only when you ask.

## Return to the defaults

To revert one role, remove its entry. To revert everything, delete `~/.config/rex/flow-models.json`. The change applies to later launches.
