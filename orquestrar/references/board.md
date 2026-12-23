# Board commands

Backlog.md 1.57.4 (`npm i -g --ignore-scripts backlog.md@1.57.4`). Another version can differ, so check `backlog <command> --help`.

## Create the board

Check that git ignores `.localdev/kanban`. The flags keep the command away from `AGENTS.md`, `CLAUDE.md` and git.

```text
mkdir -p .localdev/kanban && cd .localdev/kanban && export BACKLOG_CWD="$PWD"
backlog init "<project>" --no-git --integration-mode none --auto-open-browser false --check-branches false --include-remote false --task-prefix task --defaults
```

Then set these lines in `backlog/config.yml`. Keep `Ready` last, because a dependency is free only when its card is in the
last status.

```text
statuses: ["To do", "Planning", "Building", "Reviewing", "Fixing", "Waiting for you", "Blocked", "Ready"]
default_status: "To do"
```

## Use it

Always use `--plain`, because some commands open a screen without it. In Windows use Git Bash, because the `.cmd` form can
break notes with several lines.

```text
backlog task create "<title>" -s "To do" --ref M3,V7 --dep 4 --plain
backlog task edit 12 -s Building --notes "$(cat notes.txt)" --plain
backlog task edit 12 --comment "<what happened>" --plain
backlog task 12 --plain
backlog task list -s "To do" --ready --plain
backlog task list --json
backlog doctor
```

- `--ref` holds the IDs of the source items. `--dep` replaces all dependencies of the card.
- `--notes` replaces the notes. Write them to a file first.
- Do not run `backlog cleanup`. Archive a card only after its merge and the post-merge checks (see `SKILL.md`).
