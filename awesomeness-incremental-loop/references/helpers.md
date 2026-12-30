# Helpers: agentic-workflow, fan-out and Context7

A cycle has one owner and as many helpers as its work has independent parts.
Fan-out is the default. The human does not need to ask for it.

## agentic-workflow

Load the `agentic-workflow` skill at the Start, and in each cycle. With no
skill tool, read `~/.claude/AGENTIC.md` and the `references/delegation.md` of
that skill. Use its roles, its brief block and its evidence rules.
The journal and the trail stay the only ledger of the loop: do not
make a second card or handoff for a cycle. When the two disagree about a
cycle, this skill wins.

## Fan out inside a cycle

List the parts of the step. Start every part that does not need the result of
another part, in one message. The limits are independence and the harness, not
a fixed number (Claude Code: about 20 running subagents for the session, all
lanes and scouts included). On `Concurrent subagent limit reached`, do the
part yourself or wait. Do not retry at once.

| Step | Helpers that run together |
| --- | --- |
| 3-4, before the build | `finder` for the code and its callers, `researcher` for each library, `researcher` for the reference evidence |
| 6, build | One builder for each part with its own files: `builder-fast` for a clear part, `builder-smart` for a hard one |
| 7, check | `tester` or `watcher` for each check that shares no port, build output or app |
| 8, a contract surface or a risky diff | `reviewer`, while the other checks run |
| Review cycle | One helper for each question of `references/review-prompt.md` that needs its own reading |

Two groups run in each work cycle, also for a small change:

- **Before the build:** a `finder` and a `researcher`, together. Skip one only
  when a scout file at HEAD already answers its question.
- **After the build:** a `reviewer` on the product diff, together with the
  checks. The cycle verifies each finding before it acts.

Only the build can stay in the cycle: do not split one small edit to get more
agents. In the first trial (2026-12-23) a cycle called its whole step
"small" and started no helper. Name the helpers in the `predict` and `see`
notes, so that the trail shows them.

When the harness cannot start subagents from a cycle, do the parts yourself,
in order.

Rules for each helper:

- Its brief gives the absolute path of the cycle's worktree (in `pr-per-task`
  mode, the task worktree) and, with GitNexus on, the `repo` from the brief's
  `INDEX` line. It uses absolute paths only: the session's folder can be another lane.
- The cycle owns the trail, the lock, the journal, the commits and the
  decision. A helper does not run `state.py`: it shares the agent pid
  of the cycle, so its `lock` call takes the lock of the cycle.
- Two builders never write the same file. When the parts share a file, one
  builder does both, or each gets its own worktree.
- One helper at a time uses the live app, its debug port or the dev server.
- A helper does not start helpers.
- A helper's report is not proof (lesson 15). The cycle checks the merged
  result on the real artifact.
- End no cycle while a helper runs. Wait for it or stop it.

## Scouts for the next rows

While a cycle runs, the orchestrator starts one read-only scout for each of
the next open rows, at most 3. Skip a row whose scout file names the current
HEAD, and a row that another lane owns. Stop the scout of a row before you arm
that row. A scout reads the code, the
reference and the Context7 docs for its row. It writes
`<project or lane>/.localdev/awesomeness/scout/<row-slug>.md` (an absolute
path in its brief), at most 40 lines: the HEAD
commit, the files and callers, the documented API facts with their library
ID, and the reference numbers with their source. It returns one line. It
changes nothing else and starts no app. Start it as a general subagent on the
cheapest model, because `finder` and `researcher` cannot do both lookups.

A cycle reads the scout file of its row after the pick. It is a hypothesis:
check it against HEAD. The cycle deletes the file at its end.

## Context7

Read the current docs before the code, in every cycle. Memory of an API can be
out of date.

1. Name each library, framework, engine, SDK or CLI whose API the change
   uses, and its version in the project (manifest or lockfile).
2. Call `resolve-library-id`, then `query-docs` with one question for each
   concept. At most 3 calls for each question. Send no project code or names.
3. Record it on the first `try` note:
   `--docs "/mrdoob/three.js r180: setMatrixAt needs instanceMatrix.needsUpdate"`.
   A change that uses no external API records `--docs "none: <reason>"`.
   `state.py` refuses the first `try` of a cycle without it.
4. Put the facts and the library ID in each builder's brief, so that it does
   not look them up again. A builder reads the docs itself for an API that the
   brief does not cover.

When Context7 has no match, use the official docs and record their URL. When
the installed package disagrees with the docs, the installed package wins.

**Not installed.** At the Start, make one real `resolve-library-id` call.
When the tool is missing, fix it:

1. Claude Code: `claude plugin list`. If Context7 is absent, run
   `claude plugin install context7@claude-plugins-official`. If it is
   disabled, run `claude plugin enable context7@claude-plugins-official`.
2. The tools load only after the human types `/reload-plugins --force`, or in
   a new session. Tell the human in one line, and do not wait.
3. Until then, and on a harness with no MCP, use the CLI. It needs no login:
   `npx -y ctx7 library "<name>" "<question>"`, then
   `npx -y ctx7 docs <library ID> "<question>"`.

On a quota or login error, do not retry. Use the official docs, and tell the
human once.
