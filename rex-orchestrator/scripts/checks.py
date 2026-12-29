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


def text_or_absent(row, *keys):
    return all(type(row.get(key)) in (str, type(None)) for key in keys)


def block_rows(response):
    """Terminals of a session by block ID. Each ID appears once, or the listing names no owner."""
    if not isinstance(response, dict) or "blocks" not in response:
        raise ValueError("Rex did not return a block inventory.")
    rows = response["blocks"]
    if rows is None:
        return {}
    if not isinstance(rows, list) or any(
            not isinstance(b, dict) or type(b.get("block_id")) is not str or not b["block_id"].strip()
            or type(b.get("placement")) is not str or not b["placement"] or not text_or_absent(b, "label")
            for b in rows):
        raise ValueError("Incomplete Rex block inventory.")
    panes = {b["block_id"]: b for b in rows}
    if len(panes) != len(rows):
        raise ValueError("Rex listed the same terminal more than once.")
    return panes


def status_row(row):
    """One program status row, including the owner object Rex attaches to it.

    The agent's own row has no id (absent or null). A child has a nonempty text or positive
    number. An empty or zero id is neither, so the whole reply is refused."""
    owner = row.get("owner") if isinstance(row, dict) else None
    return (isinstance(row, dict) and text_or_absent(row, "app", "effective_app", "state", "updated_at")
            and (row.get("id") is None or (type(row["id"]) is str and bool(row["id"].strip())) or whole(row["id"], 1))
            and (owner is None or (isinstance(owner, dict) and text_or_absent(owner, "name")
                                   and (owner.get("pid") is None or whole(owner["pid"], 2)))))


def status_records(response):
    """Program status rows whose every compared field, nested ones included, has its expected type."""
    if not isinstance(response, dict) or "records" not in response:
        raise ValueError("Missing Rex program status.")
    rows = response["records"]
    if rows is None:
        return []
    if not isinstance(rows, list) or not all(status_row(row) for row in rows):
        raise ValueError("Invalid Rex program status.")
    return rows


def process(info):
    """The reply of a terminal's process method, which must hold a foreground program."""
    if not isinstance(info, dict) or not isinstance(info.get("foreground"), dict):
        raise ValueError("Rex returned no foreground process.")
    # Every part that is dereferenced later, so a reply like child="login" is refused here.
    for part in (info["foreground"], info.get("child")):
        if part is not None and not (isinstance(part, dict) and text_or_absent(part, "name", "path", "cwd")
                                     and (part.get("pid") is None or whole(part["pid"]))):
            raise ValueError("Rex returned a malformed process record.")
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
    read. Only the two replies Rex 1.0.1 was seen to send are accepted:
    whole    content, total equal to its UTF-8 byte length, eof true, no id
    partial  content, a positive id, total above the content length, eof absent or false
    Missing fields prove nothing, so content alone is not a whole screen."""
    if not isinstance(reply, dict) or type(reply.get("content")) is not str:
        raise ValueError("Terminal output unavailable.")
    content, ident, total, eof = (reply.get(key) for key in ("content", "id", "total", "eof"))
    size = len(content.encode("utf-8"))
    if ident is None and eof is True and whole(total) and total == size:
        return content, None
    if whole(ident, 1) and eof in (None, False) and whole(total, 1) and total > size:
        return content, (ident, total)
    raise ValueError("Rex returned screen capture fields that do not prove where the screen ends.")


def capture_tail(blob, ident, total, offset):
    """Text of a blob_read reply that covers the capture from the requested offset to its end.

    The offset is a byte position and may fall inside a character. Rex 1.0.1 then replaces each
    dangling continuation byte with U+FFFD, which adds two bytes apiece (measured: 4 extra after
    the first byte of a three-byte character, 2 extra after its second). So the length is exact,
    or longer by two bytes for each of up to three leading replacement characters. Anything
    shorter is a fragment, not the end."""
    if not isinstance(blob, dict) or type(blob.get("data")) is not str:
        raise ValueError("Terminal output expired.")
    if (blob.get("eof") is not True or type(blob.get("id")) is not int or blob["id"] != ident
            or type(blob.get("total")) is not int or blob["total"] != total):
        raise ValueError("Rex did not confirm the end of the terminal screen.")
    extra = len(blob["data"].encode("utf-8")) - (total - offset)
    if extra not in (0, 2, 4, 6) or (extra and (not offset or not blob["data"].startswith("\ufffd" * (extra // 2)))):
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
