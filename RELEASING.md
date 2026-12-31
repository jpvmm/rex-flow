# Releasing Rex Flow

Releases are Git tags on `main`. The version lives only in the tag name, so there is no version file to edit. Pushing a tag runs [CI](.github/workflows/ci.yml). When the tests pass, CI creates a **draft** GitHub release with generated notes. A maintainer reviews and publishes it by hand.

CI never creates, moves or deletes tags, and it never publishes a release.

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

CI checks the tag format and ancestry. Maintainers choose the version bump. The release workflow marks candidates as pre-releases and rejects other `v*` formats, including build metadata and other prerelease labels.

## Tag the release

The tagged commit must already be on `main`, must include `.github/workflows/ci.yml`, and should have a green CI run.

```sh
git switch main
git pull --ff-only
version=0.2.0  # replace with the chosen version
git tag -a "v$version" -m "Rex Flow v$version"
git push origin "refs/tags/v$version"
```

Use an annotated tag (`-a`) so the tag records who created it and when. Push only the one tag, never `--tags`.

## Review and publish the draft

Open the draft under **Releases** once the tag run finishes.

1. Check the tag and the **Previous tag** used for the notes. For a stable release that follows release candidates, select the last stable tag and regenerate the notes.
2. Add direct commits. Generated notes list merged pull requests only. Compare them with the commits on `main`.

   ```sh
   git log --oneline --first-parent v0.1.0..v0.2.0
   git log --oneline --first-parent v0.1.0   # first release: the whole history
   ```

3. Confirm **Set as a pre-release** is checked for `-rc.N` tags and clear for stable tags.
4. Publish.

## Reruns and recovery

| Situation | What to do |
| --- | --- |
| A test failed for an unrelated reason | Rerun the failed jobs. A rerun never creates a second release for the same tag. |
| A draft or release for the tag already exists | The release job reports it and exits successfully. Delete the draft first if you want CI to create a fresh one. |
| The release job says the tag is not on `main` | Get the same commit onto `main` with a merge or fast-forward, then rerun. A squash or rebase creates a different commit, so tag that commit under a new version instead. |
| The tag name is invalid or points at the wrong commit, and nothing was published | Discard the incorrect draft. Choose a fresh version for the corrected commit. Never reuse a pushed tag. |
| A published release is wrong | Leave the tag in place. Fix `main` and choose a new version using the rules above. |

Never move a tag that has been pushed. People may already have installed it.

## Install a pinned tag

New install:

```sh
git clone --branch v0.1.0 https://github.com/jpvmm/rex-flow.git ~/rex-flow
python3 ~/rex-flow/rex-orchestrator/scripts/flow.py setup
```

Existing clone:

```sh
git -C ~/rex-flow fetch --tags
git -C ~/rex-flow checkout --detach v0.1.0
python3 ~/rex-flow/rex-orchestrator/scripts/flow.py setup
```
