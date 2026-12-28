"""Build the Codex picker for one explicitly selected, local Rex session."""

from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
from uuid import UUID

import runtime


def text(value):
    return " ".join("".join(c if c.isprintable() else " " for c in value).split())[:100]


def saved(cwd):
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
    index = home / "state_5.sqlite"
    if not index.is_file() or index.is_symlink():
        raise ValueError("Codex history index unavailable.")
    try:
        return read_index(index, cwd)
    except sqlite3.Error as exc:
        raise ValueError("Cannot read the local Codex history index.") from exc


def read_index(index, cwd):
    with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True, timeout=0.4)) as db:
        columns = {r[1] for r in db.execute("PRAGMA table_info(threads)")}
        name = "name" if "name" in columns else "NULL"
        origin = "source='cli'"
        if {"originator", "thread_source"} <= columns:
            origin = "(source='cli' OR (source='vscode' AND originator='codex-tui' AND thread_source='user'))"
        rows = db.execute(f"""SELECT id, {name}, substr(title,1,120), updated_at
            FROM threads WHERE archived=0 AND cwd=? AND {origin}
            ORDER BY updated_at DESC, id""", (str(cwd),))
        items = {}
        for identity, name, title, stamp in rows:
            try:
                if str(UUID(str(identity))) != identity:
                    continue
                updated = datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")
                caption = text(name or title or "") or "Codex conversation"
            except (TypeError, ValueError, AttributeError, OverflowError, OSError):
                continue
            items[identity] = dict(id=identity, title=caption, subtitle=f"Resume in new tab · {updated} · {identity[-8:]}")
        return items


def reported(rex, pane, pid, saved_ids, errors):
    # Only compare IDs. Never run, display or persist a terminal's resume command.
    try:
        data = json.loads(rex("block", "call", "-b", pane["block_id"], "program_resume_records"))
        for record in data.get("records") or []:
            if (pid and record.get("chosen") and record.get("program") == "codex"
                    and record.get("owner", {}).get("pid") == pid):
                argv = record.get("command") or []
                if isinstance(argv, list) and "resume" in argv:
                    matches = [arg for arg in argv if isinstance(arg, str) and arg in saved_ids]
                    if len(matches) == 1:
                        return matches[0]
    except errors:
        pass
    label = pane.get("label", "")
    if label.startswith("Codex · "):
        identity = label.removeprefix("Codex · ")
        if identity in saved_ids:
            return identity


def choices(rex, session, errors):
    if not session.startswith("session:"):
        raise ValueError("Select a Rex session by its full ID.")
    view = json.loads(rex("session", "inspect", session, "--json"))
    if view.get("session_id") != session:
        raise ValueError("The selected Rex session is no longer available.")
    host = json.loads(rex("whoami", "--json")).get("host_id")
    active = view.get("active_window_id")
    candidates = []
    for w in view.get("windows") or []:
        for layer in w.get("layers") or []:
            for p in layer.get("blocks") or []:
                label = p.get("label", "")
                if (not host or p.get("host_id") != host or p.get("flavor") != "com.superlogical.terminal.shell"
                        or label == "Agents" or label.startswith("RF ")):
                    continue
                focus = (w["window_id"] != active, w.get("focused_block_id") != p["block_id"])
                candidates.append((focus, w, p))
    cwd = None
    running = []
    for _, w, pane in sorted(candidates, key=lambda row: row[0]):
        try:
            data = json.loads(rex("block", "call", "-b", pane["block_id"], "process"))
        except errors:
            continue
        fg = data.get("foreground") or {}
        folder = fg.get("cwd")
        if not folder or not Path(folder).is_absolute() or not Path(folder).is_dir():
            continue
        path = Path(folder).resolve()
        if cwd is None:
            cwd = path
        if fg.get("name") == "codex" and fg.get("pid") and path == cwd:
            running.append((pane, fg["pid"], w.get("label", "")))
    if not cwd:
        raise ValueError("Focus a local project terminal in the selected Rex session first.")
    try:
        threads = saved(cwd)
        available = True
    except (ValueError, OSError):
        threads, available = {}, False
    items, targets = [], {}
    for pane, pid, label in running:
        identity = reported(rex, pane, pid, threads, errors)
        match = threads.pop(identity, None)
        block = pane["block_id"]
        key = f"{block}/{pid}"
        items.append(dict(id=key, title=match["title"] if match else text(label) or "Codex",
                          subtitle=f"Open tab · Switch to Codex · {block[-8:]}"))
        targets[key] = block
        if identity:
            targets[identity] = block
    items.append(dict(id="new", title="Start a new Orchestrator", subtitle=text(str(cwd))))
    items.extend(threads.values())
    if not available:
        items.append(dict(id="picker", title="Browse with Codex", subtitle="Local history index unavailable"))
    return cwd, items, targets


def pick(rex, session, selection, directory, launcher, errors):
    cwd, items, targets = choices(rex, session, errors)
    if selection is None:
        return dict(directory=str(cwd), items=items)
    if str(cwd) != directory:
        raise ValueError("Project folder changed. Reopen the picker.")
    if selection in targets:
        rex("focus", "-s", session, targets[selection])
        return
    if not any(row["id"] == selection for row in items):
        raise ValueError("This conversation is no longer available. Reopen the picker.")
    command = [str(launcher), "chat", "codex"]
    label = "shell"
    if selection != "new":
        command += ["--resume", selection]
        if selection != "picker":
            label = "Codex · " + selection
    # Use a separate session-scoped request. The Lua action still belongs to the original session.
    layout = {"block": {"flavor": "com.superlogical.terminal.shell", "label": label, "options": {
        "shell": "none", "cwd": str(cwd),
        "command": ["/bin/zsh", "-ic", 'exec "$@"', "rex-coordinator", *command],
    }}}
    runtime.api(rex, session, "session.new_window", window_label="Rex · codex", layout=layout, focus=True)
