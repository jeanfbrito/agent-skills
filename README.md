# agent-skills

Personal collection of [Claude Code](https://docs.claude.com/en/docs/claude-code)
skills. Each folder is one skill with a `SKILL.md` manifest. The manifest's
`description` lists the phrases that trigger the skill. The body has the full
procedure.

## Skills

### Git and pull requests

| Skill | What it does | Notes |
| --- | --- | --- |
| [fix-audit](fix-audit/SKILL.md) | Fixes each audit or review finding at its root cause, with a test that fails on the old code, and commits one purpose per commit. | No push. |
| [polishing](polishing/SKILL.md) | Loops on a branch: a new reviewer runs the ponytail review, then it fixes with fix-audit, checks and commits, until a review is clean, a quiet round ends it, or a stop rule in `loop.py` fires (4 rounds by default). | Needs the ponytail plugin. Commits, no push. |
| [inspection](inspection/SKILL.md) | Audits a repository area by area, read-only, then gives one ranked list and fixes every finding, unless you ask to choose fix, ticket or drop. Drops stay dropped. | Needs the ponytail plugin. Fixes with fix-audit, tickets with jira. |
| [commit](commit/SKILL.md) | Groups changes by concern and checks the exact staged delta. Handles stale captures and Windows review output without weakening byte checks. | |
| [pr-description](pr-description/SKILL.md) | Drafts PR text from exact heads and separates local, CI, and missing proof. Checks batch workflow fanout before authorized publication waves. | Draft-first. Uses `shared/tone.md`. `check-links.sh` checks every URL. `overlap.sh` lists open PRs that change the same files. |
| [babysit](babysit/SKILL.md) | Fixes open PRs until checks pass, reviews threads sequentially, or makes authorized finite corrections while PRs stay closed. | Own worktree for fixes. Verified resolutions and supported declines. Comments are draft-first. Optional `local-config.yml`. |
| [pr-status](pr-status/SKILL.md) | Prints one line per PR: merge state, unresolved threads, failed and pending checks. Can wait until no check is pending. | Read-only. `pr-status.sh`. |
| [pr-triage](pr-triage/SKILL.md) | Weekly triage of the repo's open PRs: what blocks your own PRs, review drafts for third-party PRs, duplicate checks for bot PRs. | Draft-first. Keeps head SHAs in `local-state.json`. |
| [branch-triage](branch-triage/SKILL.md) | Sorts a remote's branches into merged and open, and deletes merged ones after you confirm the list. | |
| [worktree-gc](worktree-gc/SKILL.md) | Finds worktrees, branches and stashes left by merged or abandoned work. An audit script classifies each one first. | Deletes only what you confirm. |

### Tickets, reports and team communication

| Skill | What it does | Notes |
| --- | --- | --- |
| [jira](jira/SKILL.md) | Drives Jira through [jira-cli](https://github.com/ankitpokhrel/jira-cli): JQL, tickets, sprints, and `jira-link-pr` to link a PR to its ticket. | Run `setup.sh` once. |
| [ticket](commands/ticket.md) | Runs a ticket, Jira task or bug report from start to finish: analyze, research, branch, plan, implement, validate, self-review. Takes a Jira key or URL. | A command (`/ticket`), not a skill. See [Commands](#commands). |
| [why](why/SKILL.md) | Finds why code, a setting or a behavior is the way it is, from git history, PRs and every connected source. Grades each claim. | |
| [postmortem](postmortem/SKILL.md) | Writes a post-mortem after a hard task, extracts the lessons, and drafts the write-up and team summary. | Draft-first. Uses `shared/tone.md`. `check-links.sh` checks every URL. |
| [weekly-digest](weekly-digest/SKILL.md) | Drafts a short weekly update in impact language from real sources (ledger, PRs, git, Jira). | Draft-first. Uses `shared/tone.md`. `check-links.sh` checks every URL. |
| [proposal](proposal/SKILL.md) | Drafts a one-page technical proposal backed by evidence from the project. | Draft-first. Uses `shared/tone.md`. `check-links.sh` checks every URL. |
| [work-highlights](work-highlights/SKILL.md) | Turns a period of work into a sourced highlights infographic (Design canvas) with a sources appendix, and saves the record as IDP evidence. | Draft-first. Uses `shared/tone.md`. `collect.sh` measures, `export-record.py` writes the record. |

### Daily routine

| Skill | What it does | Notes |
| --- | --- | --- |
| [good-morning](good-morning/SKILL.md) | Builds the day plan from Jira, Rocket.Chat, GitHub and the ledgers, ranked on a fixed ladder, with one main focus. | Read-only. Setup in `good-morning/README.md`. |
| [good-night](good-night/SKILL.md) | Collects what you did today and drafts the closing note that good-morning reads next. Optional wellbeing check-in. | Local only. Setup in `good-night/README.md`. |

### Agents and skills

| Skill | What it does | Notes |
| --- | --- | --- |
| [learn](learn/SKILL.md) | Puts each lesson of a session where it fires: a check, the skill that missed it, the repo's docs, a file-type rule, auto-memory or a wiki. Proposes new skills for repeated work. | |
| [update-skill](update-skill/SKILL.md) | Creates or updates a skill in this repo with the repo's conventions (frontmatter, absolute paths, README, symlink). | |
| [skill-checkup](skill-checkup/SKILL.md) | Grades the skills against recent session history and drafts `SKILL.md` edits. | Local HTML report. |
| [awesomeness-incremental-loop](awesomeness-incremental-loop/SKILL.md) | Runs a reference-based improvement loop with a product objective per cycle. It never stops while work is left: it keeps decisions for the human and asks them when the human comes back. It records each choice it makes for reviewers to validate, and plans the PR split. Each cycle fans out to helper subagents and reads Context7 docs first, and independent rows run in parallel lanes. | Never pushes. Guides in `references/` and `senses/`. |
| [grok-build](grok-build/SKILL.md) | Hands coding tasks to the Grok CLI in headless mode, with verification and worktree isolation. | Needs `grok login`. |
| [orca-control](orca-control/SKILL.md) | Supervises a running Orca orchestration from outside: reads the coordinator, workers and board, reports what needs the user, and passes the user's decisions to the coordinator. `scripts/guard.py` works for each project of each paired server and reads the settings from the project folder. `guard.py <project> connect` makes board cards from a project's own task file. `scripts/orca-server-setup.ps1` sets up a new Windows server. | Needs Orca and `~/.config/orquestra/board.json`. Windows servers only. Pairs with orquestrar. |
| [orquestrar](orquestrar/SKILL.md) | Coordinates Codex, Grok and Claude workers through Orca, from a reviewed plan to a reviewed result per task. | Needs Orca. One profile per project. `placar.csv` is local. |
| [session-address](session-address/SKILL.md) | Shows the name, ref and IDs another session needs to message this one, with a ready `SendMessage` call. | Read only. |
| [session-mining](session-mining/SKILL.md) | Reads coding-agent history to find repeated work and review tool use. | Local, read-only. Python standard library. Uses `shared/tone.md` for public drafts. |
| [asd-ste100](asd-ste100/SKILL.md) | Rewrites English in Simplified Technical English. `scripts/ste-lint.py` checks the text. | Installs alone: `npx skills add jeanfbrito/agent-skills -s asd-ste100 -g`. |

### Machine and measurement

| Skill | What it does | Notes |
| --- | --- | --- |
| [disk-cleanup](disk-cleanup/SKILL.md) | Frees disk space on macOS. It measures first and cleans caches that rebuild themselves. It restarts a hung Docker before the prune, and asks before it touches your files. | |
| [photo-measure](photo-measure/SKILL.md) | Measures objects in photos in millimetres. It makes a printable marker card to ask for, finds the reference points, and checks the fit before it gives lengths and radii. For catalog photos it uses two anchors and states their error. For room photos it places furniture from the building geometry. | `photo_measure.py`, `mat_calib.py` (cutting-mat camera calibration and triangulation; run through uv). |
| [benchmark-checklist](benchmark-checklist/SKILL.md) | Checks a performance number before you report it or act on it. | |
| [prove-test-fails](prove-test-fails/SKILL.md) | Removes a fix for one test run to show that its test fails, then writes the file back and checks the bytes. | `prove.py` (Python standard library). |
| [proxmox-lxc-service](proxmox-lxc-service/SKILL.md) | Deploys native LXC services with persistent data, address planning, and recovery checks. Includes read-only inventory and access-policy checks. | Reuses `opnsense` for router changes. Uses `shared/tone.md`. |
| [searxng-search](searxng-search/SKILL.md) | Searches the web through your self-hosted SearXNG instance and prints numbered results for the agent to read and cite. | `search.py` (stdlib only). Defaults to the instance on the owner's LAN. For another one, set `local-config.yml` or `SEARXNG_URL`. |

### Design and game development

| Skill | What it does | Notes |
| --- | --- | --- |
| [one-page-design](one-page-design/SKILL.md) | Draws one printable diagram of one design idea. `fit-check.sh` fails on a second page or a broken layout rule. | Writes `designs/`. Does not commit. |
| [procedural-animation](procedural-animation/SKILL.md) | Reference corpus for character and procedural animation (IK, foot sliding, springs, motion matching). | Self-contained. |
| [mixamo-download](mixamo-download/SKILL.md) | Searches Mixamo and downloads clips through your logged-in Chrome session. | You approve each download list. |
| [street-view-reference](street-view-reference/SKILL.md) | Reopens a selected Maps view and saves stills from local photos, video, or 360 photos. | No Maps key. Google views stay live. |
| [codex-imagegen](codex-imagegen/SKILL.md) | Generates or edits raster assets through Codex and checks the saved image. | Needs Codex authentication and its built-in imagegen skill. Uses `shared/tone.md`. |
| [fit-to-object](fit-to-object/SKILL.md) | Runs the test-print loop for a part that must fit a real object: measure at the part's height, label inputs measured or guessed, back up each print, read the fit photos and refit only the measured misfit. | Uses photo-measure, plus freecad-mcp-modeling and freecad-render-check from the private [freecad-skills](https://github.com/jeanfbrito/freecad-skills) repo. |
| [unreal-editor-loop](unreal-editor-loop/SKILL.md) | Drives an Unreal editor through MCP, builds and Play. One call closes, builds, opens and plays, and refuses while a person plays. Checks command execution and observable GUI effects, not only successful tool responses. | Needs the Unreal MCP plugin. |
| [unreal-anim-lab](unreal-anim-lab/SKILL.md) | Builds an in-game animation lab and measures poses with captures. Checks startup readiness, measured state and firing cadence before accepting probe results. | Uses unreal-editor-loop. Debug-only code. |
| [unreal-rig-match](unreal-rig-match/SKILL.md) | Makes a character body follow a reference rig of another size: prop move, hand IK, finger reach, elbow side, with lab proof. | Uses unreal-anim-lab. Keep licensed reference assets out of git. |
| [unreal-pve](unreal-pve/SKILL.md) | Grows and tunes trees with the UE 5.8 Procedural Vegetation Editor from Python, exports them through the editor UI and places them with wind. | Uses unreal-editor-loop. Needs the PVE plugin. |

### Moved

- **yt-transcript** now lives in
  [jeanfbrito/yt2txt](https://github.com/jeanfbrito/yt2txt), in
  [`skill/yt-transcript`](https://github.com/jeanfbrito/yt2txt/tree/main/skill/yt-transcript).
  Its `./install.sh` installs the CLIs and links the skill.
- **freecad-mcp-modeling**, **freecad-render-check** and
  **freecad-photo-reference** now live in
  [jeanfbrito/freecad-skills](https://github.com/jeanfbrito/freecad-skills)
  (private).

## Commands

- **ticket** (`commands/ticket.md`): the ticket and task workflow, `/ticket`.

## Conventions

- Cross-file references use absolute paths (`~/Github/agent-skills/...`),
  because the skills are installed as symlinks. `asd-ste100` is the exception:
  it uses paths relative to its own folder, so it works wherever it is
  installed.
- A skill that writes text for other people loads
  [`shared/tone.md`](shared/tone.md) and shows the draft before it sends
  anything.
- Per-user settings and state live in a gitignored `local-config.yml` (or
  `local-state.json`) next to the skill.
- [`shared/embargo-guard.sh`](shared/embargo-guard.sh) stops embargoed work
  from leaving the machine. As a git `pre-push` hook, it blocks named refs,
  commits that only an embargoed branch has, and embargoed strings in commit
  messages. With `text <file>`, it checks a PR body or a post. The rules live
  in a private file outside the repos (`~/.config/embargo/denylist`).
- [`shared/worktree-deps.sh`](shared/worktree-deps.sh) gives a new worktree
  APFS clones of installed `node_modules` (macOS). As a git `post-checkout`
  hook, it runs on `git worktree add`. It clones from a checkout installed
  from the same `yarn.lock`, else from the newest install. A clone takes
  about 1 s and almost no disk. Run it with no arguments to give an existing
  worktree its dependencies again. Install the hook in a repo:
  `printf '#!/bin/sh\nexec "$HOME/Github/agent-skills/shared/worktree-deps.sh" "$@"\n' > .git/hooks/post-checkout && chmod +x .git/hooks/post-checkout`.

## Install

Clone once, then link the skills into `~/.claude/skills/`. Symlinks let a
`git pull` update every skill. Point every machine at the same clone.

```bash
git clone https://github.com/jeanfbrito/agent-skills.git ~/Github/agent-skills
mkdir -p ~/.claude/skills ~/.claude/commands
for d in ~/Github/agent-skills/*/; do
  [ -f "$d/SKILL.md" ] && ln -sfn "${d%/}" ~/.claude/skills/"$(basename "$d")"
done
ln -sfn ~/Github/agent-skills/commands/ticket.md ~/.claude/commands/ticket.md
```

To install one skill only:
`ln -s ~/Github/agent-skills/<name> ~/.claude/skills/<name>`.

The **jira** skill also needs a one-time setup. It installs jira-cli, stores
the API token in the macOS Keychain and writes `local-config.yml`:

```bash
~/.claude/skills/jira/setup.sh
```

Skills load when a session starts. Restart Claude Code or start a new session.

## Credits

- **skill-checkup** is adapted from
  [warpdotdev/common-skills](https://github.com/warpdotdev/common-skills)
  `skill-doctor` (MIT License).
- **benchmark-checklist** and **why** are adapted from
  [cursor/plugins](https://github.com/cursor/plugins) `pstack` (MIT License).
- **asd-ste100** is vendored from
  [danyuchn/asd-ste100-skill](https://github.com/danyuchn/asd-ste100-skill)
  (MIT License). The local changes are in `asd-ste100/UPSTREAM.md`.
- **orquestrar** is adapted in part from
  [tBeltty/orca-orchestration-skills](https://github.com/tBeltty/orca-orchestration-skills)
  (MIT License).
- **one-page-design** uses Stone Librande's GDC 2010 one-page design tests.
- **awesomeness-incremental-loop** is adapted from the gauntlet loop.
- **pr-description** replaces the `pr` skill from `mattpocock/skills`.

See `THIRD_PARTY_NOTICES.md` for the license texts.
