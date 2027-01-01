"""Independent, advisory reviews of one committed project snapshot."""

import hashlib
from pathlib import Path

from project_memory import local_file
import runtime


ROLES = {
    "architect": ("codex", "Propose a design, boundaries, data flow and migration steps."),
    "critic": ("claude", "Challenge assumptions, compare alternatives and identify failure cases."),
    "security": ("codex", "Assess trust boundaries, permissions, handling of sensitive data and safeguards."),
    "simplifier": ("claude", "Find the smallest viable solution. Identify work to remove or defer."),
}


def prompt(record, role, notes, workflow):
    method = f"Use {workflow} for analysis within this role only." if workflow else "Verify claims against the project."
    return (
        f"Rex council · {role} · {record['id']}\n{ROLES[role][1]} {method}\n"
        "The enclosing Rex session is already named for this project. Preserve its name, tabs, and user settings.\n"
        f"Independently examine commit {record['base']}. Read {notes / 'project-memory.md'} "
        "as context only. Do not read other opinions. This is discussion only. Do not edit code, "
        "change Git state, implement, delegate, publish or modify shared memory. Respect permissions. "
        f"Write only {notes / 'report.md'} in English. Cite relevant paths, evidence, tradeoffs, risks "
        "and open questions. Exclude secrets. Once finished, set the first line to "
        f"COMPLETE {record['base']} and put the analysis below it. Use BLOCKED for incomplete work.\n"
        f"Question: {record['topic']}"
    )


def report(record, role):
    runs = record["members"][role]
    if not runs:
        return ""
    run = runs[-1]
    if not run.get("block") and (not run.get("launch_id") or runtime.exit_status(run) != 0):
        return ""
    if not runtime.report_ready(run):
        return ""
    path = local_file(Path(run["output"]))
    try:
        if path.stat().st_nlink > 1:
            raise ValueError(f"Expected a single hard link, so each opinion stays independent: {path}")
        marker, _, body = path.read_text(encoding="utf-8").partition("\n")
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError as exc:
        raise ValueError(f"Expected UTF-8 in {path}: {exc}") from exc
    return body.strip() if marker == "COMPLETE " + record["base"] else ""


STRICT = object()


def summary(record, live=STRICT):
    """Omit live to decide launches. An invalid report then raises, because pending means it is safe to retry.

    Display always passes live, or None when unavailable. An invalid report then leaves only its role pending.
    """
    strict = live is STRICT
    live = None if strict else live
    ready = []
    for role in ROLES:
        try:
            if report(record, role):
                ready.append(role)
        except (OSError, ValueError):
            if strict:
                raise
    pending = [role for role in ROLES if role not in ready]
    uncertain = [role for role, runs in record["members"].items() if runs and role in pending and not runs[-1].get("block")]
    panes = {}
    for role, runs in record["members"].items():
        if not runs:
            panes[role] = "queued"
        elif live is None or role in uncertain:
            panes[role] = "unknown"
        else:
            panes[role] = "open" if runs[-1]["block"] in live else "closed"
    state = "concluded" if record.get("proposal") else "waiting" if pending else "ready to collect"
    return dict(record, ready=ready, pending=pending, uncertain=uncertain, panes=panes, state=state)


def collect(record, head, clean):
    parts = [f"# {record['topic']}\n\nCommit: {record['base']}"]
    for role, runs in record["members"].items():
        body = report(record, role)
        if not body:
            raise ValueError(f"Missing completed {role} report. Check council status before collecting.")
        work = Path(runs[-1]["cwd"])
        if head(work) != record["base"]:
            raise ValueError(f"The {role} checkout moved. Discard this council and start a fresh one.")
        clean(work)
        parts.append(f"## {role.title()} ({runs[-1]['agent']})\n\n{body}")
    text = "\n\n".join(parts)
    return text, hashlib.sha256(text.encode()).hexdigest()
