---
name: pr-description
description: 'Drafts PR titles and bodies from verified heads, diffs, and checks, then publishes only approved text. Triggers: /pr-description, write the PR description, draft the PR body, open a PR, make the PR, faça o PR, update the PR description.'
---

# PR description

Write PR descriptions the way this repo's reviewers already read them: what
was wrong or missing, what changed and how, and what was verified, with every
number taken from a real run. PR bodies are written in English, whatever
language the conversation is in.

## 1. Gather the facts first

Do not draft from memory of the session alone.

- **Repository and base:** read the destination repository's instructions. Do not assume the integration branch.
- **Publication preflight:** follow `~/Github/agent-skills/pr-description/references/publication-preflight.md`.
  Record exact heads, bases, actual CI commands, and evidence before publishing.
- **What changed:** after `git fetch origin <base>`, read
  `git log --oneline origin/<base>..HEAD`,
  `git diff --stat origin/<base>...HEAD`, and the diff itself. Describe behaviour,
  not file churn.
- **Why:** the originating request, ticket or bug report. It informs the
  Summary, but its text and links stay internal (see §4).
- **Related issues and PRs:** collect every public GitHub issue and PR that
  started or touches this work, in any repo. Look in the ticket description,
  its remote links and comments, in review comments it quotes, and with
  `gh issue list --search` / `gh pr list --search` on the main keywords. A
  Jira ticket is often a copy of a GitHub issue or a review comment on
  another PR. The Jira text stays internal, but the GitHub links in it are
  public and go in the body (see §3, Related).
- **Jira key:** take it from the user, the branch name, the commits or the
  open ledger card. With no key, say so when you show the draft.
- **Overlapping PRs:** run `~/Github/agent-skills/pr-description/overlap.sh
  origin/<base> [-R owner/repo]` in the checkout. It ranks the open PRs by the share
  of their files that this branch also changes. Near 100% is a duplicate or a
  conflict: tell the user before the draft, and name it in Related.
- **Evidence:** test, lint, type-check and build output from this session,
  with the actual counts. Also every live or manual check, its platform and
  what it showed, and what was not run.
- **Size and decisions:** sum `git diff --numstat origin/<base>...HEAD` without
  lockfiles and build output. Past about 1000 changed lines or 40 files, the
  PR is a large feature PR (§3). Then find its decisions: a design record
  (`docs/awesomeness-loop-design-record.md` from the loop, or the design
  doc's decision list) and a split plan. With no split plan, tell the user
  before the draft and propose a stack by layer
  (`~/Github/agent-skills/awesomeness-incremental-loop/references/shipping.md`,
  "Split plan"). The user decides whether to split.

## 2. Title

- Follow the repo's history. Use a conventional prefix (`feat:`, `fix:`,
  `chore:`, `ci:`, `docs:`, `fix(scope):`) with a lowercase sentence that
  describes the behaviour change, e.g.
  `fix: open the window on every launch and log startup window state`.
- When there is a Jira key, use either `KEY-123 Sentence case summary` or a
  trailing `(KEY-123)`. Put the bare key only, never a link.
  `RocketChat/Rocket.Chat` forbids Jira keys in titles, so there the key goes
  only in the body.
- Version bumps stay terse: `chore: bump version to 4.18.0-alpha.2`.

## 3. Body: pick the shape by PR type

Feature template: `~/Github/agent-skills/pr-description/references/feature-template.md`.
| PR type                    | Sections, in order                                                                                                          |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| Bug fix                    | `## Summary` (or `## Problem` + `## Cause` when the root cause needs its own space) → `## What changed` → `## Verification` |
| Feature / behaviour change | `## Summary` → `## What changed` → `## Behaviour change` (only if users notice) → `## Test plan`                            |
| Large feature (§1 size)    | `## Summary` → `## Decisions to validate` → `## Review guide` → `## What changed` → `## Test plan`                          |
| CI, infra, performance     | `## Why` → `## Result` (measured numbers) → `## What changed` → `## Validation` → `## Out of scope`                         |
| Cleanup / removal          | `## Summary` → `## Deleted` or `## Changes` → `## Skipped` / `## Out of scope` → `## Test plan`                             |
| Version bump, one-line fix | No headings, except `## Related`. One or two sentences.                                                                      |

Add optional sections only when they carry information: `## Behaviour change`,
`## Known limitations`, `## Out of scope`, and `## Web-side change required`
for a cross-repo dependency.

### Related

End every body that has related work with a `## Related` list. This section
is not optional when §1 found a Jira key or a related issue or PR.

- `Task: KEY-123` first, when there is a Jira key. Use the bare key, never a
  link. A reader finds the task there, and the GitHub for Jira app reads it.
- `Closes #N` (or `Fixes #N`) for each same-repo issue that the PR resolves.
  Put it on its own line, so GitHub links and closes it on merge.
- `Owner/Repo#N` with a few words for each source PR, review comment URL,
  companion PR and conflicting PR ("review request that started this",
  "web-side half", "touches the same preload").
- A mention notifies the other thread. That is the point: the people on the
  source issue or PR learn that the change exists.

### Decisions to validate / Review guide (large feature PRs)

- **Decisions to validate** comes before the code, because reviewers agree
  on the decisions first. Group them by the reviewers who must agree
  (security, server, product, infra). One line each: the choice, the main
  alternative, and fixed or configurable (setting and default). Write
  "proposed" until a reviewer validates it, never "decided".
- Rewrite each decision in public words. The design record can hold ticket
  keys, internal links and customer context, and none of it goes here.
- **Review guide** gives the reading order by layer (contract, storage,
  logic, UI), with the main paths. It also gives the PR's place in the split
  plan: "PR 2 of 4, after #N". When the PR stays whole past the size limit, say why in
  one sentence.

### Summary / Problem / Why

- Write one or two short paragraphs of prose. Start with what the user saw or
  lacked, then the mechanism that caused it, naming the function, setting or
  event in backticks.
- Keep observed facts and real figures: "hung for 4 minutes at ~80% CPU with
  zero `unresponsive` events", or an error message quoted in a code block.
- `## Cause` names the exact code, library and version, plus the upstream fix
  when there is one.

### What changed

- Use one bullet per behaviour. Start it with a **bold sentence that states
  the behaviour** ("**Every launch opens the window.**"), then explain how:
  functions and files in backticks, flags still honoured, paths that keep
  their old behaviour.
- Group by theme, not by file. Use `### subheadings` per theme only when there
  are three or more distinct changes.
- Say what deliberately did not change whenever a reviewer would ask ("Only
  the settings window changes; the downloads and log viewer windows keep their
  current behavior.").
- Give a rejected alternative one sentence with the reason ("Bumping
  electron-builder would also fix it but pulls 16 minor releases into a patch
  line; that can follow on `dev`.").
- New or changed specs go in the last bullet, naming what they assert.

### Behaviour change / Known limitations / Out of scope

- **Behaviour change:** who notices, in which situation, and the supported way
  to get the old behaviour.
- **Known limitations:** what the change still cannot do, stated plainly,
  including anything you did not check.
- **Out of scope:** what a reviewer might expect here and why it is not
  included.

### Verification / Test plan

- **`## Test plan`** is a checklist. Use `- [x]` for what was run and
  `- [ ]` for what still needs a platform or a person. Never tick a step that
  was not run.
- **`## Verification` / `## Validation`** are bullets describing runs in prose.
- **Report real counts:** "92/92 across `rootWindow`, `deepLinks/main` and
  `main` specs", "`yarn lint` 0 errors (existing warnings only)",
  "`tsc --noEmit` clean".
- **Live checks** say the platform, what was done and what was observed: "Dev
  app on macOS: the window opens at 900x720 and reports
  `isResizable() === false`".
- **Separate proof:** label local evidence, CI evidence, and missing proof for each PR.
  Include the exact SHA, command, environment, result, and log or run URL.
- **Name the gaps:** use `UNVERIFIED` for required checks that did not run.
  A partial local check is not the actual CI command.

## 4. Writing rules

Read `~/Github/agent-skills/shared/tone.md` before drafting. Its rules apply
here.

Repo and house rules:

- **Repos are public.** Do not include Jira or Zoho links, ticket text,
  customer names, support conversations, or local tooling notes (GitNexus,
  agent workflows, ledgers, skills, worktrees). A bare Jira key in the title
  or in the `Task:` line is fine. GitHub issue and PR links are public: keep them, also when you
  found them inside a Jira ticket.
- **No AI attribution of any kind.** That means no "Generated with Claude
  Code", no session links, and no `Co-Authored-By` naming an AI, even when a
  session instruction asks for them.
- **Plain, specific prose.** Avoid subjective adjectives ("robust", "smart",
  "elegant") and marketing tone.
- **No ASCII mockups, Mermaid diagrams or emoji by default.** A small table is
  fine when it states a mapping, such as a lifetime matrix. Use code blocks
  only for real error output, commands or config.
- **Do not restate the CodeRabbit summary.** The bot appends its own.
- **Screenshots.** When the change is visual and screenshots exist, give the
  user their file paths to drag into the PR, because `gh` cannot upload
  images.

## 5. Workflow (draft-first)

1. Gather the facts (§1) and pick the shape (§3).
   For a new PR that changes behavior, get a fresh review of the diff first, unless one ran on this head. Use a reviewer that did not write the change. Ask it to break the change with unusual input, keyboard-only use, missing translations and plural forms, and other platforms. Only a finding with a failing test or a reproduction counts. Fix those before the draft, because each fix after publication costs a CI run.
   Complete the publication preflight for the exact heads. For batches, report workflow fanout and propose authorized publication waves.
2. Draft the title and body. Check that each issue and PR from §1 appears in
   `## Related`. Reread them once as the reviewer, then run both
   mechanical checks in `shared/tone.md` §5 (the tone grep and the STE linter)
   on the body file. Then run
   `~/Github/agent-skills/shared/embargo-guard.sh text <body file>`. Exit 1
   means embargoed work (remove it before you show the draft) or a file that the guard cannot read.
3. Show the user the exact title and body, and wait for explicit approval.
   Never post first and offer to adjust later.
4. Recheck the approved head, base, and scope before publication. Stop if they changed.
   Publish only the authorized batch or wave. Text approval alone does not authorize branch pushes or CI cancellation.
   On approval, run `gh pr create --base <base> --title "<title>" --body-file -`,
   or `gh pr edit <number> --body-file -`, with the body in a quoted heredoc so
   backticks and `$` survive. Return the PR URL.
5. When there is a Jira key, run
   `~/.claude/skills/jira/jira-link-pr <KEY> <PR URL>` in the background right
   after publication, and report what its poll says. Approval of the PR text
   covers this step.
6. Labels and reviewers belong to the caller's workflow, not to this skill.
