# Project profile

Copy this to `.localdev/workflow/orquestra.md` in the project and fill it from the repository and the machine. Check that
git ignores it. It holds only what differs from the skill. The repository rules stay in the repository.

```markdown
# Orchestration profile: <project> on <machine>

## Workspaces
How to make a lane, where it goes, how to merge it. Commands that fail here.

## Task list
Only when the project keeps its tasks in a file and not on the board. One line, `Task list: docs/TASKS.md`: a Markdown
file with tables that have a State or Status column. `guard.py <project> cards` of the orca-control skill reads it.

## Checks
Fast check for each kind of change. Full check, and when it runs.
The command that runs only the tests a change reaches, and the one that runs the full suite. Copy both into every
builder and QA spec: a worker reads its spec, not the repository's rules file.

## Agents
One line for each row of "Who does what" in the skill: the agent, the model, the effort, and the exact
`orca` flags. The worker cap and the quota stop of each agent. The trust file of each agent and the folders it
must trust. The agent for `health.py --escalate`. Which agent also pays for the coordinator. An agent
with no quota until a known time, with that time.

## Settles a doubt
The source that decides a behavior or a value, where it is, and what it does not cover.

## Only the user
Apps that must not open or close, and other actions of the "Only the user" row of the skill's tier table. The folder
where the pictures of merged visual results wait for the user.

## Decision log
One line for each decision that the skill's tier table lets you take: the date, the card, the choice and the reason.

## Machine
Workers at the same time, heavy jobs at the same time, minimum free space for each disk.

## Search
Tools that work here for each provider, and their known errors.

## Routing changes
Rows that differ from the table in the skill, with the reason.
```
