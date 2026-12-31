---
name: rex-merge
description: Integrate an approved task locally in Rex when the user invokes rex-merge.
---

Read the installed `rex-orchestrator` skill (Codex: `~/.agents/skills/rex-orchestrator/SKILL.md`, Claude Code: `~/.claude/skills/rex-orchestrator/SKILL.md`) and apply its **merge** workflow to the user's request.

Check the target checkout and branch, the approved commit and the exact handoff bytes. A changed report requires a new review. Keep the integration local and report verification results.
