"""Terminal monitor for managed Rex blocks and project-local provider activity."""

import curses
from dataclasses import replace
import fcntl
import json
import os
import subprocess
import tempfile
import threading
import time
import unicodedata

import inventory
from inventory import Agent


STATES = {
    "blocked": ("! Needs input", curses.COLOR_YELLOW),
    "attention": ("! Inspect", curses.COLOR_YELLOW),
    "error": ("× Error", curses.COLOR_RED),
    "working": ("● Running", curses.COLOR_CYAN),
    "starting": ("◌ Starting", curses.COLOR_CYAN),
    "unknown": ("? Unknown", curses.COLOR_MAGENTA),
    "idle": ("○ Idle", curses.COLOR_WHITE),
    "done": ("✓ Done", curses.COLOR_GREEN),
    "closed": ("– Closed", curses.COLOR_WHITE),
}


def relevant(line):
    try:
        event = json.loads(line)["payload"]["event"]
        return (event["type"] in ("block_created", "block_closed", "block_placed", "block_detached")
                or (event["type"] == "block_event" and event["payload"].get("name") in
                    ("program_status_changed", "program_status_removed", "child_exited")))
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


class Recent:
    """Retain only bounded metadata, never terminal output or task goals."""
    def __init__(self, path):
        self.path = path
        self.known = {}
        self.reload()

    def reload(self):
        path = self.path
        self.entries = []
        try:
            if path.is_file() and not path.is_symlink() and path.stat().st_size < 512000:
                data = json.loads(path.read_text())
                self.entries = [a for a in data if isinstance(a, dict) and a.get("state") in STATES
                                and isinstance(a.get("key"), str)][-256:]
        except (OSError, TypeError, ValueError):
            pass

    def record(self, rows):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.reload()
            previous = {e["key"]: e["state"] for e in self.entries}
            changes = [dict(key=a.key, state=a.state, timestamp=int(time.time()), task=a.task, role=a.role,
                            provider=a.provider, origin=a.origin) for a in rows
                       if previous.get(a.key, self.known.get(a.key)) != a.state]
            if changes:
                self.entries = (self.entries + changes)[-256:]
                with tempfile.NamedTemporaryFile("w", dir=self.path.parent, delete=False) as out:
                    json.dump(self.entries, out)
                os.replace(out.name, self.path)
            self.known = {a.key: a.state for a in rows}
        times = {e["key"]: e.get("timestamp") for e in self.entries if e["state"] == "closed"}
        for i, row in enumerate(rows):
            when = times.get(row.key)
            if row.state == "closed" and not row.timestamp and isinstance(when, int):
                rows[i] = replace(row, timestamp=when, updated=time.strftime("%H:%M:%S", time.localtime(when)))

    def missing(self, rows):
        seen = {r.key for r in rows}
        for e in reversed(self.entries):
            if e["key"] in seen:
                continue
            seen.add(e["key"])
            try:
                stamp = int(e["timestamp"])
                state = e["state"] if e["state"] in ("done", "error", "closed") else "unknown"
                yield Agent(str(e["task"]), str(e["role"]), str(e["provider"]), state,
                            time.strftime("%H:%M:%S", time.localtime(stamp)), e["key"],
                            placement="history", timestamp=stamp, origin="history")
            except (KeyError, OSError, TypeError, ValueError, OverflowError):
                continue


class Feed:
    def __init__(self, project, session, executable):
        self.project, self.session, self.executable = project, session, executable
        self.dirty = threading.Event()
        self.stopped = threading.Event()
        self.discover = threading.Event()
        self.discover.set()
        self.data = (None, [], "Loading…", "")
        self.process = None
        self.external = ([], ["Checking native agents…"])
        self.history = Recent(project.home / ("activity-" + session.split(":")[-1] + ".json"))

    def events(self):
        while not self.stopped.is_set():
            try:
                with subprocess.Popen([self.executable, "--autostart=false", "events", "-s",
                                       self.session, "--json"], stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL) as process:
                    self.process = process
                    if self.stopped.is_set():
                        process.terminate()
                        return
                    for line in process.stdout:
                        if relevant(line):
                            self.dirty.set()
            except OSError:
                pass
            self.stopped.wait(5)

    def collect_native(self):
        while True:
            self.discover.wait()
            if self.stopped.is_set():
                return
            self.discover.clear()
            try:
                self.external = inventory.external(type(self.project)())
            except Exception:
                self.external = ([], ["Native inventory unavailable"])
            self.dirty.set()

    def refresh(self):
        self.discover.set()
        self.dirty.set()

    def collect(self):
        while not self.stopped.is_set():
            self.dirty.clear()
            try:
                managed = self.project.monitored_agents(self.session)
                external, warnings = self.external
                current = inventory.ordered(managed + external)
                notices = list(warnings)
                try:
                    self.history.record(current)
                except OSError:
                    notices.append("History unavailable")
                self.data = (current, list(self.history.missing(current)),
                             time.strftime("%H:%M:%S"), " · ".join(notices))
            except Exception:
                self.data = (None, [], "Retrying…", "Rex unavailable")
            self.dirty.wait(4)
            self.stopped.wait(0.15)

    def start(self):
        for target in (self.events, self.collect_native, self.collect):
            threading.Thread(target=target, daemon=True).start()

    def stop(self):
        self.stopped.set()
        self.dirty.set()
        self.discover.set()
        if self.process and self.process.poll() is None:
            self.process.terminate()


def clip(text, width):
    clean = []
    for ch in str(text):
        if not ch.isprintable():
            continue
        cells = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if cells > width:
            return "".join(clean[:-1])+"…" if clean else ""
        clean.append(ch)
        width -= cells
    return "".join(clean)


def draw(screen, project, agents, offset, checked, colors, *, selected=0, history=False,
         hidden=0, message="", logs=None):
    screen.erase()
    height, width = screen.getmaxyx()
    width -= 2

    def write(y, x, text, style=0, limit=None):
        room = width-x
        if room > 0 and 0 <= y < height:
            screen.addstr(y, x+1, clip(text, min(room, limit or room)), style)

    bold = curses.A_BOLD
    if width < 22 or height < 9:
        write(0, 0, "Agents · Resize pane")
        write(1, 0, "q Close")
        screen.refresh()
        return 0
    write(0, 0, ("HISTORY" if history else "AGENTS")+"  /  "+project, bold, max(1, width-12))
    write(0, width-10, checked)
    write(1, 0, "─"*width)
    if logs is not None:
        write(2, 0, "Terminal output · Esc Back", bold)
        for y, line in enumerate(logs.splitlines()[-(height-4):], 3):
            write(y, 0, line)
        screen.refresh()
        return offset
    items = agents or []
    counts = [f"{n} {name}" for state, name in (
        ("working", "running"), ("blocked", "waiting"), ("error", "failed"), ("attention", "inspect"),
        ("starting", "starting"), ("idle", "idle"), ("unknown", "unknown"), ("done", "done"), ("closed", "closed")
    ) if (n := sum(a.state == state for a in items)) or state == "working"]
    if hidden:
        counts.append(f"{hidden} archived")
    write(2, 0, " · ".join(counts) if agents is not None else "Synchronizing…", bold)
    wide = width >= 77
    step = 1 if wide else 2
    start = 5 if wide else 4
    capacity = max(1, (height-3-start)//step)
    offset = max(0, min(offset, selected, len(items)-capacity))
    offset = max(offset, selected-capacity+1)
    if wide and items:
        write(4, 0, "  TASK             ROLE         ENGINE    LOCATION    ACTIVITY       UPDATED", bold)
    if not items and agents is not None:
        write(4, 0, "No current work. H opens history." if hidden else "No agents yet.")
    for index, row in enumerate(items[offset:offset+capacity], offset):
        y = start + step*(index-offset)
        state, _ = STATES[row.state]
        place = {"detached":"Background", "placed":"Visible"}.get(row.placement, row.placement.title())
        name_width = min(15, width-16)
        safe_label = clip(row.task, name_width)
        chosen = index == selected
        style = colors.get(row.state, 0) | bold
        write(y, 0, ("› " if chosen else "  ")+safe_label.ljust(name_width), curses.A_REVERSE if chosen else bold)
        if wide:
            write(y, 19, row.role.title(), limit=12)
            write(y, 32, row.provider.title(), limit=9)
            write(y, 42, place, limit=11)
            write(y, 54, state, style)
            write(y, 69, row.updated)
        else:
            write(y, width-13, state, style)
            write(y+1, 2, f"{row.role.title()} · {row.provider.title()} · {place}")
    if items and selected < len(items):
        row = items[selected]
        if not message:
            if row.origin != "managed":
                message = f"{row.origin.title()} · Read only · {row.updated}"
            elif row.placement == "closed":
                message = "R Resume closed task"
            elif row.placement == "uncertain":
                message = "Launch unconfirmed. Inspect before retrying."
            else:
                message = "Enter Show   Esc Hide   L Output   X Stop"
    write(height-3, 0, "─"*width)
    write(height-2, 0, message, bold)
    footer = "↑↓ Select   H "+("Current" if history else "History")+"   r Refresh   Q Close"
    write(height-1, 0, footer if width >= 48 else "↑↓  H History  r  Q")
    screen.refresh()
    return offset


def watch(project, session, executable, failures):
    feed = Feed(project, session, executable)
    controller = type(project)()
    anchor = os.environ.get("REX_BLOCK")

    def loop(screen):
        colors = {}
        if curses.has_colors():
            curses.use_default_colors()
            for i, (state, (_, fg)) in enumerate(STATES.items(), 1):
                if state not in ("idle", "closed"):
                    curses.init_pair(i, fg, -1)
                    colors[state] = curses.color_pair(i)
        curses.curs_set(0)
        if hasattr(curses, "set_escdelay"):
            curses.set_escdelay(80)
        screen.timeout(150)
        offset = 0
        key_id = pending = logs = None
        history = False
        message = ""
        until = 0
        last = None
        while True:
            data = feed.data
            current, past, checked, warning = data
            items = (current or []) + past if history else [a for a in current or [] if not a.archived]
            recent = not history and not items and bool(current)
            if recent:
                items = sorted(current, key=lambda a: -a.timestamp)[:5]
            hidden = 0 if history else len(current or []) + len(past)-len(items)
            selection = next((i for i, row in enumerate(items) if row.key == key_id), 0)
            selected = items[selection] if items else None
            key_id = selected.key if selected else None
            note = message if time.monotonic() < until else warning
            archived_open = sum(a.archived and a.placement == "detached" for a in current or [])
            if archived_open and not history and not note:
                note = f"{archived_open} completed background terminals still open  ·  H history"
            if recent and not note:
                note = "Recent completions  ·  H opens full history"
            if pending:
                note = f"{pending[0].title()} {pending[1].task} · {pending[1].role}?  Y confirm / N cancel"
            snapshot = (id(data), history, key_id, hidden, note, screen.getmaxyx(), logs)
            if snapshot != last:
                offset = draw(screen, project.root.name, items if current is not None else None, offset,
                              checked, colors, selected=selection, history=history,
                              hidden=hidden, message=note, logs=logs)
                last = snapshot
            key = screen.getch()
            if key == -1:
                continue
            if logs is not None:
                logs = None
                continue
            if pending:
                action, chosen = pending
                pending = None
                if (key not in (ord("Y"), ord("y")) or not selected or
                        chosen.identity() != selected.identity()):
                    message, until = "Cancelled. Check the selected agent.", time.monotonic()+3
                    continue
            elif key in (ord("q"), ord("Q")):
                return
            elif key in (ord("h"), ord("H")):
                history, key_id, offset, until = not history, None, 0, 0
                continue
            elif key in (curses.KEY_UP, curses.KEY_DOWN, ord("j"), ord("k")) and items:
                delta = 1 if key in (curses.KEY_DOWN, ord("j")) else -1
                key_id = items[(selection+delta) % len(items)].key
                until = 0
                continue
            elif key == ord("r"):
                feed.refresh()
                continue
            else:
                action = {10:"attach", 13:"attach", curses.KEY_ENTER:"attach", 27:"detach",
                          ord("l"):"logs", ord("L"):"logs", ord("x"):"stop",
                          ord("X"):"stop", ord("R"):"resume"}.get(key)
                if not selected or not action:
                    continue
                if selected.origin != "managed":
                    message, until = "Read only. Use the original provider.", time.monotonic()+3
                    continue
                if action == "resume" and selected.placement != "closed":
                    message, until = "Only confirmed closed tasks can resume.", time.monotonic()+3
                    continue
                if action in ("stop", "resume"):
                    pending = action, selected
                    continue
            try:
                answer = controller.act(session, action, selected, anchor, selected.key)
                if action == "logs":
                    logs = answer or "No terminal output yet."
                else:
                    message = answer
                feed.dirty.set()
            except failures as exc:
                message = str(exc).splitlines()[0] if str(exc) else "Action unavailable."
            until = time.monotonic()+6

    feed.start()
    try:
        curses.wrapper(loop)
    finally:
        feed.stop()
