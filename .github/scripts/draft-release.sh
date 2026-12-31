#!/usr/bin/env bash
# Creates a draft GitHub release for $TAG in $GH_REPO. Never creates or moves tags.
set -euo pipefail

semver='(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)'
if [[ ! "$TAG" =~ ^v${semver}(-rc\.[1-9][0-9]*)?$ ]]; then
  echo "Refusing: tag is not vMAJOR.MINOR.PATCH or vMAJOR.MINOR.PATCH-rc.N." >&2
  exit 1
fi

commit=$(git rev-parse --verify --quiet "refs/tags/$TAG^{commit}") || {
  echo "Refusing: tag $TAG is not in this checkout." >&2
  exit 1
}
if ! git merge-base --is-ancestor "$commit" refs/remotes/origin/main; then
  echo "Refusing: $TAG ($commit) is not on origin/main." >&2
  exit 1
fi

existing=$(gh api --paginate "repos/$GH_REPO/releases" --jq '.[].tag_name')
if grep -Fxq -- "$TAG" <<<"$existing"; then
  echo "A release for $TAG already exists. Nothing to do."
  exit 0
fi

flags=(--draft --verify-tag --generate-notes --title "$TAG")
if [[ "$TAG" == *-rc.* ]]; then
  flags+=(--prerelease)
fi
gh release create "$TAG" "${flags[@]}"
