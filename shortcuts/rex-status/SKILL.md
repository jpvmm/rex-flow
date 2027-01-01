---
name: rex-status
description: Check tasks and handoffs in Rex when the user invokes rex-status.
---

Read the installed `rex-orchestrator` skill (Codex: `~/.agents/skills/rex-orchestrator/SKILL.md`, Claude Code: `~/.claude/skills/rex-orchestrator/SKILL.md`) and apply its **status** workflow to the user's request.

Use Rex's native activity for live progress and Flow records for task evidence. Distinguish managed workers, reviewers and read-only native sessions. Use the launch ID to inspect a specific attempt. Report busy children, unconfirmed follow-ups and missing evidence separately from terminal placement.
