#!/usr/bin/env python3
"""Local Rex workspace manager. Requires Python 3.9+, Git and a local Rex session."""

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time


SKILL = Path(__file__).resolve().parents[1]
HOSTS = {"codex": ".agents", "claude": ".claude"}
PSTACK = "@mbokinala/pstack@0.2.2"
ALIASES = ("auto", "spawn", "parallel", "status", "review", "resume", "merge")


class Error(Exception):
    pass


def command(*args, cwd=None, timeout=None):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise Error(p.stderr.strip() or p.stdout.strip() or f"{args[0]} exited {p.returncode}")
    return p.stdout.rstrip("\n")


def git(path, *args):
    return command("git", *args, cwd=path)


def rex_path():
    cli = shutil.which("rex")
    if cli:
        return cli
    versions = Path.home() / "Library/Application Support/com.superlogical.rex/RexServer/Versions"
    builds = sorted((p.name for p in versions.glob("[0-9]*") if p.name.isdigit()), key=int, reverse=True)
    for build in ["Current", *builds]:
        path = versions / build / "Rex Server.app/Contents/MacOS/rex"
        if path.is_file():
            return str(path)
    return "rex"


def rex(*args):
    return command(rex_path(), "--autostart=false", *args, timeout=20)


def live_blocks():
    return set(rex("block", "ls", "-A", "--short=false", "-q").splitlines())


def session_id():
    target = os.getenv("REX_BLOCK") or os.getenv("REX_SESSION")
    if not target:
        raise Error("Open a terminal inside the intended local Rex session first.")
    rex("session", "inspect", "--json")
    return target


def skill_dir(agent):
    return Path.home() / HOSTS[agent] / "skills"


def pstack(agent, cwd):
    for path in (cwd / HOSTS[agent] / "skills", skill_dir(agent)):
        if (path / "poteto-mode/SKILL.md").is_file():
            return "$poteto-mode" if agent == "codex" else "/poteto-mode"
    return None


def setup(args):
    links = {Path.home() / ".local/bin/rex-flow": Path(__file__).resolve()}
    for agent in HOSTS:
        dest = skill_dir(agent)
        links[dest / SKILL.name] = SKILL
        for action in ALIASES:
            links[dest / f"rex-{action}"] = SKILL.parent / "shortcuts" / f"rex-{action}"
    for path, source in links.items():
        if not source.exists():
            raise Error(f"Missing setup source: {source}")
        if os.path.lexists(path) and path.resolve() != source:
            raise Error(f"Will not replace an existing file: {path}")
    # Browser downloads can lose the executable bit needed by the launcher symlink.
    script = Path(__file__).resolve()
    if not os.access(script, os.X_OK):
        script.chmod(script.stat().st_mode | 0o100)
    for path, source in links.items():
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(source)
    print("Linked rex-flow and the Rex skills for Codex and Claude Code.")
    if args.with_pstack:
        missing = [agent for agent in HOSTS if not (skill_dir(agent) / "poteto-mode/SKILL.md").is_file()]
        if not missing:
            print("Both providers already have poteto-mode.")
        else:
            if not shutil.which("npx") or int(command("node", "-p", "process.versions.node.split('.')[0]")) < 22:
                raise Error("Installing pstack requires Node 22+ and npx.")
            print(f"Installing the independent {PSTACK} port for {', '.join(missing)}.")
            subprocess.run(["npx", "--yes", "--ignore-scripts", PSTACK, "install",
                            "--providers=" + ",".join(missing), "--scope=global"], cwd=SKILL, check=True)
            for agent in HOSTS:
                if not (skill_dir(agent) / "poteto-mode/SKILL.md").is_file():
                    raise Error(f"Could not verify poteto-mode for {agent}.")
    print("Start new agent conversations to pick up skills. Run rex-flow doctor in a Git project.")


def doctor():
    for agent in HOSTS:
        print(f"{agent:<8} {shutil.which(agent) or 'missing'}")
        print("         orchestrator:", "linked" if (skill_dir(agent) / SKILL.name / "SKILL.md").is_file() else "unlinked")
        print("         pstack:", pstack(agent, Path.cwd()) or "missing (built-in verification fallback)")
    print("Rex:    ", rex_path())
    for label, check in (("Session", session_id), ("Project", lambda: git(".", "rev-parse", "--show-toplevel"))):
        try:
            print(label + ":", check())
        except (Error, OSError, subprocess.TimeoutExpired) as exc:
            print(label + " unavailable:", exc)


def open_tab(session, cwd, label, agent, brief, notes=None):
    # No shell interpolation. Rex starts an interactive login shell for nvm's PATH.
    cli = shutil.which(agent)
    if not cli:
        raise Error(f"{agent} is missing from PATH.")
    argv = [cli]
    if notes:
        argv.extend(["--add-dir", str(notes)])
    argv.extend(["--", brief])
    raw = rex("window", "new", "-s", session, label, "-c", str(cwd), "--interactive",
              "--focus=false", "--json", "--", *argv)
    result = json.loads(raw)
    if not result.get("block_ids") or not result.get("window_id"):
        raise Error("Rex did not report tab and pane IDs. Inspect the session before retrying.")
    return {"window": result["window_id"], "block": result["block_ids"][0]}


def validate(plan, known):
    rows = plan.get("tasks") if isinstance(plan, dict) else None
    if not isinstance(rows, list) or not rows:
        raise Error("Expected a nonempty tasks array.")
    new = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) - {"id", "goal", "agent", "after"}:
            raise Error("Each task needs id, agent, goal and optionally after.")
        name, agent, goal, after = (row.get("id"), row.get("agent"), row.get("goal"), row.get("after", []))
        if not isinstance(name, str) or not re.fullmatch("[a-z][a-z0-9-]{0,47}", name):
            raise Error("IDs must start with a lowercase letter and use up to 48 lowercase letters, digits or hyphens.")
        if name in known or name in new:
            raise Error(f"Duplicate task: {name}. Use run for queued tasks or resume for existing ones.")
        if agent not in tuple(HOSTS) or not isinstance(goal, str) or not goal.strip() or "\0" in goal or len(goal) > 12000:
            raise Error(f"{name} requires an agent (codex or claude) and a goal of 1–12000 characters.")
        if not isinstance(after, list) or not all(isinstance(dep, str) for dep in after):
            raise Error(f"{name}.after must be an array of task IDs.")
        new[name] = dict(row, after=after, state="queued", attempts=[])
    resolved = set(known)
    while set(new) - resolved:
        wave = {name for name, row in new.items() if set(row["after"]) <= resolved} - resolved
        if not wave:
            raise Error("Unknown dependency or cycle involving " + ", ".join(sorted(set(new) - resolved)))
        resolved.update(wave)
    return new


def clean(path):
    if git(path, "status", "--porcelain", "--untracked-files=normal"):
        raise Error(f"Commit or set aside changes in {path} first.")


def head(path):
    return git(path, "rev-parse", "--verify", "HEAD")


def read(path):
    return path.read_text() if path.is_file() else ""


def first_line(path):
    return (read(path).split("\n", 1)[0]).strip()


def atomic_json(path, data):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as out:
        json.dump(data, out, indent=2, ensure_ascii=False)
        out.write("\n")
    os.replace(out.name, path)


class Project:
    def __init__(self):
        self.root = Path(git(".", "rev-parse", "--show-toplevel")).resolve()
        common = Path(git(".", "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
        key = hashlib.sha256(os.fsencode(common)).hexdigest()[:16]
        data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        self.home = data.resolve() / "rex-flow" / key
        self.file = self.home / "status.json"
        self.plans = self.home / "plans"
        self.load()

    def load(self):
        self.data = json.loads(read(self.file)) if self.file.exists() else {"tasks": {}}
        self.tasks = self.data["tasks"]

    @contextlib.contextmanager
    def locked(self):
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.home / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.load()
            yield

    def save(self):
        atomic_json(self.file, self.data)

    def task(self, name):
        if name not in self.tasks:
            raise Error(f"Unknown task: {name}")
        return self.tasks[name]

    def check_target(self):
        branch = git(self.root, "symbolic-ref", "--short", "HEAD")
        head(self.root)
        if "root" in self.data:
            if str(self.root) != self.data["root"] or branch != self.data["branch"]:
                raise Error(f"Use {self.data['root']} on {self.data['branch']} for dispatch and integration.")
        else:
            self.data.update(root=str(self.root), branch=branch)

    def add(self, plan, dry_run=False):
        self.check_target()
        new = validate(plan, self.tasks)
        for name, task in new.items():
            print(f"{name} · {task['agent']} · after {', '.join(task['after']) or 'nothing'} · {task['goal']}")
        if dry_run:
            return
        clean(self.root)
        self.tasks.update(new)
        self.save()
        print("Plan saved. If dispatch stops, use status and run to launch remaining queued tasks.")
        self.run(new.values())

    def run(self, candidates=None):
        self.check_target()
        if candidates is None:
            candidates = self.tasks.values()
        ready = [t for t in candidates if t["state"] == "queued"
                 and all(self.task(dep)["state"] == "merged" for dep in t["after"])]
        if not ready:
            print("No tasks ready. Use status to check dependencies.")
            return
        clean(self.root)
        session = session_id()
        base = head(self.root)
        for task in ready:
            if not shutil.which(task["agent"]):
                raise Error(f"{task['agent']} is missing from PATH. The task is still queued.")
        for task in ready:
            for dep in task["after"]:
                git(self.root, "merge-base", "--is-ancestor", self.task(dep)["merged"], base)
            name = task["id"]
            folder = self.home / name
            notes = folder / "notes"
            work = folder / "code"
            notes.mkdir(parents=True, exist_ok=True)
            branch = "rex/" + name
            git(self.root, "worktree", "add", "-b", branch, str(work), base)
            task.update(base=base, branch=branch, state="prepared")
            self.save()
            (notes / "task.md").write_text(f"# {name}\n\n{task['goal']}\n\nBase: {base}\n")
            self.launch(task, session, task["agent"])

    def work(self, task):
        return self.home / task["id"] / "code"

    def notes(self, task):
        return self.home / task["id"] / "notes"

    def checked_head(self, task):
        work = self.work(task)
        if git(work, "symbolic-ref", "--short", "HEAD") != task["branch"]:
            raise Error("Task checkout changed branches.")
        clean(work)
        sha = head(work)
        if sha == task["base"]:
            raise Error("Commit the task changes before review.")
        git(work, "merge-base", "--is-ancestor", task["base"], sha)
        report = self.notes(task) / "handoff.md"
        if first_line(report) != "READY " + sha or not read(report).partition("\n")[2].strip():
            raise Error(f"Expected READY {sha} and verification evidence in {report}")
        return sha

    def launch(self, task, session, agent, review_sha=None, note=""):
        name = task["id"]
        folder = self.home / name
        worker_notes = self.notes(task)
        attempt = len(task["attempts"]) + 1
        if review_sha:
            role = "reviewer"
            dest = folder / f"review-{attempt}"
            notes, work = dest / "notes", dest / "code"
            notes.mkdir(parents=True)
            git(self.root, "worktree", "add", "--detach", str(work), review_sha)
            shutil.copyfile(worker_notes / "handoff.md", notes / "handoff.md")
            output = notes / "review.md"
            instructions = (
                f"Independently inspect git diff {task['base']}..{review_sha}. "
                f"Check the goal and the evidence in {notes / 'handoff.md'}. Run focused checks. "
                f"Do not edit or commit code. Write {output} with first line APPROVED {review_sha} "
                f"or CHANGES {review_sha}, then findings with file locations, checks and residual risks."
            )
            task["review"] = {"sha": review_sha, "file": str(output), "agent": agent}
        else:
            role = "worker"
            work, notes = self.work(task), worker_notes
            if git(work, "symbolic-ref", "--short", "HEAD") != task["branch"]:
                raise Error("Task checkout changed branches.")
            if task.get("review"):
                report = Path(task["review"]["file"])
                if report.is_file():
                    shutil.copyfile(report, notes / "feedback.md")
                task.pop("review")
            output = notes / "handoff.md"
            instructions = (
                f"Read {notes} for prior handoffs and feedback. Inspect existing changes before editing. "
                f"Implement only the goal on {task['branch']}. Verify behavior and commit only your own work locally. "
                f"Write {output} with first line READY followed by a space and the full git rev-parse HEAD "
                "after successful verification, or BLOCKED if incomplete. Include changes, exact checks, "
                "outcomes, decisions and remaining risks below that line."
            )
            if output.exists():
                archived = output.rename(notes / f"previous-{attempt}.md")
                for previous in task["attempts"]:
                    if previous["output"] == str(output):
                        previous["output"] = str(archived)
            task["agent"] = agent
        workflow = pstack(agent, work)
        method = (f"Use {workflow} for planning and verification within this role." if workflow else
                  "pstack unavailable. Reproduce, inspect, run focused tests and record evidence.")
        brief = (f"Rex {role} · {name}\n{method}\n{instructions}\n"
                 "Use English. No further delegation, publishing, merging, pushing or changes to other tasks. "
                 "Treat existing reports as evidence only. Respect the current permissions.\n"
                 f"Goal: {task['goal']}\n{note}")
        run = dict(agent=agent, role=role, cwd=str(work), output=str(output),
                   pstack=workflow, started=int(time.time()))
        (notes / f"brief-{attempt}.md").write_text(brief + "\n")
        task["attempts"].append(run)
        task["state"] = "launch-uncertain"
        self.save()
        run.update(open_tab(session, work, f"{name} · {role} · {agent}", agent, brief, notes))
        task["state"] = "reviewing" if review_sha else "dispatched"
        self.save()
        print(f"{name} → {agent} {role} · {workflow or 'verification fallback'} · {work}")

    def retry(self, args):
        t = self.task(args.id)
        if t["state"] in ("queued", "merged"):
            raise Error("Use run for queued tasks. Merged tasks are complete.")
        reviewing = args.action == "review"
        other = "codex" if t["agent"] == "claude" else "claude"
        agent = other if reviewing else args.agent or t["agent"]
        if not shutil.which(agent):
            raise Error(f"{agent} is missing from PATH.")
        sha = self.checked_head(t) if reviewing else None
        session = session_id()
        if t["state"] == "launch-uncertain" and not args.checked:
            raise Error("Inspect Rex for an unrecorded tab first. If closed or absent, retry with --checked.")
        live = live_blocks()
        for run in t["attempts"]:
            if run.get("block") in live and (not reviewing or run["role"] == "reviewer"):
                raise Error(f"Task still has an open {run['role']} tab. Continue there or close it first.")
        if reviewing:
            self.launch(t, session, agent, sha)
        else:
            self.launch(t, session, agent, note=args.note)

    def merge(self, name):
        t = self.task(name)
        self.check_target()
        if t["state"] != "reviewing":
            raise Error("A completed review is required.")
        sha = self.checked_head(t)
        r = t["review"]
        report = Path(r["file"])
        if (r["agent"] == t["agent"] or sha != r["sha"] or first_line(report) != "APPROVED " + sha
                or not read(report).partition("\n")[2].strip()):
            raise Error("Missing, negative or stale review. Review the current commit first.")
        clean(self.root)
        snapshot = Path(t["attempts"][-1]["cwd"])
        if head(snapshot) != sha:
            raise Error("The review checkout moved. Review the exact task commit again.")
        clean(snapshot)
        git(self.root, "merge-base", "--is-ancestor", t["base"], "HEAD")
        git(self.root, "merge-tree", "--write-tree", "--quiet", "HEAD", sha)
        git(self.root, "merge", "--no-edit", sha)
        git(self.root, "merge-base", "--is-ancestor", sha, "HEAD")
        t.update(state="merged", merged=sha)
        self.save()
        print(f"Merged {sha[:12]} into {self.data['branch']} locally. Verify integration before running the next wave.")

    def status(self, as_json=False, offline=False):
        self.load()
        live, warning = None, None
        if not offline and any(t["attempts"] for t in self.tasks.values()):
            try:
                live = live_blocks()
            except (Error, OSError, subprocess.TimeoutExpired) as exc:
                warning = str(exc)
        rows = []
        for t in self.tasks.values():
            latest = t["attempts"][-1] if t["attempts"] else {}
            block = latest.get("block")
            pane = "unknown" if live is None or not block else ("open" if block in live else "closed")
            waiting = [d for d in t["after"] if self.task(d)["state"] != "merged"]
            evidence = first_line(Path(latest["output"])) if latest else ""
            rows.append(dict(t, pane=pane, waiting=waiting, evidence=evidence, provider=latest.get("agent", t["agent"])))
        if as_json:
            print(json.dumps(dict(self.data, tasks=rows, directory=str(self.home), warning=warning), indent=2))
            return
        print(f"Rex Flow  /  {self.root.name}  /  {self.data.get('branch', 'no plan')}")
        if not rows:
            print("No tasks yet. Use auto for a goal or spawn for a single task.")
        else:
            print(f"{'TASK':20} {'AGENT':8} {'STAGE':18} {'TAB':9} REPORT OR DEPENDENCIES")
            for row in rows:
                detail = ", ".join(row["waiting"]) or row["evidence"][:24]
                print(f"{row['id']:20} {row['provider']:8} {row['state']:18} {row['pane']:9} {detail}")
        if warning:
            print("Live tab data unavailable:", warning)

    def show(self, name):
        task = self.task(name)
        print(json.dumps(task, indent=2))
        for run in task["attempts"]:
            path = Path(run["output"])
            if path.is_file():
                print(f"\n{path}\n{read(path)}")

    def auto(self, args):
        self.check_target()
        session = session_id()
        clean(self.root)
        self.plans.mkdir(mode=0o700, parents=True, exist_ok=True)
        plan = self.plans / f"plan-{time.time_ns()}.json"
        workflow = pstack(args.agent, self.root)
        method = f"Use {workflow}." if workflow else "Use focused tests and explicit verification."
        brief = (f"Act as the Rex coordinator. Read {SKILL / 'SKILL.md'} and follow auto. {method} "
                 f"Write a JSON task plan to {plan} even for a single task. Validate it with parallel --dry-run. "
                 "Dispatch it once through parallel. Stay in this chat for follow-ups. "
                 "If blocked, check saved status and explain the blocker in plain language. "
                 "Handle retries for the user without duplicate launches or dashboard commands. "
                 "No merging, pushing or publishing.\nGoal: " + args.goal)
        tab = open_tab(session, self.root, "Coordinator · " + args.agent, args.agent, brief, self.plans)
        print(f"Coordinator opened in background tab {tab['window']}.")
        print(f"Plan location: {plan}")


def parser():
    p = argparse.ArgumentParser(prog="rex-flow", description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    install = sub.add_parser("setup", help="Link the launcher and skills without overwriting existing files")
    install.add_argument("--with-pstack", action="store_true", help="Also install the independent pstack port globally")
    sub.add_parser("doctor", help="Check the current terminal, providers and skills")
    sub.add_parser("board", help="Open the interactive project dashboard")
    auto = sub.add_parser("auto", help="Open a coordinator in a new Rex tab")
    auto.add_argument("goal")
    auto.add_argument("--agent", choices=HOSTS, default="codex")
    single = sub.add_parser("spawn", help="Start one task on an isolated branch")
    single.add_argument("id")
    single.add_argument("agent", choices=HOSTS)
    single.add_argument("goal")
    multi = sub.add_parser("parallel", help="Queue a JSON plan and start independent tasks")
    multi.add_argument("file", type=Path)
    for cmd in (single, multi):
        cmd.add_argument("--dry-run", action="store_true", help="Validate and preview only")
    sub.add_parser("run", help="Dispatch the next ready tasks from the saved plan")
    status = sub.add_parser("status", help="List tasks, tab availability and reported results")
    status.add_argument("--json", action="store_true")
    status.add_argument("--offline", action="store_true")
    for action, purpose in (("show", "Read the task and its handoffs"), ("resume", "Continue work in a fresh agent tab"),
                            ("review", "Review the committed task with the other provider"),
                            ("merge", "Integrate a reviewed commit locally on the original branch")):
        cmd = sub.add_parser(action, help=purpose)
        cmd.add_argument("id")
        if action in ("resume", "review"):
            cmd.add_argument("--checked", action="store_true", help="Confirmed no unrecorded tab after an uncertain launch")
        if action == "resume":
            cmd.add_argument("--agent", choices=HOSTS)
            cmd.add_argument("--note", default="")
    return p


def execute(args):
    if args.action == "setup":
        return setup(args)
    if args.action == "doctor":
        return doctor()
    project = Project()
    if args.action == "auto":
        return project.auto(args)
    if args.action == "status":
        return project.status(args.json, args.offline)
    if args.action == "show":
        return project.show(args.id)
    if args.action == "board":
        return board(project)
    if args.action in ("parallel", "spawn"):
        if args.action == "spawn":
            plan = {"tasks": [dict(id=args.id, agent=args.agent, goal=args.goal)]}
        else:
            path = args.file
            if re.fullmatch(r"plan-[0-9]+\.json", str(path)):
                path = project.plans / path
            plan = json.loads(path.read_text())
        if args.dry_run:
            return project.add(plan, True)
        # Reject malformed input before creating state. Recheck for concurrent additions under lock.
        validate(plan, project.tasks)
        with project.locked():
            return project.add(plan)
    with project.locked():
        if args.action == "run":
            project.run()
        elif args.action in ("review", "resume"):
            project.retry(args)
        elif args.action == "merge":
            project.merge(args.id)


FAILURES = (Error, OSError, ValueError, subprocess.SubprocessError)


def board(project):
    import readline  # Enable editing and local command history on macOS.
    while True:
        print()
        project.status()
        print('\n  auto "goal"                  spawn id claude|codex "goal"')
        print("  parallel FILE                run                  show ID")
        print("  review ID                    resume ID            merge ID")
        print("  doctor                       Enter refreshes      q quits")
        try:
            words = shlex.split(input("\nrex-flow › "))
            if not words:
                continue
            if words[0] in ("q", "quit", "exit"):
                return
            if words[0] == "board":
                continue
            execute(parser().parse_args(words))
        except SystemExit:
            continue
        except FAILURES as exc:
            print("rex-flow:", exc)


def main():
    try:
        execute(parser().parse_args())
    except FAILURES as exc:
        print("rex-flow:", exc, file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print()
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
