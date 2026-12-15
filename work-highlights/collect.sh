#!/usr/bin/env bash
# Prints year-over-year delivery numbers for one GitHub repo, plus the
# commit subjects of the target year, so highlights start from measured facts.
# Usage: collect.sh <repo-dir> <year> [branch]   (branch default: origin/HEAD)
set -euo pipefail
dir=${1:?repo dir}; year=${2:?year}; branch=${3:-}
cd "$dir"
git fetch -q origin 2>/dev/null || true
[ -z "$branch" ] && branch=$(git symbolic-ref -q --short refs/remotes/origin/HEAD || echo origin/main)
slug=$(gh repo view --json nameWithOwner -q .nameWithOwner)
echo "repo=$slug branch=$branch"
echo "== per year (commits, authors, merged PRs, issues closed, issues opened)"
for y in $((year-2)) $((year-1)) $year; do
  n=$((y+1))
  c=$(git log "$branch" --since="$y-01-01" --until="$n-01-01" --oneline | wc -l | tr -d ' ')
  a=$(git log "$branch" --since="$y-01-01" --until="$n-01-01" --format='%an' | sort -u | wc -l | tr -d ' ')
  p=$(gh pr list -R "$slug" --state merged --search "merged:$y-01-01..$y-12-31" -L 3000 --json number -q length)
  ic=$(gh issue list -R "$slug" --state closed --search "closed:$y-01-01..$y-12-31" -L 3000 --json number -q length)
  io=$(gh issue list -R "$slug" --state all --search "created:$y-01-01..$y-12-31" -L 3000 --json number -q length)
  echo "$y commits=$c authors=$a prs_merged=$p issues_closed=$ic issues_opened=$io"
done
echo "== releases per year (count, prerelease flag)"
gh api "repos/$slug/releases" --paginate -q '.[]|select(.draft==false)|"\(.published_at[:4]) prerelease=\(.prerelease)"' \
  | sort | uniq -c | awk -v y="$year" '$2>=y-2'
echo "== open issues now / approx open on $year-01-01 (created before, open now or closed after; reopens not counted)"
gh issue list -R "$slug" --state open -L 3000 --json number -q length
gh issue list -R "$slug" --state all --search "created:<$year-01-01" -L 5000 --json state,closedAt \
  -q "[.[]|select(.state==\"OPEN\" or (.closedAt>=\"$year-01-01\"))]|length"
echo "== commits by author in $year (top 5)"
git log "$branch" --since="$year-01-01" --until="$((year+1))-01-01" --format='%an' | sort | uniq -c | sort -rn | head -5
echo "== commit subjects in $year (no version bumps or translation bots)"
git log "$branch" --since="$year-01-01" --until="$((year+1))-01-01" --format='%ad %s' --date=short \
  | grep -viE 'bump version|lingohub|language update|^.{11}version [0-9]' || true
