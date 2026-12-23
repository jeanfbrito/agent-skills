# The health watch

`scripts/health.py` reads the run and the board and prints findings. It only reads. Run it from the project folder
with the run, the board folder, the slot limits and the disk minimums. Put the full command in the profile.

## What it finds

- **Stuck workers**: a question on the screen, a usage limit, a network error, failed hooks, an idle or frozen screen.
- **The run**: free slots, the same error in several lanes, lost results, cards with no worker, review loops.
- **Before a worker starts**: `untrusted`, a worker folder that the agent's trust file does not cover, and
  `no-worker`, a dispatch that never registered. A worker that stops on a trust prompt never appears in the worker
  list, so no screen check can see it.
- **The board**: `archive`, a merged card that still sits on the board and looks like open work.
- **`REPEAT`**: the same kind of fault started twice in 24 hours. See "Fix a repeated fault" in the skill.
- **`OVER-BUDGET`**: a worker past its time budget. Send it the stop order.
- **QA folders** (each folder where a QA worker ran, and `--qa-folders`):
  - `repeat-test-fail`: a test failed in 3 or more runs in 24 hours, and the known-tests file does not hold it.
    The file is `--known-tests`, default `Scripts/known_flaky.txt`. A line covers the tests under its path. This
    test has a fault: it is not noise. Add it with the card that owns its fix, or fix it. A single QA worker cannot see this: each new one
    reran the test and reported it as new.
  - `known-test-passes`: every test under a `known-fail` or `open-row` line passed in each run for 24 hours.
    Remove the line, so a new failure counts again.
  - `qa-copy-held`: a worker holds a QA folder, and no engine, build or test ran there for 15 minutes. Tell it to
    copy its outputs out, report the copy free and analyze outside it.
  - `qa-copy-free`: a QA folder is free for 10 minutes while cards wait for QA (`QA` in `Missing`). Start the next job.
  - `qa-no-proof`: a QA run started for a card with no `Lane proof:` line. See the QA block of specs.md.
  - `qa-brief-rules`: a QA brief lacks the lines of the QA block in specs.md. Send the block to the worker, and
    copy it word for word into the next QA brief.
- **`NEXT-STEP`**: the next steps of each card, and a free agent for each. It follows the pipeline plan, plan review,
  build, two reviews, QA, merge. The two reviews run side by side. A lane with a `Lane proof:` line gets QA beside
  them. A card with a `Risk: low` line needs one review. A review that ends FIX or FAIL needs a fix, also when
  another review passes later. A reviewer comes from another model than the author, or from a new
  session. A build waits while another open build holds one of its files. A card with a `Hold:` line gets no next
  step.

## Dispatch mode

With `--dispatch N` the watch starts up to N read-only reviews per pass, lane reviews and plan reviews, and their
results go to you. Give `--base <branch>`, what a lane review compares against, and `--lanes <folder>`, the folder of
the lane worktrees. A file `dispatch-off` next to the state file stops it. Plans, builds, fixes, QA and merges stay
with you.

## The watch terminal

At the start of the run, also start it in its own terminal with `--watch 120 --coordinator <your handle>`, **inside a
restart loop**. Two reasons for the loop: the watch exits by itself when `health.py` changes, so the loop starts the
new code, and a worker that kills stray Python processes stops it too. A watch outside a loop keeps the old code and
sends old findings.

The watch reminds an idle worker of its open task, at most twice, and sends you its findings when your turn ends. It
never types into a turn. Do not wait in a command for a worker: end your turn, and the watch or `worker_done` wakes
you.

Its terminal keeps only the screen, so the last visible lines can be older than the running process. Check the
process, not the screen, to see whether it runs.

## Escalation

After 3 failed reviews or QA runs, the next fix or plan goes to the strongest model in a new session. Name it with
`--escalate <agent>` (default `claude`). Give it the
findings of every failed round. Start an extra worker when no slot is free. When that model also fails twice, set the
card to `Blocked` with one line on what would unblock it (see "Decide a doubt" in the skill).
