"""Choose a strategy from the coordinator's assessment and verified project state."""

from pathlib import PurePosixPath
from unicodedata import normalize


def arguments(parser, providers):
    parser.add_argument("--kind", choices=("change", "question", "plan", "decision"), default="change")
    parser.add_argument("--complexity", choices=("small", "standard", "complex"), default="standard")
    parser.add_argument("--risk", choices=("low", "medium", "high"), default="medium")
    parser.add_argument("--context", choices=("light", "heavy"), default="light",
                        help="How much more context the coordinator needs")
    parser.add_argument("--specialty", help="Expertise needed beyond the current conversation")
    parser.add_argument("--lean", action="store_true", help="Minimize token and coordination costs")
    parser.add_argument("--scope", action="append", nargs="+", default=[], metavar="PATH",
                        help="Paths owned by one independent deliverable. Repeat for each independent group.")
    parser.add_argument("--agent", choices=providers, help="Honor a requested worker provider")
    preference = parser.add_mutually_exclusive_group()
    preference.add_argument("--solo", action="store_true", help="Keep all work with the coordinator")
    preference.add_argument("--existing", metavar="ID", help="Continue an unfinished task")
    preference.add_argument("--reuse-from", metavar="ID", help="Select a relevant finished worker")
    preference.add_argument("--fresh", action="store_true", help="Request a fresh worker")
    preference.add_argument("--council", action="store_true", help="Request an advisory debate")
    parser.add_argument("--json", action="store_true")


def path_key(value):
    if not isinstance(value, str) or not value.strip() or any(c in value for c in "\0*?"):
        raise ValueError("Use concrete project-relative paths for each scope.")
    path = PurePosixPath(normalize("NFC", value.casefold()))
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise ValueError(f"Expected a path inside the project: {value}")
    return path


def overlap(left, right):
    return any(a == b or a in b.parents or b in a.parents for a in left for b in right)


def decide(args, tasks, workers, council_size):
    """Return advice only. The coordinator uses the existing guarded execution paths."""
    def result(strategy, reason, count=0, source=None, agent=None, action=None):
        return dict(strategy=strategy, reason=reason, new_agents=count, source=source,
                    agent=agent or args.agent, action=action or strategy,
                    review_recommended=args.kind == "change" and args.risk == "high"
                    and strategy != "council" and not args.solo)

    if args.solo:
        return result("direct", "The user requested solo work.")
    if args.council:
        return result("council", "The user requested independent perspectives.", council_size)
    if args.kind != "change":
        if args.existing or args.reuse_from or args.fresh:
            raise ValueError("Use worker choices only for implementation tasks.")
        if args.kind == "decision" and args.complexity == "complex" and args.risk == "high" and not args.lean:
            return result("council", "A complex, high-impact decision needs independent analysis.", council_size)
        return result("direct", "The coordinator can answer or plan without implementation.")

    scopes = [{path_key(p) for p in group} for group in args.scope]
    paths = set().union(*scopes)
    existing = args.existing
    if paths and not (existing or args.fresh or args.reuse_from):
        owners = [name for name, task in tasks.items() if task["state"] != "merged"
                  and overlap(paths, {path_key(p) for p in task.get("files", [])})]
        if len(owners) > 1:
            raise ValueError("Inspect overlapping tasks before choosing owners: " + ", ".join(owners))
        if owners:
            existing = owners[0]
    if existing:
        task = tasks.get(existing)
        if not task or task["state"] == "merged":
            raise ValueError("Select an unfinished task to continue.")
        if args.agent and task["agent"] != args.agent:
            raise ValueError("Use handoff to switch providers on an existing task.")
        return result("reuse", "Check the existing task for overlapping work before continuing.",
                      source=existing, agent=task["agent"], action="inspect")

    eligible = [row for row in workers if row["available"] and
                (not args.agent or row["agent"] == args.agent)]
    if args.reuse_from:
        source = next((row for row in eligible if row["task"] == args.reuse_from), None)
        if not source:
            raise ValueError("The selected context is unavailable or belongs to a different provider.")
        return result("reuse", "The selected worker has verified context for this task.", 1,
                      source["task"], source["agent"], "spawn")
    if args.fresh:
        return result("delegate", "A fresh, isolated worker was requested.", 1, action="spawn")

    conflict = any(overlap(group, other) for i, group in enumerate(scopes) for other in scopes[:i])
    if len(scopes) > 1 and not conflict and not args.lean and args.complexity != "small" and args.risk != "high":
        return result("parallel", "Independent deliverables have disjoint ownership and can progress together.",
                      len(scopes))
    if (not args.agent and not args.specialty and args.risk == "low" and args.context == "light"
            and (args.complexity == "small" or (args.lean and args.complexity == "standard"))):
        return result("direct", "The change is low risk and already fits the coordinator's context.")

    # File history is evidence of familiarity, not a general provider ranking.
    if paths and not args.specialty:
        matches = [row for row in eligible if row["state"] == "merged" and paths.issubset(
            {PurePosixPath(normalize("NFC", p.casefold())) for p in row["files"]})]
        if len(matches) == 1:
            source = matches[0]
            return result("reuse", "One merged worker covered every named file.", 1,
                          source["task"], source["agent"], "spawn")

    if conflict:
        reason = "Overlapping write paths require one owner."
    elif args.risk == "high":
        reason = "A high-risk change needs one isolated owner and independent verification."
    elif args.specialty:
        reason = f"The task needs specialist attention in {args.specialty}."
    elif args.lean:
        reason = "One worker limits the cost of delegation."
    elif args.context == "heavy":
        reason = "A dedicated worker can gather the additional context in isolation."
    else:
        reason = "One isolated worker can own the implementation and verification."
    return result("delegate", reason, 1, action="spawn")
