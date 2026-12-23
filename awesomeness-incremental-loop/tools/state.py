#!/usr/bin/env python3
"""Read, write and guard the awesomeness-loop state on disk.

The loop writes as it works. Each step of a cycle appends one note to the
trail (.localdev/awesomeness/trail.jsonl) when it happens: the pick, the
prediction, each attempt, each capture or measure, keep or revert, the commit,
the end. Each note also rebuilds the HTML report, so the report is always
current and nobody builds it as a separate job. A run that starts later reads
the trail in `brief` and continues the open cycle from its last note.

Usage:
  state.py [brief] [--project DIR] [--journal PATH] [--root PATH] [--drift-depth 4]
  state.py note KIND [TEXT] [--row ROW] [--file PATH ...] [--metric NAME=VALUE ...]
                [--commit SHA] [--status "partial -> matches"] [--progress "0.31 -> 0.12" | none]
                [--next "next step"] [--achieved yes|no]
      KIND: pick predict try see keep revert commit step-back blocked end ack
      the first try of a cycle takes --docs "<Context7 library ID>: <fact>" or --docs "none: <reason>"
      blocked may use --blocker human when only a human verdict can unblock it
      pick takes --row, --mode gap|coverage|unblock|beyond|step-back|critic|review|waiting,
      and --why "<what a user will notice>" --target "<product outcome>" --check "<real-artifact test>"
      (required for every cycle)
  state.py arm --row ROW --mode MODE --target "<goal>" --check "<acceptance check>"
      # Define the next cycle goal before a subagent starts. Refused in a loop that has lanes (lanes.py).
      ack --drift <sha> "<why the check change is right>" clears a SENSE-DRIFT
      ack --decision <sha[,sha]> "no new decision: <why>" clears an UNRECORDED-DECISION
  state.py lock    [--project DIR] [--owner NAME] [--stale-min 90]
      # Refused when gitnexus is missing and the journal Setup has no '- GitNexus: none (<reason>)'.
      # After the lock, it brings the checkout's GitNexus index to HEAD (state.py index does only that).
      # The same agent session takes its own lock back (after a compaction).
      # A lock whose session has ended is taken over. Only another live session gets BUSY (exit 3).
  state.py unlock  --token <t> [--project DIR]    # the holder, or any run of the same agent session
  state.py unlock  --orphan [--project DIR]     # the orchestrator, after its cycle subagent ended
  state.py pause   [--project DIR]     # the human brake for every driver, and for each lane forked from this loop
  state.py resume  [--project DIR]
  state.py index   [--project DIR]     # bring the GitNexus index to HEAD now; exit 1 while it is broken
  state.py wait    [--project DIR] [--poll 60] [--max-hours 0]
      # after a cycle ends --status waiting: block, with no agent run, until a human
      # changes the journal, git HEAD, the working tree or .localdev/workflow

Exit codes: 0 ok. 2 refused. 3 another cycle holds the lock. 4 the loop is paused. 5 wait timed out.
Standard library only.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report import design_records, md_setup, md_tables, validators  # noqa: E402  (one parser for both tools)

WORK = {"missing", "partial", "below", "unknown", "lab-only", ""}
QUEUED = {"queued"}
CLOSED = {"matches", "exceeds"}
PARKED = {"blocked", "held"}
STALL_CYCLES = 3
LOAD_MAX = 10  # 1-minute load at or above which a timing row also needs a load-independent target (lesson 39)
LOG_ROW_MAX = 300
LOG_ROWS_MAX = 30
JOURNAL_MAX = 40_000
# below this, builds and captures fail with ENOSPC in the middle of a cycle (the tests set 0: not the real disk)
DISK_MIN_GB = int(os.environ.get("AWESOME_DISK_MIN_GB", 15))
DISK_CLEAR_GB = 5  # a low-disk episode ends when the free space is this far above DISK_MIN_GB
DISK_PASS_MIN = 30  # minutes that the cycle which claimed the cache pass has for it
DISK_EPISODE_H = 24  # one cache pass for each low-disk episode, and at most one in this many hours
GROW_MIN_GB = 2  # a file this large that changed in the last GROW_MIN minutes, on a low disk, is a runaway suspect
GROW_MIN = 10
TRAIL = "trail.jsonl"
LANE = "lane.json"  # lanes.py writes it in a lane's data root; a plain loop has none
INDEX_TIMEOUT_S = 900  # a first GitNexus index of Rocket.Chat.Electron took 24 s, an update with no change 3 s
KINDS = ["pick", "predict", "try", "see", "keep", "revert", "commit", "step-back", "blocked", "end", "ack"]
MODES = ["gap", "coverage", "unblock", "beyond", "step-back", "critic", "review", "waiting"]
NEEDS_WHY = ("gap", "coverage", "unblock", "beyond")  # work that changes the product or the matrix
REVIEW_EVERY = 3  # cycles between two sense-check reviews
ROTATION = ["coverage", "unblock", "beyond"]  # the steps of the exhausted procedure, in turn
NO_CODE_CYCLES = 3
VERDICT_CAP = 5  # inventions that wait for a verdict before beyond mode stops adding more
IDLE_CYCLES = 6  # unproductive cycles before a human-blocked or exhausted loop waits
AUTO_HOLD_CYCLES = 2  # one diagnosis cycle may precede a change; any mode counts. A signal, never a stop.
AGENT_NAMES = ("grok", "claude", "codex")
# Files that do not change the product: docs, the journal, tests and probes, loop data.
NOT_PRODUCT = re.compile(r"(^|/)(docs|tests?|spec|__tests__|\.localdev)/|\.md$|\.(spec|test)\.[a-z]+$|_test\.[a-z]+$|(^|/)probe|(^|/)tools/[^/]*_probe\.[a-z]+$", re.I)
IMAGE = re.compile(r"\.(png|jpe?g|webp|gif)$", re.I)
DESIGN_RECORD = "awesomeness-loop-design-record.md"
RECORD_FIELDS = ("Question", "Options", "Choice", "Why", "Evidence", "Kind", "Validate with")
PLACEHOLDERS = {"", "-", "?", "...", "tbd", "todo", "n/a", "na", "none", "fixed | configurable"}
RECORD_STATUSES = ("proposed", "validated", "changed", "reverted")
# Words in a path where a change usually decides something that other people depend on: an API, a bridge, a
# stored format, a setting, a key. The journal's "Contract surfaces" table adds globs, and `!glob` removes paths.
CONTRACT_WORDS = {"api", "apis", "rest", "route", "routes", "endpoint", "endpoints", "ipc", "preload", "bridge",
                  "protocol", "proto", "graphql", "gql", "openapi", "swagger", "schema", "schemas", "migration",
                  "migrations", "storage", "database", "setting", "settings", "config", "types", "typings",
                  "crypto", "cipher", "encrypt", "encryption", "key", "keys", "keychain", "secret", "secrets",
                  "auth", "permission", "permissions", "security", "store", "stores", "persist", "persistence",
                  "cache", "db", "limit", "limits", "quota", "lifecycle"}
UI_FILE = re.compile(r"\.(tsx|jsx|vue|svelte)$")  # only the file name counts for a UI component
NAME_ONLY_WORDS = {"store", "stores", "cache"}  # these count in a file name, not in a folder name
CONTRACT_FILES = re.compile(r"(^|/)package\.json$")  # a dependency is a decision too
# Build and editor config: words such as `config` or `settings` in these paths decide nothing for users.
NOT_CONTRACT = re.compile(r"(^|/)\.vscode/|(^|/)\.idea/|(^|/)[^/]+\.config\.[a-z]+$", re.I)
ACK_PREFIX, ACK_MIN_WHY, ACK_MAX = "no new decision:", 15, 5  # an ack names its reason and covers a few commits only
PR_LINES, PR_FILES = 1000, 40  # past either one, a reviewer cannot agree with the whole PR at once
RECENT_COMMITS = 10  # trail commits that find the branches a PR will come from
# Files that do not count toward a PR's size: lockfiles, build output, snapshots, the loop's own docs.
GENERATED = re.compile(r"(^|/)(yarn\.lock|package-lock\.json|pnpm-lock\.yaml|Cargo\.lock|go\.sum|poetry\.lock"
                       r"|Gemfile\.lock)$|(^|/)(dist|build|vendor)/|\.(snap|min\.js|min\.css|map)$"
                       r"|(^|/)docs/awesomeness-loop", re.I)
# A line that asserts or compares: an expectation, an assert, a limit, a miss count.
CHECK_LINE = re.compile(r"expect\(|assert|\.to[A-Z]\w*\(|\bcheck\w*\(|_fail\(|violation|miss|[<>]=?\s*-?\d")


def norm(s):
    return re.sub(r"[`*_]", "", s or "").strip().lower()


def status_of(row):
    # A cell can carry a note after the status ("matches (PR #12 ready)"). The leading word is the status.
    cell = norm(row.get("Status", ""))
    m = re.match(r"[a-z-]+", cell)
    word = m.group(0) if m else ""
    return word if word in WORK | CLOSED | PARKED | QUEUED else cell


def section(text, name):
    m = re.search(rf"^## {re.escape(name)}[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


def find(tables, prefix):
    for name, rows in tables.items():
        if name.lower().startswith(prefix.lower()):
            return rows
    return None


def row_cell(row):
    """The gap row that a cycle-log row worked on (`Row`, or `Item` in old journals)."""
    return norm(row.get("Row") or row.get("Item") or "")


def stall_counts(log, open_rows):
    """Cycles per open row since its last step-back, and trailing no-progress runs."""
    out = {}
    for name in open_rows:
        n = 0
        no_prog = 0
        trailing = True
        for r in reversed(log):
            if row_cell(r) != name:
                continue
            if norm(r.get("Change", "")).startswith("step-back"):
                break
            n += 1
            prog = norm(r.get("Progress", ""))
            if trailing and prog in ("none", "no progress", "-", "same"):
                no_prog += 1
            else:
                trailing = False
        out[name] = (n, no_prog)
    return out


def sense_paths(project, senses):
    paths = set()
    for r in senses or []:
        for cell in r.values():
            for tok in re.findall(r"[\w./-]+\.(?:gd|ts|tsx|js|mjs|py|sh|rs|go|cs)\b", cell or ""):
                tok = tok.lstrip("./").replace("res://", "")
                if os.path.isfile(os.path.join(project, tok)):
                    paths.add(tok)
    return paths


def sense_drift(project, paths, depth):
    """Commits that removed lines from a sense file and changed other code in the same commit."""
    if not paths:
        return []
    try:
        log = subprocess.run(
            ["git", "-C", project, "log", f"-{depth}", "--numstat", "--format=@%h %s"],
            capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    hits = []
    commit, files = None, []

    def removed_checks(sha, path):
        try:
            diff = subprocess.run(["git", "-C", project, "show", "-U0", "--format=", sha, "--", path],
                                  capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            return 0
        n = 0
        for line in diff.splitlines():
            if not line.startswith("-") or line.startswith("---"):
                continue
            body = line[1:].strip()
            if not body or body.startswith(("#", "//", "*", "/*")):
                continue
            if CHECK_LINE.search(body):
                n += 1
        return n

    def flush():
        if not commit:
            return
        code = [f for a, d, f in files if f not in paths and not f.endswith(".md")]
        if not code:
            return
        sha = commit.split()[0]
        for a_, d, f in files:
            if f in paths and d not in ("0", "-"):
                n = removed_checks(sha, f)
                if n:
                    hits.append((sha, commit[len(sha) + 1:][:50], f, n, len(code)))

    for line in log.splitlines():
        if line.startswith("@"):
            flush()
            commit, files = line[1:], []
        elif line.strip():
            parts = line.split("\t")
            if len(parts) == 3:
                files.append(tuple(parts))
    flush()
    return hits


def agent_pid():
    """The pid of the agent process that runs this command (grok, claude, codex), or None.

    A session and its subagents share one agent process, so the same pid means
    the same session. A new CLI process per cycle (drive.sh) gives a new pid.
    """
    pid, chain = os.getppid(), []
    for _ in range(12):
        try:
            out = subprocess.run(["ps", "-o", "ppid=,comm=", "-p", str(pid)],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            break
        try:
            ppid, comm = out.split(None, 1)
            pid_next = int(ppid)
        except ValueError:
            break
        chain.append((pid, os.path.basename(comm.strip()).lower()))
        pid = pid_next
        if pid <= 1:
            break
    for p, name in chain:
        if name in AGENT_NAMES:
            return p
    # Windows Git Bash has no `ps -o`, and the fork chain breaks, so the walk finds nothing.
    # Claude Code exports its own pid to every shell it starts.
    env_pid = os.environ.get("CLAUDE_PID", "")
    if env_pid.isdigit() and pid_alive(int(env_pid)):
        return int(env_pid)
    return None  # unknown agent: the lock falls back to its age check


def pid_alive(pid):
    if not pid:
        return False
    if os.name == "nt":
        # os.kill(pid, 0) on Windows calls TerminateProcess: it would kill the process it checks.
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return k.GetLastError() == 5  # access denied: it exists
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:  # it exists, and another user owns it
        return True
    except (OSError, ValueError):
        return False


def commit_files(project, sha):
    try:
        r = subprocess.run(["git", "-C", project, "show", "--name-only", "--format=", sha],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    files = [l for l in r.stdout.splitlines() if l.strip()]
    return files if r.returncode == 0 and files else None  # None: unknown (bad sha, merge, no git)


def commit_range_files(project, before, after):
    try:
        r = subprocess.run(["git", "-C", project, "diff", "--name-only", f"{before}..{after}"],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.splitlines() if r.returncode == 0 else None


def git(repo, *args, timeout=30):
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def repos_of(project, setup):
    """The project, then each repo that the journal's Setup names in `Other repos:` (a loop can commit to more than one)."""
    out = [project]
    cell = setup.get("Other repos", "")
    paths = re.findall(r"`([^`]+)`", cell) or [re.sub(r"\(.*?\)", "", p) for p in cell.split(",")]
    for p in paths:
        p = p.strip()
        if p and p.lower() not in ("none", "-"):
            p = os.path.abspath(os.path.join(project, os.path.expanduser(p)))
            if os.path.isdir(p) and p not in out:
                out.append(p)
    return out


def default_branches(setup):
    """{"": the project's base, "<repo folder>": its base} from Setup `Default branch: dev, core: develop`."""
    out = {}
    for part in re.sub(r"`", "", setup.get("Default branch", "")).split(","):
        name, sep, branch = part.partition(":")
        if not sep:
            name, branch = "", name
        if branch.strip() and branch.strip().lower() not in ("none", "-"):
            out[os.path.basename(name.strip().rstrip("/"))] = branch.strip()
    return out


def commit_index(repos, root, shas):
    """{sha: [repo, subject, files]} for each sha that one of the repos knows. A commit never changes, so a cache keeps it."""
    path = os.path.join(root, "commit-files.json")
    try:
        with open(path, encoding="utf-8") as fh:
            cache = json.load(fh)
    except (OSError, ValueError):
        cache = {}
    if not isinstance(cache, dict):
        cache = {}
    missing = [s for s in shas if s not in cache]
    for repo in repos:
        if not missing:
            break
        # -m lists the files of a merge commit too (once per parent). Unknown, blob and tree ids are skipped, not fatal.
        out = git(repo, "log", "--no-walk", "--ignore-missing", "-m", "--name-only", "--format=@%H %s", *missing, timeout=60)
        cur = None
        for line in (out or "").splitlines():
            if line.startswith("@"):
                full, _, subject = line[1:].partition(" ")
                short_ = next((s for s in missing if full.startswith(s)), None)
                cur = cache.setdefault(short_, [repo, subject, []]) if short_ else None
            elif line.strip() and cur is not None and line.strip() not in cur[2]:
                cur[2].append(line.strip())
        missing = [s for s in missing if s not in cache]  # unknown here: a later repo, or a sha that a fetch brings later
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(cache, fh)
    except OSError:
        pass
    return {s: cache[s] for s in shas if s in cache}


def surface_matcher(rows):
    """A test for contract-surface paths: the default words and files, plus the globs of the journal's Contract surfaces table."""
    import fnmatch
    add, drop = [], []
    for r in rows:
        for g in re.split(r"[,\s]+", re.sub(r"`", "", r.get("Pattern", ""))):
            if g:
                (drop if g.startswith("!") else add).append(g.lstrip("!"))

    def match(path):
        if any(fnmatch.fnmatchcase(path, g) for g in add):
            return True
        if NOT_PRODUCT.search(path) or NOT_CONTRACT.search(path) or any(fnmatch.fnmatchcase(path, g) for g in drop):
            return False
        split = lambda s: {w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", s)}  # keyStore -> key, store
        folder, name = os.path.split(path)
        # A screen in a settings or security folder only shows a choice. A `store/` folder is often app state.
        words = split(name) | (set() if UI_FILE.search(name) else split(folder) - NAME_ONLY_WORDS)
        return path.endswith(".d.ts") or bool(CONTRACT_FILES.search(path)) or bool(words & CONTRACT_WORDS)
    return match


def default_ref(repo, preferred=""):
    """The branch a PR targets: the journal's `Default branch:`, then the remote HEAD, then the usual names."""
    head = (git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") or "").strip()
    names = [f"origin/{preferred}", preferred] if preferred else []
    for name in (*names, head, "origin/main", "origin/master", "main", "master"):
        if name and git(repo, "rev-parse", "--verify", "--quiet", name + "^{commit}") is not None:
            return name
    return None


def pr_sizes(repos, setup, index, recent, planned=None):
    """[(repo, branch, base, files, lines)] for each branch that holds recent loop commits not yet in its base,
    and for each branch that the PR plan names. A slice rebuilt by cherry-picks has other shas, so only the plan finds it."""
    by_repo = {repo: [] for repo in repos}
    for sha in recent:
        if sha in index:
            by_repo.setdefault(index[sha][0], []).append(sha)
    bases = default_branches(setup)
    folders = {os.path.basename(r) for r in by_repo}
    out = []
    for repo, shas in by_repo.items():
        base = default_ref(repo, bases.get("" if repo == repos[0] else os.path.basename(repo), ""))
        if not base:
            continue
        shas = [s for s in shas if git(repo, "merge-base", "--is-ancestor", s, base) is None]  # merged work needs no plan
        refs = (git(repo, "for-each-ref", "--format=%(refname:short)", *[f"--contains={s}" for s in shas],
                    "refs/heads/") or "").split() if shas else []
        for name, cells in (planned or {}).items():
            if cells & folders and os.path.basename(repo) not in cells:
                continue  # the plan's Repo column names another repo folder
            # A local branch, or the pushed one when no local copy exists.
            ref = next((r for r in (name, f"origin/{name}")
                        if git(repo, "rev-parse", "--verify", "--quiet", r + "^{commit}") is not None), None)
            if ref and ref not in refs and name not in refs:
                refs.append(ref)
        base_name = base.split("/", 1)[1] if base.startswith("origin/") else base
        for branch in refs:
            name = branch[len("origin/"):] if branch.startswith("origin/") else branch
            if name == base_name or re.match(r"(main|master|dev|develop|trunk)$|release/", name):
                continue
            mb = (git(repo, "merge-base", base, branch) or "").strip()
            if not mb:
                continue
            files = lines = 0
            for row in (git(repo, "diff", "--numstat", mb, branch, timeout=60) or "").splitlines():
                parts = row.split("\t")
                if len(parts) != 3 or GENERATED.search(parts[2]):
                    continue
                files += 1
                if parts[0] != "-":
                    lines += int(parts[0]) + int(parts[1])
            if files:
                out.append((repo, name, base, files, lines))
    return out


def placeholder(value):
    """True when a record field still holds a template value: `<...>`, `a | b`, TBD, a dash."""
    bare = re.sub(r"`[^`]*`", "", value or "").strip()
    return not bare or bool(re.search(r"<[^<>]{2,}>", bare)) or bare.lower().strip(" .") in PLACEHOLDERS


def record_problems(records):
    """['R2: Options, Evidence', ...] for each record that a reviewer cannot validate as written."""
    out, seen = [], {}
    for rec in records:
        rid = rec.get("id", "?")
        seen[rid] = seen.get(rid, 0) + 1
        miss = [f for f in RECORD_FIELDS if f != "Options" and placeholder(rec.get(f))]
        if not re.fullmatch(r"R\d+", rid):
            miss.append("heading is `### R<n> · <title> · <status>`")
        options = rec.get("Options") or ""
        items = re.findall(r"(?m)^\s*(?:\d+[.)]|[-*])\s+\S", options) or [o for o in options.split(" | ") if o.strip()]
        if placeholder(options) or len(items) < 2:
            miss.append("Options lists 2 or more")
        elif "**" not in options:
            miss.append("Options marks the chosen one in bold")
        question = rec.get("Question") or ""
        if question and not placeholder(question) and "?" not in question:
            miss.append("Question ends with ?")
        kind = rec.get("Kind") or ""
        if kind and not placeholder(kind):
            if "|" in kind or not re.match(r"(fixed|configurable)\b", kind, re.I):
                miss.append("Kind is fixed or configurable")
            elif kind.lower().startswith("configurable") and "default" not in kind.lower():
                miss.append("Kind names the setting and its default")
        if rec.get("status") not in RECORD_STATUSES:
            miss.append(f"status is {'|'.join(RECORD_STATUSES)}")
        if rec.get("status") in ("validated", "changed") and placeholder(rec.get("Validation")):
            miss.append("Validation (who, when)")
        if miss:
            out.append(f"{rid}: {', '.join(miss)}")
    out += [f"{rid}: the number is used {n} times" for rid, n in seen.items() if n > 1]
    return out


def unrecorded(a, tables, trail, records, rpath, index, shas):
    """[(sha, subject, contract paths)] for each commit that changes a contract surface with no record and no ack."""
    surface = surface_matcher(find(tables, "Contract surfaces") or [])
    record_file = os.path.relpath(rpath, a.project).replace(os.sep, "/")  # git names files with / on Windows too
    covered = set()
    for rec in records:
        covered |= {s.lower() for s in re.findall(r"\b[0-9a-f]{7,40}\b", rec.get("Commits", ""), re.I)}
    for e in trail:
        if e.get("kind") == "ack" and e.get("decision"):
            covered |= {s for s in str(e["decision"]).lower().split(",") if re.fullmatch(r"[0-9a-f]{7,40}", s)}
    out = []
    for sha in shas:
        if sha not in index or any(sha.startswith(c) or c.startswith(sha) for c in covered):
            continue
        repo, subject, files = index[sha]
        if repo == a.project and record_file in files:  # the record was written in the same commit
            continue
        hits = [f for f in files if surface(f)]
        if hits:
            out.append((sha, subject, hits))
    return out


def design_chores(a, root, text, tables, setup, trail, records, rpath):
    """DO FIRST chores that keep every loop decision reviewable: unrecorded contract commits, incomplete records, PRs too big to review."""
    chores = []
    repos = repos_of(a.project, setup)
    shas = list(dict.fromkeys(str(e["commit"]).strip().lower() for e in trail if e.get("commit")))
    shas = [s for s in shas if re.fullmatch(r"[0-9a-f]{7,40}", s)]  # one bad value would fail the whole git call
    index = commit_index(repos, root, shas)
    todo = unrecorded(a, tables, trail, records, rpath, index, shas)
    if todo:
        rel = os.path.relpath(rpath, a.project)
        where = f"Add them to {rel}" if records or os.path.isfile(rpath) else f"{rel} does not exist. Create it"
        listed = "; ".join(f"{s[:9]} '{subj[:40]}' ({os.path.basename(h[0])}{f', +{len(h) - 1}' if len(h) > 1 else ''})"
                           for s, subj, h in todo[:4])
        empty = "" if find(tables, "Contract surfaces") else (
            " The journal's Contract surfaces table is empty: add this project's own decision files to it.")
        # Keyed by the oldest commit: a cycle that records the listed ones is not OVERDUE for the commits after them.
        chores.append((f"UNRECORDED-DECISION:{todo[0][0]}", f"UNRECORDED-DECISION: {len(todo)} loop commit(s) change a "
                       f"contract surface and no design record lists them. Oldest first: {listed}. {where} "
                       "(references/design-record.md) for at least these in this cycle: one record for each decision, "
                       "with the question, two or more options, the choice and why, the evidence, fixed or configurable, "
                       "and who must validate it. Put the commits in its Commits line. For a commit that decides nothing "
                       f"new: note ack --decision <sha> \"no new decision: <why>\".{empty}"))
    problems = record_problems(records)
    if problems:
        chores.append((f"RECORD-INCOMPLETE:{problems[0].split(':')[0]}", f"RECORD-INCOMPLETE: {len(problems)} design "
                       f"record(s) cannot be validated as written ({'; '.join(problems[:4])}). Fill them from the trail "
                       "and the commits. Write `guess` as the evidence when nothing measured it."))
    limit = re.sub(r"(?<=\d)[,_](?=\d{3})", "", setup.get("PR size limit", ""))  # 1,500 lines is 1500
    max_lines = int((re.search(r"(\d+)\s*lines?", limit) or [0, PR_LINES])[1])
    max_files = int((re.search(r"(\d+)\s*files?", limit) or [0, PR_FILES])[1])
    plan = section(text, "PR plan")
    plan_rows = find(tables, "PR plan") or []
    big, slices = {}, []
    planned = {}
    for r in plan_rows:
        for b in re.findall(r"`([^`\s]+)`", str(r.get("Branch", ""))):
            planned.setdefault(b, set()).add(re.sub(r"`", "", str(r.get("Repo", ""))).strip())
    for repo, branch, base, files, lines in pr_sizes(repos, setup, index, shas[::-1][:RECENT_COMMITS], planned):
        if lines <= max_lines and files <= max_files:
            continue
        named = re.compile(rf"(?<![\w/.-]){re.escape(branch)}(?![\w/.-])")
        row = next((r for r in plan_rows if any(named.search(str(v)) for v in r.values())), None)
        if row is None and not named.search(plan):
            big.setdefault((os.path.basename(repo), base), []).append((lines, files, branch))
        elif row is not None and re.match(r"\s*\d", str(next(iter(row.values()), ""))) and \
                not any("whole:" in str(v).lower() for v in row.values()):
            slices.append(f"{os.path.basename(repo)} '{branch}' {lines} lines in {files} files")
    for (name, base), rows in big.items():
        rows.sort(reverse=True)
        listed = "; ".join(f"'{b}' {n} lines in {f} files" for n, f, b in rows[:3])
        more = f" (+{len(rows) - 3} more)" if len(rows) > 3 else ""
        chores.append((f"PR-SPLIT:{name}", f"PR-SPLIT: {name} has loop work too big to review as one PR, against {base} "
                       f"(limit {max_lines} lines or {max_files} files): {listed}{more}. The journal's PR plan names none of "
                       "them. Write the PR plan (references/shipping.md, Split plan): the design record first, then a stack "
                       "of PRs by layer, each under the limit, in merge order. Name each branch above in the plan, with its role."))
    if slices:
        chores.append(("PR-SPLIT:slices", f"PR-SPLIT: {len(slices)} numbered PR slice(s) in the PR plan are past the limit "
                       f"({max_lines} lines or {max_files} files): {'; '.join(slices[:3])}. Split each one, or write "
                       "`whole: <why>` in its row (references/shipping.md, Split plan)."))
    return chores


def cycles_of(trail):
    """{cycle number: [notes]} in trail order."""
    out = {}
    for e in trail:
        out.setdefault(e.get("cycle", 0), []).append(e)
    return out


def cycle_mode(notes):
    pick = next((e for e in notes if e.get("kind") == "pick"), {})
    if pick.get("mode"):
        return pick["mode"]
    if any(e.get("kind") == "step-back" for e in notes):
        return "step-back"
    if re.search(r"\bcoverage\b", pick.get("text", ""), re.I):  # trails from before --mode
        return "coverage"
    return "gap"


def closes(end):
    after = (end.get("status") or "").split("->")[-1].lower()
    return any(w in after for w in ("matches", "exceeds", "blocked", "held"))


def no_code_run(project, trail, sense):
    """Trailing gap cycles that changed no product file and closed no row."""
    run = []
    cyc = cycles_of(trail)
    for n in sorted(cyc, reverse=True):
        notes = cyc[n]
        end = next((e for e in notes if e.get("kind") == "end"), None)
        if not end:
            continue
        mode = cycle_mode(notes)
        if mode == "step-back":
            break  # a step back answers NO-CODE
        if mode != "gap":
            continue  # coverage, unblock, beyond and critic cycles neither count nor reset
        if closes(end):
            break
        shas = {e["commit"] for e in notes if e.get("commit")}
        product = unknown = False
        for sha in shas:
            files = commit_files(project, sha)
            if files is None:
                unknown = True
            elif any(not NOT_PRODUCT.search(f) and f not in sense for f in files):
                product = True
                break
        if product:
            break
        if unknown:
            continue  # cannot tell: do not count it
        run.append(n)
    return run


def auto_hold_run(project, trail, sense, resume_after=0):
    """Ended cycles without a committed product change since the last explicit resume."""
    run = []
    cycles = cycles_of(trail)
    ended = [(n, notes) for n, notes in sorted(cycles.items())
             if any(e.get("kind") == "end" for e in notes)]
    for i in range(len(ended) - 1, -1, -1):
        n, notes = ended[i]
        if n <= resume_after:
            break
        end = next(e for e in notes if e.get("kind") == "end")
        if end.get("achieved") == "no":
            run.append(n)
            continue
        shas = [e["commit"] for e in notes if e.get("commit")]
        before = next((e.get("commit") for _, prev in reversed(ended[:i])
                       for e in reversed(prev) if e.get("kind") == "end" and e.get("commit")), None)
        after = next((e.get("commit") for e in reversed(notes)
                      if e.get("kind") == "end" and e.get("commit")), None)
        paths = commit_range_files(project, before, after) if before and after else None
        if paths is None:
            files = [commit_files(project, sha) for sha in shas]
            if any(item is None for item in files):
                break  # unknown commits cannot establish a no-product cycle
            paths = [p for item in files for p in item]
        if any(not NOT_PRODUCT.search(p) and p not in sense for p in paths):
            break
        run.append(n)
    return run


def auto_hold_state(project, root, trail, sense):
    """An automatic hold is a budget boundary, not a permanent project state."""
    path = os.path.join(root, "auto-hold.json")
    try:
        with open(path, encoding="utf-8") as fh:
            resume_after = int(json.load(fh).get("resume_after", 0))
    except (OSError, ValueError, TypeError, AttributeError):
        resume_after = 0
    run = auto_hold_run(project, trail, sense, resume_after)
    return run if len(run) >= AUTO_HOLD_CYCLES else []


def idle_run(project, trail, sense):
    """Trailing ended cycles of any mode that changed no product file, back to the last product change or wake."""
    run = []
    cyc = cycles_of(trail)
    for n in sorted(cyc, reverse=True):
        notes = cyc[n]
        end = next((e for e in notes if e.get("kind") == "end"), None)
        if not end:
            continue
        if (end.get("status") or "").strip().lower().startswith("waiting"):
            break  # the loop waited, and the human changed something after it
        product = unknown = False
        for sha in {e["commit"] for e in notes if e.get("commit")}:
            files = commit_files(project, sha)
            if files is None:
                unknown = True
            elif any(not NOT_PRODUCT.search(f) and f not in sense for f in files):
                product = True
                break
        if product:
            break
        if not unknown:
            run.append(n)
    return run


def moved(progress):
    p = (progress or "").strip().lower()
    if p in ("", "none", "no progress", "-", "same"):
        return False
    if "->" in p:
        before, after = (x.strip() for x in p.split("->", 1))
        return before != after and after not in ("same", "")
    return True


def next_exhausted_step(trail, has_blocked, beyond_full=False):
    last = None
    for notes in cycles_of(trail).values():
        m = cycle_mode(notes)
        if m in ROTATION:
            last = (m, notes[0].get("cycle"))
    i = (ROTATION.index(last[0]) + 1) % len(ROTATION) if last else 0
    step = ROTATION[i]
    if step == "unblock" and not has_blocked:
        step = "beyond"
    if step == "beyond" and beyond_full:
        step = "coverage"  # the human has enough to judge; a new invention would only wait too
    return step, last


def paused(root):
    """The PAUSE file that stops this loop, or "". A lane (lanes.py add) also stops on its parent loop's PAUSE."""
    own = os.path.join(root, "PAUSE")
    if os.path.exists(own):
        return own
    try:
        with open(os.path.join(root, LANE), encoding="utf-8") as fh:
            parent = os.path.join(json.load(fh)["parent_root"], "PAUSE")
    except (OSError, ValueError, KeyError, TypeError):
        return ""  # a plain loop has no lane file
    return parent if os.path.exists(parent) else ""


def lanes_of(project, root):
    """(data root, lane.json) of each lane forked from this loop (lanes.py add): its worktree has a lane.json for root."""
    found = []
    for line in (git(project, "worktree", "list", "--porcelain") or "").splitlines():
        if not line.startswith("worktree "):
            continue
        lane_root = os.path.join(line[len("worktree "):], ".localdev", "awesomeness")
        try:
            with open(os.path.join(lane_root, LANE), encoding="utf-8") as fh:
                meta = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(meta, dict) and os.path.realpath(meta.get("parent_root", "")) == os.path.realpath(root):
            found.append((lane_root, meta))
    return found


def gitnexus_cmd():
    """The GitNexus CLI that the loop needs: AWESOMENESS_GITNEXUS (a path: a wrapper, or the tests' stand-in), else PATH."""
    return os.environ.get("AWESOMENESS_GITNEXUS") or shutil.which("gitnexus")


def index_optout(setup):
    """The journal Setup line `- GitNexus: none (<reason>)`: the one way a loop runs with no index. "" when absent."""
    cell = setup.get("GitNexus", "")
    return cell if norm(cell).startswith("none") else ""


def git_paths(project):
    """(top level, git dir, common dir) of a checkout, or None outside git."""
    out = git(project, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir")
    parts = (out or "").splitlines()
    return parts if len(parts) == 3 else None


def indexed_commit(top):
    try:
        with open(os.path.join(top, ".gitnexus", "gitnexus.json"), encoding="utf-8") as fh:
            return json.load(fh).get("lastCommit", "")
    except (OSError, ValueError, AttributeError):
        return ""


def ensure_index(project):
    """Index the checkout with GitNexus when its index is missing or behind HEAD. Returns "" or the error.

    Each checkout keeps its own index. A linked worktree registers as <main checkout>@<worktree>: under the main
    checkout's name, every lookup by that name fails (references/lanes.md, GitNexus)."""
    paths, exe = git_paths(project), gitnexus_cmd()
    if not paths:
        return ""  # not a git repository: nothing to index
    if not exe:
        return "gitnexus is not installed (npm i -g gitnexus)"
    top, gdir, common = paths
    head = (git(top, "rev-parse", "HEAD") or "").strip()
    if not head or indexed_commit(top) == head:
        return ""
    exclude = os.path.join(common, "info", "exclude")  # local to this clone, never committed
    try:
        have = open(exclude, encoding="utf-8").read().split() if os.path.exists(exclude) else []
        need = [p for p in (".gitnexus/", ".gitnexusrc", ".claude/skills/gitnexus/") if p not in have]
        if need:
            os.makedirs(os.path.dirname(exclude), exist_ok=True)
            with open(exclude, "a", encoding="utf-8") as fh:
                fh.write("\n# GitNexus index (awesomeness loop)\n" + "".join(p + "\n" for p in need))
    except OSError as e:
        return f"cannot write {exclude}: {e}"
    analyze = ["analyze", "--index-only", top]
    if gdir != common:
        analyze += ["--name", f"{os.path.basename(os.path.dirname(common))}@{os.path.basename(top)}"]

    def run(args):
        """"" when the command worked (an analyze must also reach HEAD), else (the error line, the full output)."""
        try:
            r = subprocess.run([exe, *args], cwd=top, capture_output=True, text=True, timeout=INDEX_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError) as e:
            return str(e), ""
        if r.returncode == 0 and (args[0] != "analyze" or indexed_commit(top) == head):
            return "", ""
        text = r.stderr + r.stdout
        lines_ = [l.strip() for l in text.splitlines() if l.strip() and not l.strip().startswith("at ")]
        first = next((l for l in lines_ if re.search(r"error|fail|already used", l, re.I)), lines_[-1] if lines_ else "no output")
        return f"exit {r.returncode}: {first[:200]}", text

    before = git(top, "status", "--porcelain")
    err, text = run(analyze)
    gone = re.search(r'Registry name "[^"]+" is already used by "([^"]+)"', text or "")
    if err and gone and not os.path.exists(gone.group(1)):  # a removed checkout kept its registry entry
        run(["remove", "--force", gone.group(1)])
        err, text = run(analyze)
    if err:
        err, text = run(analyze + ["--force"])  # rebuild the graph
    if err:
        run(["clean", "--force"])  # delete this checkout's index, then build it new
        err, text = run(analyze)
    if err:
        return f"gitnexus analyze failed: {err}"
    after = git(top, "status", "--porcelain")
    if after != before:
        new = sorted(set((after or "").splitlines()) - set((before or "").splitlines()))
        return f"gitnexus analyze changed the checkout: {'; '.join(new)[:200]}. Revert that, and keep --index-only"
    return ""


def index_now(project, root):
    """Bring the index to HEAD and record the result for the brief. Returns the line to print."""
    err = ensure_index(project)
    paths = git_paths(project)
    if not paths:
        return ""
    head = (git(paths[0], "rev-parse", "HEAD") or "").strip()
    try:
        with open(os.path.join(root, "index.json"), "w", encoding="utf-8") as fh:
            json.dump({"head": head, "error": err, "t": time.time()}, fh)
    except OSError:
        pass
    return f"INDEX-BROKEN: {err}" if err else f"INDEX: GitNexus has {paths[0]} at {head[:9]}."


def index_brief(project, root, setup):
    """(INDEX line, DO FIRST chore or None) for the brief. Reads files only: lock does the indexing."""
    reason = index_optout(setup)
    if reason:
        return f"INDEX: off ({reason[:120]}).", None
    paths = git_paths(project)
    if not paths:
        return "", None
    if not gitnexus_cmd():
        return ("INDEX: REQUIRED. gitnexus is not installed, so state.py lock refuses every cycle. Install it "
                "(npm i -g gitnexus), or write '- GitNexus: none (<reason>)' in the journal Setup."), None
    top = paths[0]
    head, have = (git(top, "rev-parse", "HEAD") or "").strip(), indexed_commit(top)
    try:
        with open(os.path.join(root, "index.json"), encoding="utf-8") as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        rec = {}
    if rec.get("error") and rec.get("head") == head:  # state.py index clears it
        return "", ("INDEX-BROKEN", f"INDEX-BROKEN: the GitNexus index of HEAD failed: {rec['error']}. Fix the "
                    "index before the item, then run state.py index until it prints INDEX. Do not work without it.")
    if have == head:
        return f"INDEX: fresh at HEAD. Pass repo: \"{top}\" to each GitNexus call of this cycle.", None
    return f"INDEX: {'behind HEAD' if have else 'missing'}. state.py lock reindexes it.", None


def mark_scope(pid, lock_path, checkout):
    """Tell the GitNexus scope hook (agentic-workflow-framework, hooks/gitnexus-scope.cjs) which checkout the cycle
    that holds lock_path works in, so that a GitNexus call with no repo reads that index. None removes the mark.
    The hook trusts a mark only while lock_path exists and names this agent pid."""
    if not pid:
        return
    folder = os.environ.get("GITNEXUS_SCOPE_DIR") or os.path.expanduser("~/.local/state/gitnexus-scope")
    path = os.path.join(folder, f"{pid}.json")
    try:
        with open(path, encoding="utf-8") as fh:
            marks = json.load(fh)
    except (OSError, ValueError):
        marks = {}
    if not isinstance(marks, dict):
        marks = {}
    if checkout:
        marks[os.path.abspath(lock_path)] = os.path.abspath(checkout)
    else:
        marks.pop(os.path.abspath(lock_path), None)
    try:
        os.makedirs(folder, exist_ok=True)
        if not marks:
            if os.path.exists(path):
                os.remove(path)
            return
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(marks, fh)
        os.replace(path + ".tmp", path)  # two lanes of one session write this file
    except OSError:
        pass  # the hook then fills no repo; the brief still names it


def commit_checkout(project, setup, sha):
    """The checkout whose HEAD is this commit: the loop's own, or a task worktree, in the project or an Other repo."""
    for repo in repos_of(project, setup):
        full = (git(repo, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}") or "").strip()
        if not full:
            continue
        if (git(repo, "rev-parse", "HEAD") or "").strip() == full:
            return repo
        tree = None
        for line in (git(repo, "worktree", "list", "--porcelain") or "").splitlines():
            if line.startswith("worktree "):
                tree = line[len("worktree "):]
            elif line == f"HEAD {full}":
                return tree
    return None


def index_after_commit(a, root, sha):
    """After a commit note: bring the index of the checkout that holds the commit to HEAD, so that the rest of the
    cycle finds its own new code. In pr-per-task mode that checkout is the task worktree."""
    jpath = os.path.join(a.project, a.journal)
    setup = md_setup(open(jpath, encoding="utf-8").read()) if os.path.isfile(jpath) else {}
    if index_optout(setup):
        return ""
    tree = commit_checkout(a.project, setup, sha)
    if not tree:
        return ""
    if os.path.realpath(tree) == os.path.realpath(a.project):
        return index_now(a.project, root)
    err = ensure_index(tree)
    if err:
        return f"INDEX-BROKEN: {tree}: {err}. Fix it before the next GitNexus call (state.py index --project {tree})."
    mark_scope(agent_pid(), os.path.join(root, "lock"), tree)
    return f"INDEX: GitNexus has {tree} at {sha[:9]}. Pass repo: \"{tree}\" for the code of this commit."


def read_trail(root):
    out = []
    path = os.path.join(root, TRAIL)
    if os.path.isfile(path):
        for line in open(path, encoding="utf-8"):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict):
                out.append(e)
    return out


def open_cycle(trail):
    """The last cycle that has a pick and no end, as (number, row, notes), or None."""
    cycles = {}
    for e in trail:
        cycles.setdefault(e.get("cycle", 0), []).append(e)
    for n in sorted(cycles, reverse=True):
        notes = cycles[n]
        kinds = {e.get("kind") for e in notes}
        if "pick" in kinds and "end" not in kinds:
            return n, notes[0].get("row", ""), notes
        if "end" in kinds:
            return None
    return None


def trail_counts(trail, open_rows):
    """From the trail: cycles per open row since its last step-back, and trailing no-progress ends."""
    ends = [e for e in trail if e.get("kind") == "end"]
    steps = {(e.get("cycle"), norm(e.get("row", ""))) for e in trail if e.get("kind") == "step-back"}
    out = {}
    for name in open_rows:
        n = no_prog = 0
        trailing = True
        for e in reversed(ends):
            if norm(e.get("row", "")) != name:
                continue
            if (e.get("cycle"), name) in steps:
                break
            n += 1
            if trailing and norm(e.get("progress", "")) in ("none", "no progress", "-", "same", ""):
                no_prog += 1
            else:
                trailing = False
        out[name] = (n, no_prog)
    return out


def short(e):
    bits = [e.get("kind", "?"), (e.get("text") or "")[:110]]
    if e.get("metrics"):
        bits.append(" ".join(f"{k}={v}" for k, v in e["metrics"].items())[:80])
    if e.get("files"):
        bits.append(", ".join(os.path.basename(f) for f in e["files"])[:80])
    for k in ("docs", "status", "progress", "achieved", "commit", "next"):
        if e.get(k):
            bits.append(f"{k}: {e[k]}"[:90])
    return " | ".join(b for b in bits if b)


def brief(a):
    jpath = os.path.join(a.project, a.journal)
    root = os.path.join(a.project, a.root)
    out = []
    stop = paused(root)
    if stop:
        where = "" if stop == os.path.join(root, "PAUSE") else f" Lane stopped by its parent loop: {stop}."
        out.append(f"PAUSED: the human paused the loop (state.py resume to continue).{where}")
    lock_line = lock_status(root, a.stale_min)
    if lock_line:
        out.append(lock_line)
    if not os.path.isfile(jpath):
        out.append(f"SIGNAL NO-JOURNAL: {a.journal} is missing. Run the Start steps in SKILL.md.")
        print("\n".join(out))
        return 0
    text = open(jpath, encoding="utf-8").read()
    tables = md_tables(text)
    setup = md_setup(text)
    gap = find(tables, "Gap matrix") or []
    log = find(tables, "Cycle log") or []
    blocked_tbl = find(tables, "Blocked") or []
    queue = find(tables, "Critic queue") or []
    verdicts = find(tables, "Pending verdicts") or []
    asks = find(tables, "Assumptions") or []
    senses = find(tables, "Senses") or []

    head = " | ".join(f"{k}: {setup[k]}" for k in ("Project", "Reference (current bar)", "Mode", "Branch") if setup.get(k))
    out.append(head[:400] or "(no Setup)")
    index_line, index_chore = index_brief(a.project, root, setup)
    if index_line:
        out.append(index_line)
    direction = section(text, "Direction")
    lines = [l for l in direction.splitlines() if l.strip() and not l.startswith(("The review", "A review", "Each cycle"))]
    if lines:
        out.append("DIRECTION (from the last sense-check review; it outranks quick wins):")
        out += ["  " + l[:200] for l in lines[:14]]
    else:
        out.append("DIRECTION: none yet. Write the product focus in the journal's Direction section (SKILL.md, Start step 3).")
    trail = read_trail(root)
    oc = open_cycle(trail)
    hold = auto_hold_state(a.project, root, trail, sense_paths(a.project, senses)) if not oc else []
    if not oc and not stop:
        goal = armed_goal(root, trail)
        out.append(f"ARMED: cycle {goal['cycle']} on '{goal['row']}' targets {goal['target']}; check: {goal['check']}"
                   if goal else "UNARMED: define --row, --target and --check with state.py arm before a new cycle.")
    if oc:
        n, row, notes = oc
        out.append(f"IN PROGRESS: cycle {n} on '{row}' has no end note. Continue it from its last note. "
                   f"Do not pick it again and do not redo a step that has a note.")
        out += ["  " + short(e) for e in notes[-14:]]
        if any(e.get("kind") == "blocked" for e in notes):
            gap_rows = find(tables, "Gap matrix") or []
            row_status = next((status_of(r) for r in gap_rows if norm(r.get("Item", "")) == norm(row)), "")
            if row_status == "blocked":
                out.append("END-BLOCKED-CYCLE: this cycle already recorded its blocker. Do not check the same "
                           "evidence again. Record `note end --status \"<before> -> blocked\" --progress none --achieved no --next "
                           "\"the missing evidence\"`, then unlock. The next cycle skips this parked row.")
    else:
        ends = [e for e in trail if e.get("kind") == "end"]
        if ends:
            last = ends[-1]
            out.append(f"NOW: last cycle {last.get('cycle')} on '{last.get('row', '')}' ended: {short(last)}")
        else:
            now = section(text, "Now")  # journals from before the trail
            if now:
                out.append("NOW:")
                out += ["  " + l for l in now.splitlines()[:25] if l.strip() and not l.startswith("The cycle that")]
    focus = norm(oc[1]) if oc else norm(next((e.get("row", "") for e in reversed(trail) if e.get("kind") == "end"), ""))
    reverts = [e for e in trail if e.get("kind") == "revert" and norm(e.get("row", "")) == focus][-6:]
    if reverts:
        out.append("DO NOT RETRY on this row (reverted before):")
        out += ["  - " + (e.get("text") or "")[:150] for e in reverts]

    by_status = {}
    for r in gap:
        by_status.setdefault(status_of(r), []).append(r)
    work = [r for r in gap if status_of(r) not in CLOSED | PARKED | QUEUED]
    queued = [r for r in gap if status_of(r) in QUEUED]
    parked = [r for r in gap if status_of(r) in PARKED]
    has_done_col = bool(gap) and "Done when" in gap[0]
    names = [norm(r.get("Item", "")) for r in work]
    from_log = stall_counts(log, names)  # journals from before the trail
    from_trail = trail_counts(trail, names)
    counts = {n: from_trail[n] if any(e.get("kind") == "end" and norm(e.get("row", "")) == n for e in trail)
              else from_log[n] for n in names}

    out.append(f"ROWS: {len(gap)} total, {len(work)} open, {len(queued)} queued, "
               f"{sum(len(by_status.get(s, [])) for s in CLOSED)} closed, {len(parked)} parked")
    for r in work[:12]:
        name = norm(r.get("Item", ""))
        n, _ = counts.get(name, (0, 0))
        dw = (r.get("Done when") or "").strip()
        out.append(f"  - {r.get('Item', '')[:70]} | {status_of(r) or 'unknown'} | cycles since step-back: {n}"
                   + (f" | done when: {dw[:90]}" if dw else ""))
    if len(work) > 12:
        out.append(f"  - ... {len(work) - 12} more open rows")
    if not trail:
        for r in log[-3:]:
            cells = " | ".join(v for v in r.values() if v)
            out.append(f"  log: {cells[:170]}")

    chores, items = [], []  # chores: small, done first in this cycle. items: decide this cycle's work.
    if index_chore:
        chores.append(index_chore)
    stale = [f"{k}: {v}" for k, v in setup.items() if re.search(r"drive\.sh|detach|scheduler", f"{k} {v}", re.I)]
    if stale:
        chores.append(("STALE-DRIVER", f"STALE-DRIVER: the journal says '{stale[0][:80]}'. The loop runs in the session "
                       "(SKILL.md, Start step 6). Delete that line. Do not start drive.sh."))
    stale_model = [f"{k}: {v}" for k, v in setup.items() if re.search(r"cycle model", k, re.I)]
    if stale_model:
        chores.append(("STALE-MODEL", f"STALE-MODEL: the journal says '{stale_model[0][:80]}'. Each cycle runs on the model "
                       "of the session that the human started (references/drivers.md, step 1). Delete that line."))
    open_verdicts = [v for v in verdicts if (v.get("Verdict") or "").strip() and not (v.get("Applied") or "").strip()]
    open_answers = [v for v in asks if (v.get("Verdict") or "").strip() and not (v.get("Applied") or "").strip()]
    if open_verdicts or open_answers:
        chores.append(("APPLY", f"APPLY: {len(open_verdicts)} verdict(s) and {len(open_answers)} answer(s) are written and not applied. Apply them. A keep verdict also adds a check that fails "
                       "if a later cycle changes the kept behavior."))
    dpath = os.path.join(a.project, os.path.dirname(a.journal), "awesomeness-loop-decisions.md")
    if os.path.isfile(dpath):
        entries = re.split(r"(?m)^### ", open(dpath, encoding="utf-8").read())[1:]
        def field(e, name):
            m = re.search(rf"(?m)^- {name}:[ \t]*(.*)$", e)
            return m.group(1).strip() if m else ""
        open_d = [e for e in entries if not field(e, "Answer")]
        unapplied = [e.splitlines()[0][:60] for e in entries if field(e, "Answer") and not field(e, "Applied")]
        if open_d:
            out.append(f"DECISIONS: {len(open_d)} open in {os.path.relpath(dpath, a.project)}. "
                       "The orchestrator asks them when the human comes back (references/decisions.md).")
        if unapplied:
            chores.append(("APPLY-DECISIONS", f"APPLY-DECISIONS: {len(unapplied)} answered and not applied "
                           f"({'; '.join(unapplied[:3])}). Apply each. When an answer picks one option over another, "
                           "add a check that passes on the chosen option and fails on the rejected one. "
                           "Then fill its Applied line with the commit and the check."))
    rpath = os.path.join(a.project, os.path.dirname(a.journal), DESIGN_RECORD)
    records = load_records(rpath)
    if records:
        states = {}
        for rec in records:
            states[rec.get("status") or "?"] = states.get(rec.get("status") or "?", 0) + 1
        groups = {}
        for rec in records:
            if rec.get("status") == "proposed":
                for g in validators(rec):
                    groups[g] = groups.get(g, 0) + 1
        conf = sum(1 for rec in records if rec.get("Kind", "").lower().startswith("configurable"))
        out.append(f"DESIGN RECORD: {len(records)} decision(s) ({', '.join(f'{n} {s}' for s, n in states.items())}; "
                   f"{conf} configurable). Proposed, by validator: "
                   f"{', '.join(f'{g} {n}' for g, n in sorted(groups.items(), key=lambda x: -x[1])) or 'none'}.")
    chores += design_chores(a, root, text, tables, setup, trail, records, rpath)
    blocked_names = {norm(r.get("Item", "")) for r in blocked_tbl}
    for r in gap:
        if norm(r.get("Item", "")) in blocked_names and status_of(r) not in PARKED:
            chores.append((f"MISMATCH:{norm(r.get('Item', ''))}", f"MISMATCH: '{r.get('Item', '')[:60]}' is in the Blocked table but its status is "
                           f"'{status_of(r)}'. Set blocked or held, or remove it from Blocked."))
    if gap and not has_done_col:
        chores.append(("NO-DONE-WHEN", "NO-DONE-WHEN: the gap matrix has no 'Done when' column. Add it, and fill it for each open row."))
    elif has_done_col:
        missing = [r.get("Item", "")[:40] for r in work if not (r.get("Done when") or "").strip()]
        if missing:
            chores.append(("NO-DONE-WHEN", f"NO-DONE-WHEN: {len(missing)} open row(s) have no 'Done when': {', '.join(missing[:4])}. Write it."))
    for r in queued:
        name = norm(r.get("Item", ""))
        cyc = cycles_of(trail)
        last_end = next((e for e in reversed(trail) if e.get("kind") == "end" and norm(e.get("row", "")) == name
                         and cycle_mode(cyc.get(e.get("cycle"), [])) != "critic"), None)
        if last_end and not moved(last_end.get("progress")):
            chores.append((f"QUEUED-NO-PROGRESS:{name}", f"QUEUED-NO-PROGRESS: '{r.get('Item', '')[:60]}' went to queued in cycle "
                           f"{last_end.get('cycle')} with no measured move ('{last_end.get('progress', 'none')}'). Set it back to "
                           "partial. A row waits for the critic only after its metric moved toward the reference."))
    acked = [str(e["drift"]).strip().lower() for e in trail if e.get("kind") == "ack" and e.get("drift")]
    drift = {}
    for sha, subject, f, n, code in sense_drift(a.project, sense_paths(a.project, senses), a.drift_depth):
        if any(sha.lower().startswith(x) or x.startswith(sha.lower()) for x in acked if len(x) >= 4):
            continue
        d = drift.setdefault(sha, [subject, [], 0, code])
        d[1].append(f)
        d[2] += n
    for sha, (subject, files_, n, code) in list(drift.items())[:4]:
        chores.append((f"SENSE-DRIFT:{sha[:7]}", f"SENSE-DRIFT: {sha[:7]} '{subject}' changes {n} check line(s) in {', '.join(files_)} "
                       f"together with {code} code file(s). Read the diff. If a check was loosened or turned to fit the output, restore "
                       f"it in its own commit. If it is right, record that: note ack --drift {sha[:7]} \"<why it is right>\"."))
    long_rows = [r for r in log if len(" | ".join(r.values())) > LOG_ROW_MAX]
    size = len(text.encode("utf-8"))
    if long_rows or len(log) > LOG_ROWS_MAX or size > JOURNAL_MAX:
        chores.append(("JOURNAL-LONG", f"JOURNAL-LONG: {size} bytes, {len(log)} log rows, {len(long_rows)} over {LOG_ROW_MAX} chars. "
                       f"The history lives in the trail. Move the cycle log out of the journal and keep the tables short."))
    # A low disk gets one cache pass, in the cycle whose lock claimed it. Later cycles get a note, not a chore:
    # a pass that cannot reach the limit must not use up every cycle (lesson 45).
    free_gb = disk_free_gb(a.project)
    disk_note = None
    episode = disk_episode(root, free_gb)
    # A runaway writer (a REPL with no stdin wrote 55 GB of tracebacks) fills the disk faster than any cache pass frees it.
    growing = growing_files([tempfile.gettempdir(), os.path.join(a.project, "Saved")]) \
        if free_gb is not None and free_gb < DISK_MIN_GB * 2 else []
    if growing:
        names = "; ".join(f"{p} ({gb:.1f} GB)" for p, gb in growing)
        chores.append(("DISK-RUNAWAY", f"DISK-RUNAWAY: {free_gb:.1f} GB free and a large file grew in the last "
                       f"{GROW_MIN} min: {names}. A cache pass does not stop it. Find the process that writes it. "
                       "If this loop or one of its runs started it, stop the process and delete the file. If the kill is "
                       "refused or you do not know the owner, write a decisions entry that names the process and the file, "
                       "and do not spawn a cycle until the human answers."))
    if free_gb is not None and free_gb < DISK_MIN_GB:
        this_cycle = oc[0] if oc else max([e.get("cycle", 0) for e in trail] or [0]) + 1
        in_pass = episode and episode["cycle"] == this_cycle and time.time() - episode["t"] < DISK_PASS_MIN * 60
        if not episode or in_pass:
            chores.append(("DISK-LOW", f"DISK-LOW: {free_gb:.1f} GB free, below {DISK_MIN_GB} GB. Builds and captures can fail with ENOSPC. "
                           "Do one pass, in this cycle only: delete caches that rebuild themselves (package manager, build and "
                           "tool caches). Do not delete user files, repos or downloads. Do not start a second pass. If the disk "
                           "is still below the limit after the pass, write one entry in the decisions file that names what the "
                           "human can delete (references/decisions.md). Then do the cycle's item."))
        else:
            disk_note = (f"DISK: {free_gb:.1f} GB free, below {DISK_MIN_GB} GB. Cycle {episode['cycle']} had the one cache pass "
                         f"for this ({episode.get('free_gb', '?')} GB free before it). Do not clean again: more space needs the "
                         "human. If the decisions file has no entry for it, write one. Keep builds and captures small, and do "
                         "the cycle's item.")

    cyc_all = cycles_of(trail)
    since_review = 0
    for n_ in sorted(cyc_all, reverse=True):
        notes_ = cyc_all[n_]
        if cycle_mode(notes_) == "review" and any(e.get("kind") == "end" for e in notes_):
            break
        if any(e.get("kind") == "end" for e in notes_):
            since_review += 1
    idle = idle_run(a.project, trail, sense_paths(a.project, senses)) if gap else []
    # A row that waits on the human never stops the loop while another row is open (decisions wait in their file).
    if len(idle) >= IDLE_CYCLES and not work and not queued:
        items.append(f"WAITING: cycles {min(idle)}-{max(idle)} ({len(idle)}) changed no product file "
                     "and no row is open. "
                     "This cycle builds nothing and does no review: write at most 5 verdicts and asks for the human, "
                     "most useful first, in the journal's 'Waiting on you' section (pick --mode waiting). "
                     "Commit it, and end with --status waiting. The orchestrator then runs `state.py wait` "
                     "(references/signals.md, WAITING).")
    if hold:
        rows = sorted({cyc_row for n_ in hold for cyc_row in [next((e.get("row") for e in cycles_of(trail)[n_]
                                                                    if e.get("kind") == "pick"), "")] if cyc_row})
        items.append(f"NO-PRODUCT: cycles {min(hold)}-{max(hold)} ({len(hold)}) committed no product change "
                     f"(rows: {', '.join(r[:40] for r in rows) or '?'}). Do not repeat that route. This cycle changes "
                     "the product on another open row, or steps back on the stalled row: split it, change the "
                     "approach, or set it blocked and write the choice in the decisions file. Never stop the loop "
                     "for a decision: the orchestrator asks it when the human comes back.")
    if since_review >= REVIEW_EVERY:
        items.append(f"REVIEW-DUE: {since_review} cycles since the last sense-check review. This cycle is the review "
                     "(pick --mode review). Follow references/review-prompt.md.")
    for r in work:
        name = norm(r.get("Item", ""))
        n, no_prog = counts.get(name, (0, 0))
        if n >= STALL_CYCLES or no_prog >= 2:
            why = f"{n} cycles since its last step-back" if n >= STALL_CYCLES else f"{no_prog} cycles in a row with no progress"
            items.append(f"STALL: '{r.get('Item', '')[:60]}' has {why}. This cycle is the step back "
                         "(pick --mode step-back; references/signals.md, Step back).")
    run = no_code_run(a.project, trail, sense_paths(a.project, senses))
    if len(run) >= NO_CODE_CYCLES:
        items.append(f"NO-CODE: cycles {', '.join(str(c) for c in sorted(run))} changed no product file and closed no row. This cycle "
                     "changes the product for an open row. If a measure cannot lead to a change, step back on that row.")
    if len(queue) >= 5 or (queued and not work):
        items.append(f"CRITIC-DUE: {max(len(queue), len(queued))} row(s) wait for the critic gate. Run one blind round now (pick --mode critic).")
    if gap and not work and not queued:
        has_blocked = any(status_of(r) == "blocked" for r in gap)
        unjudged = [v for v in verdicts if not (v.get("Verdict") or "").strip()]
        full = len(unjudged) >= VERDICT_CAP
        step, last = next_exhausted_step(trail, has_blocked, full)
        why = f"the last round, cycle {last[1]}, did {last[0]}" if last else "no round has run yet"
        if full:
            why += f"; beyond is skipped: {len(unjudged)} toggles wait for a verdict, the cap is {VERDICT_CAP}"
        items.append(f"EXHAUSTED: no open rows ({len(parked)} parked). Next step: {step.upper()} ({why}). "
                     f"Pick with --mode {step}. Each step gets one round, in turn: coverage, unblock, beyond "
                     "(references/signals.md, EXHAUSTED). Do not stop the loop.")

    # A chore that shows up in a second cycle is overdue. Track it by cycle number, not by brief call.
    cur = oc[0] if oc else max([e.get("cycle", 0) for e in trail] or [0]) + 1
    seen_path = os.path.join(root, "signals.json")
    try:
        seen = json.load(open(seen_path))
    except (OSError, ValueError):
        seen = {}
    if not isinstance(seen, dict):
        seen = {}
    fresh = {}
    for key, _ in chores:
        try:
            first, last_c = (int(x) for x in seen.get(key, (cur, cur)))
        except (TypeError, ValueError):
            first, last_c = cur, cur
        fresh[key] = (first if last_c >= cur - 1 else cur, cur)
    try:
        os.makedirs(root, exist_ok=True)
        json.dump(fresh, open(seen_path, "w"))
    except OSError:
        pass
    if disk_note:
        out.append(disk_note)
    if chores or items:
        out.append("SIGNALS:")
    else:
        out.append("SIGNALS: none")
    if chores:
        out.append("  DO FIRST (small chores, in this cycle, before the item):")
        for key, msg in chores:
            first = fresh[key][0]
            tag = f"[OVERDUE since cycle {first}] " if first < cur else ""
            out.append(f"    - {tag}{msg}")
    if items:
        out.append("  THIS CYCLE'S ITEM (the first line decides):")
        out += [f"    - {m}" for m in items]
    out.append(f"report: {os.path.join(a.root, 'report', 'index.html')}")
    print("\n".join(out))
    return 0


def note(a):
    root = os.path.join(a.project, a.root)
    os.makedirs(root, exist_ok=True)
    if not a.rest or a.rest[0] not in KINDS:
        print(f"note: give a KIND first, one of: {' '.join(KINDS)}")
        return 2
    kind, text = a.rest[0], " ".join(a.rest[1:]).strip()
    trail = read_trail(root)
    oc = open_cycle(trail)
    if kind == "pick":
        if paused(root):
            print("PAUSED: no new cycle starts until state.py resume.")
            return 4
        if oc:
            print(f"REFUSED: cycle {oc[0]} on '{oc[1]}' is still open. Continue it, or close it with "
                  f"`note end --status abandoned --progress none` and say why.")
            return 2
        goal = armed_goal(root, trail)
        if not goal and (a.mode or "gap") == "gap":
            jpath = os.path.join(a.project, a.journal)
            if os.path.isfile(jpath):
                with open(jpath, encoding="utf-8") as fh:
                    rows = find(md_tables(fh.read()), "Gap matrix") or []
                if any(norm(r.get("Item", "")) == norm(a.row) and status_of(r) in PARKED for r in rows):
                    print(f"REFUSED: '{a.row}' is parked. Select an open row.")
                    return 2
        if not goal:
            print("UNARMED: set this cycle's goal with state.py arm before the pick.")
            return 2
        if (a.row, a.mode or "gap", getattr(a, "target", None), getattr(a, "check", None)) != (
                goal["row"], goal["mode"], goal["target"], goal["check"]):
            print("REFUSED: the pick must use the row, mode, target and check armed before this cycle.")
            return 2
        if not a.row:
            print("REFUSED: a pick needs --row (the gap-matrix item).")
            return 2
        if (a.mode or "gap") == "gap":
            jpath = os.path.join(a.project, a.journal)
            if os.path.isfile(jpath):
                rows = find(md_tables(open(jpath, encoding="utf-8").read()), "Gap matrix") or []
                if any(norm(r.get("Item", "")) == norm(a.row) and status_of(r) in PARKED for r in rows):
                    print(f"REFUSED: '{a.row}' is parked. Select an open row, or use --mode unblock "
                          "after new evidence addresses its blocker.")
                    return 2
        if a.mode and a.mode not in MODES:
            print(f"REFUSED: --mode is one of {', '.join(MODES)}.")
            return 2
        if (a.mode or "gap") in NEEDS_WHY and not (a.why or "").strip():
            print('REFUSED: a pick needs --why: the effect that a user of this project will notice, and how it serves '
                  'the product focus in the journal\'s Direction section. If you cannot write it, pick another row, '
                  'or set this row held with "low value: <reason>".')
            return 2
        if not (getattr(a, "target", None) or "").strip() or not (getattr(a, "check", None) or "").strip():
            print("REFUSED: define this cycle's objective with --target and its acceptance check with --check "
                  "before the pick. Work cycles need a measurable product outcome, not a diagnostic as the goal; "
                  "review and step-back cycles need a concrete decision.")
            return 2
        cycle = max([e.get("cycle", 0) for e in trail] or [0]) + 1
        row = a.row
    elif kind == "ack":
        decision = getattr(a, "decision", None)
        if not (a.drift or decision) or not text:
            print('REFUSED: ack needs --drift <sha> or --decision <sha[,sha]>, and the reason, for example: '
                  'note ack --drift 13caac5 "the spec now adds stone", or '
                  'note ack --decision 9f2c1e0 "no new decision: moves the setting key, same default"')
            return 2
        if decision:
            shas = [s.strip().lower() for s in decision.split(",")]
            if not all(re.fullmatch(r"[0-9a-f]{7,40}", s) for s in shas) or len(shas) > ACK_MAX:
                print(f"REFUSED: --decision takes 1 to {ACK_MAX} commit shas (7 to 40 hex characters), comma-separated. "
                      "Acknowledge the commits that the brief lists, one reason each group.")
                return 2
            why = text[len(ACK_PREFIX):].strip() if text.lower().startswith(ACK_PREFIX) else ""
            if len(why) < ACK_MIN_WHY:
                print(f'REFUSED: the reason starts with "{ACK_PREFIX}" and says in {ACK_MIN_WHY} or more characters why the '
                      'commit changes no contract, for example: "no new decision: moves the setting key, same default".')
                return 2
        cycle = oc[0] if oc else max([e.get("cycle", 0) for e in trail] or [0])
        row = oc[1] if oc else ""
    else:
        if not oc:
            print("REFUSED: no open cycle. Start one with `note pick --row ROW \"the item\"`.")
            return 2
        cycle, row = oc[0], a.row or oc[1]
        docs = (getattr(a, "docs", None) or "").strip()
        if kind == "try" and re.fullmatch(r"(none)?\W*", docs, re.I) and not any(e.get("docs") for e in oc[2]):
            print('REFUSED: read the Context7 docs before the first try of a cycle, then record them: '
                  '--docs "<library ID>: <fact that the change uses>", or --docs "none: <why no external API is used>". '
                  'No Context7 tool: npx -y ctx7 library "<name>" "<question>" (references/helpers.md).')
            return 2
    if kind == "end" and oc and any(e.get("target") for e in oc[2]) and getattr(a, "achieved", None) not in ("yes", "no"):
        print("REFUSED: an armed cycle end needs --achieved yes|no from its stated acceptance check. "
              "A changed metric or a new probe is not proof that the goal was met.")
        return 2
    metrics = {}
    for m in a.metric or []:
        k, _, v = m.partition("=")
        try:
            v = float(v)
        except ValueError:
            pass
        metrics[k.strip()] = v
    if a.blocker and kind != "blocked":
        print("REFUSED: --blocker human is only valid on a blocked note.")
        return 2
    if kind in ("predict", "see") and "load1" not in metrics:  # a timing is valid only with its machine load (lesson 39)
        try:
            metrics["load1"] = round(os.getloadavg()[0], 1)
        except (OSError, AttributeError):  # Windows has no getloadavg
            pass
    if kind == "predict" and isinstance(metrics.get("load1"), float) and metrics["load1"] >= LOAD_MAX:
        print(f"LOAD {metrics['load1']} (>= {LOAD_MAX}): the timing counts: record the load next to it and do "
              f"not wait for a quiet window. Also give the cost row a count or a gate that the load does not change.")
    files =[os.path.abspath(os.path.join(a.project, f)) for f in (a.file or [])]
    entry = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "cycle": cycle, "row": row, "kind": kind}
    commit = a.commit
    if kind == "end" and not commit:  # the end note carries the cycle's last commit
        commit = next((e.get("commit") for e in reversed(oc[2]) if e.get("commit")), None)
    mode = a.mode if kind == "pick" else None  # without --mode, the pick text decides (cycle_mode)
    for k, v in (("text", text), ("files", files), ("metrics", metrics), ("commit", commit), ("mode", mode),
                 ("why", a.why if kind == "pick" else None),
                 ("target", getattr(a, "target", None) if kind == "pick" else None),
                 ("check", getattr(a, "check", None) if kind == "pick" else None),
                 ("blocker", a.blocker if kind == "blocked" else None),
                 ("drift", a.drift.strip().lower() if kind == "ack" and a.drift else None),
                 ("decision", ",".join(s.strip().lower() for s in a.decision.split(","))
                  if kind == "ack" and getattr(a, "decision", None) else None),
                 ("docs", (getattr(a, "docs", None) or "").strip()),
                 ("status", a.status), ("progress", a.progress), ("next", a.next),
                 ("achieved", getattr(a, "achieved", None) if kind == "end" else None)):
        if v:
            entry[k] = v
    with open(os.path.join(root, TRAIL), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    if kind == "pick":
        os.remove(os.path.join(root, "armed-goal.json"))
    lock_path = os.path.join(root, "lock")
    if os.path.exists(lock_path):  # each note is a heartbeat for the cycle lock
        try:
            held = json.load(open(lock_path))
            held["started"] = time.time()
            write_lock(lock_path, held)
        except (OSError, ValueError):
            pass
    try:
        import report
        report.build(root, os.path.join(a.project, a.journal), os.path.join(root, "report"))
        where = os.path.join(a.root, "report", "index.html")
    except Exception as exc:  # the note is written; a report failure must not lose it
        where = f"report not rebuilt ({exc.__class__.__name__}: {exc})"
    print(f"noted {kind} in cycle {cycle} ('{row}'). report: {where}")
    if kind == "commit" and re.fullmatch(r"[0-9a-f]{7,40}", str(commit or "").strip().lower()):
        advice = record_now(a, root, trail + [entry], str(commit).strip().lower())
        if advice:
            print(advice)
        line = index_after_commit(a, root, str(commit).strip().lower())
        if line:
            print(line)
    return 0


def load_records(rpath):
    if not os.path.isfile(rpath):
        return []
    with open(rpath, encoding="utf-8") as fh:
        return design_records(fh.read())


def record_now(a, root, trail, sha):
    """One line after a commit note: does this commit decide something with no record? The cycle that decided knows why."""
    jpath = os.path.join(a.project, a.journal)
    try:
        with open(jpath, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return ""
    tables, setup = md_tables(text), md_setup(text)
    rpath = os.path.join(a.project, os.path.dirname(a.journal), DESIGN_RECORD)
    index = commit_index(repos_of(a.project, setup), root, [sha])
    todo = unrecorded(a, tables, trail, load_records(rpath), rpath, index, [sha])
    if not todo:
        return ""
    return (f"RECORD-NOW: {sha[:9]} changes a contract surface ({', '.join(todo[0][2][:3])}) and no design record lists it. "
            f"You made this choice: write its record now, with the options you weighed "
            f"({os.path.relpath(rpath, a.project)}, references/design-record.md), or ack it if it decides nothing new.")


def lock_status(root, stale_min):
    """One LOCK line for the brief, so an orchestrator sees a busy loop before it spawns a cycle."""
    path = os.path.join(root, "lock")
    if not os.path.exists(path):
        return "LOCK: free."
    try:
        held = json.load(open(path))
    except (OSError, ValueError):
        return "LOCK: the lock file cannot be read. The next lock call replaces it."
    holder = held.get("agent_pid")
    age = (time.time() - float(held.get("started", 0))) / 60
    if holder and holder == agent_pid():
        return f"LOCK: held by this agent session (agent pid {holder}), renewed {age:.0f} min ago."
    if holder and not pid_alive(holder):
        return f"LOCK: left by agent pid {holder}, which has ended. The next lock call takes it over."
    if age >= stale_min:
        return f"LOCK: stale, no note for {age:.0f} min. The next lock call takes it over."
    return (f"LOCK: BUSY. Another live agent session (agent pid {holder or '?'}, {held.get('owner', '?')}) "
            f"holds it, renewed {age:.0f} min ago. Do not spawn a cycle: tell the human which session runs the loop.")


def disk_free_gb(project):
    try:
        return shutil.disk_usage(project).free / 2**30
    except OSError:
        return None


def growing_files(dirs, min_gb=GROW_MIN_GB, minutes=GROW_MIN, max_entries=200_000):
    """Files of at least min_gb changed in the last minutes, largest first. The walk stops after max_entries."""
    cutoff, seen, found = time.time() - minutes * 60, 0, []
    for top in dirs:
        for dirpath, _dirs, files in os.walk(top):
            for name in files:
                seen += 1
                if seen > max_entries:
                    return sorted(found, key=lambda f: -f[1])[:3]
                path = os.path.join(dirpath, name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if st.st_mtime >= cutoff and st.st_size >= min_gb * 2**30:
                    found.append((path, st.st_size / 2**30))
    return sorted(found, key=lambda f: -f[1])[:3]


def disk_episode(root, free_gb):
    """The low-disk episode on record, or None. Enough free space, or a record older than a day, ends it."""
    path = os.path.join(root, "disk-low.json")
    try:
        with open(path, encoding="utf-8") as fh:
            episode = json.load(fh)
        episode["cycle"], episode["t"] = int(episode["cycle"]), float(episode["t"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    old = time.time() - episode["t"] > DISK_EPISODE_H * 3600
    if old or (free_gb is not None and free_gb >= DISK_MIN_GB + DISK_CLEAR_GB):
        try:
            os.remove(path)
        except OSError:
            pass
        return None
    return episode


def claim_disk_pass(project, root, cycle):
    """Lock calls this. The first cycle that starts on a low disk gets the one cache pass of the episode.
    Only a cycle takes the lock, so a brief that the orchestrator or the human reads claims nothing."""
    free_gb = disk_free_gb(project)
    if free_gb is None or free_gb >= DISK_MIN_GB or disk_episode(root, free_gb):
        return
    try:
        with open(os.path.join(root, "disk-low.json"), "w", encoding="utf-8") as fh:
            json.dump({"cycle": cycle, "t": time.time(), "free_gb": round(free_gb, 1)}, fh)
    except OSError:
        pass


def armed_goal(root, trail):
    try:
        with open(os.path.join(root, "armed-goal.json"), encoding="utf-8") as fh:
            goal = json.load(fh)
    except (OSError, ValueError):
        return None
    next_cycle = max((e.get("cycle", 0) for e in trail), default=0) + 1
    return goal if goal.get("cycle") == next_cycle else None


def arm(a):
    root = os.path.join(a.project, a.root)
    os.makedirs(root, exist_ok=True)
    trail = read_trail(root)
    if open_cycle(trail) or os.path.exists(os.path.join(root, "lock")):
        print("REFUSED: finish the current cycle before arming another goal.")
        return 2
    if paused(root):
        print("REFUSED: the human paused the loop.")
        return 4
    lanes = [meta.get("lane", "?") for _, meta in lanes_of(a.project, root)]
    if lanes:
        print(f"REFUSED: this loop has lanes ({', '.join(lanes)}). A parent and its lanes do not run at the same "
              "time: arm a lane with lanes.py arm, or retire the lanes first (references/lanes.md).")
        return 2
    if a.mode and a.mode not in MODES:
        print(f"REFUSED: --mode is one of {', '.join(MODES)}.")
        return 2
    if not all((getattr(a, name, None) or "").strip() for name in ("row", "target", "check")):
        print("REFUSED: arm needs --row, --target and --check before a new cycle.")
        return 2
    goal = {"cycle": max((e.get("cycle", 0) for e in trail), default=0) + 1,
            "row": a.row, "target": a.target, "check": a.check, "mode": a.mode or "gap"}
    with open(os.path.join(root, "armed-goal.json"), "w", encoding="utf-8") as fh:
        json.dump(goal, fh)
    print(f"ARMED: cycle {goal['cycle']} on '{a.row}' targets {a.target}; check: {a.check}")
    print("SPAWN: one new general subagent with no model argument and no role that has its own model. "
          "The cycle runs on the model of this session, the one that the human chose.")
    return 0


def write_lock(path, held, new=False):
    """Put the complete lock file in place in one step, so that no reader finds it empty (an empty lock reads as stale).
    new: the caller saw no lock. False when another session made one in the meantime."""
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w") as fh:
        json.dump(held, fh)
    try:
        if new:
            try:
                os.link(tmp, path)  # fails when the file exists, where os.replace takes it over
            except FileExistsError:
                raise
            except OSError:  # a filesystem with no hard links (FAT, exFAT)
                with open(path, "x") as fh:
                    json.dump(held, fh)
            os.remove(tmp)
        else:
            os.replace(tmp, path)
    except FileExistsError:
        os.remove(tmp)
        return False
    return True


def lock(a):
    root = os.path.join(a.project, a.root)
    os.makedirs(root, exist_ok=True)
    if paused(root):
        print("PAUSED: the human paused the loop. This run does nothing.")
        return 4
    trail = read_trail(root)
    oc = open_cycle(trail)
    if not oc:
        if not armed_goal(root, trail):
            print("UNARMED: set a goal and a check with state.py arm before a new cycle.")
            return 4
    path = os.path.join(root, "lock")
    now = time.time()
    me = agent_pid()
    why = ""
    existed = os.path.exists(path)
    if existed:
        try:
            held = json.load(open(path))
        except (OSError, ValueError):
            held = {}
        age = (now - float(held.get("started", 0))) / 60
        holder = held.get("agent_pid")
        if me and holder == me:
            # Same agent session: this run after a context compaction, or an earlier cycle of this
            # session that ended without unlocking. The orchestrator runs one cycle at a time.
            why = " (taken back: this agent session already held it. If the brief shows a cycle IN PROGRESS, continue it)"
        elif holder and not pid_alive(holder):
            why = f" (taken over: the session that held it, agent pid {holder}, has ended)"
        elif age < a.stale_min:
            print(f"BUSY: another live agent session (agent pid {holder or '?'}, {held.get('owner', '?')}) holds the cycle "
                  f"lock, renewed {age:.0f} min ago. This run does nothing.")
            return 3
        else:
            why = f" (taken over: the lock had no note for {age:.0f} min)"
    jpath = os.path.join(a.project, a.journal)
    setup = md_setup(open(jpath, encoding="utf-8").read()) if os.path.isfile(jpath) else {}
    optout = index_optout(setup)
    if not optout and not gitnexus_cmd() and git_paths(a.project):
        print("REFUSED: the loop needs a GitNexus index, and gitnexus is not installed. Install it (npm i -g gitnexus), "
              "or write '- GitNexus: none (<reason>)' in the journal Setup.")
        return 2
    token = os.urandom(4).hex()
    if not write_lock(path, {"owner": a.owner, "token": token, "started": now, "agent_pid": me}, new=not existed):
        print("BUSY: another agent session took the cycle lock at the same moment. This run does nothing.")
        return 3
    claim_disk_pass(a.project, root, oc[0] if oc else max((e.get("cycle", 0) for e in trail), default=0) + 1)
    print(f"LOCKED token={token} (owner {a.owner}, agent pid {me}){why}. Unlock with: unlock --token {token}")
    line = "" if optout else index_now(a.project, root)
    if line:
        print(line)
        mark_scope(me, path, a.project)
    return 0


def unlock(a):
    path = os.path.join(a.project, a.root, "lock")
    if not os.path.exists(path):
        print("UNLOCKED (no lock was held)")
        return 0
    try:
        held = json.load(open(path))
    except (OSError, ValueError):
        held = {}
    if a.orphan:
        os.remove(path)
        mark_scope(held.get("agent_pid"), path, None)
        print(f"UNLOCKED: removed the lock of {held.get('owner', '?')}, a run that has ended.")
        return 0
    me = agent_pid()
    same_session = bool(me) and held.get("agent_pid") == me
    if held.get("token") and held.get("token") != a.token and not same_session:
        print(f"REFUSED: this lock belongs to {held.get('owner', '?')}. Only the run that took it unlocks it "
              f"(--token from its LOCKED line).")
        return 3
    os.remove(path)
    mark_scope(held.get("agent_pid") or me, path, None)
    print("UNLOCKED")
    return 0


def pause(a, on):
    root = os.path.join(a.project, a.root)
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, "PAUSE")
    if on:
        open(path, "w").write(time.strftime("%Y-%m-%d %H:%M\n"))
        print("PAUSED: every driver skips its cycles until state.py resume.")
        # A cycle that holds the lock still runs to its end; the human needs to know that before calling it a stop.
        print(lock_status(root, a.stale_min))
        for lane_root, meta in lanes_of(a.project, root):
            print(f"LANE {meta.get('lane', '?')}: {lock_status(lane_root, a.stale_min)}")
    else:
        if os.path.exists(path):
            os.remove(path)
        trail = read_trail(root)
        if not open_cycle(trail):
            last = max((e.get("cycle", 0) for e in trail if e.get("kind") == "end"), default=0)
            with open(os.path.join(root, "auto-hold.json"), "w", encoding="utf-8") as fh:
                json.dump({"resume_after": last}, fh)
        print("RESUMED: one new product-change attempt; prior trail kept.")
    return 0


def human_inputs(a):
    """What a human change touches: the journal, git HEAD, the working tree, the project's ledger cards."""
    parts = []
    jpath = os.path.join(a.project, a.journal)
    parts.append(open(jpath, "rb").read() if os.path.isfile(jpath) else b"")
    for cmd in (["rev-parse", "HEAD"], ["status", "--porcelain"]):
        try:
            r = subprocess.run(["git", "-C", a.project] + cmd, capture_output=True, timeout=30)
            parts.append(r.stdout)
        except (OSError, subprocess.SubprocessError):
            parts.append(b"?")
    cards = os.path.join(a.project, ".localdev", "workflow")
    for dirpath, _, names in os.walk(cards):
        for name in sorted(names):
            p = os.path.join(dirpath, name)
            try:
                st = os.stat(p)
                parts.append(f"{p}:{st.st_mtime_ns}:{st.st_size}".encode())
            except OSError:
                pass
    labels = ("the journal", "git HEAD", "the working tree", "the ledger cards")
    return dict(zip(labels, (parts[0], parts[1], parts[2], b"".join(parts[3:]))))


def wait(a):
    """Block, with no agent run, until a human changes the journal, the code or the cards."""
    before = human_inputs(a)
    limit = time.time() + a.max_hours * 3600 if a.max_hours > 0 else None
    print(f"WAITING: no cycle runs until a human changes {a.journal}, the code or the cards "
          f"(check every {a.poll:.0f}s). Answer in the journal's 'Waiting on you' section.", flush=True)
    while True:
        time.sleep(a.poll)
        now = human_inputs(a)
        changed = [k for k in now if now[k] != before[k]]
        if changed:
            print(f"WOKE: {', '.join(changed)} changed. Spawn the next cycle.")
            return 0
        if limit and time.time() >= limit:
            print(f"STILL WAITING after {a.max_hours:g} h. Run wait again.")
            return 5


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", nargs="?", default="brief", choices=["brief", "arm", "note", "lock", "unlock", "pause", "resume", "wait", "index"])
    ap.add_argument("rest", nargs="*", help="for note: KIND, then the text")
    ap.add_argument("--row")
    ap.add_argument("--file", action="append")
    ap.add_argument("--metric", action="append")
    ap.add_argument("--commit")
    ap.add_argument("--status")
    ap.add_argument("--progress")
    ap.add_argument("--next")
    ap.add_argument("--mode", help=f"for pick: {'|'.join(MODES)} (default gap)")
    ap.add_argument("--why", help="for pick: the effect a user of this project will notice (required for work modes)")
    ap.add_argument("--target", help="for a work pick: the measurable product change intended this cycle")
    ap.add_argument("--check", help="for a pick: the real-artifact acceptance check")
    ap.add_argument("--docs", help="for the first try of a cycle: the Context7 library ID and fact, or 'none: <reason>'")
    ap.add_argument("--achieved", choices=["yes", "no"], help="for end: whether the armed goal passed its check")
    ap.add_argument("--drift", help="for ack: the commit whose check change you reviewed")
    ap.add_argument("--decision", help="for ack: commit(s), comma-separated, that touch a contract surface and decide nothing new")
    ap.add_argument("--blocker", choices=["human"], help="for blocked: only a human verdict can unblock this row")
    ap.add_argument("--project", default=".")
    ap.add_argument("--journal", default="docs/awesomeness-loop.md")
    ap.add_argument("--root", default=".localdev/awesomeness")
    ap.add_argument("--owner", default=os.environ.get("AWESOME_OWNER", f"run-{os.getppid()}"))
    ap.add_argument("--stale-min", type=float, default=90, help="minutes with no note before a lock is stale")
    ap.add_argument("--token", help="for unlock: the token that lock printed")
    ap.add_argument("--orphan", action="store_true",
                    help="for unlock: remove a lock whose run has ended (the orchestrator uses it after a cycle subagent ends)")
    ap.add_argument("--drift-depth", type=int, default=4, help="commits to scan for sense drift (the last cycle)")
    ap.add_argument("--poll", type=float, default=60, help="for wait: seconds between two checks")
    ap.add_argument("--max-hours", type=float, default=0, help="for wait: give up after this many hours, exit 5 (0: never)")
    a = ap.parse_intermixed_args()
    a.project = os.path.abspath(a.project)
    if a.cmd == "brief":
        return brief(a)
    if a.cmd == "arm":
        return arm(a)
    if a.cmd == "note":
        return note(a)
    if a.cmd == "lock":
        return lock(a)
    if a.cmd == "unlock":
        return unlock(a)
    if a.cmd == "wait":
        return wait(a)
    if a.cmd == "index":
        root = os.path.join(a.project, a.root)
        os.makedirs(root, exist_ok=True)
        line = index_now(a.project, root) or "INDEX: not a git repository, nothing to index."
        print(line)
        return 1 if line.startswith("INDEX-BROKEN") else 0
    return pause(a, a.cmd == "pause")


if __name__ == "__main__":
    sys.exit(main())
