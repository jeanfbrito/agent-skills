#!/usr/bin/env bash
# Lists the open PRs that change files that this branch also changes, so a
# duplicate or competing PR is found before a new one goes up.
# Usage: overlap.sh origin/<base> [head] [-R owner/repo] [-n count]   (in the checkout)
# Output: the top <count> (default 10) PRs by the share of their own changed
# files that this branch also changes. A duplicate shows near 100%. A large
# PR that only shares a hot file (i18n, a registry) shows a low share.
# Bot PRs are left out. gh lists at most 100 files per PR.
set -euo pipefail

base=""; head="HEAD"; repo=(); count=10
while [ $# -gt 0 ]; do
  case "$1" in
    -R) repo=(-R "$2"); shift 2 ;;
    -n) count="$2"; shift 2 ;;
    *) if [ -z "$base" ]; then base="$1"; else head="$1"; fi; shift ;;
  esac
done
[ -n "$base" ] || { echo "usage: overlap.sh <base> [head] [-R owner/repo] [-n count]" >&2; exit 2; }

mine=$(git diff --name-only "$base...$head" | jq -R . | jq -s .)
branch=$(git rev-parse --abbrev-ref "$head" 2>/dev/null || true)

gh pr list "${repo[@]}" --state open --limit 200 \
  --json number,title,headRefName,author,changedFiles,files |
  jq -r --arg me "$branch" --argjson mine "$mine" --argjson count "$count" '
    [ .[] | select(.headRefName != $me and (.author.is_bot | not))
      | ([.files[].path] | map(select(. as $f | $mine | index($f)))) as $shared
      | select($shared | length > 0)
      | { line: "#\(.number) \($shared | length)/\(.changedFiles) files (\(100 * ($shared | length) / .changedFiles | floor)%) \(.title) [\(.headRefName)]: \($shared[:5] | join(", "))\(if ($shared | length) > 5 then ", ..." else "" end)",
          share: (($shared | length) / .changedFiles) } ]
    | sort_by(-.share) | .[:$count][] | .line'
