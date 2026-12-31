#!/usr/bin/env bash
# Simulates draft-release.sh against a throwaway repository and a fake gh. Touches no remote.
set -euo pipefail

script=$(cd "$(dirname "$0")" && pwd)/draft-release.sh
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

mkdir "$work/bin" "$work/repo"
cat > "$work/bin/gh" <<'GH'
#!/bin/bash
printf '%s\n' "$*" >> "$GH_LOG"
case "$1 $2" in
  "api --paginate") [ -z "${GH_FAIL:-}" ] || exit 1; cat "$GH_RELEASES" ;;
  "release create") echo "$3" >> "$GH_RELEASES" ;;
  *) exit 2 ;;
esac
GH
chmod +x "$work/bin/gh"

export PATH="$work/bin:$PATH" GH_REPO=example/repo
export GH_LOG="$work/log" GH_RELEASES="$work/releases"
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=Test GIT_AUTHOR_EMAIL=test@example.invalid
export GIT_COMMITTER_NAME=Test GIT_COMMITTER_EMAIL=test@example.invalid

cd "$work/repo"
git init -q
git commit -q --allow-empty -m main
git update-ref refs/remotes/origin/main HEAD
git tag v1.2.3
git tag -a v1.2.4 -m annotated
git tag v2.0.0-rc.1
git tag v1.2 && git tag v1.2.3-beta.1 && git tag v01.2.3 && git tag v1.2.3-rc.0 && git tag v1.2.3-rc1
git commit -q --allow-empty -m "not on main"
git tag v9.9.9
tags_before=$(git show-ref --tags)

failures=0
check() {
  local name=$1 want_status=$2 want_log=$3 status=0
  : > "$GH_LOG"
  "$script" > "$work/out" 2>&1 || status=$?
  if [ "$status" -eq "$want_status" ] && [ "$(cat "$GH_LOG")" = "$want_log" ]; then
    echo "ok   $name"
  else
    echo "FAIL $name: status $status, gh calls: $(tr '\n' '|' < "$GH_LOG") output: $(cat "$work/out")"
    failures=$((failures + 1))
  fi
}

list="api --paginate repos/example/repo/releases --jq .[].tag_name"
create="--draft --verify-tag --generate-notes --title"
: > "$GH_RELEASES"

TAG=v1.2.3 check "stable tag creates a draft" 0 "$list
release create v1.2.3 $create v1.2.3"
TAG=v1.2.3 check "rerun creates no duplicate" 0 "$list"
TAG=v1.2.4 check "annotated tag creates a draft" 0 "$list
release create v1.2.4 $create v1.2.4"
TAG=v2.0.0-rc.1 check "rc tag creates a prerelease draft" 0 "$list
release create v2.0.0-rc.1 $create v2.0.0-rc.1 --prerelease"
TAG=v2.0.0-rc.1 check "rc rerun creates no duplicate" 0 "$list"

# shellcheck disable=SC2016 # the literal $(...) is the injection probe
for bad in v1.2 v1.2.3-beta.1 v01.2.3 v1.2.3-rc.0 v1.2.3-rc1 1.2.3 main "" \
  'v1.2.3;touch pwned' 'v1.2.3$(touch pwned)' $'v1.2.3\nv1.2.4' '--help'; do
  TAG=$bad check "invalid ref '$bad' is refused before gh" 1 ""
done
TAG=v9.9.9 check "tag outside main is refused before gh" 1 ""
TAG=v3.0.0 check "tag missing from checkout is refused before gh" 1 ""

: > "$GH_RELEASES"
GH_FAIL=1 TAG=v1.2.3 check "failed release lookup creates nothing" 1 "$list"

if [ "$(git show-ref --tags)" != "$tags_before" ] || [ -e pwned ]; then
  echo "FAIL tags changed or injected command ran"
  failures=$((failures + 1))
else
  echo "ok   tags untouched and nothing injected"
fi

[ "$failures" -eq 0 ]
