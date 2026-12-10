# Jira CLI Skill — Claude Code

## Files

| File | Purpose |
|------|---------|
| `SKILL.md` | Skill definition |
| `setup.sh` | Installer for jira-cli (macOS — Homebrew + Keychain) |
| `jira-env.sh` | Env helper (macOS — reads from Keychain) |
| `jira-mine` | My tickets across all projects, priority projects first |
| `jira-link-pr` | Links a PR to its ticket and moves the ticket to In Progress |

The Linux (Hermes) variant was removed on 2026-12-10. Git history has it:
`git log -- jira/hermes`.

## Claude Code (macOS) install

```bash
./setup.sh
```
