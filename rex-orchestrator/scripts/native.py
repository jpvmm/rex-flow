"""Read-only discovery of project-local, provider-managed background sessions."""

from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import time
from collections import OrderedDict


MAX_AGENTS = 128
TAIL_BYTES = 128 * 1024
MAX_SCAN = 4 * 1024 * 1024
STALE_SECONDS = 15 * 60
_turns = OrderedDict()
_next_path = {}
EVENTS = {"task_started": "working", "task_complete": "done", "turn_aborted": "idle",
          "turn_started": "working", "turn_complete": "done", "turn_failed": "error"}
CLAUDE_STATES = {
    "running": "working", "working": "working", "busy": "working",
    "waiting": "blocked", "needs_input": "blocked", "blocked": "blocked",
    "error": "error", "failed": "error", "done": "done", "completed": "done",
    "idle": "idle", "stopped": "idle",
}


def _row(provider, identity, state, stamp, role, label=None):
    updated = datetime.fromtimestamp(stamp).strftime("%H:%M:%S") if stamp else ""
    return dict(key=f"native:{provider}:{identity}", native_id=identity, provider=provider,
                task=label or f"{provider.title()} · {identity[-6:]}", role=role,
                state=state, updated=updated, timestamp=float(stamp))


def _codex_turn(home, path, identity, updated):
    # An open spawn edge can outlive many turns. Only lifecycle events establish activity.
    file = Path(path)
    sessions = home / "sessions"
    expected = file.name == f"{identity}.jsonl" or file.name.endswith(f"-{identity}.jsonl")
    if (not expected or not file.is_absolute() or not file.is_relative_to(sessions)
            or file.resolve() != file or not file.is_file()):
        return "unknown", updated
    stat = file.stat()
    inode, cursor, old_state, old_time = _turns.get(file, (None, 0, "unknown", updated))
    if inode != stat.st_ino or stat.st_size < cursor:
        cursor, old_state, old_time = 0, "unknown", updated
    start = max(cursor, stat.st_size-MAX_SCAN)
    if start != cursor:
        old_state, old_time = "unknown", updated
    with file.open("rb") as log:
        log.seek(start)
        data = log.read(MAX_SCAN)
    end = data.rfind(b"\n") + 1
    # Leave an incomplete event for the next scan. Never cache message bodies.
    if start > cursor:
        data = data[data.find(b"\n")+1:end]
    else:
        data = data[:end]
    state, stamp = old_state, old_time
    for line in reversed(data.splitlines()):
        if b'"event_msg"' not in line or len(line) > TAIL_BYTES:
            continue
        try:
            event = json.loads(line)
            if event.get("type") != "event_msg":
                continue
            marker = EVENTS.get(event["payload"]["type"])
            if marker:
                when = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
                state, stamp = marker, when.timestamp()
                break
        except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
            continue
    _turns[file] = stat.st_ino, start+end, state, stamp
    _turns.move_to_end(file)
    if len(_turns) > MAX_AGENTS:
        _turns.popitem(last=False)
    if state == "working" and time.time()-stat.st_mtime > STALE_SECONDS:
        return "unknown", stamp
    return state, stamp


def _codex(paths, excluded, warnings):
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
    index = home / "state_5.sqlite"
    if index.is_symlink() or not index.is_file():
        warnings.add("Codex index unavailable")
        return
    slots = ",".join("?" for _ in paths)
    query = f"""SELECT c.id, c.agent_role, c.agent_path, c.rollout_path, c.updated_at, e.status
                FROM thread_spawn_edges e JOIN threads c ON c.id=e.child_thread_id
                JOIN threads p ON p.id=e.parent_thread_id
                WHERE p.archived=0 AND c.archived=0
                  AND p.cwd IN ({slots}) AND c.cwd IN ({slots})
                ORDER BY c.updated_at DESC LIMIT ?"""
    with closing(sqlite3.connect(index.as_uri()+"?mode=ro", uri=True, timeout=0.2)) as db:
        deadline = time.monotonic() + 0.5
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        found = db.execute(query, (*paths, *paths, MAX_AGENTS+1)).fetchall()
    if len(found) > MAX_AGENTS:
        warnings.add("Codex results limited")
    for identity, role, path, rollout, updated, edge in found[:MAX_AGENTS]:
        if identity in excluded or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", identity):
            continue
        if role not in ("worker", "explorer", "reviewer", "default"):
            role = "subagent"
        leaf = (path or "").split("/")[-1]
        label = leaf if re.fullmatch(r"[a-z][a-z0-9_-]{0,23}", leaf) else None
        try:
            state, stamp = _codex_turn(home, rollout or "", identity, updated or 0)
        except (OSError, RuntimeError):
            state, stamp = "unknown", updated or 0
        if state == "working" and edge != "open":
            state = "unknown"
        if state == "unknown":
            warnings.add("Codex turn data incomplete")
        yield _row("codex", identity, state, stamp, role, label)


def _claude(paths, excluded, warnings):
    exe = Path(shutil.which("claude") or Path.home() / ".local/bin/claude")
    if not exe.is_absolute() or not exe.is_file():
        warnings.add("Claude CLI unavailable")
        return
    deadline = time.monotonic() + 3
    root, *children = paths
    index = _next_path.get(root, 0) % max(1, len(children))
    for path in [root, *children[index:], *children[:index]]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            warnings.add("Claude results limited")
            return
        if path != root:
            _next_path[root] = (children.index(path)+1) % len(children)
        try:
            result = subprocess.run(
                [str(exe), "--restricted", "--strict-mcp-config", "agents", "--json", "--all", "--cwd", path],
                cwd=Path.home(), timeout=min(remaining, 2), check=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            if len(result.stdout) > 2_000_000:
                raise ValueError("Claude inventory too large")
            records = json.loads(result.stdout)
            if not isinstance(records, list):
                raise ValueError("Unknown Claude inventory")
        except (OSError, ValueError, subprocess.SubprocessError):
            warnings.add("Claude inventory unavailable")
            continue
        for item in records:
            try:
                if item["cwd"] != path or item["kind"] != "background":
                    continue
                identity = item.get("sessionId") or item["id"]
                if identity in excluded or (item.get("id") and item["id"] in excluded):
                    continue
                if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", identity):
                    continue
                state = CLAUDE_STATES.get(item.get("state") or item.get("status"), "unknown")
                stamp = (item.get("completedAt") or item.get("updatedAt") or item.get("startedAt") or 0)/1000
                if not item.get("completedAt") and not item.get("updatedAt"):
                    # Some Claude versions only return a start time. Stat the session file, never read it.
                    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").resolve()
                    folder = re.sub(r"[^a-zA-Z0-9]", "-", path)
                    log = home / "projects" / folder / f"{identity}.jsonl"
                    if log.resolve() == log and log.is_file():
                        stamp = max(stamp, log.stat().st_mtime)
                yield _row("claude", identity, state, stamp, "background")
            except (KeyError, TypeError, ValueError, OSError, OverflowError, AttributeError):
                warnings.add("Claude record unavailable")


def discover(root: Path, worktrees: list[Path], managed_ids: set[str]) -> tuple[list[dict], list[str]]:
    """Return display metadata and capability warnings, independently for each provider."""
    warnings = set()
    paths = {}
    for path in (root, *worktrees):
        if len(paths) >= 128:
            warnings.add("Native worktree scan limited")
            break
        try:
            paths[str(Path(path).resolve())] = None
        except (OSError, ValueError, RuntimeError):
            warnings.add("Native worktree unavailable")
    rows = {}
    for name, provider in (("Codex", _codex), ("Claude", _claude)):
        try:
            for row in provider(paths, managed_ids, warnings):
                rows[row["key"]] = row
                if len(rows) == MAX_AGENTS*2:
                    warnings.add("Native results limited")
                    break
        except (OSError, sqlite3.Error, subprocess.SubprocessError, TypeError, ValueError,
                KeyError, OverflowError, AttributeError, RuntimeError):
            warnings.add(f"{name} inventory unavailable")
    return list(rows.values()), sorted(warnings)
