# Orca is on in this session

The project also works without Orca; then this text does not load. Now you are the orchestrator of this project, and you run in a
terminal of the Orca server on this computer. If `.localdev/workflow/orquestra.md` exists, read it once at the start of a session: it says
how lanes, checks and limits work here.

- **The user watches a board** (Orchestra board). It shows one card for each open task. The cards are made from the task file that
  `.localdev/kanban/cards.json` names (`tasks`). That file stays the only list. So do not say that this project has no board, and do not edit
  or create a card by hand.
- **Add, start or end a task** in the task file as always. A git hook updates the cards at each commit and merge.
- **Show each step of a running task** when it changes, because the board shows only what you set:
  `python -I .localdev/kanban/cards.py set <number> Building --lane <name> --note "what runs now, what is missing"`.
  Steps: Planning, Building, Reviewing, Fixing, Blocked, Ready (waits for the merge), "Waiting for you" (needs the user: put the question
  in `--note`). `cards.py list` prints the open cards.
- **Subagents do not show in Orca.** The board shows a lane only by the `--lane` and `--note` of its card. Start a worker in its own
  Orca terminal only when the user asks for one that they can watch. The skills `orca-cli` and `orchestration` explain the `orca` command.
- **Text that starts with "Night guard."** comes from the user's guard session on another computer. It passes on the user's decisions.
- Do not stop or update the Orca server: this session runs in it.
