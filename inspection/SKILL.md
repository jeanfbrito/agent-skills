---
name: inspection
description: Inspects a repository area by area. Each round, a new auditor runs the ponytail audit on the next area that is not covered yet, and changes no code. At the end it merges the findings into one ranked triage list. The user chooses fix, ticket or drop for each finding. Dropped findings stay dropped in later inspections. Use when the user asks to audit a whole repository or folder in rounds, or to inspect a codebase. Triggered by '/inspection'.
argument-hint: "[optional: folder] [optional: --rounds N]"
---

# Inspection

An audit always finds more, so the goal is not a clean result. The goal is to cover each area once and give the
user one list to decide on. You are the orchestrator. The rounds only read: nothing changes the code until the user decides.
`~/Github/agent-skills/inspection/inspection.py` holds the areas, the findings, the decisions and the drops.

## Start

1. Run `inspection.py plan` in the repository (or in the folder that the user named). It prints the areas with their
   size. An area that ends in `*` holds only the files directly in that folder. Merge very small areas with a neighbor. Put the areas in risk order: input from users, money, auth, data
   writes, background jobs, code shared between processes, then the rest.
2. If `inspection.py next` prints an area (an inspection in progress, for example after a context reset), go to
   "Rounds" and continue it. The user can name a folder that does not hold that area. Then ask
   the user first: continue the old inspection, or start a new one with `--new`. If it prints `DONE` and `inspection.py list` shows rows, go to "Triage" for rows with no
   decision, and to "Act on the decisions" for `fix` and `ticket` rows (not `done` rows). A new start replaces all rows, so ask the
   user first.
   Otherwise run `inspection.py start --area '<path>' --area '<path>' ... [--rounds N]`. Quote each area: the shell
   expands an area such as `b/*` into file names. It refuses to replace an
   inspection in progress. Give `--new` only when the user asks for a new inspection. Without `--rounds`, each area gets one
   round. A new inspection keeps the dropped findings of earlier inspections.

## Rounds

1. Run `inspection.py next --n 3`. It prints up to 3 lines `<k> <area>` for areas that are not covered, or
   `DONE: <reason>`. On `DONE`, go to "Triage".
2. Start one new `reviewer` subagent for each area, at the same time, with the prompt in "Auditor prompt". They change
   nothing, so they can run together.
   Give each auditor the `k` of its area from `next`. Each area always has the same `k`. A late report of an earlier
   auditor then lands only in the report file of its own area.
3. When an auditor ends, run `inspection.py round '<area>' <report path>`. Run the `round` commands one after another,
   never at the same time. If it refuses the report, start the audit of that area again, once.
   After a second refusal, run `inspection.py round '<area>' --failed`. That closes the area with no findings, and
   `list` names it as not audited.
4. When all auditors of step 2 and their audits again of step 3 ended, go to step 1.

## Auditor prompt

```text
Audit one area of a repository. Edit no file, except the report file.
Repository: <path>. The area: <area path>. Find faults in the files of this area. An area that ends in `*` holds only the files directly in that folder. Read code outside the area only
to follow a call, and report a fault there only when the area causes it.
Do sections 1 to 3 of the instructions in this file: <newest
~/.claude/plugins/cache/ponytail/ponytail/*/skills/ponytail-audit/SKILL.md>. Do not write its section 4 text.
Write only this JSON to <$(git rev-parse --absolute-git-dir)>/inspection-report-<k>.json:
{"findings": [{"group": "must|should|nice", "size": "small|medium|large", "file": "path from the repository root", "line": 12,
  "title": "the claim in one line", "case": "input or state -> wrong result", "fix": "the smallest fix"}]}
size is the work of the fix: small is under an hour, large is more than a day.
The user dropped these findings before; do not report them again: <the drops from $(git rev-parse --git-common-dir)/inspection-drops.json, or "none">.
Your final message: the number of findings in each group, nothing more.
```

## Triage

1. Run `inspection.py list`. It merges the findings (one per file and claim), leaves out the drops, ranks them by
   group and size, and writes the table to `<git dir>/inspection-list.md`.
2. When two rows are the same fault in different words, say so and keep the clearer one.
3. Show the table to the user. Say which areas the rounds did not cover. Ask the user to choose for each row:
   `fix`, `ticket` or `drop` (with a reason). The user can answer for many rows at once ("fix 1-4, ticket 5, drop 6").
4. Record each choice: `inspection.py decide <id> fix|ticket|drop [--reason "<text>"]`. Run the `decide` commands one
   after another (join them with `&&`), never at the same time: each command rewrites the whole state file.

## Act on the decisions

- `fix`: do the procedure of `~/Github/agent-skills/fix-audit/SKILL.md` for these rows, on a work branch.
  If the current branch is the default branch, ask the user for a branch name first.
- `ticket`: use the `jira` skill, and obey its rules for drafts, project and assignee. One ticket for each row,
  or one for each group of rows with one cause. Put the case and the fix of the row in the ticket.
- `drop`: nothing more. Later inspections do not report it again.

After you fix or ticket a row, run `inspection.py decide <id> done`. A `done` row is never acted on again, and later
inspections do not report a ticketed row again.

Then report: the rows fixed (with commits), the tickets (with keys), the rows dropped, and the areas not covered.

## Rules

- The rounds change no code and make no commit. Only the `fix` step changes code, and only for the rows that the user
  chose.
- Do not push. Do not file a ticket that the user did not choose.
- Report each auditor failure. Do not fill a missing area with your own guesses.
