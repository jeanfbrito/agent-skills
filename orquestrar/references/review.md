# Review of a delivery

## 1. Compare the report with the branch

1. Read the whole report, the commits (`git log <base>..<commit>`) and the diff (`git diff <base>...<commit>`).
2. The lane is clean: `git status --porcelain` is empty.
3. Each item of the spec has a change and a check. Each changed file is in the list that the task owns.
4. Look for what nobody asked for: new dependencies, skipped tests, lower thresholds, longer timeouts, debug output.
5. Run the check yourself on that commit. If a number differs from the report, find out why first.

## 2. Independent review

Give the commit hash, not the branch name, to a provider that did not build it. Use the lane review spec in `specs.md`.
While a lane is in review, its builder does not change it.

Ask the reviewer two questions about each test. Does it fail when the behavior breaks? Does a fake decide its result?

Review movement (animation, transition, video) at real speed. Still frames miss what breaks between them. If that needs
the user or an app that is not free, the task waits for it, and `Falta` says so.

## 3. Findings

PASS means no open blocker and no open "should fix". A lane with only nits passes.

| Severity | Meaning | Action |
| --- | --- | --- |
| Blocker | Wrong behavior, lost data, security hole, broken contract | Not `Pronta` |
| Should fix | Fault with a narrow trigger, missing test, misleading name | Fix before `Pronta` |
| Nit | Style or wording | Fix with the others. Alone, it needs no new review |

Reproduce a finding before you accept it. Reject a wrong one in writing. Send all accepted findings in one message,
blockers first, with file, line and the case that fails. For a failed run, add
the exact error lines. If a finding shows that the plan was wrong, correct the plan
first and tell each worker that uses it.

A second review checks that each finding is closed, then the new changes and what they affect. A new blocker needs new
evidence. This stops endless rounds on code that did not change.

## 4. Before `Pronta`

- The check passes on the last commit, after the last fix.
- A trial merge (`git merge-tree`) with the target, and with each lane that shares a file, has no conflict. If two lanes
  change the same function, one starts from the commit of the other.
- `Falta` names each proof that is missing and who can give it.

## 5. Merge, after the user approves

Merge one lane at a time, with the procedure of the repository. Run the check on the result after each one, because two
lanes that pass alone can fail together. Merge a shared interface before the lanes that use it. For a conflict, read both
sides: to keep one side whole can drop a fix.

## 6. Do not wait on a fault

One fault must not stop the other work. Recover in the same round, without the user.

- **The integrated build or test fails.** Find the lane that causes it: build without the newest lanes, or add the lanes
  one at a time. Take that lane out, set its card to `Corrigindo` with the error, and send it to its builder. Build the
  other lanes again and continue. Do not wait for the fix.
- **Merge each lane that passes.** Do not hold a lane that passed until the whole group passes.
- **The same fault comes back in several lanes.** A rule is missing, and the fault is not in one lane. Write a check
  that finds it, run it on the target and on every lane, and tell each builder.
- **A worker waits for another worker for more than 10 minutes.** Give it other work that it can stop, such as a
  review or an audit. Tell it to go back to the first task when the wait ends.
- **A check fails twice with the same error and no code changed.** The cause is the tool or the machine. Fix or replace
  the tool. Do not send the lane back.
