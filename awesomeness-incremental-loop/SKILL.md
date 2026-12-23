---
name: awesomeness-incremental-loop
description: Runs a continuous improvement loop that closes gaps between a project and the reference material in its docs. Each cycle runs as a new subagent, picks the most important open gap from the journal, builds and checks the smallest change, commits it, and records it in a trail. Use for /awesomeness-incremental-loop, when the user asks to run the awesomeness loop, to find what is missing versus the references, to keep improving until stopped, or to finish the open cycle and stop.
argument-hint: "[optional: focus area] [optional: --no-commit] [optional: --reference NAME] [optional: --lanes N, 1 for no lanes]"
---

# Awesomeness Incremental Loop

The loop runs one **cycle** at a time. It does not stop while a row is left to work on.
The session that runs the skill is the **orchestrator**. It gives each cycle to a new subagent, and it
starts the next one when that one ends (`references/drivers.md`). No cycle keeps
anything in memory, so the
loop runs the same on every agent harness.

**Write as you work.** Each step of a cycle writes one note to the **trail**
(`S note`, below) at the moment it happens. The notes are the pick, the
prediction, each attempt, each capture and measure, keep or revert, the
commit and the end. Do not
save notes for the end of the cycle. A later run reads the trail and continues
the open cycle from its last note, so a kill loses at most the step in
progress. Each note also rebuilds the HTML report. The trail is the report:
it organizes the screenshots and metrics so anyone can see where the work is
and recall what happened. Nobody builds the report as a separate job.

**The human is the brake.** Each cycle starts with a clear goal and a check.
Two cycles in a row without committed product change, or with an unmet goal,
raise `NO-PRODUCT`. The next cycle does not repeat that route: it changes the
product on another row, or steps back on the stalled row. A choice that only
the human can make goes in the decisions file, and its row goes to `blocked`.
The loop never stops to wait for a decision. The orchestrator asks the open
decisions when the human comes back (`references/decisions.md`). The loop
waits only when no row is left to work on. The human stops it with
`state.py pause`.

## Start small, grow when stable

Every dimension starts at its smallest useful size. It grows one step only
when the current step is stable: its checks pass on two runs in a row, and no
new invariant breaks. Small is about scope. Small is not a reason to keep an
approach that cannot reach the reference (`references/signals.md`, "Step back").
Small is not a limit on helpers: each step fans out to every independent part,
from the first cycle (`references/helpers.md`).

| Dimension | Start | Grow to |
| --- | --- | --- |
| Scope | One subject in a lab | The full project |
| Rates | 30 or 60 fps, physics at the same rate | More only on proof (`senses/metrics.md`) |
| Views | The one view that the item needs | More angles for 3D (`senses/3d-views.md`) |
| Checks | The focused senses | Wider gates, then the critic gate |
| Lanes | One loop | 2 after the first cycle, then 3, when the rows allow it (`references/lanes.md`, "When") |
| Reference | The bar the project can reach | A harder bar when ours wins |
| Senses, invariants, report | The few that the item needs | More as blockers and complaints show gaps |

Files are in `~/Github/agent-skills/awesomeness-incremental-loop/`:

| File | Use |
| --- | --- |
| `tools/state.py` | `arm`, `lock`, `brief`, `note`, `unlock`, `pause`, `resume`, `wait`. The brief shows the state, the open cycle and the due signals |
| `tools/drive.sh` | A loop outside the session, only when the human asks for one |
| `tools/lanes.py`, `references/lanes.md` | Lanes: forks of this loop that run at the same time, each in its own worktree. `add`, `arm` (one lane for each row), `gate` (the merge check) |
| `tools/report.py` | Builds the HTML report and `report-data.json`. Each note runs it |
| `references/drivers.md` | The orchestrator, and what to do on a harness with no subagents |
| `references/helpers.md` | agentic-workflow, the fan-out inside a cycle, the scouts, and Context7 with its install fix |
| `references/fire-prompt.md` | The fixed prompt that each cycle subagent gets |
| `references/review-prompt.md` | The sense-check review every 3 cycles: is the loop making the project better for its users? |
| `references/checks.md`, `critic-brief.md` | The check ladder and the blind critic |
| `references/signals.md` | What a `STALL`, `EXHAUSTED` or `WAITING` cycle does |
| `references/decisions.md` | The decisions file: what the human must decide, asked when the human comes back |
| `references/design-record.md` | The design record: every choice the loop made, for reviewers to validate at the handover |
| `references/shipping.md` | Shipping modes (one loop branch, or one worktree and PR for each task), and the split plan for PRs too big to review |
| `references/gap-matrix.md` | Sources, coverage, `Done when`, statuses |
| `references/lessons.md` | Traps from past runs |
| `references/labs.md`, `beyond.md`, `report.md`, `schemas.md` | Labs, toggles, report, data formats |
| `references/final-reports.md` | The two reports for other people: the feature report and the process retrospective |
| `senses/README.md` | How to control, measure and see the project, including render capture outside a loop |
| `journal-template.md` | The journal |
| `examples.md` | The gauntlet-style prompt that this procedure carries out, with example fills |

## Start (in the session that the human started, and on every restart)

Start in any state: mid-work, dirty tree, open cards, no journal. Do not ask
about uncommitted changes. The user owns the state they leave. Commit only
the files that the loop changed.

1. **Read the project rules**: `AGENTS.md`, `CLAUDE.md`, project memory. If
   a project rule and this skill disagree, the project rule wins. Read
   `references/lessons.md` and `references/checks.md`. Load the
   `agentic-workflow` skill and read `references/helpers.md`. Make one real
   Context7 call. If the tool is missing, install it as that file says.
2. **Journal**: `docs/awesomeness-loop.md`. If it is missing, create it from
   the journal template. If it has old columns, add the template's new
   sections and columns. Keep the rows.
3. **Product focus, sources and coverage** (`references/gap-matrix.md`).
   First write the product focus in the journal's `Direction` section. Use
   one or two sentences: who uses this project, and what makes it worth
   using. Take it from the pitch in `AGENTS.md`, `CLAUDE.md` or the README. Then make one gap
   row for each feature area of the reference that serves that focus. Give
   each open row a `Done when`.
   **Visual target** (a model, scene or animation that must match reference
   images): settle the form while the human is here. The loop does not wait
   later. State the exact variant, and list about 10
   features and proportions that identify it. Then make only a blockout and
   show it beside the references from the same angles. Start the cycles after
   the human accepts both. On a restart, skip this when the journal's
   `Direction` section records the acceptance.
4. **Senses**: list the project's own capture, test, gate and analysis tools
   before you build any. Write them in the Senses table. Run each one once.
   Fill the "Contract surfaces" table with the paths where a change decides
   something that other people depend on (`references/design-record.md`).
   List any other repo that the loop will commit to in Setup, `Other repos:`.
5. **Git**: on the default branch, create `awesomeness/<YYYY-MM-DD>`. Add the
   data root `.localdev/awesomeness/` to `.gitignore`. Add
   `docs/awesomeness-loop*.md` to the ignore file of each formatter that the
   project or its hooks run (lesson 40). With `--no-commit`, do
   not commit. Then read the project's **shipping mode**
   (`references/shipping.md`). With no project rule, the mode is `loop-branch`:
   all commits go on the loop branch. When the project rules ask for one
   worktree and one PR for each task, the mode is `pr-per-task`. Write the
   mode in the journal's Setup section.
   Write a `--lanes N` argument there too, as `- Lanes: <N>, human`.
   The loop needs a GitNexus index of its checkout. `S lock` refuses every
   cycle when the `gitnexus` CLI is missing. Otherwise, it brings the index
   to HEAD at each cycle start, and each `commit` note does the same for the
   checkout of that commit. A linked worktree gets its own index, under
   the name `<main checkout>@<worktree>`. For a project that GitNexus cannot
   read, write `- GitNexus: none (<reason>)` in Setup.
6. **Run the loop in this session.** Print one line:
   `Awesomeness loop: [PROJECT] against [REFERENCE]. Next: [row]. Report: [path]. You are the brake.`
   Then this session is the **orchestrator** (`references/drivers.md`).
   When the human sends a message and the decisions file has `open`
   entries, the orchestrator asks them first (`references/decisions.md`). For
   each cycle, it spawns one new subagent with the cycle prompt in
   `references/fire-prompt.md`, reads the status line that comes back, and
   spawns the next one. The subagent gets no model argument: every cycle
   runs on the model of this session, the one that the human chose. When the human says finish this cycle and stop, finish the open cycle, print the report path, and do not spawn the next one. When the human asks for a report, or stops the loop after a milestone, write the feature report and the process retrospective from `references/final-reports.md`, as two separate documents. The feature report starts with the decisions to validate. The orchestrator does no cycle work itself, so its
   context stays small. Each subagent starts new and reads its state from
   the trail, so no cycle carries the history of the cycles before it.
   After the first cycle ends, fork 2 lanes when `references/lanes.md`, "When",
   allows it. Tell the human in one line how many lanes run, and that
   `--lanes 1` keeps one.
   A journal line, a memory or an old note that says to start `drive.sh` or a
   scheduler is out of date. It is not a project rule. Delete it, and run the
   loop in this session.

## One cycle

`S` means `python3 ~/Github/agent-skills/awesomeness-incremental-loop/tools/state.py --project <repo>`.
Define it as a shell function at the start of each Bash call:
`S() { python3 ~/Github/agent-skills/awesomeness-incremental-loop/tools/state.py --project <repo> "$@"; }`.
Do not use `S="python3 ..."` and `$S`: zsh does not split a variable into
words, so the call fails (66 failed calls in one run).

Each step names its note. Write the note right after the step, with the
files and the numbers it produced. The form is
`S note <kind> "<what>" [--file <capture>] [--metric name=value]`. Kinds:
`pick`, `predict`, `try`, `see`, `keep`, `revert`, `commit`, `step-back`,
`blocked`, `end`, and `ack` (a reviewed sense drift, or a contract commit
that decides nothing new).

1. **Lock and read.** Load the `agentic-workflow` skill and read
   `references/helpers.md`. The orchestrator sets this cycle's goal with `S arm`
   before it starts the subagent. Run `S lock`. It knows your agent session.
   After a context compaction, it gives your session its lock back. It also takes
   over the lock of a session that has ended. Exit 2 means that the machine
   has no GitNexus. Exit 3 means that another live session holds the lock.
   Exit 4 means paused. On 2, 3 or 4, print the line and end the run.
   For each GitNexus call of the cycle, pass the `repo` that the brief's
   `INDEX` line names. After a `commit` note, use the `repo` that the note
   prints: it indexed the checkout of that commit (in `pr-per-task` mode,
   the task worktree). A call with no `repo` reads the checkout that `lock`
   recorded for this session, when the session has the GitNexus scope hook.
   Each note renews the lock. Before a step that can take more than an hour,
   write its `try` note first. Run `S brief`. If it says `NO-PRODUCT`, do
   not repeat the route of those cycles. If it says `IN PROGRESS`,
   continue that cycle from its last note. Do not repeat a step that has a
   note, and do not retry what it lists under `DO NOT RETRY`.
   The brief's signals have two parts. Do every line under **Do first** in
   this cycle, before the item. They are small chores of three kinds:
   - Decisions: `APPLY` verdicts and answers, `UNRECORDED-DECISION`,
     `RECORD-INCOMPLETE`, `PR-SPLIT`.
   - Journal: `MISMATCH`, `NO-DONE-WHEN`, `QUEUED-NO-PROGRESS`,
     `SENSE-DRIFT`, `JOURNAL-LONG`, `STALE-DRIVER`, `STALE-MODEL`.
   - Machine: `DISK-RUNAWAY`, `DISK-LOW`, `INDEX-BROKEN`.

   `lock` already tried each automatic fix of the index: an update, a
   name that a deleted checkout kept, a rebuild, and a new index. For
   `INDEX-BROKEN`, find the cause in the error (a GitNexus bug: `gitnexus
   update`), then run `S index` until it prints `INDEX:`. Do not work
   around a broken index. A chore marked `OVERDUE` was
   skipped in an earlier cycle. For a verdict: `keep` sets the toggle default
   ON, `kill` deletes it and its toggle, `tweak: <note>` queues it. If
   `END-BLOCKED-CYCLE` appears, do not check the same evidence again: end the
   open cycle with `--status "<before> -> blocked" --progress none --achieved no` and the
   missing evidence as `--next`, then unlock. Then the first line
   under **THIS CYCLE'S ITEM** decides the item (`WAITING`, `STALL`,
   `NO-CODE`, `CRITIC-DUE`, `EXHAUSTED`, `REVIEW-DUE`). With no item line, use "Picking
   the item".
2. **Pick the item** (next section). If its row has no `Done when`, write one
   first: a measurable target from the reference evidence. Before any work cycle,
   define the product change to deliver *this cycle*. Define a check on the real
   artifact that proves the change. A probe or journal entry is not the goal.
   Note: `S note pick "<item>" --row "<gap row>" --mode <mode> --why "<what
   a user will notice>" --target "<product outcome this cycle>" --check "<real-artifact test>"`.
   Use the row, mode, target and check from the orchestrator's `S arm` call.
   The CLI refuses a different goal or an unarmed cycle.
   The `why` ties the item to the product focus. The CLI refuses any pick
   without `--target` and `--check`. Work cycles need a product outcome.
   Review and step-back cycles need a concrete decision and its evidence.
   Both count toward the `NO-PRODUCT` streak. If
   you cannot write one, the item is not worth a cycle: set its row `held`
   with `low value: <reason>` and pick another. The mode is
   `gap` for normal work, or the step that a signal named: `step-back`,
   `critic`, `coverage`, `unblock`, `beyond`, `waiting`.
3. **Read the docs, then write the acceptance check and the prediction.**
   Read the scout file of the row, if there is one. Start the finders and
   researchers together. Read the Context7 docs of each library that the
   change uses (`references/helpers.md`). Name the done-when
   metric, its value now, and the value that you expect after this step.
   Note: `predict`, with the current value as `--metric`.
   For a cost or speed row, the `predict` note names the largest sub-part and
   its ms, measured by a timer or profiler in this cycle. A quotient (a total
   divided by a count) or a guess about the language is not a timing. Write
   no `try` note before that measure.
4. **Isolate and perceive.** In a busy project, use a lab first
   (`references/labs.md`). If no sense can judge the item, build that sense
   first. Name the user-visible result that the sense must check. Use a
   repeatable real path with a positive and a negative contrast. Make the
   sense fail on the known bad state and report the first failing boundary
   (`senses/README.md`). For visual work, start with debug gizmos.
5. **Fix the sense before the change.** A new or changed check goes in its
   own commit, with the reason in the commit body. A change commit can add
   checks. It does not loosen or rewrite an existing check to fit its own
   output (lesson 26). A sense measures the distance to the reference, not
   the numbers that the current code makes. A sense-only commit does not
   satisfy the cycle goal or reset `NO-PRODUCT`. Follow it with the product
   change in the same cycle or end the cycle as unmet.
6. **Build** the smallest change that moves the done-when metric. In
   `pr-per-task` mode, build it in the item's own task worktree, never on the
   loop branch (`references/shipping.md`). Drive the
   cause, not the visible output (lesson 11). Start one builder for each part
   that has its own files, all at the same time (`references/helpers.md`). A
   project rule on who builds wins. Note: `try`, one per attempt. The first one
   carries `--docs "<library ID>: <fact>"`, or `--docs "none: <reason>"`.
7. **Self-check (level 0)** on the real artifact. A builder's report is not
   proof. Read the invariant breaks first (`senses/invariants.md`). Look once
   at the frame or the gizmo view behind each new PASS. For 3D, use two angles
   (`senses/3d-views.md`). Run only the checks that the change can affect.
   Run checks that share no state at the same time.
   Note: `see`, one per capture or measure, with `--file` and `--metric`.
8. **Decide.** Note: `keep` or `revert` with the reason, and `commit` with
   `--commit <sha>` after each commit. A revert note is what later runs do not retry.
   - Lab senses pass: set `lab-only`. Commit. The integration is the next step.
   - Full-project senses pass and `Done when` holds: a `functional only` row
     goes to `matches`. A `quality bar` row goes to `queued` and the critic
     queue, but only when the product changed and its metric moved toward
     the reference in this row's cycles. A measure alone does not queue a
     row (`QUEUED-NO-PROGRESS`, `NO-CODE`). Commit.
   - Senses pass and `Done when` does not hold yet: the row stays open.
     Commit. Progress is the metric's move toward `Done when`. A cycle that
     leaves that metric the same made no progress, even when every check passes.
     A test or a changed metric without committed product behavior does not
     reset `NO-PRODUCT`. End and report why the stated cycle objective failed;
     do not call the diagnosis a delivered result.
   - Senses fail: fix and check again. Revert a change that made it worse.
     After two failed attempts at the same step, do the step back.
   - Only a human verdict can show the next fix: note `blocked --blocker
     human` once, set the row to `blocked`, then end this cycle with `--status
     "<before> -> blocked" --progress none --achieved no`. Do not leave a picked cycle open
     while waiting.
   Write a status change in the gap matrix when you decide it, not later.
   A change can pick between options that a reviewer could choose
   differently, or change a contract surface. Then write or update its entry in
   `docs/awesomeness-loop-design-record.md` in the same commit
   (`references/design-record.md`). `S note commit` prints `RECORD-NOW`
   when you missed one. The entry stays `proposed` until a
   reviewer validates it. When the step needs a human choice (an `ask`, a decision-type
   `assumption`, a toggle verdict), write it also as an entry in
   `docs/awesomeness-loop-decisions.md` (`references/decisions.md`).
9. **End the cycle.** Run the predeclared check. Record `--achieved yes` only
   if the stated goal passed. Otherwise record `--achieved no`, even when a
   probe or another behavior improved. `S note end --status "<before> -> <after>"
   --progress "<metric before> -> <after>" --achieved yes|no` (or
   `--progress none`) `--next "<next step>"`.
   Update the project's own ledgers. Run `S unlock --token <token>`. Print the status line,
   then end the run:
   `cycle N | <row> | <status before → after> | progress: <before → after> | <commit> | next: <step> | report: <path>`

## Picking the item

Take the first rule that gives an item:

1. A regression or a failing check that the loop caused.
2. An item that the human put first: the focus argument, recent feedback, open
   cards (`[doing]`, then `[todo]`), explicit priorities. The human is the
   authority. The critic is not. Skip a `blocked` or `held` row even if it is
   first. Revisit it only when new evidence addresses its blocker. Use a
   different open row while the human decides or listens.
3. The row of the last cycle (`NOW` in the brief), while it is open and has
   no `STALL`. Finish a row before you start a new one.
4. The `Next priorities` in the brief's `DIRECTION`, in order. Skip what its
   `Stop doing` names.
5. A full critic queue (about 5 rows) or a mode change: the critic gate.
6. A `lab-only` row. Integrate it before new lab work.
7. A quick win: a `missing` or `below` row with high impact and small effort.
8. The highest-impact open row, even when its effort is L.

**Anti-lazy rule:** after 3 quick wins in a row, the next item comes from rule
2, 4, 6 or 8.

**Form before finish:** on a visual target, do not work on light, camera or
material while the silhouette row is `below`. A better finish on a wrong shape
still fails. After 5 cycles on the silhouette, or 2 in a row with no visible
gain, stop the small edits. Rebuild the form with a different method, or put
the choice in the decisions file with the images and set the row to `blocked`.

## Signal cycles

`STALL`, `EXHAUSTED` and `WAITING` replace the normal item. Each brief line
names its section in `references/signals.md`:

- `STALL` (step back): a row stays open too long. Do no build. Split the
  row, change the approach, ask the critic, or block it.
- `EXHAUSTED`: no row is open. Coverage, unblock and beyond mode take turns.
  Do not stop the loop.
- `WAITING`: only the human can help. Write at most 5 asks, end the cycle
  with `--status waiting --achieved no`, and the orchestrator runs `S wait`.

## Critic gate and beyond mode

The critic gate (`references/checks.md`): one blind round for the whole queue,
with the last captures. Wins and ties go to `matches` or `exceeds`. A loss goes
to `below`, and each deficit becomes a sense check. If ours wins on most rows,
choose a harder reference. In beyond mode (`references/beyond.md`), every
invention ships behind a toggle, default OFF. At most 5 toggles wait for a verdict at
a time. When the sources leave a value
open, choose one, write it under "Assumptions and asks", and continue.

Ask a human decision only with a way to perceive each option: a clip, a
screenshot or a build switch, named in plain words and opened with one
command. Code names and numbers alone are not an ask. When cited real-world
data settles the choice, choose it, keep the other option as a switch, and
list it for the human's test.

## Do not

- Do not end a cycle without one of these results: a proven step, a reverted attempt, a step back, a `blocked` row, or the
  `WAITING` asks.
- Do not put state in a stored prompt. Do not create, change or delete a
  schedule from a cycle. The journal holds the state.
- Do not resume an earlier cycle subagent. Spawn a new one, and let it
  continue the work from the trail.
- Do not soften the critic, lower the reference, loosen a check, or accept a
  builder's report as proof. Do not mark a row `matches` without evidence.
- Do not push, open PRs, post, or send anything outside the repo. Those need
  explicit approval. A `pr-per-task` project rule, or a human rule in the
  journal, can approve task branches and PRs. It never approves a push of
  the loop branch.
- Do not take the user's mouse or focus, and do not run capture farms that
  slow the machine. Do not break the project's rules to get a capture.
- Do not change a human-approved feature because the critic prefers another.
  Put the alternative behind a toggle. A check that fails on the rejected option
  enforces this (`APPLY` chores, `references/drivers.md`).
- Do not build tooling for its own sake. Build a sense when an item needs it.
- Do not spend a cycle on what no user of this project would notice: a
  constant, a byte or an internal detail of the reference. Fold it into the
  `Done when` of the row that it belongs to.
- Do not bring raw logs, full consoles or full-desktop screenshots into the
  context. Use a digest (`senses/digest.md`) and a clean, cropped capture.
