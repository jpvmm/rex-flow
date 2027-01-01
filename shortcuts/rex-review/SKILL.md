---
name: rex-review
description: Review a task with a different provider in Rex when the user invokes rex-review.
---

Read the installed `rex-orchestrator` skill (Codex: `~/.agents/skills/rex-orchestrator/SKILL.md`, Claude Code: `~/.claude/skills/rex-orchestrator/SKILL.md`) and apply its **review** workflow to the user's request.

Check the current commit, handoff and latest attempt. Report a matching intact review without opening another reviewer. Reserve `--new` for an explicit request for a fresh review of identical evidence. Count every launch against the skill's round limit and any tighter one. At the limit use `show ID` or `status` only, never `review`.
