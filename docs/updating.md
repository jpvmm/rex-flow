# Update or roll back, one machine at a time

[Home](../README.md) · [Sessions and recovery](operations.md) · [Releases](../RELEASING.md)

| Machine | Owns | Loads |
| --- | --- | --- |
| Mac running Rex | Its clone, launcher, skill links and `init.lua` | `rex-flow.lua` from the Mac, for shortcuts on every host |
| Each remote host | Its own clone, launcher and skill links | That host's launcher and skills |

Updating one machine changes nothing on another. The Mac's Lua calls the launcher on the host that owns the focused session, so aim for the same commit everywhere. There is no cross-host update command and the switch is not atomic.

## Before you start

This guide covers a standard clone of a source you trust, linked by `setup`, with no local overrides. Overrides include Git settings, hooks, attributes, ignore rules or replace refs that you added, copied or wrapper launchers, linked worktrees, downloaded archives, and Rex Flow code pasted into `init.lua` instead of a `dofile` line. **If you are unsure, hold.**

**Hold** means stop, keep every file and ask the machine's owner. Do not stash, reset, clean, delete, ignore, remove locks, overwrite or copy settings to get past it. Also hold on backups of these files from an unknown source. Updating needs no permission or trust change.

## 1. Check

Finish or pause dispatches, close the Agents panel and open an ordinary terminal on the machine. These checks do not run the launcher or any code from the clone. Set `clone` to your clone's path and keep the terminal open.

```sh
clone="$HOME/rex-flow"
readlink "$HOME/.local/bin/rex-flow"
env | grep -E '^GIT_(DIR|WORK_TREE|COMMON_DIR|INDEX_FILE|OBJECT_DIRECTORY|ALTERNATE|NAMESPACE|CONFIG)'
git -C "$clone" rev-parse --show-toplevel --git-dir HEAD
git -C "$clone" config --local --list
```

| Command | Continue only if it prints |
| --- | --- |
| `readlink` | Your clone's full path followed by `/rex-orchestrator/scripts/flow.py` |
| `env` | Nothing |
| `rev-parse` | Your clone's full path, `.git` and a commit. **Write down the commit.** |
| `config` | Only what cloning writes: `core.repositoryformatversion`, `filemode`, `bare`, `logallrefupdates`, `ignorecase`, `precomposeunicode`, `remote.origin.*` with your trusted source, and `branch.*` |

If `readlink` prints nothing, run `ls -l "$HOME/.local/bin/rex-flow"`. No file means [not installed](#missing-install). A regular file is a copy or wrapper. Its version is unknown, whatever commit another clone has, so hold.

When all four match, run these.

```sh
find "$clone/.git" -name '*.lock' -o -name MERGE_HEAD -o -name CHERRY_PICK_HEAD \
  -o -name REVERT_HEAD -o -name BISECT_LOG -o -name 'rebase-*' -o -name sequencer \
  -o -path '*/info/attributes' -o -path '*/hooks/*' ! -name '*.sample'
git -C "$clone" replace -l
git -C "$clone" ls-files -v | grep -v '^H '
git -C "$clone" --no-optional-locks status --porcelain --untracked-files=all --ignored
```

The first three must print nothing. They find locks (including the current branch's), unfinished operations, local overrides and files hidden from `status`.

In `status`, the only acceptable lines start with `??` or `!!` and name a `rex-orchestrator/scripts/__pycache__/NAME.pyc` file. Python writes these in normal use. **Any other line is a hold**, including a staged cache file such as `A`, an ignored file or a new directory. If you do not know where a cache file came from, hold too. Any error from these commands is also a hold.

To compare machines, note each commit and `rex version`. From the Mac, this reads a running server's API revision. Take `HOST` from `rex hosts list`, or drop `-S "$HOST"` for the Mac.

```sh
rex -S "$HOST" --autostart=false api call server.status |
  python3 -I -B -c 'import json,sys; print("server API", json.load(sys.stdin)["api_revision"])'
```

## 2. Update

Run the check first. Then fetch, and stop if the fetch fails.

```sh
git -C "$clone" fetch --tags origin
```

Set `REF` to a full commit ID, or a tag written as `refs/tags/NAME`, from the [release notes](https://github.com/jpvmm/rex-flow/releases) or your team. A short name can also match a branch, so do not use one. Its code can run as soon as the clone changes, so choose one you trust.

```sh
REF=''
commit=$(git -C "$clone" rev-parse --verify "${REF:?}^{commit}") &&
git -C "$clone" checkout --detach --no-overwrite-ignore "$commit" &&
python3 -B "$clone/rex-orchestrator/scripts/flow.py" setup
```

- **`rev-parse` fails.** Nothing changed.
- **Checkout fails.** It may have written some files, and the launcher link runs them immediately. Do not run `rex-flow` or its shortcuts on that machine. Do not retry or roll back over the mixed files. Keep the output and hold.
- **Setup fails.** The clone is at `REF` but the install is incomplete. Keep the conflicting file and hold. Rolling back restores the earlier code, but setup stops on the same conflict.

The clone stays detached, so `git pull` will not move it. Repeat on the next machine with the same `REF`.

### Missing install

If the location where you would clone (`~/rex-flow` by default) already exists, stop and hold. Otherwise follow [Install on macOS](../README.md#install-on-macos) on that machine, then run the check and update to `REF`.

## 3. Verify the installed code

These steps run code from the clone. Start only after checkout and setup both succeeded on code you trust.

1. Repeat the check. The commit must be the one you chose.
2. From a Rex terminal in a project, run `PYTHONDONTWRITEBYTECODE=1 ~/.local/bin/rex-flow doctor`.
3. If you use the shortcuts, run `rex config check` on the Mac, choose **Reload Config**, then try a shortcut in a session on each host.

If the version has `refresh`, you can also compare installed skill text. Set `DIGEST` to another machine's value, or leave it unset to print this one.

```sh
(cd / && PYTHONDONTWRITEBYTECODE=1 ~/.local/bin/rex-flow refresh --since "${DIGEST-}" | sed -n 1,2p)
```

`Unchanged` means the skill text matches. It says nothing about the runtime or Lua version.

Open conversations can [refresh their instructions](operations.md#already-in-a-conversation). Running workers keep the brief they started with.

## Roll back

Run the check, then the switch block with `REF` set to the commit you wrote down for that machine, known to have worked there. No fetch is needed. Then verify. If the Mac's Lua and a host no longer work together, return both to their recorded commits.

This restores the code in the clone only. It does not revert project memory, task records, settings or `init.lua`, and setup does not remove links added by a newer version. If the older version cannot read newer records or reports a broken link, stop and keep the files for diagnosis.
