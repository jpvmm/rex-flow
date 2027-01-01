---
name: rex-resume
description: Resume a Rex Flow task or hand it off between Claude, Codex and DeepSeek when the user invokes rex-resume.
---

Read the installed `rex-orchestrator` skill (Codex: `~/.agents/skills/rex-orchestrator/SKILL.md`, Claude Code: `~/.claude/skills/rex-orchestrator/SKILL.md`) and apply its **resume** workflow to the user's request.

Check the task's terminals first. Use **resume** with feedback once all earlier terminals have closed. While the worker is open and idle, one guarded **followup** is allowed. Never retry an uncertain send, even after `--cancel`. Never type or assume the terminal will close by itself. A switch between providers needs the user's authorization and uses **Agent handoff**.
