---
name: work-highlights
description: Turns a period of engineering work into a sourced highlights infographic for leadership. A "Details and sources" appendix links every claim to its PR, ticket or report, and the record goes into the IDP as evidence. Use when a manager asks for highlights, a year in review or R&D review material. Use it also when the user wants their work made visible. Triggered by "/work-highlights".
---

# Work highlights

Builds what a manager can show to the company: the value of the work, in
numbers and short stories, where every statement has a source. The output is
a claude-artifacts Design canvas (one artboard: infographic on top, sources
appendix below) and a markdown record in the IDP repo.

Helper scripts:

- `~/Github/agent-skills/work-highlights/collect.sh <repo-dir> <year> [branch]`
  prints commits, authors, merged PRs and issues for 3 years, and releases
  for each year. It also prints the open issues now and on Jan 1, the top
  authors, and every commit message of the year.
- `~/Github/agent-skills/work-highlights/export-record.py <Main.dc.html> <repo-url> <jira-url> <title>`
  turns the appendix of the artboard into markdown.

## Rules that never bend

Read `~/Github/agent-skills/shared/tone.md`. The rules that matter here:

- **Facts only.** Each number comes from a command output, a CI run in a PR
  body, a test report or a doc. Never invent a customer segment ("government
  customers on Linux"), a drop in support tickets, a buyer motive, or a
  cause ("this workflow made X possible"). A claim with no source is cut or
  becomes a question to the user.
- **Value = fact + its direct consequence.** "PR checks 34 → 5.2 min" is a
  fact. "Fixes reach users with less risk" is not, unless something measured
  it.
- **Mark approximations.** A reconstructed number gets `~` and a note on how
  you made it.
- **Check each PR's state.** An open PR is "in progress" or "PR still
  open", never a delivery.
- **Anonymize customers.** Internal ticket keys are fine.
- **Draft-first.** Send nothing to a person or a channel until the user
  approves the exact text.

## Procedure

Copy these steps into the todo list.

1. **Scope.** Settle the period, the repos, the audience and the language
   from the request. Default: the audience is the whole company, so the text
   is in English. Ask once only if the language or the audience is unclear.

2. **Measure.** Run `collect.sh` for each repo. Then get the numbers that
   it cannot:
   - CI and build times: `gh pr view <n> --json body` on the speed PRs, and
     take the before/after table as written.
   - Test coverage: the repo's coverage history doc (for example
     `docs/COVERAGE.md`) and the spec-file count at the start and end of the
     period (`git ls-tree -r --name-only <rev> | grep -cE '\.spec\.tsx?$'`).
   - QA and platform matrices: the results of the test lab (for example the
     mOSdat `results/` reports). Read the pass/fail tables, and say which
     test passed in which configurations. Report a failed run with its known cause.
   - Jira: `jira issue list` pages hold at most 100 rows (`--paginate
     <from>:100`). A count that comes back as a round 100 or 500 is a paging
     fault, not data. Drop a count that you cannot check.
   - Release asset `download_count` includes update checks (`.yml`,
     `.blockmap`) and auto-updates. Do not present it as installs.

3. **Find the stories.** Read every commit message of the period, not only
   `feat:`. Group them into themes. Before you call the draft complete, check
   each theme on this list:
   - architecture and platform changes
   - self-recovery and stability
   - security
   - each OS (Linux distros, Windows, macOS)
   - user experience (navigation, settings, windows)
   - integrations (calls, notifications)
   - updates
   - release process
   - CI speed
   - tests and coverage
   - tools for other teams
   - AI and agent workflow
   - docs and post-mortems
   - backlog triage
   - support escalations fixed
   - POCs in progress

   Then ask the user what they remember that is not in the list. The items
   that the user remembers often matter most to them. Examples: a test
   matrix, a new tabs view.

4. **Draft the text.** Lead with one main message, then the numbers against
   the earlier period, then 5 to 8 sections. Each section has a title that
   states the outcome and 3 to 5 bullets of facts. Show it in the reply and
   get the user's corrections before building anything.

5. **Build the canvas.** Call `guide` with intent `design`, then
   `create_from_type` with the Design type, and follow the type's
   instructions (design system, canvas.json, one artboard `Main.dc.html`).
   Layout that worked:
   - Header with the period and an SVG illustration of the product.
   - "The year in numbers": stat cards (big number, label, earlier-period
     comparison) and horizontal bar charts for the per-year counts.
   - One card per section. Each card has its own inline SVG illustration
     that draws the fact. Examples: a bridge between two boxes, a heartbeat
     that stops and recovers, a grid of passed tests. Use `role="img"` and an
     `aria-label`. No emoji, no stock photos.
   - POCs in progress in a contrasting block at the end.
   - "Details and sources": every item with its links. Keep the appendix as
     data in `renderVals()` so `export-record.py` can read it:
     `groups = [{ title, items: [{ text, links: [pr(N), jr('KEY'), ln('label', url), tx('plain source')] }] }]`.
   Canvas traps:
   - The HTML parser moves an `<sc-for>` out of a `<table>` or `<tbody>`. Build tables as CSS grid rows.
   - Before each publish, compare `list_files` sha256 of `Main.dc.html`
     with your local copy. A difference is a hand edit by the user: read it
     and keep it.
   - After the user shares the canvas, every publish needs `shared_live`
     with the `read` value (`org`, `users` or `public`).
   - The root has a fixed height. Raise it in the artboard and in
     `canvas.json` whenever you add content.
   - You cannot render the canvas here. Say that the layout is not
     verified, and name the parts most at risk.

6. **Gap pass.** Before you report the canvas as done, compare the commit
   messages with the canvas once more and list what is still missing, most
   valuable first. Add what the user approves.

7. **Record.** Run `export-record.py` into the IDP repo
   (`~/Github/idp/reports/<period>-<product>-highlights.md`), with the canvas
   link at the top. Then record one IDP `note` per theme (`--action 1`, a
   `--ref` per theme, the canvas as `--link`). The record holds the
   measured numbers and the PR and ticket keys, so the self-review can use
   it. Record a `post` only when the user says that the text or link
   went to a named person.

8. **Hand over.** Give the canvas link, the open checks (layout not
   rendered, approximations, open PRs), and offer to send the summary with
   the `rocket-send` skill (draft-first).

## Output

- A Design canvas: infographic on top, "Details and sources" appendix below.
- `~/Github/idp/reports/<period>-<product>-highlights.md`.
- IDP evidence notes, one per theme.
