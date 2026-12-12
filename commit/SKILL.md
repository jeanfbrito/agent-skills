---
name: commit
description: Smart git committing that groups related changes into separate, well-described commits. Use this skill whenever the user says "commit", "/commit", "save my changes", "commit my work", "create commits", or anything that implies they want their current modifications committed to git. Also trigger when the user finishes a task and asks to wrap up or save progress.
allowed-tools: Bash(git add *) Bash(git commit *) Bash(git status *) Bash(git diff *) Bash(git log *) mcp__plugin_context-mode_context-mode__ctx_batch_execute mcp__plugin_context-mode_context-mode__ctx_search
---

# Commit

Create clean, well-organized git commits from the current working tree changes. The key idea: changes that serve different purposes get separate commits, because a reviewer reading the git log should be able to understand each commit independently.

## Workflow

### 1. Gather context

First resolve the integration branch this repo actually branches from — don't assume `main`. Use `git symbolic-ref --short refs/remotes/origin/HEAD` (strip the `origin/` prefix), falling back to whichever of `dev`, `main`, `master` exists. Call it `<base>` below.

Then use context-mode to run git commands that produce potentially long output. This keeps raw diffs and logs out of the main context window, saving tokens. Run a single batch call:

```
mcp__plugin_context-mode_context-mode__ctx_batch_execute(
  commands: [
    "git status",
    "git remote -v",
    "git diff --stat",
    "git diff --cached --stat",
    "git log --oneline -10",
    "git log --oneline <base>..HEAD"
  ]
)
```

If the user asked for a push and `git remote -v` prints nothing, say so before you commit. Ask where the push goes.

The `<base>..HEAD` log tells you whether this branch already has commits — this matters for the branch-name prefix rule below.

### 2. Analyze and group changes

For task-specific publication from a shared or dirty tree, use task-delta isolation.
Read `~/Github/agent-skills/commit/references/task-delta.md` before editing source.
Capture explicit paths before the task. A reviewer must inspect the full delta before sealing it.
The agent can act as reviewer within the authorized task. Ask the user only about ambiguous ownership or expanded scope.
A baseline does not establish authorship. Do not seal unrelated edits, including edits in the same file.
After authorized staging, run the sealed delta check against the publication repository.
Stop if the source, baseline, or reviewed delta changed, or if application is ambiguous.
The helper does not stage, commit, push, execute manifest commands, or change source files.
Keep the captured source HEAD fixed through sealing. A changed HEAD invalidates the capture.
Never rewrite its recorded HEAD or hashes. Use the bounded recovery in the task-delta reference when ownership is clear.
On Windows, use `python -X utf8 -I`. Preserve line endings during checkout and patch application.
Require a successful full review display before sealing. A review file alone does not prove that display completed.

Use context-mode to read the actual diffs — these can be very large and must not flood the context window:

```
mcp__plugin_context-mode_context-mode__ctx_batch_execute(
  commands: ["git diff", "git diff --cached"]
)
```

Then use `ctx_search` to query the indexed diff output for the information you need (e.g., what each file's changes do, which changes are related). This lets you reason about the diffs without pulling the full content into context.

If the context-mode tools aren't available in this session, fall back to plain `git` via Bash — prefer `--stat` summaries first and read per-file diffs (`git diff -- <file>`) only for files whose grouping is unclear, rather than dumping the whole diff at once.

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
For a sealed task delta, stage only that concern in the publication tree under that authorization.
Run `verify-staged` immediately before each authorized commit. Stop if the check fails.
Do not stage a whole shared-source file merely because it is a captured task path.
For other groups, stage the relevant files and commit. Use native git commands only — this ensures the user's configured git identity (name, email, GPG signing) is used correctly.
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
- Do not include any AI attribution, co-author lines, or "Generated by" footers — ever
- Do not amend existing commits

**Branch name prefix** (e.g., `GSD-1234`): Include the ticket/branch identifier at the start of the commit message **only if this is the first commit on the branch** (i.e., `git log --oneline <base>..HEAD` shows zero commits before yours). This links the first commit to the ticket in issue trackers. Subsequent commits on the same branch don't need it — the branch name already provides that context.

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

### 5. Generate MR/PR description

Read `~/Github/agent-skills/shared/tone.md` before drafting outward-facing text.
Use real numbers, frame gaps as scope, avoid a defensive lead, and anonymize customer details.
Show the exact draft for approval before any external publication.

After all commits are made, produce a short summary suitable for a Merge Request or Pull Request description. To write this, look at **all commits on the branch** (not just the ones you created now) via context-mode:

```
mcp__plugin_context-mode_context-mode__ctx_batch_execute(
  commands: ["git log --oneline <base>..HEAD"]
)
```

The description should:

- Summarize what the branch accomplishes overall (1-2 sentences)
- List the key changes as bullet points
- Be written for a reviewer who hasn't seen the code yet — explain the *why*, not just the *what*
- Be concise — a few bullet points, not an essay

**Example output:**

> Adds backend support for fetching related documents from the Lexion API and displaying them in the legal dashboard.
>
> - Implement Lexion client method for related document lookup
> - Add `document_details` endpoint to surface related docs
> - Scope document visibility through `visible_legal_tasks`
> - Fix Lexion client stub in legal dashboard spec

Present this to the user so they can copy it directly into their MR/PR.

## Edge cases

- **Nothing to commit**: If `git status` shows a clean working tree, say so and stop.
- **Files already staged**: Check `git diff --cached --stat` before you stage more, because a commit takes everything in the index. Staged files can be left from other work. If they are one concern and part of this request, commit them as staged. If some are unrelated, take them out of the index with `git restore --staged <path>` (the edits stay in the working tree) and name them in the report.
- **Conflicts or merge state**: If the repo is in a merge/rebase state, warn the user and don't proceed with commits.
- **Untracked files**: Ask before including untracked files — they might be intentionally untracked (build artifacts, local config, etc.). Never add files that look like secrets (`.env`, credentials, keys).
