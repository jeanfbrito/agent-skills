---
name: postmortem
description: Write a post-mortem and extract durable lessons after completing a challenging task, then publish it for visibility (internal write-up, team-channel summary, optional blog draft). Use when the user says "/postmortem", "document what we learned", "write a post-mortem", "extract lessons", or after any task that involved debugging, failed attempts, or non-obvious solutions. Turns hard-won experience into persistent rules and visible artifacts.
---

# Post-Mortem & Knowledge Extraction

After a challenging task — especially one with failed attempts, debugging
rabbit holes, or non-obvious solutions — run this skill to crystallize the
experience into durable project knowledge, and to publish it where people
actually see it.

## Framing (for every section)

Post-mortems are outward-facing artifacts: enterprise customers, account
managers, auditors, and future-you writing a PR description all read them.
Negative framing damages trust even when technically accurate.

Before you draft, read `~/Github/agent-skills/shared/tone.md` and apply it.
Keep the technical root cause exact.

## Workflow

### 1. Reconstruct the timeline

Don't rely on memory — gather the actual evidence:

- The conversation history: real code changes, error messages, screenshots.
- The project ledger if present: `.localdev/workflow/done.md` entries,
  handoffs in `.localdev/workflow/handoffs/`, `findings.md`.
- Git history of the arc: `git log` on the branch, PR discussion via `gh`.
- Any forensic artifacts the task produced (watchdog reports, log captures).

Then identify:

- **What was the goal?** (1 sentence)
- **What approaches were tried?** List each attempt chronologically.
- **What failed, and why?** Root cause per attempt — not the symptom.
- **What finally worked, and why?** The key insight that made the difference.
- **What was the cost of each wrong path?** (only real, observable costs)

### 2. Write the post-mortem document

Create `docs/postmortem-<topic>.md` in the project root, on a `docs/<topic>`
branch in a worktree cut from the integration branch — never on whatever
feature branch is checked out. In a **public repo**, the repo doc leaves out
internal hostnames, recording links, people's names and personal tooling
(skills, memories, hooks); put the full internal copy in Confluence or a file
the user shares (e.g. `~/Downloads`).

```markdown
# Post-Mortem: <Topic>

## Objective

What we were trying to achieve (1-2 sentences).

## Impact

Who noticed and what changed for them — users, support, other teams.
Observable effects only (ticket categories closed, behavior fixed,
platform paths now covered). Skip if genuinely internal-only.

## Timeline

### Attempt N: <Name> (failed/succeeded)

**What was done:** Concrete description of the approach.
**What went wrong:** Specific technical explanation of the failure.
**Root cause:** The underlying reason, not just the symptom.

### Attempt N+1: ...

(repeat for each attempt)

## Lessons Learned

### 1. <Lesson title>

Explain the lesson with enough context that a future reader can understand
it without reading the full timeline. Include the specific mistake and the
correct approach.

(repeat for each lesson)

## What this does NOT fix

Clarify any misconceptions about what the solution achieves. If the original
problem description was partially wrong, say so here.
```

### 3. Capture the lessons

Run `/learn`. It puts each lesson in the place where it fires: a check or hook
first, then the owning skill, the repo's docs or auto-memory. Link each lesson
to the post-mortem doc for the full story.

Also check for outdated memories: if the task invalidated previous
assumptions, update or delete the stale entries.

### 4. Close the ledger

If the project uses the agentic workflow ledger, append the completion entry
to `.localdev/workflow/done.md` (canonical `## YYYY-MM-DD HH:MM — <title>`
format) with a link to the post-mortem doc, and absorb + delete any handoff
for the task.

### 5. Publish for visibility (draft first)

A post-mortem that dies in `docs/` is invisible. Turn it into artifacts
people see. Other people read what you publish, so send or publish nothing until the user approves
the exact draft first:

- **Internal write-up**: offer to create a Confluence page from the
  post-mortem (Atlassian MCP, `createConfluenceContent`). Ask which space, or
  reuse the space from a previous run. Link it from the done.md entry.
  If an `updateConfluenceContent` call **times out, re-read the page before
  retrying**. The write usually applies despite the timeout, and a blind
  retry creates a needless version. For a long page or one with images, use
  REST, because the MCP body passes through the context: `POST
  /wiki/rest/api/content` with storage XHTML, upload each image to
  `/content/<id>/child/attachment` with `X-Atlassian-Token: no-check`, then
  `PUT` the body with the version number + 1.
- **Team-channel summary**: draft a 5–10 line post for the team channel —
  what happened, impact, one key lesson, link to the full doc. Run it through
  the tone rules. Before offering to send it yourself, check the target
  profile is writable (`rocket-cli --profile <name> send` refuses on a
  read-only profile; `rocket-cli profiles` shows which ones are); if it is not, hand the exact text to
  the user to paste and say so — do not present it as sent.
- **Public blog** (optional): if the story generalizes beyond the company,
  offer a handoff to the `blog-post` skill, which strips private/proprietary
  content and drafts for the personal blog.

If the user declines all three, that's fine — record the decision and stop.

## Quality checklist

Before finishing, verify:

- [ ] Post-mortem covers ALL attempts, not just the successful one
- [ ] Each failed attempt has a specific root cause, not just "it didn't work"
- [ ] Impact section states observable effects only (or was consciously skipped)
- [ ] `/learn` ran, and stale memories are updated or deleted
- [ ] done.md entry appended (if the project uses the ledger)
- [ ] Tone check passed per `shared/tone.md`: grep ran, every hit reviewed,
      no customer names, no external tracker IDs, no invented numbers
- [ ] Every URL resolves (`~/Github/agent-skills/postmortem/check-links.sh <doc>`;
      open each `REPO-ONLY` and `AUTH` link by hand, because the script does not check those)
      and every claim about a tool or hook matches what it did in the session
      record, not what it is designed to do
- [ ] Distribution drafts offered; nothing was sent without explicit approval

## Anti-patterns to avoid

- **Vague lessons**: "Be more careful" is not a lesson. "Always A/B test
  against baseline before declaring success" is.
- **Symptom-level explanations**: "The rendering was broken" is a symptom.
  "CheckBoundingBox is a partial order that produces wrong results in
  pairwise comparison sorts" is a root cause.
- **Missing the reason**: Every rule needs its reason. "Do not use pairwise
  comparison" — why? Because CheckBoundingBox returns true in both directions
  for edge/surface pairs, causing the sort to leave them in arbitrary order.
- **Skipping failed attempts**: The failures are the most valuable part.
  Future readers (including future Claude sessions) need to know what not to
  do and why.
- **Publishing internals externally**: the blog handoff strips proprietary
  detail; never paste the internal doc into a public artifact as-is.
- **Auto-sending**: distribution is draft → user approves → user (or approved
  tool call) sends, because a sent message cannot be taken back.
