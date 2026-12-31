#!/usr/bin/env python3
"""Test committed changes together in a disposable Git repository."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


EXIT_CODES = {"passed": 0, "failed": 1, "error": 2, "conflict": 3}
GIT = [
    "git", "--no-lazy-fetch", "--no-replace-objects",
    "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false",
    "-c", "core.warnAmbiguousRefs=true", "-c", "advice.objectNameWarning=true",
    "-c", "user.name=Combined test", "-c", "user.email=test@example.invalid",
]


def git(env, cwd, *args):
    result = subprocess.run(
        [*GIT, *args], cwd=cwd, env=env, capture_output=True, encoding="utf-8", errors="replace",
    )
    # Git can resolve an ambiguous name with a warning and exit successfully.
    if result.returncode or (args[0] == "rev-parse" and result.stderr):
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or f"git {args[0]} failed")
    return result.stdout.rstrip("\n")


def pin(env, ref):
    if ref.startswith("-") or ref in ("FETCH_HEAD", "MERGE_HEAD"):
        raise ValueError(f"Invalid ref {ref!r}")
    try:
        git(env, None, "check-ref-format", "--allow-onelevel", ref)
        oid = git(env, None, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
    except RuntimeError as error:
        raise ValueError(f"Cannot resolve {ref!r} to one local commit. {error}") from error
    return {"ref": ref, "commit": oid}


def copy_objects(env, repo, inputs):
    # A named pack would stage temporary files in the source object store.
    revisions = "".join(item["commit"] + "\n" for item in inputs).encode("ascii")
    with subprocess.Popen([*GIT, "index-pack", "--stdin"], cwd=repo, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) as index:
        with index.stdin:
            pack = subprocess.run([*GIT, "pack-objects", "--quiet", "--revs", "--stdout"],
                                  env=env, input=revisions, stdout=index.stdin, stderr=subprocess.PIPE)
    if pack.returncode:
        raise RuntimeError(pack.stderr.decode("utf-8", "replace").strip() or "git pack-objects failed")
    if index.returncode:
        raise RuntimeError("git index-pack failed")


def combine(env, repo, inputs):
    info = git(env, None, "rev-parse", "--show-object-format", "--is-shallow-repository")
    fmt, shallow = info.splitlines()
    if shallow != "false":
        raise ValueError("Use a complete local repository. Shallow history is unsupported.")
    git(env, repo, "init", "--quiet", "--template=", f"--object-format={fmt}")
    copy_objects(env, repo, inputs)
    git(env, repo, "checkout", "--quiet", "--detach", inputs[0]["commit"])
    for item in inputs[1:]:
        try:
            git(env, repo, "merge", "--no-ff", "--no-edit", "--no-gpg-sign", item["commit"])
        except RuntimeError as error:
            paths = git(env, repo, "diff", "--name-only", "--diff-filter=U", "-z")
            if not paths:
                raise RuntimeError(f"Cannot merge {item['ref']!r}. {error}") from error
            return {"status": "conflict", "ref": item["ref"], "conflicts": paths.rstrip("\0").split("\0")}
    return {"tree": git(env, repo, "rev-parse", "HEAD^{tree}")}


def run(args, command, report):
    env = {
        "PATH": os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p)),
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ATTR_NOSYSTEM": "1",
        "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1",
    }
    # tempfile probes candidate directories by writing a file.
    tmp = os.getenv("TMPDIR") or os.getenv("TEMP") or os.getenv("TMP") or tempfile.gettempdir()
    tmp = Path(tmp).resolve()
    probe = subprocess.run(["git", "rev-parse", "--git-dir"], env=env, cwd=tmp, capture_output=True)
    if probe.returncode == 0:
        raise ValueError("Choose a TMPDIR outside Git repositories.")
    with tempfile.TemporaryDirectory(prefix="combined-", dir=tmp) as home:
        env.update(HOME=home, TMPDIR=home)
        repo = Path(home) / "repo"
        repo.mkdir()
        inputs = report["inputs"]
        for ref in args.refs:
            inputs.append(pin(env, ref))
        report.update(combine(env, repo, inputs))
        if report["tree"] is None:
            return
        result = subprocess.run(command, cwd=repo, env=dict(env, GIT_ALLOW_PROTOCOL="file"),
                                stdin=subprocess.DEVNULL,
                                stdout=sys.stderr if args.json else None)
        report.update(status="failed" if result.returncode else "passed", test_exit=result.returncode)


def main(argv):
    parser = argparse.ArgumentParser(
        description=__doc__, allow_abbrev=False,
        usage="%(prog)s [--json] --base BASE REF [REF ...] -- COMMAND [ARG ...]",
    )
    parser.add_argument("--json", action="store_true", help="write a JSON report to stdout")
    parser.add_argument("--base", required=True, dest="refs", nargs=argparse.REMAINDER,
                        help="local starting commit followed by refs in merge order")
    split = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    if len(args.refs) < 2:
        parser.error("supply a base and at least one ref")
    command = argv[split + 1:]
    if not command or not command[0]:
        parser.error("supply a trusted command after --")

    report = {"inputs": [], "tree": None, "test_exit": None}
    try:
        run(args, command, report)
    except (OSError, RuntimeError, ValueError) as error:
        report.update(status="error", error=str(error))
    if args.json:
        print(json.dumps(report))
    else:
        sys.stdout.reconfigure(errors="backslashreplace")
        for i, item in enumerate(report["inputs"]):
            print("base" if i == 0 else "ref", item["ref"], item["commit"])
        if report["tree"]:
            print("tree", report["tree"])
        if report["status"] == "error":
            print(report["error"], file=sys.stderr)
        elif report["status"] == "conflict":
            print(f"conflict applying {report['ref']}", *report["conflicts"], sep="\n", file=sys.stderr)
        else:
            print(f"tests {report['status']} (exit {report['test_exit']})")
    return EXIT_CODES[report["status"]]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
