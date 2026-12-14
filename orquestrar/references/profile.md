# Project profile

Copy this to `.localdev/workflow/orquestra.md` in the project and fill it from the repository and the machine. Check that
git ignores it. It holds only what differs from the skill. The repository rules stay in the repository.

```markdown
# Orchestration profile: <project> on <machine>

## Workspaces
How to make a lane, where it goes, how to merge it. Commands that fail here.

## Checks
Fast check for each kind of change. Full check, and when it runs.

## Settles a doubt
The source that decides a behavior or a value, where it is, and what it does not cover.

## Only the user
Apps that must not open or close, approvals, visual or feel tests.

## Machine
Workers at the same time, heavy jobs at the same time, minimum free space for each disk.

## Search
Tools that work here for each provider, and their known errors.

## Routing changes
Rows that differ from the table in the skill, with the reason.
```
