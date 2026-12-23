---
name: fix-audit
description: Fixes each audit or review finding at its root cause. Each fix gets a test that fails on the old code. Runs the build and the full suite once, then commits one purpose per commit. Use when the user asks to fix audit, review or reviewer findings and commit them. Triggered by '/fix-audit'.
---

# Fix audit

Close a list of audit or review findings with proof, and leave clean commits.

## Procedure

1. **Number the findings.** Copy each finding into the todo list as `F<n>: <file:line> <claim>`.
   If the user's count differs from the list ("fix both" for three findings), ask which items before you change code.
   If a finding is wrong, keep it in the list as `skip: <evidence>`. Do not fix it.
2. **Fix each finding at its root cause.** Before you edit a shared function, find all of its callers.
   Fix the shared code once. Do not patch each caller.
3. **Prove each fix.** Add or change a test that fails on the old code and passes on the new code.
   Prove it with `~/Github/agent-skills/prove-test-fails/SKILL.md`: its script removes the fix for one run and writes the file back. Do not revert by hand: `git checkout --` and `git restore` wait for a permission prompt. Record the `PROVED` line.
   A finding that a test cannot reach gets a check that can (a command, a log value, a screenshot), or `UNVERIFIED: <reason>`.
4. **Check the result once.** After all fixes, run the build once and the full suite once on the result.
   Run a slow suite in the background. A FAIL that the fixes caused goes back to step 2.
   A FAIL that existed before the fixes: report it, and do not fix it in this run.
5. **Commit by purpose.** One commit for each finding, or for each group of findings with one cause.
   Stage only the files of that commit (`git add -p` or `git commit -- <paths>`). Obey the repository's commit
   message rules and its hooks. When a hook refuses the commit, fix the cause and commit again. Do not skip hooks.
   Do not push.
6. **Report.** Start with what the user must do, or "Nothing needed". Then give one table:

   | Finding | Fix | Test (real output) | Commit |
   | --- | --- | --- | --- |
   | F1 `file:line` claim | one line | `name: PASS` | `abc1234` |

   Then list the skipped findings with their evidence, and the suite and build output lines.

## Rules

- Do not widen the scope. A new problem found during a fix goes to the report as a new finding, not into the diff.
- Keep the error handling and the validation of code that you move.
- A test that passes on the old code proves nothing. Show that it fails first.
