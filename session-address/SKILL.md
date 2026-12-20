---
name: session-address
description: Shows the address another agent or Claude Code session needs to message this session (the SendMessage name and ref, the session UUID for resume, the Remote Control bridge ID), with a ready-to-paste SendMessage call. Use when the user asks for this session's ID, name or address, or how another session can talk to this one. Works on the first turn of a new session. Triggered by '/session-address'.
---

# Session address

Gives the user the values another session needs to reach this one. Read
only: it sends no message and changes nothing.

## Steps

1. Call the `ListAgents` tool with no arguments. Its first line names this
   session: `This session is <name> [<ref>]`. That name is the address for
   `SendMessage`. If `ListAgents` is deferred, load it with
   `ToolSearch` (`select:ListAgents`) first.
2. Run this command to get the session UUID and this session's own bridge
   ID:

   ```bash
   ~/Github/agent-skills/session-address/ids.py
   ```

   It reads the bridge ID from this session's file in `~/.claude/sessions/`.
   Do not use `CLAUDE_CODE_BRIDGE_SESSION_ID`: a session started from inside
   another session inherits the parent's value. `bridge_id=off` means
   Remote Control is off.
3. Show the result in this form, and fill in only values you read in steps
   1 and 2:

   ````
   Address: <name>   (ref <ref>)

   In the other session:
   SendMessage({to: "<name>", message: "..."})
   If two sessions have the same name: to: "<name> [<ref>]"
   Stable address (Remote Control on): to: "<bridge_id>"

   Session UUID (claude --resume only): <session_uuid>
   ````

   Leave out the stable-address line when Remote Control is off.

## New or generic names

- A new session gets its name from its first prompt. When this skill is the
  first prompt, the name can be generic (for example "Session address").
- When the name is generic, or `ListAgents` gives no name, tell the user to
  run `/rename <name>` and then run this skill again. A rename changes the
  address, so a session that already has the old name must use the new one.
- Use `<name> [<ref>]` when the name is not unique.

## Notes

- The other session can confirm the address with its own `ListAgents`
  call: this session shows there as a peer.
- `SendMessage` reaches only sessions on this machine, or cloud and Remote
  Control sessions of the same account.
- The session UUID is not an address: `SendMessage` to it fails with "No
  agent named ... is reachable" (tested 2026-12-20). The bridge ID
  (`session_01...`) is an address and is unique. A send and a reply between two sessions through bridge IDs
  worked (tested 2026-12-20). The other agent accepts an ID only when its
  user pasted that ID in a message, so the user must paste it there.
