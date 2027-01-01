# Update or roll back, one machine at a time

[Home](../README.md) · [Sessions and recovery](operations.md) · [Releases](../RELEASING.md)

## What each machine owns

| Machine | Owns | Loads |
| --- | --- | --- |
| Mac running Rex | Its clone, launcher, skill links and `init.lua` | `rex-flow.lua` from the Mac, for shortcuts on every host |
| Each remote host | Its own clone, launcher and skill links | That host's launcher and skills |

Updating one machine changes nothing on another. The Mac's Lua calls the launcher on the host that owns the focused session, so aim for the same commit everywhere. There is no cross-host update command and the switch is not atomic.

## Check, update or roll back

Use one block on each machine, in an ordinary terminal there. With `REF` empty it only checks and changes nothing. With `REF` set to a tag or full commit, it repeats the checks and then switches the clone. Set `clone` if yours is elsewhere, and only to a clone you know is your Rex Flow installation.

```sh
(
  REF=''
  clone="$HOME/rex-flow"

  set -eu
  hold() { echo "HOLD: $*"; exit 1; }
  launcher="$HOME/.local/bin/rex-flow"
  script="$clone/rex-orchestrator/scripts/flow.py"
  command -v rex >/dev/null && rex version || echo "rex: not on PATH"
  [ -e "$launcher" ] || hold "Rex Flow is not installed at $launcher"
  python3 -I -B -c 'import os,sys
a, b = map(os.path.realpath, sys.argv[1:])
print("launcher:", a)
sys.exit(a != b)' "$launcher" "$script" || hold "launcher is not from $clone, so its commit is unknown"
  if env | grep -qE '^GIT_(DIR|WORK_TREE|COMMON_DIR|INDEX_FILE|OBJECT_DIRECTORY|ALTERNATE_OBJECT_DIRECTORIES|NAMESPACE|CONFIG[A-Z0-9_]*)='
  then hold "Git environment overrides are set"; fi
  cd "$clone"
  [ -d .git ] && [ "$(git rev-parse --git-dir)" = .git ] || hold "not a standalone clone"
  for f in HEAD.lock index.lock MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD \
           rebase-merge rebase-apply sequencer BISECT_LOG; do
    [ ! -e "$(git rev-parse --git-path "$f")" ] || hold "Git lock or unfinished operation: $f"
  done
  flags=$(git ls-files -v)
  if printf '%s\n' "$flags" | grep -qv '^H '; then hold "some files are hidden from git status or unmerged"; fi
  changes=$(git --no-optional-locks status --porcelain --untracked-files=all -- . \
    ':(exclude)rex-orchestrator/scripts/__pycache__/*.pyc')
  [ -z "$changes" ] || hold "local changes:
$changes"
  previous=$(git rev-parse HEAD)
  echo "commit: $previous"
  digest=$(cd / && PYTHONDONTWRITEBYTECODE=1 "$launcher" refresh 2>/dev/null) || digest="skills digest: unavailable"
  printf '%s\n' "$digest" | sed -n 1p

  [ -n "$REF" ] || exit 0
  target=$(git rev-parse --verify "$REF^{commit}")
  git checkout --detach --no-overwrite-ignore "$target" ||
    hold "checkout failed and files may be mixed. Stop here (previous commit $previous)"
  python3 -B "$script" setup ||
    hold "setup failed after switching to $target (previous commit $previous)"
  echo "now at $target, previous commit $previous"
)
```

- **Commit** identifies the code. Python's own `__pycache__` files are the only untracked files the check ignores.
- **`Rex Flow skills DIGEST`** covers the installed skill text, not the runtime or Lua. Older versions have no `refresh` and show `unavailable`.
- **`rex version`** describes the Rex binary on that machine.

After the check passes, `(cd / && PYTHONDONTWRITEBYTECODE=1 ~/.local/bin/rex-flow refresh --since DIGEST)` reports `Unchanged` if the skills match another machine's digest. From the Mac, this reads a running server's API revision, with `HOST` from `rex hosts list`:

```sh
rex -S "$HOST" --autostart=false api call server.status |
  python3 -I -B -c 'import json,sys; print("server API", json.load(sys.stdin)["api_revision"])'
```

## When it holds

A hold before the switch changes nothing. Keep the files and ask the machine's owner. Do not stash, reset, clean, delete, remove locks, overwrite or copy settings to get past it. Updating needs no permission or trust change.

Copied or wrapper launchers, linked worktrees and downloaded archives cannot be verified this way, even if they work. Leave them as they are. Also hold if `init.lua` contains pasted Rex Flow code instead of a `dofile` line (`rex config check` prints its path), or if you find backups of these files and do not know who made them.

**If checkout fails**, it may already have written some files, and the launcher link runs them immediately. Do not run `rex-flow` or its shortcuts for that machine, and do not retry or roll back over the mixed files. Keep the output and have the owner inspect the clone.

**If setup fails**, the clone is already at `REF`. Keep the conflicting file, then roll back or ask the owner.

## Update

1. Finish or pause dispatches and close the Agents panel. Run the block with `REF` empty.
2. Run `git -C "$HOME/rex-flow" fetch --tags origin`. Stop if it fails.
3. Choose a tag or full commit from the [release notes](https://github.com/jpvmm/rex-flow/releases) or your team. Set `REF` and run the block again.
4. **Write down the previous commit for this machine.** Repeat on the next machine with the same `REF`.

For a missing install, follow [Install on macOS](../README.md#install-on-macos) on that machine, then update to `REF` as above. The clone stays detached at `REF`, so `git pull` will not move it.

## Verify each machine

1. Run the block with `REF` empty. Confirm the commit is the one you chose.
2. From a Rex terminal in a project, run `PYTHONDONTWRITEBYTECODE=1 ~/.local/bin/rex-flow doctor`.
3. If you use the shortcuts, run `rex config check` on the Mac, choose **Reload Config**, then try a shortcut in a session on each host.

Open conversations can [refresh their instructions](operations.md#already-in-a-conversation). Running workers keep the brief they started with.

## Roll back

Set `REF` to the previous commit you wrote down for that machine, known to have worked there, and run the block. No fetch is needed. Then verify. If the Mac's Lua and a host no longer work together, return both to their recorded commits.

This restores the code in the clone only. It does not revert project memory, task records, settings or `init.lua`, and setup does not remove links added by a newer version. If the older version cannot read newer records or reports a broken link, stop and keep the files for diagnosis.
