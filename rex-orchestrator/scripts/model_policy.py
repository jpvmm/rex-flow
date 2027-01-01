"""Local model choices for managed provider launches."""

import json
import os
from pathlib import Path
import re
import stat
from typing import NamedTuple


PROVIDERS = ("codex", "claude")
ROLES = ("worker", "reviewer", "coordinator", "council")
MAX_BYTES = 65536


class ModelChoice(NamedTuple):
    model: str
    effort: str = ""

    def options(self, agent, *, finite=False):
        argv = ["--model", self.model]
        if self.effort:
            if agent == "codex" and not finite:
                argv.extend(["-c", f'model_reasoning_effort="{self.effort}"'])
            else:
                argv.extend(["--effort", self.effort])
        return argv


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def load():
    path = Path.home() / ".config/rex/flow-models.json"
    try:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return {}
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("expected a regular local file")
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError(f"file exceeds {MAX_BYTES} bytes")
        raw = json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys)
        if not isinstance(raw, dict) or raw.keys() - PROVIDERS:
            raise ValueError("expected an object with only codex and claude provider keys")
        choices = {}
        for agent, roles in raw.items():
            if not isinstance(roles, dict) or roles.keys() - ROLES:
                raise ValueError(f"{agent} must be an object with only {', '.join(ROLES)} role keys")
            for role, entry in roles.items():
                field = f"{agent}.{role}"
                if not isinstance(entry, dict) or entry.keys() - {"model", "effort"}:
                    raise ValueError(f"{field} must be an object with model and optional effort")
                model, effort = entry.get("model"), entry.get("effort", "")
                if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", model):
                    raise ValueError(f"{field}.model must be a simple model ID or alias")
                if "effort" in entry and effort not in ("low", "medium", "high"):
                    raise ValueError(f"{field}.effort must be low, medium or high")
                choices[agent, role] = ModelChoice(model, effort)
        return choices
    except (OSError, ValueError, RecursionError) as exc:
        raise ValueError(f"Invalid model configuration {path}: {exc}") from None
