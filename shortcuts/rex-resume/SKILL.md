---
name: rex-resume
description: Resume a Rex Flow task or hand it off between Claude, Codex and DeepSeek when the user invokes rex-resume.
---

Read the installed `rex-orchestrator` skill (Codex: `~/.agents/skills/rex-orchestrator/SKILL.md`, Claude Code: `~/.claude/skills/rex-orchestrator/SKILL.md`) and apply its **resume** workflow to the user's request.

Check the task's evidence and terminal activity. Prefer `resume ID --isolated` for a verified correction while a completed attempt stays open. Use `resume ID --isolated --note '...'` for explicit new work when the task meets the same checkout and evidence safeguards. Use **resume** with feedback once all earlier terminals are confirmed closed. Leave completed terminals open for history. Stop a live agent only when the user explicitly requests stopping that attempt.

Use one guarded **followup** only when the isolated path is ineligible and the worker meets the follow-up safeguards. Never retry an uncertain send, even after `--cancel`. Never type into the terminal or clear a draft. A switch between providers needs the user's authorization and uses **Agent handoff**.
