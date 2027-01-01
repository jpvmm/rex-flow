---
name: rex-parallel
description: Dispatch a task plan with dependencies in Rex when the user invokes rex-parallel.
---

Read the installed `rex-orchestrator` skill (Codex: `~/.agents/skills/rex-orchestrator/SKILL.md`, Claude Code: `~/.claude/skills/rex-orchestrator/SKILL.md`) and apply its **parallel** workflow to the user's request.

Preview the plan with `parallel FILE --dry-run`. Give every task one owner, its references, constraints and acceptance evidence. Fill available capacity with independent work only. After dispatch, distinguish started tasks from tasks waiting for a slot or a merged dependency.
