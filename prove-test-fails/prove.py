#!/usr/bin/env python3
"""Show that a test catches a bug: remove the fix for one run, then put the file back.

Usage:
  prove.py --file PATH --find TEXT --replace TEXT [--no-baseline] [--tail N] [--grep RE] -- COMMAND...

The script:
  1. Runs COMMAND with the file unchanged. It must pass, or the proof means nothing.
  2. Replaces TEXT, which must occur exactly once, and runs COMMAND again. It must fail.
  3. Writes the original bytes back, also after an error or Ctrl-C, and compares them.

Exit codes: 0 proved, 1 not proved (the test passes without the fix),
2 the proof could not run (TEXT not found once, the unchanged run failed, restore failed).
"""

import argparse
import hashlib
import os
import re
import signal
import subprocess
import sys
import tempfile


def run(command, tail, grep):
    result = subprocess.run(command, capture_output=True, text=True, errors="replace")
    lines = (result.stdout + result.stderr).rstrip().splitlines()
    if grep:
        lines = [line for line in lines if grep.search(line)]
    return result.returncode, "\n".join(lines[-tail:]) if tail else ""


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", required=True, help="the file that holds the fix")
    parser.add_argument("--find", required=True, help="the fix, as exact text in the file")
    parser.add_argument("--replace", required=True, help="the text without the fix")
    parser.add_argument("--no-baseline", action="store_true",
                        help="skip the run with the unchanged file (only when it passed just now)")
    parser.add_argument("--tail", type=int, default=15, help="output lines to show from each run")
    parser.add_argument("--grep", type=re.compile,
                        help="show only the output lines that match, such as the failing test names")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="-- then the test command")
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("give the test command after --")

    with open(args.file, "rb") as handle:
        original = handle.read()
    find, replace = args.find.encode(), args.replace.encode()
    count = original.count(find)
    if count != 1:
        print(f"CANNOT RUN: the text occurs {count} times in {args.file}; it must occur once.")
        return 2

    if not args.no_baseline:
        code, output = run(command, args.tail, args.grep)
        if code != 0:
            print(f"CANNOT RUN: the test fails with the fix in place (exit {code}).\n{output}")
            return 2

    digest = hashlib.sha256(original).hexdigest()
    backup = tempfile.NamedTemporaryFile(prefix="prove-backup-", delete=False)
    backup.write(original)
    backup.close()

    def restore(*_):
        with open(args.file, "wb") as handle:
            handle.write(original)

    # Ctrl-C or a kill still puts the fix back.
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: (restore(), sys.exit(130)))
    try:
        with open(args.file, "wb") as handle:
            handle.write(original.replace(find, replace, 1))
        code, output = run(command, args.tail, args.grep)
    finally:
        restore()

    with open(args.file, "rb") as handle:
        if hashlib.sha256(handle.read()).hexdigest() != digest:
            print(f"RESTORE FAILED: {args.file} differs from the original. Copy it back from {backup.name}.")
            return 2
    os.unlink(backup.name)

    if code == 0:
        print(f"NOT PROVED: the test passes without the fix.\n{output}")
        return 1
    print(f"PROVED: the test fails without the fix (exit {code}). The file is restored.\n{output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
