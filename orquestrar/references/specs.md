# Specs

A worker knows only its spec. Codex and Grok do not load the project skills or memory. Copy into the spec the steps,
limits and traps that apply, word for word. Drop the lines that do not apply.

A lane does not contain `.localdev/`, because git ignores it. Give the plan as an absolute path that the worker can read, or
copy its section into the spec.

## Common block

```text
Task #<n>: <goal in one sentence>.
Workspace: <path>, based on commit <hash>. Work only here.
Read first: <absolute path of the plan, and its section>, <project docs>, <files>.
Project rules that apply: <copied text>.
Machine limits: <heavy jobs, disk, apps you must not open or close>.
Do not push, merge, publish or delete. Leave temporary files in place and list them in the report.
Commit with `git commit -- <paths>`. Put no AI attribution line in the commit.
If the code does not match this spec, or the plan looks wrong, ask with `orca orchestration ask` and end your turn. Do not
choose another approach alone. Do not wait for the user in this terminal. Do not wait in a command
for another worker. Say in one line what you wait for and end your turn.
Time budget: <N> minutes. When it passes, commit what passes its checks, report the rest as partial and stop.
Prove a claim about real data (map geometry, assets, clips) with the real data in the product's own engine or scene,
not with a model that you write: a model can only agree with itself. Use the project's existing scene or crop tool.
A message with the subject "status" gets a one-line answer. Then continue.
```

## Builder

```text
You own only these files: <paths>. Do not change others.
Known callers and traps: <callers with file and line, past failures>.
Steps:
1. <step and its acceptance condition>
Done means: `<command>` exits 0, and <result that can be observed>.
A test must fail when the behavior breaks. A fake must not decide what the test proves.
Report: commits, commands with their results, what you could not check, and what you think is wrong in the plan.
```

## Plan review (read-only)

```text
Check the plan at <path> against the code. Edit nothing.
Look for: wrong causes, missing steps, callers that the plan does not name, tasks that change the same file, checks that
pass when the work is wrong, and a simpler approach.
For each finding: task, file and line, why the plan fails there, the correction, and how sure you are.
Say also which claims you verified and which you could not verify.
```

## Lane review (read-only)

```text
Workspace: <path of the lane>. Review commit <hash> against base <hash>. Edit nothing.
The goal: <text>. The plan: <path and section>. Settled decisions, do not reopen them: <list>.
Report every fault, small ones too, sorted as blocker, should fix or nit. For each one: file, line, the input or state
that makes it fail, and how sure you are.
Check the callers, not only the diff. Run the tests in this lane only, and say which ones you ran.
The first line is PASS or FIX. PASS means no blocker and no should fix. List the nits also with a PASS.
```

## Second review (read-only)

```text
Findings of the last review: <list>. The new commit is <hash>.
First say for each finding: closed or open, with the evidence. Then review only the new changes and what they affect.
A new blocker needs new evidence. The first line is PASS or FIX, with the same meaning as before.
```

## QA

```text
QA of card #<n> on <lane> at <hash>, in <QA worktree>. Steps: <the real build, the tests, the scene checks>.
When a step fails, find its cause first. When the cause is clear and the fix is small (a few lines, a known cause, a
test-side or driver fault), fix it in the lane <lane path>: add a test that fails before the fix, commit with
`git commit -- <paths>`, rebuild, and run the failed step and the steps after it again. Report each fix as its own
section with the commit, so that a second reader can review it. When the fix is not small, or the cause is unclear,
stop and report FAIL with the cause: the card goes back to its builder. Do not change a limit or an expected value to
make a check pass.
Known tests: <known-tests file>. A test under a line of that file is not a new failure of this card. Report it as known,
with the card of its line, and do not run it again.
A test that fails twice the same way in this job is a fault: report it, do not run it a third time.
A run can end INCOMPLETE, on a timeout, or before the scenario reached its measured part. That is a test fault, not
a game result. Report FAIL (test fault) with what the setup missed. The card goes back to its builder.
Copy the logs and outputs that you need to <review folder>, and report the copy free before you analyze them.
Do the analysis and the report outside the copy.
```

Before a card goes to QA, the card needs one line `Lane proof: <log> <what it showed>`. For that line, the builder runs
the new or changed check once in the lane. The check must reach its measured part. It must fail on the base for the
reason that the card names. A card with no such line goes back to its builder, not to a QA folder. The health watch reports `qa-no-proof`.

## Audit (read-only)

```text
Find faults in <area>. Edit nothing. Do not report faults that are in <known list>.
For each one: file, line, the case that fails, the effect for the user and how sure you are. Write them to <file>.
```
