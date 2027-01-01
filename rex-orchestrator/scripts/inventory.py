"""Join project records and live terminal metadata without inferring successful work."""

from dataclasses import asdict, dataclass
from datetime import datetime
import json
import re
from pathlib import Path
import time

import checks
import native
import runtime


PRIORITY = ("blocked", "error", "attention", "working", "starting", "unknown", "idle", "done", "closed")


@dataclass(frozen=True)
class Agent:
    task: str
    role: str
    provider: str
    state: str
    updated: str
    key: str = ""
    block: str = ""
    placement: str = "placed"
    timestamp: float = 0
    origin: str = "managed"
    host: str = ""
    superseded: bool = False

    def identity(self):
        return self.key, self.block, self.host, self.placement

    def public(self):
        return asdict(self)

    @property
    def archived(self):
        if self.placement == "detached" and self.state != "done":
            return False
        old = time.time()-self.timestamp > 300
        return ((self.superseded and self.placement == "closed")
                or (old and self.state in ("done", "closed"))
                or (old and self.origin == "native" and self.state in ("idle", "error", "unknown")))


records = checks.status_records


def reported_by(records, provider):
    aliases = {"claude": ("claude", "claude-code"), "deepseek": ("deepseek", "dsh")}.get(provider, (provider,))
    return [r for r in (records or []) if (r.get("effective_app") or r.get("app")) in aliases]


def unsettled(records, provider, exited=False, pid=None):
    """Name why this terminal may still act. None needs one quiet provider root and no contrary record.

    After the provider process exited its root record says nothing, but a child can outlive it.
    With pid, a root that names its owner must name that process."""
    roots = [r for r in reported_by(records, provider) if not r.get("id")]
    if len(roots) > 1:
        return f"{len(roots)} conflicting {provider} status records"
    root = roots[0] if roots else None
    if not exited:
        if not root:
            return f"no {provider} status record"
        if pid is not None and (root.get("owner") or {}).get("pid") not in (None, pid):
            return f"the {provider} status belongs to another process"
        if root.get("state") not in ("idle", "done"):
            return f"{provider} is {root.get('state') or 'unknown'}"
    for row in records:
        if row is not root and row.get("state") not in ("idle", "done"):
            name = row.get("id") or row.get("effective_app") or row.get("app") or "unnamed"
            return f"child {name} is {row.get('state') or 'unknown'}"
    return None


# Prompt mark, whether rules frame the composer, footer lines allowed below it, and the only
# segments a footer line may hold, joined by " · ". Any other text can be a dialog.
COMPOSERS = {
    "claude": ("❯", True, (0, 3), r"[⏵⏸]+ [a-z ]+ on \(shift\+tab to cycle\)|\? for shortcuts"),
    "codex": ("›", False, (1, 1), r"gpt-[\w.-]+( \w+)?|\d{1,3}% context left|\? for shortcuts"),
}


def prompt_problem(screen, provider):
    """Name why the visible screen does not end in one empty input prompt. None means it does.

    Plain text cannot tell a placeholder suggestion from a typed draft, so both are refused.
    Every line near the prompt must be a known part of the provider's composer."""
    lines = [line.rstrip() for line in screen.rstrip().splitlines()][-12:]
    mark, framed, (fewest, most), footer = COMPOSERS[provider]
    found = [i for i, line in enumerate(lines) if line.startswith(mark)]
    if not found:
        return f"no {provider} input prompt at the bottom of the screen"
    row = found[-1]
    if lines[row] != mark:
        return "the prompt holds text, a suggestion or a menu choice"

    def edge(line):
        return bool(line) and not line.strip("─") if framed else not line
    below = lines[row+1:]
    # Both neighbors must be in the capture. A prompt on its first or last line shows too little.
    if not row or not below or not edge(lines[row-1]) or not edge(below[0]):
        return "the lines around the prompt are not an empty composer"
    rest = [line for line in below[1:] if line.strip()]
    if not fewest <= len(rest) <= most or not all(
            re.fullmatch(footer, part) for line in rest for part in line.strip().split(" · ")):
        return "unrecognized text below the prompt"
    return None


def root_state(records, provider, pid):
    """State of the provider's single root record, if it does not name another process as owner.

    A child, another program, a second root or another owner never stands in for it."""
    roots = [r for r in reported_by(records, provider) if not r.get("id")]
    if len(roots) != 1 or (roots[0].get("owner") or {}).get("pid") not in (None, pid):
        return None
    return roots[0].get("state")


def activity(records, provider):
    matches = reported_by(records, provider)
    if not matches:
        return "unknown", 0
    roots = [r for r in matches if not r.get("id")]
    if len(roots) > 1:
        # Two roots can say working and idle at once. Neither frees a slot.
        return "unknown", 0
    root = roots[0] if roots else None
    current = root or max(matches, key=lambda r: r.get("updated_at") or "")
    try:
        stamp = datetime.fromisoformat((current.get("updated_at") or "").replace("Z", "+00:00")).timestamp()
    except (ValueError, OSError, OverflowError):
        stamp = 0
    state = current.get("state")
    return state if state in ("idle", "working", "done", "blocked", "error") else "unknown", stamp


def managed(project, session, rex, errors):
    project.load()
    live = runtime.blocks(rex, session)
    result, seen, all_blocks = [], set(), None
    latest = set()
    replies = {}

    def terminal(block, method):
        key = block, method
        if key not in replies:
            replies[key] = None
            try:
                replies[key] = json.loads(rex("block", "call", "-b", block, method))
            except errors:
                pass
        return replies[key]

    for name, role, run in reversed(list(runtime.attempts(project))):
        block = run.get("block", "")
        identity = run.get("launch_id") or block
        if not identity or identity in seen:
            continue
        pane = live.get(block)
        if not pane and run.get("rex_session") != session:
            continue
        if not pane and run.get("rex_session") == session and block:
            # A terminal moved to another session is not a closed terminal.
            if all_blocks is None:
                all_blocks = set(rex("block", "ls", "-A", "--short=false", "-q").splitlines())
            if block in all_blocks:
                continue
        seen.add(identity)
        superseded = (name, role) in latest
        latest.add((name, role))
        started = run.get("started", 0)
        stamp = started
        placement = pane["placement"] if pane else "closed" if block or run.get("checked_absent") else "uncertain"
        try:
            code = runtime.exit_status(run)
            if code is not None:
                stamp = Path(run["exit_file"]).stat().st_mtime if run.get("exit_file") else started
                state = "error" if code else "closed"
            elif pane and run["agent"] == "deepseek":
                data = terminal(block, "process")
                state = "unknown"
                if isinstance(data, dict):
                    last_exit = data.get("last_exit")
                    if last_exit is None and ("last_exit" in data or isinstance(data.get("foreground"), dict)):
                        state = "working"
                    elif isinstance(last_exit, dict) and type(last_exit.get("exit_code")) is int:
                        state = "error" if last_exit["exit_code"] else "closed"
            elif pane:
                data = terminal(block, "program_status")
                state, when = activity(records(data), run["agent"])
                stamp = when or started
                if state == "unknown" and run.get("launch_mode") == "background":
                    state = "attention" if time.time()-started >= 25 else "starting"
            else:
                state = "closed" if block or run.get("checked_absent") else "attention"
                if state == "closed":
                    stamp = 0
        except errors:
            state = "unknown"
        updated = time.strftime("%H:%M:%S", time.localtime(stamp)) if stamp else ""
        result.append(Agent(name, role, run["agent"], state, updated, identity, block,
                            placement, stamp, host=(pane or {}).get("host_id", ""), superseded=superseded))
    return result


def external(project):
    runs = [r for _, _, r in runtime.attempts(project)]
    paths = [Path(r["cwd"]) for r in reversed(runs)
             if r.get("cwd") and Path(r["cwd"]).is_dir() and Path(r["cwd"]).resolve().is_relative_to(project.home)]
    excluded = {r["session_id"] for r in runs if r.get("session_id")}
    items, warnings = native.discover(project.root, paths, excluded)
    agents = [Agent(item["task"], item["role"], item["provider"], item["state"],
                    item["updated"], item["key"], placement="native", origin="native",
                    timestamp=item["timestamp"]) for item in items]
    return agents, warnings


def ordered(agents):
    return sorted(agents, key=lambda a: (PRIORITY.index(a.state), -a.timestamp, a.task, a.role))
