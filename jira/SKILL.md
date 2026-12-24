---
name: jira
description: Drive the Atlassian Jira workspace from a terminal through the `jira` CLI (ankitpokhrel/jira-cli). Use this skill ANY time the user asks about Jira tickets, issues, sprints, JQL, boards, story points or worklogs, names a project key, asks about their own work status (what is on their plate, blocked, or in the current sprint), or wants a PR or branch linked to a ticket, even when they do not say "Jira". Not for Confluence pages, GitHub PRs or Slack messages.
---

# Atlassian Jira workflow (jira-cli)

This skill captures a working setup against any Atlassian Cloud Jira so you
can answer Jira questions and execute Jira workflows directly in the
terminal instead of nudging the user to "go check Jira."

User-specific config — Atlassian site, email, primary project, default
component, default assignee — lives in `local-config.yml` next to this
file. That file is gitignored; run `setup.sh` once to populate it. Read
defaults from `local-config.yml` whenever this document references "your
primary project" / "your default component" etc.

**Setup gate.** If `jira-env.sh` warns that `local-config.yml` is missing,
stop before any project/issue-type probing: run
`~/.claude/skills/jira/setup.sh` (or ask the user for the primary project
key once and write `defaults.primary_project` to `local-config.yml`
yourself). Do not re-derive project keys, boards, or issue types ad hoc
with `jira project list` / grep chains — that costs 5–10 tool calls per
session.

## Preconditions — verify before running commands

Before the first `jira` invocation in a session, verify the binary exists:

```bash
command -v jira >/dev/null 2>&1 || echo "MISSING"
```

If it prints `MISSING`, tell the user to run
`~/.claude/skills/jira/setup.sh` and stop.

Also verify the config has an `issue.types` block before any write attempt
(`CONFIG_INCOMPLETE` → tell the user to run `setup.sh`, don't hand-write
the block — full recovery steps in
`~/Github/agent-skills/jira/references/troubleshooting.md`):

```bash
grep -qE "^[[:space:]]+types:" ~/.config/.jira/.config.yml || echo "CONFIG_INCOMPLETE"
```

## Loading the CLI and auth

`jira-cli` reads the API token from the `JIRA_API_TOKEN` env var. The
token lives in macOS Keychain (service `jira-cli`, account = your
Atlassian email). Source the skill-local helper before any `jira`
invocation so the env var is always fresh:

```bash
source ~/.claude/skills/jira/jira-env.sh && jira me
```

If the user has already added `source jira-env.sh` to their shell rc, the
explicit `source` is redundant — but it's cheap and harmless, and
guarantees the command works even in a one-off shell.

401 on `jira me` → stale/revoked token; tell the user to mint a fresh one
and rerun `setup.sh` (details:
`~/Github/agent-skills/jira/references/troubleshooting.md`).

## Defaults from `local-config.yml`

- `defaults.primary_project` — the project to assume when the user says
  "ticket / issue / bug" without a key.
- `defaults.default_component` — pass `--component <value>` when creating
  in the primary project.
- `defaults.default_assignee` — the assignee of a new ticket. When it is
  empty, assign the ticket to the user (`-a "$(jira me)"`).
- `defaults.watch_jql` / `watch_projects` — tickets in another project
  that belong in the primary one (for example, Desktop tickets that others
  still file in CORE). `jira-mine` and good-morning list them under
  "WATCHED". Move each one to the primary project. The single-issue Move
  in the Jira UI works with the "Move Issues" permission. The bulk move API
  needs the global "Bulk Change" permission. A REST edit of `project`
  returns 204 and changes nothing.
- `workflow_statuses` — pinned status names so you don't have to
  rediscover the workflow chain every session.
- `defaults.priority_projects` — comma-separated project keys whose
  tickets are customer-facing escalations. **They always rank above
  everything else** when answering "what's on my plate" / "what should I
  do first", regardless of the Jira priority field: list them in their own
  block at the top, then the rest by priority. `jira-mine` already does
  this split. Never bury one of these under an internal Highest ticket.

Full issue-type table, status-chain conventions, project discovery, and
component listing: read when creating/moving tickets and you need the
complete reference —
`~/Github/agent-skills/jira/references/project-conventions.md`

## Core command patterns

**List** (assignee/status/project filters via JQL, plain output for
scripting):

```bash
jira issue list -q "assignee = currentUser() AND resolution = Unresolved" --plain --no-headers --columns key,summary,status,priority
```

A list of exactly 100 rows is cut: jira-cli stops there, and `--paginate`
offsets do not work on Jira Cloud. Split the JQL before you report a count
(`~/Github/agent-skills/jira/references/troubleshooting.md`).

**Project scope trap.** `jira issue list` silently ANDs `project = <primary
project>` into every query unless the `-q` string itself mentions `project`.
For "what's on my plate" / "my open tickets" / anything cross-project, add
`project is not EMPTY` (always true) to the JQL so nothing gets hidden —
support escalations assigned to the user (e.g. SUP tickets) otherwise never
show up. Sorting: use `--order-by <field>`. It puts the newest or
highest first, and `--reverse` puts the oldest or lowest first; an
`ORDER BY` inside `-q` returns a 400. The skill ships this as a script:

```bash
~/.claude/skills/jira/jira-mine                        # all my open issues, all projects, Highest first
~/.claude/skills/jira/jira-mine "status = 'In Progress'"   # extra JQL AND-ed in
~/.claude/skills/jira/jira-mine --count
```

Output comes in two blocks: `defaults.priority_projects` first (always the
top of the answer), then everything else ordered by priority.

**View** a single issue:

```bash
jira issue view <KEY>
```

**Create** (a simple write — see below). First search the project for an
open ticket on the same subject (step 0 in
`~/Github/agent-skills/jira/references/workflows.md`):

```bash
jira issue create --project <KEY> --type Task --summary "Brief actionable summary" --body "Detailed description (markdown ok)" --no-input </dev/null
```

Close stdin (`</dev/null`) on every `jira` write. `--no-input` alone does
not stop all prompts: a `jira issue create` waited 6 minutes for input in a
non-TTY session and created nothing. With stdin closed, the same command
finished in seconds.

Start a `--body` with a `##` heading. When the body starts with a plain
paragraph and a heading follows it, jira-cli can merge them into one line
(`…text.h2. Problem`).

**Move** (transition status — target name must exactly match a valid
transition):

```bash
jira issue move <KEY> "In Progress" </dev/null
```

**Comment** (draft-first — see below). Always pass `--no-input`; without it
the CLI opens an interactive prompt that hangs a non-TTY session. For
multi-line bodies write the text to a file and use `--template`:

```bash
jira issue comment add <KEY> "Shipped the dep bumps in PR #1234" --no-input </dev/null
jira issue comment add <KEY> --template /path/to/comment.md --no-input </dev/null
```

**Worklog:**

```bash
jira issue worklog add <KEY> "2h 30m" --comment "Reviewing CVE patches"
```

**Assign** (`$(jira me)` / an email / `default` / `x` to unassign):

```bash
jira issue assign <KEY> $(jira me)
```

**Edit fields** (description, summary, labels, custom fields):

```bash
jira issue edit <KEY> --summary "New summary" --label needs-review
```

**JQL search** — one canonical form; the full cookbook (stale tickets,
sprint filters, cross-project escalations, `ORDER BY` gotcha) is in
`~/Github/agent-skills/jira/references/jql-and-output.md`:

```bash
jira issue list -q "project = <KEY> AND status = 'Ready for Dev'" --plain --no-headers --columns key,summary | head
```

Full output-flag table (`--raw`, `--csv`, `--paginate`) and board/sprint
commands: `~/Github/agent-skills/jira/references/jql-and-output.md`

## Link tickets to code (GitHub for Jira)

The issue's Development panel lists a PR only when the GitHub for Jira app
finds the key in the **branch name, PR title, PR body or a commit message**.
The key in the body also works when you add it after the merge. A remote link
alone does not fill that panel.

- **From the start:** for code work, get the key first, then name the
  branch with it (`fix/CORE-1234-short-desc`), put `- Task: CORE-1234` in
  the `## Related` section of the PR body, and end the PR title with
  `(CORE-1234)`, except in `RocketChat/Rocket.Chat`. The squash-merge commit then carries the key too.
- **After a PR exists**, run the helper. It appends `(KEY)` to the title
  and `- Task: KEY` to the body if they are missing, moves the issue to In Progress, adds the PR as a
  "fixed by" remote link, then polls the dev-status API and prints
  whether the panel shows the PR:

```bash
~/.claude/skills/jira/jira-link-pr CORE-1234 3548 [-R owner/repo] [--wait 300] [--no-title]
```

`--no-title` keeps the PR title as it is. The helper always skips the
title for `RocketChat/Rocket.Chat`: core PR titles must not carry Jira
keys, so there the key goes in the body.

The app can take minutes, so do not report the panel as linked until the
helper's poll says so.

## Simple writes run, complex writes ask

**Simple writes run directly** when the user asks for the work. Report
what you ran and the result. Do not ask in chat first. `jira-link-pr` is also
simple: its title and body edits, move and link are what the user asked for.
These are simple writes:
- Create one ticket, assigned to the user.
- Move a ticket to another status.
- Assign a ticket, or add a worklog.
- Link a PR or another ticket.

**Text that other people read is shown first.** For a comment, or an edit
that rewrites a summary or a description, print the exact target and text,
then run the command in the same turn. The permission prompt is the approval.

**Complex writes ask in chat first.** Show the exact fields and the command,
and wait for a yes. One yes covers the whole list. These are complex writes:
- A write that touches more than one ticket.
- A move to another project, or a delete.
- A ticket in a project that the user does not work in.

For the two highest-value write workflows — synthesizing a session into a
ticket comment, and opening a new ticket for in-flight work (plus
cross-project linking/escalation) — the full patterns, worked examples,
and common slips are in
`~/Github/agent-skills/jira/references/workflows.md`

## Tone for ticket text

Before drafting any comment, description, or worklog note a human will
read, load `~/Github/agent-skills/shared/tone.md` and apply it. Key rules
to keep front of mind while drafting:

- **Real numbers only** — never invent metrics, counts, or time estimates.
- **Don't name third parties** — no blaming individuals or other teams by
  name in ticket text.
- **Don't guess the source channel** — if you don't know whether a report
  came from a customer, a teammate, or monitoring, say so or omit it
  rather than assume.
- No defensive lead when replying to a raised issue — investigate first,
  explain after.

## Reference index

- `~/Github/agent-skills/jira/references/project-conventions.md` — read
  when discovering project keys, or you need the full issue-type/status/
  component reference before creating or moving a ticket.
- `~/Github/agent-skills/jira/references/jql-and-output.md` — read when
  writing a JQL query beyond the canonical example above, or picking
  output flags for scripting/piping, boards/sprints.
- `~/Github/agent-skills/jira/references/workflows.md` — read when
  synthesizing session work into a ticket comment, opening a new ticket
  for in-flight work, or linking/escalating across support and
  engineering projects.
- `~/Github/agent-skills/jira/references/troubleshooting.md` — read when
  any `jira` command errors, the config looks incomplete, or you need the
  full error catalog / REST escape-hatch details.
