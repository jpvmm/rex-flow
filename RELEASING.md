# Releasing Rex Flow

Run checks locally and publish releases manually with Git and the GitHub CLI. The annotated tag on `main` is the source of truth for the version. Pushing a commit or tag does not start a workflow.

## Choose the version

Rex Flow follows [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html). The public interface includes documented CLI commands and flags, exit codes, JSON output fields, configuration keys and on-disk formats that users must maintain. Internal Python helpers are private.

Compare all changes against the last published non-prerelease version. Choose the largest applicable bump and reset lower components to zero.

**Before 1.0.0**, the public interface is still evolving. Rex Flow uses PATCH for compatible fixes and MINOR for new features, deprecations or incompatible changes. Highlight breaking changes and migration steps in the release notes. For example, adding the optional DeepSeek provider to `0.1.0` calls for `0.2.0`. Release `1.0.0` when the public interface is ready for a stability commitment.

**From 1.0.0 onward**, use these rules.

| Change | Bump | Example |
| --- | --- | --- |
| Incompatible public interface change | MAJOR | `1.4.2` → `2.0.0` |
| Compatible feature or public deprecation | MINOR | `1.4.2` → `1.5.0` |
| Compatible bug fix | PATCH | `1.4.2` → `1.4.3` |

## Tag format

The Git tag adds a `v` prefix to the version. Rex Flow accepts `vMAJOR.MINOR.PATCH` and release candidates of the form `vMAJOR.MINOR.PATCH-rc.N`. Start `N` at 1 and increment it for each candidate. Omit leading zeros. For example, `v0.2.0-rc.1` precedes `v0.2.0`.

The [local draft script](scripts/draft-release.sh) checks the tag format and ancestry. It marks candidates as pre-releases. Maintainers choose the version bump.

## Check changes that touch Rex

Before tagging, work through the items that apply when a change calls Rex, edits `rex-flow.lua` or interprets terminal state. Note the Rex version and host beside each result.

1. **Reuse Rex first.** Rex already runs detached blocks, waits for a child to exit, streams events and reports program activity. Compare the change with the official [CLI](https://www.superlogical.com/rex/docs/reference/cli), [API](https://www.superlogical.com/rex/docs/reference/api), [Lua](https://www.superlogical.com/rex/docs/reference/lua) and [program status](https://www.superlogical.com/rex/docs/build/program-status) pages.
2. **Check the local client and server.** `rex version` and `rex COMMAND --help` describe the client. The other commands below ask the connected server. If the docs differ, follow the help and `describe` output.

   ```sh
   rex version
   rex --autostart=false whoami
   rex --autostart=false api list
   rex --autostart=false api describe METHOD
   ```

3. **Check the host that owns the session.** Repeat the server commands with `rex -S HOST`, using the full host label, and confirm the server that `whoami` names. An unreachable `REX_SERVER` address can fall back to the local server without an error.
4. **Try shortcuts from local and remote sessions.** Lua `rex.exec` runs on the Mac even when the focused session is remote. Session commands need `host_exec` in [rex-flow.lua](rex-flow.lua). See [remote setup](README.md#optional-rex-shortcuts).
5. **Test without Rex.** The [regression tests](docs/testing.md#targeted-regression-tests) simulate Rex, so a pass says nothing about a live host. Confirm that `rex-flow status --offline --json` still reads saved records.
6. **State the gaps.** If a host lacks a method, test the fallback or the error. List every host you did not check as untested. A version number or a local result does not cover it.
7. **Protect trust settings.** Test [repository trust](docs/operations.md#repository-trust) with a disposable `HOME` and a fake provider. Unset `GIT_DIR`, `GIT_WORK_TREE` and `GIT_COMMON_DIR` first, because Rex Flow skips automatic trust when any of them is set.
8. **Require Git evidence.** Queued terminal input, an activity status and a zero exit code do not prove a finished turn or an approval. Check the full commit ID, handoff and verdict against [evidence during integration](docs/validation.md#evidence-during-integration).

## Test locally and tag

The optional combined testing tool and its tests need a Git that supports `--no-lazy-fetch`. Full coverage also uses Python 3.11 or newer and Lua 5.1. These are test requirements, and the runtime minimums stay the same.

Use a clean checkout of the commit already pushed to `main`. Stop if a command fails, the checkout has local edits or HEAD differs from origin/main.

```sh
git switch main
git pull --ff-only
git status --short
test "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)"
SHELL=/bin/bash /bin/bash -ec 'python3 -B -m unittest discover -s tests -v'
SHELL=/bin/zsh /bin/zsh -ec 'python3 -B -m unittest discover -s tests -v'
/bin/bash scripts/test-draft-release.sh
```

After the [checks](docs/testing.md#full-suite) pass, choose an unused version and push only its tag.

```sh
version=0.2.1  # replace with the chosen version
git tag -a "v$version" -m "Rex Flow v$version"
git push origin "refs/tags/v$version"
```

## Create, review and publish the draft

Sign in with `gh auth login` if needed. In the same shell, run the following command to create a draft with generated notes.

```sh
GH_REPO=jpvmm/rex-flow TAG="v$version" /bin/bash scripts/draft-release.sh
```

Open the draft under **Releases** on GitHub.

1. Check the tag and the **Previous tag** used for the notes. For a stable release that follows release candidates, select the last stable tag and regenerate the notes.
2. Add direct commits. Generated notes list merged pull requests only. Compare them with the commits on `main`.

   ```sh
   git log --oneline --first-parent v0.1.0..v0.2.0
   git log --oneline --first-parent v0.1.0   # first release: the whole history
   ```

3. Confirm **Set as a pre-release** is checked for `-rc.N` tags and clear for stable tags.
4. Publish.

## Recovery

If a check fails, fix the problem and rerun the local checks before tagging. If draft creation fails, verify that the tag exists on GitHub and its commit is on `origin/main`. Fetch the latest refs and run the draft script again. It preserves any existing release or draft for the same tag.

Never move or reuse a pushed tag. If the tag points to the wrong commit, discard any incorrect draft and choose a fresh version for the corrected commit. Leave published tags intact.

## Install a pinned tag

This is for a new install only. Use a trusted repository and release tag, and a destination path that does not exist yet. Replace `vX.Y.Z` with the tag. The commands resolve the tag to one commit and run setup only if every earlier step succeeds.

```sh
version=vX.Y.Z
dir="$HOME/rex-flow"
git clone --no-checkout https://github.com/jpvmm/rex-flow.git "$dir" &&
  commit=$(git -C "$dir" rev-parse --verify "refs/tags/$version^{commit}") &&
  git -C "$dir" checkout --detach "$commit" &&
  python3 "$dir/rex-orchestrator/scripts/flow.py" setup
```
