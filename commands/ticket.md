---
description: Solve a ticket, Jira task, bug report, or feature request, from the source evidence to a checked change.
argument-hint: [ticket key, Jira URL, or pasted ticket content]
---

# Ticket

Ticket: $ARGUMENTS

Goal: a change that meets the acceptance criteria of the ticket, on its own branch, with proof, ready for the user to
commit.

- **Get the ticket.** For a Jira key or URL, use the jira skill or `jira issue view <KEY>`. Ask the user to paste it
  only if the fetch fails. With no ticket at all, ask for one.
- **Evidence first.** If the ticket links a recording, screenshots, or logs, get them before you research code. If a
  link needs a login you do not have (a Loom page, a private drive), ask the user for the file at once, and do not
  reason from the ticket text alone. For a video: `ffmpeg -i <file> -vf "fps=1/3,scale=1280:-1" f_%02d.jpg`, tile the
  frames into one sheet with `ffmpeg -i f_%02d.jpg -vf "scale=640:-1,tile=5x5" -frames:v 1 sheet.jpg`, read the
  sheet, and transcribe the audio with `whisper`. A ticket written from a transcript drops the visual detail that
  decides the cause (which page, which part of the window).
- **Cause outside this repo.** If the root cause is in another system (server config, a third-party deployment,
  another repo), draft a ticket comment with the cause, the evidence, and the fix steps. Post it only after the user
  approves the text, and stop. Do not create a branch. Routing the work to the owner is the managers' job.
- **Branch.** Start from a fresh branch off the integration branch that the project's `AGENTS.md`, `CLAUDE.md` or
  `CONTRIBUTING.md` names, else `origin/dev`, else the default branch. Do this also when you are already on a branch,
  so that the work does not inherit unrelated commits. Name it `<type>/<short-description>`.
- **Plan.** Give a short plan with the acceptance criteria, your assumptions and the risks. Wait for approval only when
  the plan has a product choice that no experiment settles, or when the user asked to review it.

Done when:

- Each acceptance criterion has a check that you ran, with its real output.
- The lint, the type check and the tests that the change reaches pass. Build when the change can break the build.
- A UI change has a screenshot of the running app.
- You read the final diff once for unrelated edits, debug code and platform differences.

Report what changed and why, the checks, the decisions you made, and what the user must test by hand. Then ask if they
want a commit.
