# Workers

Flags change between Orca versions. `orca <command> --help` on the machine wins over this file.

## Start

Write the spec to a file. Do not use heredocs or here-strings in Orca commands, because they can hang the shell.

```text
orca orchestration worker-start --environment local --worktree "<workspace>" --task-title "#5 construir" --agent <agent> --model <model> --effort <effort> --spec-file <file>
```

- Workspace: use the procedure that the profile gives. With no procedure, use `--worktree new-child --name <short-name>`
  for a builder. A plan review or an audit can use `current`. A lane review runs in the lane.
- To start several workers, use one shell command, as `orca skills get orchestration --reference
  references/parallel-start.md` shows. Read every receipt, and write the dispatch ID in the run notes.
- If a start fails, do not repeat it. Read `failedStage` and load `references/recovery-and-cleanup.md` from the same
  guide.

## Hooks of a Grok worker

Grok loads the hooks and the plugins of Claude Code by default. On Windows, Grok runs them in PowerShell, and many fail.
On one machine, the workers waited for hooks for about 30% of their time.

1. Run `python3 ~/Github/agent-skills/orquestrar/scripts/grok_hooks.py` on the machine of the workers after the first tasks.
2. If the hooks take more than 10% of the time, or if a hook always fails, show the user the list.
3. Ask the user before you change `~/.grok/config.toml`. Make a copy of the file first.
4. To stop the Claude hooks, set `hooks = false` in `[compat.claude]`. This does not stop the plugins.
5. To stop the plugins, add their names to `disabled` in `[plugins]`.
6. If a project hook protects something, add it again in `~/.grok/hooks/`. Grok sends `toolName` and `toolInput`, not
   `tool_name` and `tool_input`.
7. Test one command in a new Grok session. A session that is open keeps the old hooks.
8. If a new session says "Hooks loaded with N errors", read `hookLoadErrors` in `grok inspect --json`. Entries from
   `~/.cursor/hooks.json` do not run. Set `[compat.cursor] hooks = false` to remove the warning.

## One worker for each task

A new task gets a new worker. A worker that just finished carries the decisions and files of its old task.

Send the findings of a review to the worker that built the lane:

```text
orca orchestration send --to dispatch:<id> --subject "#5 fixes 1" --body-file <file>
```

After three fix rounds, stop that worker. Start a new one in the same lane, on the agent that `health.py` names (see "Escalation" in `health.md`). Its spec has the open
findings, the state of the branch, the failed attempts and the settled decisions. Give the evidence, not your theory. If
that worker also fails two rounds, set `Blocked`, keep the lane and continue with the other tasks.

Before a new worker uses the lane of an old one, confirm that the old one stopped. The receipt of `worker-stop` must say so.
No process can work in that folder, and its files must not change for a minute.

## Read and answer

- `worker-read --dispatch <id>` shows the recent output. `worker-show --dispatch <id>` shows the state.
- Answer a question with `reply --id <message_id> --body-file <file>`. Answer from the plan, the profile or the
  reference. If the answer changes the plan, correct the plan too.
- Steer with `send`. Add `--interrupt` only when the current work is wrong. Do not type in the terminal of a
  worker.

## A silent worker

Silence, a timeout or `unverifiable` does not prove that a worker stopped.

1. Run `worker-show`. If `observation.agentWait` names a permission prompt, use the command that its escalation shows.
   `approve` works only if the user turned it on, and only for an action inside the plan. Otherwise refuse with
   `deny --dispatch <id> --prompt <approval_id> --reason "<why and what to do instead>"`, or set `Waiting for you`. Never type
   an approval in the terminal.
2. If it still runs, send a message with the subject `status` and continue with other tasks.
3. If it gives no sign for two rounds, read its output. An API or network error needs a message to continue. A usage
   limit needs another provider.
4. Stop it only when you know that it is stuck. After `worker-stop`, claim that it stopped only if the receipt confirms
   it. On `stop_unknown`, do not start a second worker in that lane.

## Close

Most finished workers close alone. After the review passes, use `worker-release --dispatch <id>` for one that stays open.

Keep the lane until its work is merged and the user agrees to remove it. Before you remove it, `git status --porcelain`
is empty, the branch is an ancestor of the target and no worker uses it. List large leftovers (build folders,
dependencies, captures) for the user.
