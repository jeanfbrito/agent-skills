---
name: prove-test-fails
description: "Proves that a new or changed test catches the bug it is for. It removes the fix for one run, checks that the test fails, and writes the file back byte for byte. Use it after a bug fix or a review fix gets a test, before you report that the test covers the fix. Use it also when asked whether a test really catches a regression. Triggered by '/prove-test-fails'."
---

# Prove that a test fails without its fix

A test that passes with the fix proves nothing alone. It can also pass without
the fix. This skill runs the test with the fix removed and shows the failure.

The script `~/Github/agent-skills/prove-test-fails/prove.py` does each step.
It uses only the Python standard library.

## Steps

1. Find the smallest text that is the fix: one condition, one value, one
   call. Do not remove a whole function. A larger removal can make the test
   fail for an unrelated reason.
2. Write the text that brings the bug back. Examples: the old value, `true`
   for a guard, an empty list.
3. Run the script. Give the narrowest test command that runs the new test:

   ```bash
   python3 -I ~/Github/agent-skills/prove-test-fails/prove.py \
     --file src/feature.ts \
     --find "isAllowed(user)" --replace "true" \
     --grep '●|Tests:' \
     -- yarn test src/feature.spec.ts -t "refuses a guest"
   ```

4. Read the first word of the output:
   - `PROVED` (exit 0): the test failed without the fix. The file is back.
   - `NOT PROVED` (exit 1): the test passed without the fix. The test does
     not catch the bug. Change the test, not the proof.
   - `CANNOT RUN` (exit 2): the text is not in the file exactly once, or the
     test failed with the fix in place. Fix the input and run again.
   - `RESTORE FAILED` (exit 2): copy the file back from the backup path that
     the output gives.
5. In the report, quote the `PROVED` line and the failing test names.

## Rules

- Do one proof per run. For several fixes, run the script once per fix, one
  after the other.
- Do not edit the file while a proof runs. The script writes the original
  bytes back, so an edit made during the run is lost. Another agent that
  writes the same file must wait.
- The script first runs the test with the fix in place. Skip that run with
  `--no-baseline` only when the same command passed on the same tree just now.
- `--find` and `--replace` are exact text, not patterns. Copy the text from
  the file, because a formatter can wrap lines in a different way.
- Jest prints the name of each test only when one spec file runs. For more
  files, use `--grep '●|Tests:'`, because `●` starts each failure block.
  pytest: use `--grep 'FAILED|passed|failed'`.
