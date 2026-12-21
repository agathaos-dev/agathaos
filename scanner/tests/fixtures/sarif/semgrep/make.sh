#!/bin/sh
# Regenerates the recorded Semgrep SARIF files of this directory. Tests never
# run it: they read the committed files. Needs Semgrep 1.182.1, for example
#   uv venv semgrep-venv && uv pip install --python semgrep-venv/bin/python semgrep==1.182.1
#   SEMGREP=$PWD/semgrep-venv/bin/semgrep ./make.sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
semgrep=${SEMGREP:-semgrep}
version=$("$semgrep" --version)
[ "$version" = "1.182.1" ] || { echo "need Semgrep 1.182.1, found $version" >&2; exit 1; }

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
repo="$work/repo"
mkdir "$repo"
git -C "$repo" init -q --initial-branch=main
# Semgrep prefixes rule ids with the directories of the --config path, so the
# rules are passed as ../rules.yml: the ids stay `fixture.*` on every machine.
cp "$here/rules.yml" "$work/rules.yml"

# commit MESSAGE DATE: fixed author, committer and dates, so the ids are stable.
commit() {
  git -C "$repo" add -A
  GIT_AUTHOR_DATE=$2 GIT_COMMITTER_DATE=$2 git -C "$repo" \
    -c user.name=fixture -c user.email=fixture@example.invalid commit -q -m "$1"
}
cp -R "$here/base/." "$repo/"
commit base 2026-10-24T00:00:00Z
cp -R "$here/head/." "$repo/"
commit head 2026-10-24T00:01:00Z

# scan REV OUT [ARGS]: Semgrep on the checkout at REV, SARIF written to OUT.
scan() {
  git -C "$repo" checkout -q "$1"
  out=$2
  shift 2
  (cd "$repo" && "$semgrep" scan --config ../rules.yml --metrics=off \
    --disable-version-check --sarif-output="$here/$out" "$@" .) >/dev/null 2>&1
}
scan main~1 base.sarif
scan main head.sarif
scan main head-baseline-commit.sarif --baseline-commit main~1
echo "base $(git -C "$repo" rev-parse main~1)"
echo "head $(git -C "$repo" rev-parse main)"
