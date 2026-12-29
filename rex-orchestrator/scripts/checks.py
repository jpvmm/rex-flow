"""Fail-closed parsing of Rex replies and saved records. Reject on doubt. Never repair or guess.

Rex replies and status.json are read by commands that type into terminals or approve merges.
Every field those decisions rest on is checked here for type and for agreement with its
neighbors, so a malformed or contradictory value ends as a refusal, not as a comparison that
happens to pass."""

import re

FOLLOWUP_STATES = ("reserved", "ambiguous", "delivered", "withdrawn")
COMMIT = re.compile(r"[0-9a-f]{40,64}")
DIGEST = re.compile(r"[0-9a-f]{64}")


def whole(value, least=0):
    """A real integer of at least this size. Booleans, floats and digit strings are not."""
    return type(value) is int and value >= least


def identity(value, what):
    """A block, session or launch name: one printable token with no spaces."""
    if type(value) is not str or not value or not value.isprintable() or any(c.isspace() for c in value):
        raise ValueError(f"Rex gave no valid {what}.")
    return value


def status_records(response):
    """Program status rows whose app, state and id fields have the types the callers compare."""
    if not isinstance(response, dict) or "records" not in response:
        raise ValueError("Missing Rex program status.")
    rows = response["records"]
    if rows is None:
        return []
    if not isinstance(rows, list) or any(
            not isinstance(row, dict)
            or any(type(row.get(key)) not in (str, type(None)) for key in ("app", "effective_app", "state"))
            or not (row.get("id") is None or type(row["id"]) is str or whole(row["id"])) for row in rows):
        raise ValueError("Invalid Rex program status.")
    return rows


def process(info):
    """The reply of a terminal's process method, which must hold a foreground program."""
    if not isinstance(info, dict) or not isinstance(info.get("foreground"), dict):
        raise ValueError("Rex returned no foreground process.")
    return info


def program(foreground):
    """Name, process ID and folder of a foreground program. PID 0 and 1 are never an agent."""
    name, pid, cwd = (foreground.get(key) for key in ("name", "pid", "cwd"))
    if (type(name) is not str or not name.strip() or not whole(pid, 2)
            or type(cwd) is not str or not cwd.startswith("/")):
        raise ValueError("Rex returned an incomplete foreground process.")
    return name, pid, cwd


def capture(reply):
    """Content of a format reply and whether it is the whole screen.

    Returns (content, None) for a whole screen and (content, (id, total)) when a tail must be
    read. The length fields must agree with the content and with each other."""
    if not isinstance(reply, dict) or type(reply.get("content")) is not str:
        raise ValueError("Terminal output unavailable.")
    content, ident, total, eof = (reply.get(key) for key in ("content", "id", "total", "eof"))
    size = len(content.encode("utf-8"))
    if (eof is None or type(eof) is bool) and (total is None or whole(total)):
        if ident is None and eof is not False and total in (None, size):
            return content, None
        if whole(ident, 1) and eof is not True and whole(total, 1) and total > size:
            return content, (ident, total)
    raise ValueError("Rex returned screen capture fields that do not agree.")


def capture_tail(blob, ident, total):
    """Text of a blob_read reply that reaches the end of the same capture."""
    if not isinstance(blob, dict) or type(blob.get("data")) is not str:
        raise ValueError("Terminal output expired.")
    if (blob.get("eof") is not True or blob.get("id") != ident or type(blob["id"]) is not int
            or blob.get("total") != total or len(blob["data"].encode("utf-8")) > total):
        raise ValueError("Rex did not confirm the end of the terminal screen.")
    return blob["data"]


def followups(run):
    """Saved follow-up records of one attempt."""
    rows = run.get("followups", [])
    if not isinstance(rows, list) or any(
            not isinstance(row, dict) or type(row.get("id")) is not str or not row["id"]
            or row.get("state") not in FOLLOWUP_STATES for row in rows):
        raise ValueError("A saved follow-up record is malformed. Inspect status.json before dispatching.")
    return rows


def review(task, providers):
    """The task's review record and the reviewer attempt it must describe.

    The launcher writes both together. A record that points anywhere else, such as at an older
    report, is not an approval of anything."""
    r, attempts = task.get("review"), task.get("attempts")
    if (not isinstance(r, dict) or type(r.get("sha")) is not str or not COMMIT.fullmatch(r["sha"])
            or type(r.get("file")) is not str or not r["file"].strip()):
        raise ValueError("no usable review record")
    if (type(r.get("agent")) is not str or type(task.get("agent")) is not str or r["agent"] not in providers
            or task["agent"] not in providers or r["agent"] == task["agent"]):
        raise ValueError("the reviewer is not the other known provider")
    bound = "handoff_sha256" in r
    if bound and (type(r["handoff_sha256"]) is not str or not DIGEST.fullmatch(r["handoff_sha256"])):
        raise ValueError("its handoff digest is malformed")
    run = attempts[-1] if isinstance(attempts, list) and attempts and isinstance(attempts[-1], dict) else {}
    if (run.get("role") != "reviewer" or run.get("agent") != r["agent"] or run.get("output") != r["file"]
            or run.get("review_sha", None if bound else r["sha"]) != r["sha"]
            or (bound and run.get("handoff_sha256") != r["handoff_sha256"])):
        raise ValueError("it does not match the latest reviewer attempt")
    return r, run
