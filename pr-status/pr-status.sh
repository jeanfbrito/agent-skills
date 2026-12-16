#!/bin/zsh
# Prints one status line per pull request: state, merge state, unresolved
# review threads, failed checks and pending checks.
# Usage: pr-status.sh [-R owner/repo] [--wait MINUTES] [PR ...]
# With no PR numbers it uses your open PRs in the repo.
set -u
repo="" wait_min=0 prs=()
while (( $# )); do
  case $1 in
    -R) repo=$2; shift 2 ;;
    --wait) wait_min=$2; shift 2 ;;
    -h|--help) sed -n '2,5p' "$0" | sed 's/^# //'; exit 0 ;;
    *) prs+=("$1"); shift ;;
  esac
done
[[ -z $repo ]] && repo=$(gh repo view --json nameWithOwner --jq .nameWithOwner) || true
[[ -z $repo ]] && { echo "pr-status: no repo; pass -R owner/repo" >&2; exit 2; }
owner=${repo%%/*} name=${repo##*/}
(( ${#prs} )) || prs=(${(f)"$(gh pr list -R $repo --author @me --state open --json number --jq '.[].number')"})
(( ${#prs} )) || { echo "pr-status: no open PRs of yours in $repo" >&2; exit 0; }

FAIL='FAILURE|TIMED_OUT|CANCELLED|ACTION_REQUIRED|STARTUP_FAILURE|ERROR'
line() {
  local pr=$1 v th
  v=$(gh pr view $pr -R $repo --json state,mergeStateStatus,statusCheckRollup --jq "
    def n: (.name // .context);
    def failed: ((.conclusion // .state // \"\") | test(\"^($FAIL)\$\"));
    def pending: ((.status != null and .status != \"COMPLETED\") or ((.state // \"\") | test(\"^(PENDING|EXPECTED)\$\")));
    \"\(.state)/\(.mergeStateStatus)\t\([.statusCheckRollup[]|select(failed)|n]|join(\", \"))\t\([.statusCheckRollup[]|select(pending)|n]|join(\", \"))\"" 2>/dev/null)
  th=$(gh api graphql -f query="{repository(owner:\"$owner\",name:\"$name\"){pullRequest(number:$pr){reviewThreads(first:100){nodes{isResolved}}}}}" \
    --jq '[.data.repository.pullRequest.reviewThreads.nodes[]|select(.isResolved|not)]|length' 2>/dev/null)
  local -a f=("${(@s:	:)v}")
  print -r -- "#$pr ${f[1]:-?} threads=${th:-?} FAIL[${f[2]:-}] PENDING[${f[3]:-}]"
}

deadline=$(( $(date +%s) + wait_min * 60 ))
while :; do
  out=$(for pr in "${prs[@]}"; do line $pr; done)
  if (( wait_min == 0 )) || ! print -r -- "$out" | grep -q 'PENDING\[[^]]'; then break; fi
  (( $(date +%s) >= deadline )) && { print -r -- "$out"; echo "pr-status: still pending after $wait_min min" >&2; exit 3; }
  sleep 60
done
print -r -- "$out"
