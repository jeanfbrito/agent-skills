---
name: pr-status
description: Prints one status line per GitHub pull request (state, merge state, unresolved review threads, failed and pending checks) and can wait until no check is pending. Use when the user asks whether PRs are green, mergeable or blocked, what still runs on a set of PRs, or to wait for CI before a merge. Triggered by '/pr-status'.
---

# PR status

One command answers "which of these PRs can merge, and what blocks the
others". Use it instead of separate `gh pr checks`, `gh pr view` and GraphQL
thread queries for each PR.

## Run it

```bash
~/Github/agent-skills/pr-status/pr-status.sh [-R owner/repo] [--wait MINUTES] [PR ...]
```

- With no PR numbers, it uses your open PRs in the repo.
- Without `-R`, it uses the repo of the current directory.
- `--wait N` checks again each minute until no check is pending, for at
  most N minutes. It exits 3 when checks are still pending at the end. Run
  it in the background for a long wait.

Output, one line per PR:

```
#3760 OPEN/BLOCKED threads=0 FAIL[Layne Security Scan] PENDING[]
#3761 OPEN/BLOCKED threads=3 FAIL[] PENDING[test (macos-latest, 1)]
```

## Read the result

- A PR is green when the state is `OPEN/CLEAN` (or `OPEN/UNSTABLE` with
  only optional checks failing), `threads=0`, `FAIL[]` and `PENDING[]`.
- `BLOCKED` with empty `FAIL` and `PENDING` lists usually means a required
  review or an unresolved thread. `threads` tells you which.
- `DIRTY` means a merge conflict with the base branch. Rebase first.
- A check that fails on every PR in the list at once is usually not caused
  by the PRs. Read its output before you change code.
- `threads` counts unresolved review threads only. Resolve a thread after
  you fix or answer it. A green line does not replace reading new comments.

## Limits

- Reads the first 100 review threads of each PR.
- Makes two GitHub API calls per PR on each round, so keep `--wait` lists
  short (about 20 PRs) to stay inside the API rate limit.
- Read-only: it never merges, comments or reruns anything.
