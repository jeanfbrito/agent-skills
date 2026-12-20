#!/usr/bin/env python3
"""Print this session's UUID and its own Remote Control bridge ID."""
import glob
import json
import os

# CLAUDE_CODE_BRIDGE_SESSION_ID is inherited by sessions started from inside
# another session, so the bridge ID comes from this session's state file.
sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
bridge = "off"
for path in glob.glob(os.path.expanduser("~/.claude/sessions/*.json")):
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        continue
    if sid and data.get("sessionId") == sid:
        bridge = data.get("bridgeSessionId") or "off"
        break
print(f"session_uuid={sid or 'unknown'}")
print(f"bridge_id={bridge}")
