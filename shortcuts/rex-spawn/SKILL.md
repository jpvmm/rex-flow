---
name: rex-spawn
description: Start one isolated worker in Rex when the user invokes rex-spawn.
---

Read the installed `rex-orchestrator` skill (Codex: `~/.agents/skills/rex-orchestrator/SKILL.md`, Claude Code: `~/.claude/skills/rex-orchestrator/SKILL.md`) and apply its **spawn** workflow to the user's request.

Inspect existing workers and ownership before dispatch. Use a verified source for related context or start fresh. A new task gets its own checkout and a background terminal by default.
