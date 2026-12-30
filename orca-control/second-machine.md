# Run the heavy work on a second machine

One machine does the thinking: the agents, the lanes and all commits. A second one lends its processor for builds, tests and long batches.
It needs no agent, no Orca and no login of Claude: it gets a commit, runs one tool of the project and sends the output back.

Use it when the processor is what the agents wait for. It does not help when they wait for the model.

## Use it

In the folder of the checkout, with the work committed:

    python -I <folder>/send_job.py TOOL ARGUMENTS...
    python -I <folder>/send_job.py --get build/results TOOL ARGUMENTS...     also copies a folder of results to build/second-results
    python -I <folder>/send_job.py --status                                  paused or open, and the jobs that run

| Belongs there | Stays on the first machine |
| --- | --- |
| Builds, tests, labs, long batches of simulations | What opens a window: SSH has no desktop |
| A second try of a result, on other hardware | The agents, git merges, pushes |
| The half of a big check that needs no window | A comparison of times whose first half ran here |

Rules for the agents, for their brief or the limits file of the project:

1. Commit first. The second machine gets HEAD, not the open files.
2. One job at a time for each checkout. Different checkouts can run side by side; the queue of the project keeps the order.
3. Compare before and after on the same machine.
4. A batch that would wait more than 5 minutes on one machine goes to the other when that one is free.
5. When it says PAUSED or does not answer, run the job here. Do not wait for it.

## Lend it and take it back

On the second machine, or over SSH from anywhere:

    ssh <user@second> "python -I job_runner.py pause <why>"     running jobs finish, new ones are refused
    ssh <user@second> "python -I job_runner.py status"          "0 running" means that the machine is free
    ssh <user@second> "python -I job_runner.py resume"

When the owner wants the machine back: pause, tell the coordinator, wait for "0 running", then tell the owner that it is free. When the owner
needs it at once, ask before you stop a job: its result is lost.

## Set it up

Ask the owner first: the first machine gets a key that can run programs on the second one.

1. **Tools.** Install on the second machine what the project needs to build, in the versions of the first, and Python and Git. Turn on SSH.
2. **Key.** On the first machine make a key of its own for this (`ssh-keygen -t ed25519 -f ~/.ssh/second_machine -N ""`). Put the public half in the
   `authorized_keys` of the second one, with `from="<address of the first>"` before it. On Windows, an administrator's keys are in
   `C:\ProgramData\ssh\administrators_authorized_keys`. Keep a copy of that file before you change it.
3. **Repository.** Clone the project there into a folder of its own, not into one that the owner works in. The first `git push` of a job fills it.
4. **Runner.** Copy `second-machine/job_runner.py` to the home folder there, and write `job_runner.json` beside it (below).
5. **Sender.** Copy `second-machine/send_job.py` to a folder of the project that git ignores (`.localdev/`), with `send_job.json` beside it.
6. **Prove it**, in this order: `--status`; a short job; a job that fails (the exit code must come back); `--get` with a folder of results;
   `pause`, then a job that is refused; and the real check of the project on a commit whose result you know. The numbers must be the same.

`job_runner.json`, one entry for each project:

    {"game": {"repo": "C:/work/game-jobs-repo", "jobs": "C:/work/game-jobs", "main": "game", "max_minutes": 90,
              "path": ["~/tools/**/ninja.exe"],
              "tools":  {"check": ["PYTHON", "-I", "tools/check.py"]},
              "before": {"check": {"build": ["PYTHON", "-I", "tools/build.py"]}}}}

| Key | Meaning |
| --- | --- |
| `repo`, `jobs` | The clone, and the folder where each checkout gets its own worktree |
| `main` | The checkout that runs in `repo` itself, for a check that the project allows only in its main folder. Optional |
| `path` | Programs that SSH does not find; their folders go in front of PATH. Optional |
| `tools` | The only commands that a job can start. `PYTHON` is the Python of that machine |
| `before` | Steps that run before a tool: a build, data that must be made anew. Optional |

`send_job.json`:

    {"project": "game", "host": "me@second", "key": "~/.ssh/second_machine", "repo": "C:/work/game-jobs-repo", "jobs": "C:/work/game-jobs", "main": "game",
     "ssh_bin": "C:/Program Files/Git/usr/bin/", "receive_pack": "powershell -NoProfile git receive-pack"}

`ssh_bin` and `receive_pack` are for Windows only: leave them out when both machines run macOS or Linux.

## Traps that cost time

- **Old data gives a wrong result with no error.** A tool that neither builds nor makes its data runs happily on yesterday's. Put both in `before`.
- **The SSH of Windows can hang after the last line of a job.** Use the one of Git (`ssh_bin`).
- **`scp` needs `/C:/...` for a drive.** `send_job.py` adds the slash.
- **Programs with a window fail over SSH.** Somebody must be signed in, and a scheduled task with the logon type Interactive must start them.
- **A key in the tool list is not a wall.** The `tools` list stops mistakes. Who has the key can still run anything there, so keep `from=` on it.
- **Memory runs out before the processor does** when many programs with graphics run at once. Limit those to one check at a time.
- **After an install over SSH**, a program is on the PATH only from the next logon. Use `path`.
- **The new machine becomes the new queue.** Look at both loads: the first machine can stand idle while every lane waits for the second.
