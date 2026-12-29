"""Control only the selected Rex Flow attempt. Native sessions stay read-only."""

import json

import runtime


def resolve(project, name):
    matches = []
    for task, role, run in runtime.attempts(project):
        if name and name in (run.get("launch_id"), run.get("block")):
            matches.append((task, role, run))
        elif task == name and task in project.tasks and project.tasks[task]["attempts"][-1:] == [run]:
            matches.append((task, role, run))
        elif name == task + ":" + role and task in project.councils:
            if project.councils[task]["members"].get(role, [])[-1:] == [run]:
                matches.append((task, role, run))
    if len(matches) != 1:
        raise ValueError("No unique managed attempt. Check status for its launch ID.")
    return matches[0]


def output(rex, block, to_end=False):
    """Recent terminal lines for display. With to_end, fail unless Rex confirms they reach the end."""
    reply = json.loads(rex("block", "call", "-b", block, "format", '{"trim":true,"max_bytes":32768}'))
    if not isinstance(reply, dict) or not isinstance(reply.get("content"), str):
        raise ValueError("Terminal output unavailable.")
    text = reply["content"]
    partial = "id" in reply or reply.get("eof", True) is not True
    if partial and all(type(reply.get(key)) is int and reply[key] > 0 for key in ("id", "total")):
        request = dict(id=reply["id"], offset=max(0, reply["total"]-16000), max_bytes=100000)
        blob = json.loads(rex("block", "call", "-b", block, "blob_read", json.dumps(request)))
        if not isinstance(blob, dict) or not isinstance(blob.get("data"), str):
            raise ValueError("Terminal output expired.")
        text = blob["data"]
        partial = (blob.get("eof") is not True or blob.get("id") != reply["id"]
                   or blob.get("total") != reply["total"])
    if to_end and partial:
        raise ValueError("Rex did not confirm the end of the terminal screen.")
    return "\n".join("".join(c for c in line if c.isprintable()) for line in text.splitlines()[-60:])


def control(project, session, rex, action, identity, anchor=None, expected=None, confirmed=None):
    """Caller holds the project lock. Re-read the session before any side effect."""
    name, role, run = resolve(project, identity)
    block = run.get("block")
    if not block or run.get("rex_session", session) != session:
        raise ValueError("Attempt unconfirmed or in a different session.")
    live = runtime.blocks(rex, session)
    pane = live.get(block)
    if not pane or block == anchor:
        raise ValueError("Agent no longer available. Refresh the monitor.")
    if expected and (block != expected.block or pane.get("host_id", "") != expected.host
                     or (action in ("attach", "stop") and pane["placement"] != expected.placement)):
        raise ValueError("Agent changed. Select it again.")
    if run.get("label") and pane.get("label") != run["label"]:
        raise ValueError("Launch label changed. Inspect the pane manually.")
    if action == "logs":
        return output(rex, block)
    if action == "attach" and pane["placement"] == "placed":
        rex("focus", "-s", session, block)
        return "Focused the existing pane."
    if run.get("launch_mode") != "background" or not run.get("launch_id") or not run.get("label"):
        raise ValueError("Existing tabs can be focused, but only managed background launches can be changed.")
    if action == "stop":
        if confirmed != run["launch_id"]:
            raise ValueError(f"Stopping ends this process. Confirm with --confirm {run['launch_id']}")
        runtime.api(rex, session, "block.close", block_id=block, undoable=False)
        return f"Stopped {name} · {role}."
    if not anchor or anchor not in live or live[anchor].get("placement") != "placed":
        raise ValueError("Choose a visible anchor in this session.")
    if action == "attach":
        if pane["placement"] != "detached":
            raise ValueError("Unknown placement. Refresh the monitor.")
        runtime.api(rex, session, "session.move_block", block_id=block, anchor_block_id=anchor,
                    direction="vertical", side="after", ratio=0.47)
        run["attached_by"] = anchor
        project.save()
        return "Shown below. Esc here hides it. Closing the terminal stops the agent."
    if action == "detach":
        old = run.get("attached_by")
        if ((old and old != anchor and old in live) or pane.get("placement") != "placed" or
                pane.get("window_id") != live[anchor].get("window_id")):
            raise ValueError("Use the original live anchor or a replacement in the same window.")
        runtime.api(rex, session, "session.detach_block", block_id=block)
        run.pop("attached_by", None)
        project.save()
        return "Hidden. The same process is still running."
    raise ValueError("Unknown action.")
