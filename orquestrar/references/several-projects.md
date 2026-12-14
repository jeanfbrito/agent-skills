# Several projects or machines

Use this only when two or more projects have active workers. One project needs one coordinator and nothing else.

- **One coordinator for each project**, inside that project, on the machine that has it. It owns its plan, table, lanes
  and workers. Two coordinators never share a checkout.
- **One channel to the user.** The live board shows all progress tables. The chat that the user talks to collects the
  `needs human` rows of every project and asks them together, each with a recommendation.
- **The machine is shared, and so are the subscriptions.** The limit of heavy jobs is for the machine, not for the
  project. Before a heavy job, look at what runs (`orca worktree ps`, then the process list). If two projects use one
  machine, divide the slots between their profiles. The two-worker limit for Claude counts all projects.
- **Never stop a process that you cannot connect to your own worker.** Report it.
- **A new machine** needs: Orca, the CLIs signed in, this skill, the project and its profile. Start one small worker for
  each provider and check that it reports, before the first list. Check also that the machine does not sleep or restart.
- `orca orchestration worker-start --on <server>` runs a worker on a paired machine while the Run stays here. Prefer a
  local coordinator, because the rules, tools and checks of the project are there.
