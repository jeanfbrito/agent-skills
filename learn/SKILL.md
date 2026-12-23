---
name: learn
description: Captures durable lessons from the current session and puts each one where it will fire (a check or hook, the owning skill, the repo's docs, a file-type rule, auto-memory or the wiki). Spots repeated work that should become a skill. Use on /learn, when the user asks to remember or record a lesson, says a skill missed something or should have fired, or asks whether some work should become a skill. Offer it after a session with repeated corrections, several failed attempts, a non-obvious discovery, or a multi-step procedure worth reusing.
---

# /learn

Turn what this session taught into something that changes the next one.

## 1. Collect candidates

Scan the conversation for:

- corrections and guidance from the user, above all what they had to repeat
- failed approaches, and why the right one works
- behavior that differs from the docs or from the first guess
- a skill that fired wrongly, did not fire, or missed a step
- context that the user pasted and a connected tool could have fetched (a Jira key, a chat thread, a PR, a log)
- a procedure worked out by trial that will come back

## 2. Filter

Keep a candidate only if it is:

- **durable**: still true after paths, SHAs and versions change
- **decision-changing**: a future agent acts differently because of it
- **new**: read the target file first. If the rule exists and was skipped, change its wording or its place. Do not add
  a second copy. A rule that was broken twice moves up the table in step 3
- **more than one odd session**

## 3. Put each lesson in the first place that can hold it

| Place | Holds |
| --- | --- |
| A type, lint, CI check, test or hook | A mistake that a mechanism can stop. Propose it, or build it when the user asked for fixes. It needs no text copy. |
| The `SKILL.md` of a skill | A step, rule or trigger that the skill lacked. See "Skill feedback". |
| The repo's `AGENTS.md` or docs | A fact that each contributor of this codebase needs. |
| `~/.claude/rules/<topic>.md` with a `paths:` list | A trap of one file type or tool. It loads with those files. |
| The project's auto-memory | A correction or context that the repo cannot hold. One fact for each file, plus a line in `MEMORY.md`. |
| The wiki folder (`wiki_dir` in `~/.claude/agentic-config.json`) | How something works, with the evidence. Without a wiki folder, use auto-memory. |

Do not collect lessons in one long file that no session loads. When the project's own rules set a place or a format, use
that.

Write a rule as one sentence that says what to do, then the reason. For a finding, add the evidence: what you measured
and when. Record a user correction as the user stated it. Keep an entry under 10 lines.

## 4. Skill feedback

The fix is an edit to a skill, not a note about code. Show it, and apply it with `update-skill` after approval. For a
skill that is symlinked from another repository, edit that repository's clone. For a skill that is not the user's (a
plugin or a built-in skill), put the workaround in auto-memory.

```
## Skill feedback: <skill-name>
**What happened**: what the skill got wrong or missed
**Edit**: section + exact text
```

## 5. Skill candidates

A lesson is a rule. A skill is a procedure with steps, a script or a trigger. Propose a new skill when the procedure:

- was seen at least two times: this session plus one earlier piece of evidence (auto-memory, handoffs, or
  `session-mining`). For one session only, propose it as "watch"
- is not covered by an installed skill, a plugin skill or a shared team catalog. If one covers it and did not fire, it
  is skill feedback

```
## Skill candidate: <kebab-name>  (build | watch)
**Evidence**: this session + the earlier occurrence
**Description**: draft frontmatter line
**Steps**: 3 to 7 lines, with the scripts it would ship
**Location**: the project's .claude/skills/ | ~/Github/agent-skills
```

Build it only after approval, with the commands that worked in this session. Save a "watch" candidate in the project's
auto-memory, so that the next /learn can count it.

## 6. Report

Say what was learned and where each lesson went. List the skill candidates, or write "no skill candidates". Do not
commit.
