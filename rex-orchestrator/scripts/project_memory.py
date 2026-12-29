"""Local project context. Only the coordinator updates the shared copy."""

from collections import deque
from datetime import datetime, timezone
from os.path import lexists
from pathlib import Path


SECTIONS = {
    "project": "Purpose, users, constraints and success criteria.",
    "architecture": "Components, boundaries, dependencies and data flow.",
    "decisions": "Accepted decisions, rationale and superseded choices.",
    "conventions": "Repository conventions and verified development commands.",
    "backlog": "Open work, blockers and completed follow-ups.",
}
PRIVATE_PATHS = [".gitignore", *(f"{key}.md" for key in SECTIONS), "handoffs", "councils"]


def local_file(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Expected a regular local file: {path}")
    return path


def local_directory(path):
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise ValueError(f"Expected a local directory: {path}")
    return path


def write_once(path, text):
    with local_file(path).open("x", encoding="utf-8") as stream:
        stream.write(text)


def checkpoint_text(text):
    text = text.strip()
    if not text or len(text) > 1000 or not text.isprintable():
        raise ValueError("Supply a single printable checkpoint of up to 1000 characters.")
    return text


class ProjectMemory:
    def __init__(self, checkout):
        self.root = Path(checkout) / ".rex"

    def has_notebook(self):
        root = local_directory(self.root)
        return any(lexists(root / name) for name in PRIVATE_PATHS)

    def section(self, key):
        if key not in SECTIONS:
            raise ValueError(f"Unknown memory section: {key}")
        local_directory(self.root)
        return local_file(self.root / f"{key}.md")

    def check_merge(self, git, base, sha):
        if not self.root.exists():
            return
        # Git may overwrite ignored paths when a branch starts tracking them.
        paths = git(self.root.parent, "diff", "--name-only", "--no-renames", "-z", base, sha, "--", ":(icase).rex")
        for path in paths.split("\0"):
            parts = path.casefold().split("/")
            if path and (len(parts) == 1 or parts[1] in PRIVATE_PATHS):
                raise ValueError(f"Merge would track private Rex memory: {path}")

    def check_private(self, git):
        local_directory(self.root)
        paths = [f":(icase).rex/{name}" for name in PRIVATE_PATHS]
        if git(self.root.parent, "ls-files", "--", *paths):
            raise ValueError("Rex memory overlaps tracked files. Keep private notes out of version control.")

    def prepare(self, git, *, existing_only=False):
        root = local_directory(self.root)
        ignore = local_file(root / ".gitignore")
        rules = "".join(f"/{name}\n" for name in PRIVATE_PATHS)
        if ignore.exists() and ignore.read_text() != rules:
            raise ValueError(f"Existing ignore rules in {ignore}. Keep them intact and resolve the conflict first.")
        self.check_private(git)
        for key in SECTIONS:
            self.section(key)
        for name in ("handoffs", "councils"):
            local_directory(root / name)
        if existing_only:
            if not ignore.exists():
                raise ValueError(f"Restore the private memory layout in {root} before dispatch.")
            return
        root.mkdir(mode=0o700, exist_ok=True)
        if not ignore.exists():
            write_once(ignore, rules)
        for key, hint in SECTIONS.items():
            path = self.section(key)
            if not path.exists():
                write_once(path, f"# {key.title()}\n\n<!-- {hint} -->\n")
        for name in ("handoffs", "councils"):
            (root / name).mkdir(mode=0o700, exist_ok=True)

    def add(self, key, text):
        text = text.strip()
        if not text or "\n" in text or "\r" in text:
            raise ValueError("Supply a single nonempty memory entry.")
        path = self.section(key)
        previous = path.read_text()
        entry = "- " + text
        if entry not in previous.splitlines():
            with path.open("a", encoding="utf-8") as stream:
                if not previous.endswith("\n"):
                    stream.write("\n")
                stream.write(entry + "\n")

    def context(self):
        parts = []
        for key in SECTIONS:
            path = self.section(key)
            if path.exists():
                parts.append(f"<!-- {path.name} -->\n{path.read_text().strip()}")
        return "\n\n".join(parts) + "\n" if parts else ""

    def checkpoint_path(self):
        folder = local_directory(local_directory(self.root) / "handoffs")
        return local_file(folder / "coordinator.md")

    def recent_checkpoints(self):
        path = self.checkpoint_path()
        recent = deque(maxlen=3)
        count = 0
        if not path.exists():
            return recent, 0
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    recent.append(line)
                    count += 1
        return recent, count - len(recent)

    def checkpoint(self, text):
        recent, _ = self.recent_checkpoints()
        if recent and recent[-1].rstrip().partition(" · ")[2] == text:
            return
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.checkpoint_path().open("a", encoding="utf-8") as stream:
            if recent and not recent[-1].endswith("\n"):
                stream.write("\n")
            stream.write(f"- {stamp} · {text}\n")

    def archive(self, category, name, filename, text):
        directory = local_directory(local_directory(self.root / category) / name)
        directory.mkdir(mode=0o700, exist_ok=True)
        path = directory / filename
        write_once(path, text)
        return path
