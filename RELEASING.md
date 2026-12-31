# Releasing Rex Flow

Releases are Git tags on `main`. The version lives only in the tag name, so there is no version file to edit. Pushing a tag runs [CI](.github/workflows/ci.yml). When the tests pass, CI creates a **draft** GitHub release with generated notes. A maintainer reviews and publishes it by hand.

CI never creates, moves or deletes tags, and it never publishes a release.

## Choose the version

Tags must match `vMAJOR.MINOR.PATCH` or `vMAJOR.MINOR.PATCH-rc.N`, with `N` starting at 1 and no leading zeros. Any other `v*` tag fails the release job.

| Change since the last release | Bump | Example |
| --- | --- | --- |
| Breaking change to commands, files or setup | MAJOR | `v1.4.2` to `v2.0.0` |
| New behavior that stays compatible | MINOR | `v1.4.2` to `v1.5.0` |
| Fixes only | PATCH | `v1.4.2` to `v1.4.3` |
| Candidate for any of the above | `-rc.N` | `v1.5.0-rc.1`, then `v1.5.0` |

The first release is `v0.1.0`. Tag `v0.1.0-rc.1` first if you want a trial run of the process. Release candidates become drafts marked as pre-releases.

## Tag the release

The tagged commit must already be on `main`, must include `.github/workflows/ci.yml`, and should have a green CI run.

```sh
git switch main
git pull --ff-only
git tag -a v0.1.0 -m "Rex Flow v0.1.0"
git push origin v0.1.0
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
| The tag name is invalid or points at the wrong commit, and nothing was published | Delete the draft if one exists, delete the tag with `git push origin :refs/tags/TAG` and `git tag -d TAG`, then tag again. |
| A published release is wrong | Leave the tag in place. Fix `main` and release the next PATCH version. |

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
