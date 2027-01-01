"""Rex Flow terminal identities, transport and managed agent inventory."""

import json
import os
import pwd
import re
import stat
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import checks
from project_memory import local_file

# Both shells read their interactive startup file before this code runs.
# The provider, its arguments and the expected checkout are positional data.
BACKGROUND = r'''
status_file=$1
work=$2
shift 2
finite=
if [[ ${status_file##*/} == .rex-finite-* ]]; then
    finite=1
    expected_home=$1
    expected_config=$2
    shift 2
fi
if [[ -x "${1%/*}/node" ]]; then export PATH="${1%/*}:$PATH"; fi
if [[ ! . -ef "$work" ]]; then
    code=125
elif [[ $finite ]]; then
    code=125
    notes=${work%/*}/notes
    if [[ $HOME == "$expected_home" && ! ${GIT_DIR:-}${GIT_WORK_TREE:-}${GIT_COMMON_DIR:-} ]] &&
       [[ -d "$notes" && ! -L "$notes" && -r "$notes" && -w "$notes" && -x "$notes" ]] &&
       { [[ $expected_config && ${CODEX_HOME:-"$HOME/.codex"} == "$expected_config" ]] ||
         [[ ! $expected_config && ! ${CLAUDE_CONFIG_DIR:-} ]]; }; then
        code=0
        "$@" </dev/null || code=$?
    fi
else
    code=0
    "$@" || code=$?
fi
if [[ $finite ]]; then
    (umask 077
     [[ ! -d "$status_file" ]] &&
     tmp=$(mktemp "$status_file.XXXXXXXX") &&
     printf 'exit %s %d\n' "${status_file##*/}" "$code" > "$tmp" &&
     mv -f "$tmp" "$status_file") || :
elif [[ ${status_file##*/} == .dsh-result-* ]]; then
    (umask 077
     tmp=$(mktemp "$status_file.XXXXXXXX") &&
     printf 'exit %d\n' "$code" > "$tmp" &&
     mv -f "$tmp" "$status_file") || :
else
    (set -C; umask 077; printf '%d\n' "$code" > "$status_file") || :
fi
exit "$code"
'''


def shell_path():
    """Pick an interactive Bash or Zsh executable, never a shell command string."""
    override = os.environ.get("REX_FLOW_SHELL")
    shell = override or os.environ.get("SHELL") or pwd.getpwuid(os.getuid()).pw_shell
    if shell in ("bash", "zsh"):
        shell = "/bin/" + shell
    path = Path(shell)
    if path.is_absolute() and path.name in ("bash", "zsh") and path.is_file() and os.access(path, os.X_OK):
        return str(path)
    if override:
        raise ValueError("Set REX_FLOW_SHELL to bash, zsh or the absolute path to either executable.")
    for candidate in ("/bin/zsh", "/bin/bash"):
        if os.access(candidate, os.X_OK):
            return candidate
    raise ValueError("Rex Flow requires Bash or Zsh. Set REX_FLOW_SHELL to its absolute path.")


def interactive(*argv, script='exec "$@"'):
    return [shell_path(), "-ic", script, "rex-flow", *argv]


def foreground(info):
    """Resolve a local terminal's process, including macOS login-wrapped commands."""
    process = info.get("foreground") or {}
    pid = process.get("pid")
    if (process.get("cwd") or process.get("path") != "/usr/bin/login"
            or type(pid) is not int or pid <= 1 or (info.get("child") or {}).get("pid") != pid):
        return process

    # login may own the foreground group. Only accept its single direct child
    # in our account and in that group. Never inspect command arguments.
    try:
        raw = subprocess.check_output(
            ["/usr/sbin/lsof", "-nP", "-a", "-g", str(pid), "-u", str(os.getuid()),
             "-d", "cwd", "-F0pcRfn"], stderr=subprocess.DEVNULL, timeout=2)
        owner, file, end = raw.split(b"\0\n")
        fields = {part[:1]: part[1:] for part in (owner + b"\0" + file).split(b"\0")}
        if (end or int(fields[b"R"]) != pid or fields[b"f"] != b"cwd"
                or not fields[b"n"].startswith(b"/")):
            return process
        return {"pid": int(fields[b"p"]), "name": os.fsdecode(fields[b"c"]),
                "cwd": os.fsdecode(fields[b"n"])}
    except (OSError, subprocess.SubprocessError, KeyError, ValueError):
        return process


def api(rex, session, method, **fields):
    return json.loads(rex("api", "call", "-s", session, method, fields))


def blocks(rex, session):
    return checks.block_rows(api(rex, session, "session.list_blocks"))


def attempts(project):
    for task in project.tasks.values():
        for run in task["attempts"]:
            yield task["id"], run["role"], run
    for council in project.councils.values():
        for role, runs in council["members"].items():
            for run in runs:
                yield council["id"], role, run


def target(rex, session):
    location = json.loads(rex("session", "inspect", session, "--json"))
    return location.get("session_id", session)


def finite_receipt(run):
    return Path(run["cwd"]).parent / f".rex-finite-{run['agent']}-{run['role']}-{run['launch_id']}"


def prepare(run, session, name, role, mode, notes):
    token = uuid4().hex
    run.update(launch_id=token, rex_session=session, launch_mode=mode)
    if mode == "background":
        run["label"] = f"RF {name} {role} {token} · close stops agent"
    if run.get("finite"):
        run["exit_file"] = str(finite_receipt(run))
    elif run["agent"] == "deepseek":
        # The headless process has write access to notes and the checkout.
        run["exit_file"] = str(notes.parent / (".dsh-result-" + token))
    elif mode == "background":
        run["exit_file"] = str(notes / (".rex-exit-" + token))


def create(rex, run, argv):
    env = []
    if run.get("finite"):
        home = str(Path.home())
        config = (os.environ.get("CODEX_HOME") or str(Path(home) / ".codex")) if run["agent"] == "codex" else ""
        env = [home, config]
    request = dict(flavor="com.superlogical.terminal.shell", label=run["label"],
                   idempotency_key=run["launch_id"],
                   options=dict(shell="none", login=False, cwd=run["cwd"], size=dict(columns=112, rows=32),
                                command=interactive(run["exit_file"], run["cwd"], *env, *argv, script=BACKGROUND)))
    result = api(rex, run["rex_session"], "session.new_block", **request)
    if not isinstance(result, dict) or not isinstance(result.get("block_id"), str) or not result["block_id"]:
        raise ValueError("Missing block ID. Inspect the launch before retrying.")
    run["block"] = result["block_id"]


def reconcile(project, rex, selected=None, checked=False):
    """Called only under the project lock. Never replay an ambiguous request."""
    listing = {}
    changed = False
    for name, role, run in attempts(project):
        if selected is not None and not any(run is r for r in selected):
            continue
        if run.get("block") or run.get("checked_absent") or not run.get("label") or not run.get("launch_id"):
            continue
        session = run["rex_session"]
        if session not in listing:
            if checked:
                sessions = json.loads(rex("session", "ls", "--json")).get("sessions")
                if not isinstance(sessions, list) or any(not isinstance(s, dict) or not s.get("session_id")
                                                         for s in sessions):
                    raise ValueError("Cannot establish which Rex sessions are live.")
                if session not in {s["session_id"] for s in sessions}:
                    listing[session] = {}
                    continue
            listing[session] = blocks(rex, session)
        matches = [b for b in listing[session].values() if b.get("label") == run["label"]]
        if len(matches) > 1:
            raise ValueError("Duplicate launch labels. Inspect the Rex session before continuing.")
        if not matches:
            continue
        run["block"] = matches[0]["block_id"]
        task = project.tasks.get(name)
        if task and task["attempts"] and task["attempts"][-1] is run and task.get("state") == "launch-uncertain":
            task["state"] = "reviewing" if role == "reviewer" else "dispatched"
        changed = True
    if changed:
        project.save()


def exit_status(run, *, missing=None):
    """Only an absent receipt may use the caller's default. Invalid receipts never count as success."""
    try:
        if "finite" in run:
            if (run["finite"] is not True or run.get("launch_mode") != "background"
                    or run.get("agent") not in ("codex", "claude") or run.get("role") not in ("worker", "reviewer")
                    or not re.fullmatch(r"[0-9a-f]{32}", run.get("launch_id", ""))):
                return None
            path = finite_receipt(run)
            work = Path(run["cwd"])
            notes = Path(run["output"]).parent
            if (run.get("exit_file") != str(path) or not path.is_absolute()
                    or work.name != "code" or work.resolve() != work
                    or notes != path.parent / "notes" or notes.resolve() != notes):
                return None
            prefix = re.escape(f"exit {path.name} ".encode())
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as receipt:
                metadata = os.fstat(receipt.fileno())
                if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
                        or metadata.st_nlink != 1 or metadata.st_mode & 0o077):
                    return None
                code = re.fullmatch(prefix + rb"(0|[1-9][0-9]{0,2})\n", receipt.read(len(prefix) + 5))
            return int(code[1]) if code and int(code[1]) <= 255 else None
        if "exit_file" not in run:
            return missing
        path = local_file(Path(run["exit_file"]))
        if path.name.startswith(".rex-finite-"):
            return None
        dsh_result = path.name.startswith(".dsh-result-")
        if dsh_result and run.get("agent") != "deepseek":
            return None
        value = path.read_bytes().strip()
    except FileNotFoundError:
        return missing
    except (KeyError, OSError, RuntimeError, TypeError, ValueError):
        return None
    if dsh_result:
        if not value.startswith(b"exit "):
            return None
        value = value[5:]
    return int(value) if value.isdigit() and len(value) <= 3 else None


def report_ready(run):
    """Interactive agents can finish a report while their conversation stays open."""
    needs_receipt = "finite" in run or run.get("agent") == "deepseek"
    return exit_status(run, missing=None if needs_receipt else 0) == 0


def limit():
    value = os.environ.get("REX_FLOW_MAX_ACTIVE", "4")
    if not value.isdecimal() or not 1 <= int(value) <= 128:
        raise ValueError("REX_FLOW_MAX_ACTIVE must be between 1 and 128.")
    return int(value)


def reserved(run):
    """A follow-up holds its slot until receipt is confirmed or the request is withdrawn."""
    try:
        rows = checks.followups(run)
    except ValueError:
        # An unreadable record may be an unresolved request. Hold the slot until someone looks.
        return True
    return bool(rows) and rows[-1]["state"] in ("reserved", "ambiguous")


def status_reading(rex, block, readings):
    """Program status of one terminal, read at most once per admission decision.

    A decision that reads a terminal twice can act on the reading it likes. Every check of one
    decision shares this reading, and a failed read stays failed."""
    if block not in readings:
        try:
            readings[block] = json.loads(rex("block", "call", "-b", block, "program_status"))
        except Exception as exc:
            readings[block] = exc
    if isinstance(readings[block], Exception):
        raise readings[block]
    return readings[block]


def capacity(project, rex, active_blocks, errors, readings=None):
    from inventory import activity, records, unsettled
    readings = {} if readings is None else readings
    available = limit()
    counted = set()
    for _, _, run in attempts(project):
        block = run.get("block")
        if reserved(run):
            # Held whether or not the pane is still listed, until confirmed or withdrawn.
            available -= 1
            counted.add(block)
            continue
        if not block and run.get("launch_id") and not run.get("checked_absent") and exit_status(run) is None:
            available -= 1
        if block in counted or block not in active_blocks:
            continue
        counted.add(block)
        try:
            exited = exit_status(run) is not None
            if "finite" in run and not exited:
                available -= 1
                continue
            rows = records(status_reading(rex, block, readings))
            if exited:
                # The exited provider's own row is stale. A child that outlived it still works here.
                if unsettled(rows, run["agent"], exited=True):
                    available -= 1
                continue
            state, _ = activity(rows, run["agent"])
            # Only one quiet row of the provider's own, with no busy child, releases the slot.
            if unsettled(rows, run["agent"]):
                state = "unknown"
        except errors:
            state = "unknown"
        if state not in ("idle", "done") or (
                state == "idle" and time.time()-run["started"] < 15):
            available -= 1
    return max(available, 0)
