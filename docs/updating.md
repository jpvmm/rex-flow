# Update or roll back, one machine at a time

[Home](../README.md) · [Sessions and recovery](operations.md) · [Releases](../RELEASING.md)

## What each machine owns

| Machine | Owns | Loads |
| --- | --- | --- |
| Mac running Rex | Its clone, launcher, skill links and `init.lua` | `rex-flow.lua` from the Mac, for shortcuts on every host |
| Each remote host | Its own clone, launcher and skill links | That host's launcher and skills |

Updating one machine changes nothing on another. The Mac's Lua calls the launcher on the host that owns the focused session, so aim for the same commit everywhere. There is no cross-host update command and the switch is not atomic.

## Check a machine

Run this in a terminal on each machine. It changes nothing.

```sh
(
  launcher="$HOME/.local/bin/rex-flow"
  [ -x "$launcher" ] || { echo "Rex Flow is not installed: $launcher"; exit 1; }
  flow=$(python3 -I -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$launcher")
  echo "launcher: $flow"
  top=$(git -C "$(dirname "$flow")" rev-parse --show-toplevel 2>/dev/null)
  if [ "$flow" = "$top/rex-orchestrator/scripts/flow.py" ] &&
     git -C "$top" ls-files --error-unmatch rex-orchestrator/scripts/flow.py >/dev/null 2>&1; then
    echo "commit: $(git -C "$top" rev-parse HEAD)"
    git -C "$top" status --short
    "$launcher" refresh | sed -n 1p
  else
    echo "commit: unknown (copied or custom launcher)"
  fi
  rex version
)
```

- **Commit** identifies the code only when the clone is clean. If it is unknown, do not infer it from another clone.
- **`Rex Flow skills DIGEST`** covers the installed skill text, not the runtime or Lua. `rex-flow refresh --since DIGEST` reports `Unchanged` when they match. Older versions may not have `refresh`. The check does not run a copied or custom launcher.
- **`rex version`** describes the Rex binary on the machine where it runs.

To read a server's API revision from the Mac, take `HOST` from `rex hosts list`:

```sh
rex -S "$HOST" api call server.status |
  python3 -I -c 'import json,sys; print("server API", json.load(sys.stdin)["api_revision"])'
```

## Hold before changing anything

Stop and ask the machine's owner if any of these apply:

- `git status` shows edits, untracked files or conflicts, or Git reports a lock
- the launcher is a copy, a wrapper or links somewhere you did not expect
- setup reports `Will not replace an existing file`
- `init.lua` contains pasted Rex Flow code instead of a `dofile` line (`rex config check` prints its path)
- you find backups of these files and do not know who made them

Do not stash, reset, clean, delete, overwrite or copy settings to get past a hold. Updating does not require a change to permission or trust settings.

## Update

Finish or pause dispatches and close the Agents panel first. The launcher is a link into the clone, so a checkout takes effect immediately.

For a missing install, follow [Install on macOS](../README.md#install-on-macos) or [install a pinned tag](../RELEASING.md#install-a-pinned-tag). On a remote host, run the same two commands there.

For an existing clone, choose a tag or full commit from the [release notes](https://github.com/jpvmm/rex-flow/releases) or your team, then set `REF` to it. Adjust `clone` if yours is elsewhere.

```sh
git -C "$HOME/rex-flow" fetch --tags origin
```

If the fetch fails, stop. Otherwise:

```sh
REF='replace-with-tag-or-commit'
(
  set -eu
  clone="$HOME/rex-flow"
  cd "$clone"
  python3 -I -c 'import os,sys; sys.exit(os.path.realpath(sys.argv[1]) != os.path.realpath(sys.argv[2]))' \
    "$HOME/.local/bin/rex-flow" rex-orchestrator/scripts/flow.py ||
    { echo "HOLD: the active launcher is not from $clone"; exit 1; }
  changes=$(git status --porcelain)
  [ -z "$changes" ] || { echo "HOLD: local changes"; echo "$changes"; exit 1; }
  [ ! -e "$(git rev-parse --git-path index.lock)" ] || { echo "HOLD: Git lock"; exit 1; }
  target=$(git rev-parse --verify "$REF^{commit}")
  echo "previous commit: $(git rev-parse HEAD)"
  git checkout --detach --no-overwrite-ignore "$target"
  python3 rex-orchestrator/scripts/flow.py setup
)
```

If setup stops, the clone is already at `REF` and the machine may be partly updated. Keep the conflicting file, then [roll back](#roll-back) or ask its owner.

**Write down the previous commit for this machine.** The clone is now detached at `REF`, so `git pull` will not move it. Repeat on the next machine with the same `REF`.

## Verify each machine

1. Run the check above. Confirm the commit matches `REF` and the clone is clean.
2. From a Rex terminal in a project, run `~/.local/bin/rex-flow doctor`.
3. If you use the shortcuts, run `rex config check` on the Mac, choose **Reload Config**, then try a shortcut in a session on each host.

Open conversations can [refresh their instructions](operations.md#already-in-a-conversation). Running workers keep the brief they started with.

## Roll back

Set `REF` to the previous commit you wrote down for that machine, known to have worked there, and run the update block again. Skip the fetch. Then verify. If the Mac's Lua and a host no longer work together, return both to their recorded commits.

This restores the code in the clone only. It does not revert project memory, task records, settings or `init.lua`, and setup does not remove links added by a newer version. If the older version cannot read newer records or reports a broken link, stop and keep the files for diagnosis. To return to following `main` later, run `git switch main` in the clone, then update as usual.
