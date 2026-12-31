---
name: rex-resume
description: Resume a Rex Flow task or hand it off between Claude, Codex and DeepSeek when the user invokes rex-resume.
---

Read the installed `rex-orchestrator` skill (Codex: `~/.agents/skills/rex-orchestrator/SKILL.md`, Claude Code: `~/.claude/skills/rex-orchestrator/SKILL.md`) and apply its **resume** workflow to the user's request.

Check the worker's actual terminal first. For a live idle worker on the same task, use the guarded **followup** workflow. Use **resume** once all earlier terminals for that task have closed. A switch between providers uses **Agent handoff**.
