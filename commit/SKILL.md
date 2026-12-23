---
name: commit
description: Smart git committing that groups related changes into separate, well-described commits. Use this skill whenever the user says "commit", "/commit", "save my changes", "commit my work", "create commits", or anything that implies they want their current modifications committed to git. Also trigger when the user finishes a task and asks to wrap up or save progress.
allowed-tools: Bash(git add *) Bash(git commit *) Bash(git status *) Bash(git diff *) Bash(git log *) Bash(git remote -v)
---

# Commit

Create clean, well-organized git commits from the current working tree changes. The key idea: changes that serve different purposes get separate commits, because a reviewer reading the git log should be able to understand each commit independently.

## Workflow

### 1. Gather context

First resolve the integration branch this repo actually branches from — don't assume `main`. Use `git symbolic-ref --short refs/remotes/origin/HEAD` (strip the `origin/` prefix), falling back to whichever of `dev`, `main`, `master` exists. Call it `<base>` below. Compare with `origin/<base>` after a fetch, because the local branch can be old. In a repo with no remote, use the local `<base>`.

Then run these commands:

```bash
git fetch origin <base>
git status --short
git remote -v
git diff --stat
git diff --cached --stat
git log --oneline -10
git log --oneline origin/<base>..HEAD
```

If the user asked for a push and `git remote -v` prints nothing, say so before you commit. Ask where the push goes.

The `origin/<base>..HEAD` log tells you whether this branch already has commits — this matters for the branch-name prefix rule below.

### 2. Analyze and group changes

When the tree holds edits of another agent or another task, read `~/Github/agent-skills/commit/references/task-delta.md` before you stage. It isolates and checks one concern. The index of a tree is shared too: while another agent works in it, do not stage. Commit with `git commit -- <paths>`, which takes only those paths.

Start from the `--stat` summaries. Read the diff of a file (`git diff -- <file>`) when this session did not write the change or when its grouping is unclear. Read a large diff file by file, not as one dump.

Group files into commits by their **purpose**, not by file type or directory. Common groupings:

- **Linting/style fixes** (rubocop, eslint, prettier) — these are mechanical changes and should be their own commit
- **Test fixes or additions** — if they're fixing existing broken tests (not tests for new functionality), separate them
- **New feature code** — the core changes the branch is about
- **Refactoring** — structural changes that don't alter behavior
- **Configuration or dependency changes** — Gemfile, package.json, config files

Use your judgment. If a test file was added alongside the feature code it tests, they belong in the same commit — they serve the same purpose. But if someone fixed a flaky spec that's unrelated to the feature work, that's a separate commit.

When in doubt, fewer commits is better than too many. Don't split things that naturally belong together just because they're in different directories.

When two concerns change the same file, commit the first concern's version of that file without touching the working tree. `git add -p` cannot do this when the hunks mix. Write the in-between content to a scratch file, then stage it as a blob:

```bash
git hash-object -w <scratch-file>                            # prints the blob SHA
git update-index --cacheinfo 100644,<blob-sha>,<repo-path>   # paste the SHA from the line above
git diff --cached -- <repo-path>                             # check that only the first concern is staged
```

Run each command alone. A session in a worktree refuses a compound git command, such as `$(git hash-object …)`, `cd <dir> && git …` or `git …; …`.

### 3. Create commits

Track implementation, commit, push, PR state, comments, thread resolution, and merge permissions separately.
Record the source and scope of each permission. A push restriction does not prohibit an authorized commit.
An action not requested is not a user prohibition. Do not commit or push without authorization.

Keep local isolation separate from the delivery destination. A worktree or local branch does not require publication of an intermediate branch.
Follow the user's authorized destination and the repository's branch rules.
When the user explicitly authorizes direct integration into the base, use a fast-forward when possible.
Preserve unrelated local changes. Verify the remote SHA after the push.
Keep this authorization specific to the current task, not future work.

For a stack, follow `~/Github/agent-skills/commit/references/stack-verification.md` before reporting completion.

Before the first commit in a repo, turn on the commit hooks the repo ships. If `.githooks/` exists and `git config core.hooksPath` prints nothing, run the setup that `AGENTS.md` or the README gives (usually `git config core.hooksPath .githooks`). Then a failing `commit-msg` hook stops the commit. A lint that only prints a count does not stop it. Do not bypass a hook with `--no-verify` unless the user asks.

Before each commit, run the repository's own format check on the staged files. A linter does not check layout: on Rocket.Chat PR #43785, oxlint passed and CI failed on `yarn format:check` (oxfmt). Use the `format:check` script in `package.json` when it exists, else the formatter that the repo configures (prettier, oxfmt). For a blob staged from a scratch file, check the staged content inside the repo with its repo path: `git show :<repo-path> | npx prettier --check --stdin-filepath <repo-path>`. A check of the scratch file outside the repo uses another config and can give a false warning. If the check fails, format the file, stage it again, and check again. The `format-check-advisor` hook of the agentic workflow framework reports the same problem before a commit or push, if you installed that framework.

Existing commit authorization includes normal staging within its scope. Do not request separate staging approval.
Stage the relevant files and commit. Use native git commands only — this ensures the user's configured git identity (name, email, GPG signing) is used correctly.
Untracked files are the exception to staging without approval. Before `git add`, list each untracked path you will include and ask about it.
Ask even when a committed change needs the file. Skip the question only for paths the user approved in this session.

```bash
git add <file1> <file2> ...
git commit -m "<message>"
```

**Commit message rules:**

- Write a short subject line (under 72 chars) that describes *what* changed and *why*
- If the change needs more context, add a blank line and a body paragraph
- Use the imperative mood ("Add feature" not "Added feature")
- Do not add AI attribution or a "Generated by" footer. Credit a real person whose work the commit carries with `Co-authored-by: <name> <email>`
- Do not amend existing commits

**Branch name prefix** (e.g., `GSD-1234`): Include the ticket/branch identifier at the start of the commit message **only if this is the first commit on the branch** (i.e., `git log --oneline origin/<base>..HEAD` shows zero commits before yours). This links the first commit to the ticket in issue trackers. Subsequent commits on the same branch don't need it — the branch name already provides that context.

Format when prefix is needed:
```
GSD-1234 Add legal document fetching from Lexion API
```

Format for subsequent commits:
```
Fix serializer to include nested document metadata
```

### 4. Report the delivered artifact

Read `git status --short` and the resulting commit IDs after committing.
Report one row per concern: repository, branch, commit SHA, and uncommitted remainder (paths or hunks).
Use `none` only when no remainder exists for that concern. List unrelated local changes separately.
Add the commits that are not on the remote: `git log --oneline @{u}..HEAD`, or "branch never pushed" when there is no upstream. Anyone you send a link to cannot see those commits.
Mark uncommitted concerns `NOT COMMITTED`. A backup or worktree is not a commit.
For stacks, include each node's validator result and remaining `FAIL` or `UNVERIFIED` checks.
Do not describe an incomplete node as verified because the integrated tree passed.

For a PR description, use the `pr-description` skill.

## Edge cases

- **Nothing to commit**: If `git status` shows a clean working tree, say so and stop.
- **Files already staged**: Check `git diff --cached --stat` before you stage more, because a commit takes everything in the index. Staged files can be left from other work. If they are one concern and part of this request, commit them as staged. If some are unrelated, take them out of the index with `git reset -q -- <path>` (the edits stay in the working tree) and name them in the report.
- **Conflicts or merge state**: If the repo is in a merge/rebase state, warn the user and don't proceed with commits.
- **Secrets**: Never add files that look like secrets (`.env`, credentials, keys).
