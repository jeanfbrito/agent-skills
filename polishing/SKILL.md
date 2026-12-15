---
name: polishing
description: Polishes the current branch in a loop. A new reviewer runs the ponytail review on the branch diff, then the loop fixes the findings, checks them and commits. It repeats until a review finds nothing to fix, for at most 4 rounds by default. From round 2, the loop fixes a quiet round (no must, at most 2 should findings) and then ends. Use when the user asks to keep reviewing and fixing a branch until it is clean, or to loop the ponytail review. Triggered by '/polishing'.
argument-hint: "[optional: base branch] [optional: --max N]"
---

# Polishing

The loop reviews the branch, fixes, checks and commits, round after round. You are the orchestrator.
A new subagent does each review, so the review does not anchor on your fixes.
`~/Github/agent-skills/polishing/loop.py` holds the state and decides when the loop stops. Do not decide that alone.

When the user types `/polishing`, that is the permission to commit on this branch in this session.
It does not permit a push.

## Start

1. Find the base. Use the argument if the user gave one. Otherwise use the base of the open PR
   (`gh pr view --json baseRefName`). Otherwise use the remote default branch
   (`git symbolic-ref --short refs/remotes/origin/HEAD`).
2. Find the check command: the build, lint and test commands that `AGENTS.md`, `CLAUDE.md`, `package.json`,
   `Makefile` or `pyproject.toml` name. Use the fastest set that covers the changed files. If you find none,
   use an empty command. Each round then reports `UNVERIFIED: no check command`.
3. If `loop.py status` shows a state for this branch whose last round is `CONTINUE` and has `"fixed": true`,
   continue from the next round (for example after a compaction). Otherwise run:

   ```sh
   python3 ~/Github/agent-skills/polishing/loop.py start --base <base> --check "<command>" [--max N]
   ```

   It refuses the base branch and a tree with changes. Report the refusal to the user and stop.
   Do not stash or commit the user's changes yourself.

## One round

Copy these steps into the todo list for each round, word for word.

1. **Review.** Start a new `reviewer` subagent with the prompt in "Reviewer prompt". Give it the base, the
   report path `<git dir>/polishing-round-<n>.json` (`git rev-parse --absolute-git-dir`) and the earlier rounds from
   `loop.py status`. Do not give it your opinion of the code or of the earlier fixes.
2. **Decide.** Run `loop.py round <report path>`.
   - `DONE`: go to "End".
   - `STOP: <reason>`: go to "End", and give the reason.
   - `CONTINUE`: go to step 3.
   - `LAST: <reason>`: do steps 3 to 5, then go to "End". Do not start a new review.
3. **Fix.** Do steps 1 to 5 of `~/Github/agent-skills/fix-audit/SKILL.md` for every `must`, `should` and `nice`
   finding. The nits are part of the polish. Run the check command of the state as its step 4.
   Do not fix `pre-existing` findings. Keep them for the end report.
   Do the fix-audit report (its step 6) only in "End".
4. **Check failure.** If the check fails two times after your fixes, stop the loop. Leave the changes
   uncommitted, and go to "End" with the check output.
5. **Record.** Run `loop.py fixed`, with `--skip "<title>: <evidence>"` for each finding that fix-audit rejected.
   Run it also when the round has no commit. Then start the next round, except after `LAST`.

## Reviewer prompt

```text
Review one git branch. Edit no file, except the report file.
Repository: <path>. The change: `git diff <base>...HEAD`. Read the diff, then the code that it touches.
Do sections 1 to 3 of the instructions in this file: <newest
~/.claude/plugins/cache/ponytail/ponytail/*/skills/ponytail-review/SKILL.md>. Do not write its section 4 text.
Write only this JSON to <report path>:
{"findings": [{"group": "must|should|nice|pre-existing", "file": "path", "line": 12,
  "title": "the claim in one line", "case": "input or state -> wrong result", "fix": "the smallest fix",
  "reverses": null}]}
Use "pre-existing" for a fault that the branch did not cause.
Earlier rounds fixed these findings: <findings of the rounds in loop.py status that are not in "skipped", or "none">.
Earlier rounds rejected these findings, with this evidence: <the "skipped" lines, or "none">.
Report a rejected finding again only with new evidence.
After you find the faults, compare them with that list. When a finding asks to undo one of those fixes, set
"reverses" to the number of that round.
Your final message: the number of findings in each group, nothing more.
```

## End

Report in this order:

1. What the user must do, most blocking first, or "Nothing needed".
2. The verdict of the last round, and the number of rounds.
3. The fix-audit table for all rounds: finding, fix, test with real output, commit.
4. Open items: the `pre-existing` findings, and the findings of a `STOP` round.
5. The output line of the last check command.

## Rules

- Do not push. Do not amend, rebase or force. Do not change commits that you did not make in this loop.
- Do not commit on the base branch. Do not commit files that hold secrets.
- Put no AI attribution line in a commit.
- Do not widen the scope. A fault outside the branch diff goes to the report, not into a fix.
- The stop rules are in `loop.py`. Do not continue after `STOP` or `LAST`. Do not stop before `loop.py` does for any
  reason except a check failure or a user request.
