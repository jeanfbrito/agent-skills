#!/usr/bin/env python3
"""Find stuck workers and other faults of an Orca run, and name the action for each one. Run it at the start of each round.

Usage: health.py --run <run_id> [--kanban <folder>] [--limits codex=5,grok=10,claude=2] [--builders claude,codex,grok] [--disk C:=20,D:=40]
                [--state <file>] [--environment <env>] [--orca <command>] [--json]
                [--watch <seconds> --coordinator <terminal handle>]
Exit 0: no finding. Exit 1: one or more findings.   Self-check: health.py test

With --watch it does not stop. In each pass it reminds an idle worker of its open task, at most twice and 10 minutes
apart. It sends the other findings to the coordinator only when the coordinator is idle, so it never types into a turn.

It only reads. It keeps the first time it saw each finding in --state (default .localdev/workflow/health.json), and it
prints REPEAT when the same kind of fault started two or more times in 24 hours: make a permanent fix for it.
"""
import argparse
import concurrent.futures
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

PROMPT = re.compile(r'Do you want to|Do you trust|Enter to select|Esc to cancel|\(y/n\)|Allow once|Press enter to (?:confirm|continue)|Would you like to', re.I)
LIMIT = re.compile(r"hit your .{0,20}limit|usage limit|rate.?limit (?:exceeded|reached|hit)|you(?:.re| are) (?:being )?rate.?limited|out of credits|quota exceeded", re.I)
NET = re.compile(r'API Error.{0,40}(?:connection|lost|timed? ?out|overloaded|5\d\d)', re.I)
BUSY = re.compile(r'esc to interrupt|\[stop\]|…\s*\(\d')  # Claude and Codex spinners, the stop button of Grok
HOOK = re.compile(r'hook.{0,40}(?:failed|timed out)|Hook failed', re.I)
WAITS = re.compile(r'\bwait(?:ing)? for\b|\bwaits for\b|\besperando\b|\baguardando\b', re.I)
STATUS = re.compile(r'\$\d+\.\d\d|Review\s+Audit')  # Claude status bar lines, not a message
ERROR = re.compile(r'\b(LNK\d{4}|C\d{4}|MSB\d{4})\b')
ACTIVE = {'planning', 'building', 'reviewing', 'fixing', 'planejando', 'construindo', 'revisando', 'corrigindo'}  # shortcut: Portuguese names of an older board, remove after migration
DONE = {'ready', 'pronta'}
IDLE_MIN, FROZEN_MIN, CARD_MIN, LOST_MIN, REPEAT_H = 10, 20, 30, 10, 24
# QA folders and test logs. A rule in a brief did not stop these faults, because no single worker sees them:
# a test that failed in 55 of 55 runs went to each new QA worker as a "new" failure, and a copy stayed held for hours
# with no engine or build in it (measured 2026-12-17). The watch sees every run, so the check lives here.
QA_QUIET_MIN, QA_FREE_MIN, TEST_FAIL_RUNS, TEST_SHOW = 15, 10, 3, 6
TEST_RESULT = re.compile(rb'Test Completed\. Result=\{(\w+)\}[^\n]*?Path=\{([^}\r\n]+)\}')  # an Unreal automation log line
TEST_LOGS = ('Saved/Logs/*.log',)  # shortcut: the Unreal layout of a QA folder; add a pattern for another engine
TEST_LOGS_SKIP = {'headless_tests.log'}  # a copy of another log for people: it would count each run twice
KNOWN_TESTS = 'Scripts/known_flaky.txt'  # '<test path> <rule> <reason>' lines; a path covers the tests under it
# Lines of the QA block of references/specs.md. A QA brief without them was written again from memory and lost rules
# (2026-12-17: the first QA brief after the rule change had none of them).
QA_BLOCK_MARKS = ('Known tests:', 'report the copy free')
DONE_TASK = ('done', 'completed', 'failed', 'cancelled', 'canceled')
# Minutes, about twice the 90th percentile of each step in a 404-task run. QA workers are standing roles: no budget.
ESCALATE = 3  # failed reviews or QA runs after which the next fix or plan goes to the --escalate agent
BUDGET = {'plan': 40, 'review': 45, 'fix': 50, 'build': 75}
VERDICT = re.compile(r'\b(PASS|FIX|FAIL)\b')


def step_of(title):
    """The pipeline step of a task title such as '#5 plan review (Grok)'. The order of the tests matters."""
    t = (title or '').lower()
    if re.search(r'\bqa\b', t):
        return 'qa'
    if re.search(r'revis|review|confer|check|leitor|second|segunda', t):
        return 'plan-review' if re.search(r'plan', t) else 'review'
    if re.search(r'plan', t):
        return 'plan'
    if re.search(r'fix|corre', t):
        return 'fix'
    if re.search(r'constru|build', t):
        return 'build'
    return None


def agent_of(title):
    m = re.search(r'\((claude|codex|grok)\b', title or '', re.I)
    return m[1].lower() if m else None


def verdict_of(result):
    subject = result.get('subject', '') if isinstance(result, dict) else str(result or '')
    m = VERDICT.search(subject)
    return m[1] if m else None


def iso(s):
    """Orca and Backlog.md write UTC, with or without 'Z' ('2026-12-14 13:48:07')."""
    if not s:
        return 0
    d = datetime.fromisoformat(s.replace('Z', '+00:00'))
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def numbers(title):
    """Card numbers of a worker title: '#5 review', '#5 #6 ...'."""
    return re.findall(r'#(\d+)', title or '')


def last_lines(lines, n=14):
    return [l.rstrip() for l in lines if l.strip()][-n:]


def finding(kind, who, evidence, action, terminal=None):
    return dict(kind=kind, who=who, evidence=evidence[:220], action=action, key=f'{kind}:{who}', terminal=terminal)


def worker_findings(w, now):
    """Findings of one worker. w: agent, dispatch, task, title, open, quiet_s, screen (lines), requires_action."""
    out, tail = [], '\n'.join(last_lines(w['screen']))
    who = f"{w['agent']} {w['title'] or w['task']}"
    show = f"orca orchestration worker-show --dispatch {w['dispatch']}"
    if w.get('requires_action') or PROMPT.search(tail):
        out.append(finding('question', who, (PROMPT.search(tail) or [''])[0] or 'Orca: requiresAction',
                           f'Run `{show}`. Answer with the command of its escalation, or set the card to Waiting for you.'))
    if LIMIT.search(re.sub(r'(?m)^.*\bTip:.*$', '', tail)):
        out.append(finding('limit', who, LIMIT.search(tail)[0], 'Halve the slots of this agent and write it in the run notes. Give its open tasks to another agent.'))
    busy = bool(BUSY.search(tail))
    if NET.search(tail) and not busy:
        out.append(finding('network', who, NET.search(tail)[0], 'Send "continue" to the terminal. If it fails again, stop the worker and start the task again.'))
    hooks = len(HOOK.findall('\n'.join(w['screen'])))
    if hooks >= 3:
        out.append(finding('hooks', who, f'{hooks} hook failures on the screen',
                           'Measure the hooks (grok_hooks.py for Grok) and follow "Hooks of a Grok worker" in workers.md.'))
    q = w['quiet_s'] / 60
    if w['open'] and not busy and q >= IDLE_MIN and not out:
        said = next((l.strip(' ●•✻') for l in reversed(last_lines(w['screen'], 40)) if re.match(r'\s*[●•]\s', l) and not STATUS.search(l)), '')
        why = 'waits for another worker' if WAITS.search(said) else 'stopped with its task open'
        out.append(finding('idle', who, f'{why}, {q:.0f} min: {said}',
                           'Read its last message. If it waits for another worker, give it work that it can stop, such as a review. '
                           'If it finished, read the result and start the next step. If it asks something, answer it.', w.get('terminal')))
    elif w['open'] and busy and q >= FROZEN_MIN:
        out.append(finding('frozen', who, f'the screen did not change for {q:.0f} min', f'Follow "A silent worker" in workers.md, starting with `{show}`.'))
    return out


def untrusted_findings(folders, trusted, agent='grok'):
    """A worker folder that the agent does not trust. Grok stops there on "Do you trust this directory?" and never
    becomes a worker, so no screen check can see it: check the folder before the worker starts."""
    out = []
    for f in sorted(set(folders)):
        n = f.replace('/', chr(92)).rstrip(chr(92))
        if not any(n.lower() == t.lower() or n.lower().startswith(t.lower().rstrip(chr(92)) + chr(92)) for t in trusted):
            out.append(finding('untrusted', f'{agent} {f}', 'the folder is not in the trust file',
                               f'Add the folder, or its parent, to the {agent} trust file before a worker starts there. '
                               f'A worker in an untrusted folder waits on a prompt and never appears in the worker list.'))
    return out


def read_trusted(path):
    """The folder names of a grok trusted_folders.toml. Missing file: no folder is trusted."""
    try:
        text = pathlib.Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return []
    return [m[1] for m in re.findall(r"\[folders\.(['\"])(.+?)\1\]", text)]


def read_known(path):
    """{test path: rule} of a known-tests file. Missing file: {}."""
    try:
        lines = pathlib.Path(path).read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return {}
    return {p[0]: p[1] for p in (l.split('#', 1)[0].split() for l in lines if not l.lstrip().startswith('#')) if len(p) >= 2}


def known_rule(test, known):
    """The rule of the longest known path that is the test or a parent of it ('A.B' covers 'A.B.c', not 'A.Bc')."""
    hits = [p for p in known if test == p or test.startswith(p + '.')]
    return known[max(hits, key=len)] if hits else None


def scan_test_logs(folders, cache, now):
    """Read the test results of each log in the QA folders from the last REPEAT_H hours. A log is read again only when
    its size or time changed. cache: {file: {t, size, res: {test: 'F' or 'P'}}}, changed in place.
    Returns {test: [failed runs, runs, newest file]}; one log is one run, a rerun alone is a second run."""
    seen = set()
    for folder in folders:
        for pattern in TEST_LOGS:
            for p in pathlib.Path(folder).glob(pattern):
                if p.name in TEST_LOGS_SKIP:
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                if now - st.st_mtime > REPEAT_H * 3600:
                    continue
                key = str(p)
                seen.add(key)
                old = cache.get(key)
                if old and old['t'] == st.st_mtime and old['size'] == st.st_size:
                    continue
                res = {}
                try:
                    for result, test in TEST_RESULT.findall(p.read_bytes()):
                        t = test.decode('utf-8', 'replace')
                        res[t] = 'F' if result != b'Success' or res.get(t) == 'F' else 'P'
                except OSError:
                    continue
                cache[key] = dict(t=st.st_mtime, size=st.st_size, res=res)
    for key in [k for k in cache if k not in seen]:
        del cache[key]
    stats = {}
    for key, v in sorted(cache.items(), key=lambda kv: kv[1]['t']):
        for t, r in v['res'].items():
            s = stats.setdefault(t, [0, 0, ''])
            s[0] += r == 'F'
            s[1] += 1
            s[2] = pathlib.Path(key).name
    return stats


def test_findings(stats, known, known_file=KNOWN_TESTS):
    """A test that failed in TEST_FAIL_RUNS or more runs and is not in the known file is a fault, not noise: each new QA
    worker reruns it and reports it as new. A known-fail or open-row test that now only passes should leave the file."""
    out = []
    bad = sorted(((s[0], s[1], t, s[2]) for t, s in stats.items() if s[0] >= TEST_FAIL_RUNS and not known_rule(t, known)), reverse=True)
    for fails, runs, t, last in bad[:TEST_SHOW]:
        out.append(finding('repeat-test-fail', t, f'failed in {fails} of {runs} runs in {REPEAT_H} h (newest: {last})',
                           f'It is a fault, not noise. Add it to {known_file} with the card that owns its fix (rule known-fail), '
                           'or fix it now. Until then no QA run reruns it and no QA verdict counts it as a new failure.'))
    if len(bad) > TEST_SHOW:
        out.append(finding('repeat-test-fail', f'{len(bad) - TEST_SHOW} more tests', ', '.join(t for _, _, t, _ in bad[TEST_SHOW:TEST_SHOW + 8]),
                           f'The same action for each: add it to {known_file} with its card, or fix it.'))
    healed = []  # a line is healed when every test under it passed in every run: one variant that passes is not enough
    for entry, rule in known.items():
        under = [s for t, s in stats.items() if t == entry or t.startswith(entry + '.')]
        if rule in ('known-fail', 'open-row') and under and sum(s[1] for s in under) >= TEST_FAIL_RUNS and not sum(s[0] for s in under):
            healed.append(entry)
    if healed:
        out.append(finding('known-test-passes', f'{len(healed)} lines', ', '.join(sorted(healed)[:8]),
                           f'Every test under each line passed in every run of the last {REPEAT_H} h. Remove the line from {known_file}, so a new failure counts again.'))
    return out


def process_lines():
    """The command line of each process, lowercase, with '/' for '\\'. An error gives []: no process names a folder."""
    if os.name == 'nt':
        cmd = ['powershell', '-NoProfile', '-Command', 'Get-CimInstance Win32_Process | ForEach-Object CommandLine']
    else:
        cmd = ['ps', '-eo', 'args=']
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [l.strip().lower().replace('\\', '/') for l in out.splitlines() if l.strip()]


def folder_busy(folder, lines):
    """True when a process names the folder in its command line: an engine, a build, a test runner or a script there."""
    f = re.escape(folder.lower().replace('\\', '/').rstrip('/'))
    return any(re.search(f + r'(?![\w-])', l) for l in lines)


def qa_findings(workers, folders, lines, cards, state, now):
    """A QA folder held by a worker with nothing running in it, and a free QA folder while cards wait for QA.
    state keys: quiet, free ({folder: first time seen}); proof_since (the time this check was installed)."""
    out, quiet, free = [], state.setdefault('quiet', {}), state.setdefault('free', {})
    since = state.setdefault('proof_since', now)
    norm = lambda p: p.lower().replace('\\', '/').rstrip('/')
    busy_cards = {n for w in workers for n in numbers(w['title'])}
    waiting = sorted((n for n, c in cards.items() if n not in busy_cards and c['status'] not in DONE | {'blocked', 'done'}
                      and re.search(r'\bQA\b', c.get('missing', ''))), key=int)
    for folder in folders:
        held = [w for w in workers if w['open'] and norm(w.get('folder', '')) == norm(folder)]
        running = folder_busy(folder, lines)
        if held and not running:
            q = (now - quiet.setdefault(folder, now)) / 60
            if q >= QA_QUIET_MIN:
                who = ', '.join(w['title'] or w['task'] for w in held)
                out.append(finding('qa-copy-held', folder, f'{who} holds it, and no engine, build or test ran there for {q:.0f} min',
                                   'Tell the worker: copy the logs and outputs it needs out of the folder, report that the copy is free, '
                                   'and do the analysis and the report outside it. Then start the next QA job in the folder.',
                                   held[0].get('terminal')))
        else:
            quiet.pop(folder, None)
        if not held and not running and waiting:
            q = (now - free.setdefault(folder, now)) / 60
            if q >= QA_FREE_MIN:
                out.append(finding('qa-copy-free', folder, f'free for {q:.0f} min while cards wait for QA: ' + ', '.join(waiting[:8]),
                                   'Start the next QA job in this folder now.'))
        else:
            free.pop(folder, None)
    for w in workers:
        if w['open'] and step_of(w['title']) == 'qa' and iso(w.get('created') or '') > since:
            for n in numbers(w['title']):
                if n in cards and not cards[n].get('proof'):
                    out.append(finding('qa-no-proof', f'card {n}', f'{w["title"]} started, and the card has no "Lane proof:" line',
                                       f'Before the next QA of card {n}: its builder runs the new or changed check once in the lane, '
                                       'shows that it reaches the measured part and fails on the base for the reason the card names, and '
                                       'writes "Lane proof: <log> <what it showed>" in the card. A QA run that ends INCOMPLETE, on a '
                                       'timeout or on a setup that never reached the measured part goes back to the builder as a test fault.'))
    return out


def brief_findings(workers, qa, fetch):
    """A QA worker whose brief lacks the lines of the QA block. Each brief is read once (qa['briefs'] keeps the result).
    fetch(dispatch) returns the brief text. Only workers that started after the check was installed (qa['proof_since'])."""
    out, seen = [], qa.setdefault('briefs', {})
    live = {w['dispatch'] for w in workers}
    for k in [k for k in seen if k not in live]:
        del seen[k]
    for w in workers:
        if not (w['open'] and step_of(w['title']) == 'qa' and iso(w.get('created') or '') > qa.get('proof_since', float('inf'))):
            continue
        if w['dispatch'] not in seen:
            try:
                text = fetch(w['dispatch'])
            except Exception:
                continue  # read it again next pass
            seen[w['dispatch']] = [m for m in QA_BLOCK_MARKS if m not in text]
        if seen[w['dispatch']]:
            out.append(finding('qa-brief-rules', w['title'] or w['dispatch'], 'its brief lacks: ' + '; '.join(seen[w['dispatch']]),
                               'Send the worker the QA block of references/specs.md now, and copy that block word for word into '
                               'every next QA brief. A rule written again from memory loses parts.', w.get('terminal')))
    return out


def run_findings(workers, tasks, cards, limits, now, builders=('codex', 'grok'), escalate='claude'):
    """Findings that need more than one worker: free slots, shared errors, cards with no worker, lost results, review loops."""
    tasks = list(tasks)
    tasks_by_id = {t['id']: t for t in tasks}
    out = []
    count = {}
    for w in workers:
        count[w['agent']] = count.get(w['agent'], 0) + 1
    for agent, limit in limits.items():
        if count.get(agent, 0) < limit:
            out.append(finding('free-slot', agent, f'{count.get(agent, 0)} of {limit} slots in use',
                               f'Start {limit - count.get(agent, 0)} {agent} workers on the next ready cards: backlog task list -s "To do" --ready --plain.'))
    live = {w.get('task') for w in workers}
    for t in tasks:
        started = iso(t.get('created_at'))
        if t.get('status') == 'dispatched' and t['id'] not in live and started and (now - started) / 60 >= LOST_MIN:
            out.append(finding('no-worker', t.get('task_title') or t['id'],
                               f'dispatched {(now - started) / 60:.0f} min ago, still no worker',
                               'The agent stopped before it registered: an untrusted folder, a login, or a crash. '
                               'Read its terminal, fix the cause, and dispatch it again.'))
    seen = {}
    for w in workers:
        for code in {m for l in w['screen'] if re.search(r'(?i)error', l) for m in ERROR.findall(l)}:
            seen.setdefault(code, []).append(w['title'] or w['task'])
    for code, who in seen.items():
        if len(who) >= 2:
            out.append(finding('shared-error', code, f'{code} in {len(who)} workers: {", ".join(who)}',
                               'Find the cause that the lanes share. Write a check that finds it and run it on every lane. See "Do not wait on a fault" in review.md.'))
    busy_cards = {n for w in workers for n in numbers(w['title'])}
    for w in workers:
        t = tasks_by_id.get(w['task'], {})
        step = step_of(w['title'])
        m = re.search(r'(?i)time budget:\s*(\d+)', t.get('spec') or '')
        budget = int(m[1]) if m else BUDGET.get(step)
        took = (now - iso(t.get('created_at'))) / 60 if t.get('created_at') else 0
        if w['open'] and budget and took > budget:
            out.append(finding('over-budget', f"{w['agent']} {w['title']}", f'{took:.0f} min, budget {budget} min',
                               'Send the stop order: commit what passes its checks, report the rest as partial, then stop. '
                               'Give the rest to a new worker with a smaller brief.', w.get('terminal')))
    # A worker with no card number in its title, such as 'QA-A (provas)', covers each card whose situation names it.
    names = {re.split(r'\s+\(', w['title'])[0].strip() for w in workers if w['title'] and not numbers(w['title'])}
    busy_cards |= {n for n, c in cards.items() if any(len(x) >= 3 and x in c.get('situation', '') for x in names)}
    lost = set()
    for t in tasks:
        for n in numbers(t.get('task_title')):
            c = cards.get(n)
            done = iso(t.get('completed_at'))
            if c and done and n not in busy_cards and not c.get('hold') and not c.get('archived') and done - c['updated'] > LOST_MIN * 60 and now - done > LOST_MIN * 60 and c['status'] not in DONE:
                lost.add(n)
                out.append(finding('lost-result', f'card {n}', f'{t["task_title"]} finished {int((now - done) // 60)} min ago, after the last change of the card',
                                   f'Read the result of {t["id"]} (task-list --full) and start the next step of card {n}.'))
    for n, c in cards.items():
        if c['status'] in DONE and re.match(r'(?i)merged\b', c.get('situation', '')) and now - c['updated'] > CARD_MIN * 60:
            out.append(finding('archive', f'card {n}', 'merged and still on the board',
                               f'When its post-merge checks pass, archive it: backlog task archive <prefix>-{n}. A merged card left in Ready looks like open work.'))
        if c['status'] in ACTIVE and n not in busy_cards and n not in lost and now - c['updated'] > CARD_MIN * 60:
            out.append(finding('orphan-card', f'card {n}', f'{c["status"]} with no worker for {int((now - c["updated"]) // 60)} min',
                               f'Start the next step of card {n}, or move it to the status that is true.'))
        fails = re.findall(r'\b(FIX|FAIL|PASS)\b', c.get('review', ''))
        if c['status'] in ACTIVE and fails.count('FIX') + fails.count('FAIL') >= 3 and fails[-1] != 'PASS':
            out.append(finding('review-loop', f'card {n}', f'{fails.count("FIX") + fails.count("FAIL")} failed reviews',
                               f'Give the next fix to {escalate} (the strongest model) in a new session, with the findings of every failed round. A card that it also fails twice goes to Blocked, with one line on what would unblock it.'))
    steps = next_steps(cards, tasks, workers, limits, builders, busy=busy_cards, escalate=escalate) if cards else []
    planned = {x['card'] for x in steps}
    out = [f for f in out if not (f['kind'] in ('lost-result', 'orphan-card') and f['who'].removeprefix('card ') in planned)]
    for x in steps:
        what = {'qa': 'Move it to Ready, so QA takes it.', 'merge': 'Merge it with the procedure of the profile.'}.get(
            x['step'], f"Start the {x['step']} step with {x['agent']}." if x['agent'] else f"Start the {x['step']} step when a slot is free.")
        out.append(dict(finding('next-step', f"card {x['card']}", x['why'], what), step=x['step'], agent=x['agent'], nth=x.get('nth', 0)))
    return out


NEXT = {('plan', None): 'plan-review', ('plan', 'PASS'): 'plan-review', ('plan-review', 'PASS'): 'build',
        ('plan-review', 'FIX'): 'plan', ('plan-review', 'FAIL'): 'plan', ('build', None): 'review', ('build', 'PASS'): 'review',
        ('fix', None): 'review', ('fix', 'PASS'): 'review', ('review', 'PASS'): 'review', ('review', 'FIX'): 'fix',
        ('review', 'FAIL'): 'fix', ('qa', 'PASS'): 'merge', ('qa', 'FAIL'): 'fix', ('qa', 'FIX'): 'fix'}
OPEN_STATUS = ACTIVE | {'to do', 'a fazer'}


def next_steps(cards, tasks, workers, limits, builders=('codex', 'grok'), reviews=2, busy=None, escalate='claude'):
    """Stage 1 dispatcher, advice only. For each card, the next pipeline steps and a free agent for each.

    Rules (after orca-ensemble's dispatchPlan): a card is ready when its dependencies are Ready; a reviewer is never an
    agent that wrote the plan or the code it reviews; a build or fix waits while another open build or fix holds one of
    its files; a lane needs `reviews` PASS reviews after its last build or fix, one with `Risk: low` on its card. The
    reviews run side by side, and a lane with a `Lane proof:` line gets QA beside them on the same commit: on
    2026-12-18 the QA copies stood free for 9.8 of 11 hours while cards waited for reviews in a row. A merge needs the
    reviews and a QA PASS after the last build or fix, and stays with the coordinator. Returns a list of dicts: card,
    step, agent, why."""
    free = {a: limits.get(a, 0) - sum(w['agent'] == a for w in workers) for a in limits}
    busy = set(busy or ()) | {n for w in workers for n in numbers(w['title'])}  # also cards that a QA worker covers
    held = {f for n in busy if n in cards for w in workers if n in numbers(w['title']) and step_of(w['title']) in ('build', 'fix')
            for f in cards[n].get('files', ())}
    running = {}
    for w in workers:
        for n in numbers(w['title']):
            running.setdefault(n, []).append(step_of(w['title']))
    done = [t for t in tasks if t.get('completed_at')]
    out = []
    for n, c in sorted(cards.items(), key=lambda kv: int(kv[0])):
        if c['status'] not in OPEN_STATUS or c.get('hold'):
            continue
        side = running.get(n, [])
        if n in busy and not (side and set(side) <= {'review', 'qa'}):
            continue  # a plan, build or fix holds the card, or a worker whose title names no step
        need = 1 if c.get('risk') == 'low' else reviews
        hist = sorted((t for t in done if n in numbers(t.get('task_title')) and step_of(t.get('task_title'))),
                      key=lambda t: iso(t['completed_at']))
        passed = []
        if not hist:
            if not side and c['status'] in ('to do', 'a fazer') and all(cards.get(d, {}).get('status') in DONE for d in c.get('deps', ())):
                step, why, authors, reviewed = 'plan', 'no task yet, dependencies are Ready', set(), set()
            else:
                continue
            steps = [step]
        else:
            last = hist[-1]
            ls, lv = step_of(last['task_title']), verdict_of(last.get('result'))
            step = NEXT.get((ls, lv))
            if not step:
                continue
            why = f"{last['task_title']} ended {lv or 'without a verdict'} ({last['id']})"
            since = [t for t in hist if step_of(t['task_title']) in ('build', 'fix')]
            authors = {agent_of(t['task_title']) for t in hist if step_of(t['task_title']) in ('plan', 'build', 'fix')} - {None}
            after = [t for t in hist if not since or iso(t['completed_at']) > iso(since[-1]['completed_at'])]
            passed = [agent_of(t['task_title']) for t in after if step_of(t['task_title']) == 'review' and verdict_of(t.get('result')) == 'PASS']
            passed = [x for x in passed if x]  # a title with no agent, such as a send-back fix that names a review, is no reviewer
            reviewed = set(passed)
            qa_ok = any(step_of(t['task_title']) == 'qa' and verdict_of(t.get('result')) == 'PASS' for t in after)
            runs = [t for t in after if step_of(t['task_title']) == 'qa' and verdict_of(t.get('result'))][-1:]  # a QA rerun replaces its verdict
            bad = [t for t in after if step_of(t['task_title']) == 'review'] + runs
            bad = [t for t in bad if verdict_of(t.get('result')) in ('FIX', 'FAIL')]
            if bad and step != 'fix':  # side by side, a PASS can end after a FIX and must not hide it
                step, why = 'fix', f"{bad[-1]['task_title']} ended {verdict_of(bad[-1].get('result'))} ({bad[-1]['id']}), and no fix followed it"
            elif step == 'review' and ls == 'fix' and re.search(r'(?i)\bqa\b|integra', last['task_title'] + ' ' + c.get('situation', '')):
                step = 'qa'  # a fix for a QA failure goes back to QA
            elif step in ('review', 'merge'):
                if len(passed) >= need:  # tasks, not agents: a second session of the same model counts
                    step = 'merge' if qa_ok else 'qa'
                else:
                    step = 'review'  # a QA PASS does not replace a review
            if step == 'review':
                steps = ['review'] * max(0, need - len(passed) - side.count('review'))
                if c.get('proof') and not qa_ok and 'qa' not in side:
                    steps.append('qa')
                    why += '; the lane has its proof, so QA runs beside the reviews on the same commit'
            elif step == 'qa':
                steps = [] if 'qa' in side else ['qa']
            else:
                steps = [] if side else [step]  # a merge, plan or fix waits for the workers that still run
        for i, step in enumerate(steps):
            if step in ('qa', 'merge'):
                out.append(dict(card=n, step=step, agent=None, why=why))
                continue
            if step in ('build', 'fix') and held & set(c.get('files', ())):
                out.append(dict(card=n, step=step, agent=None, why=why + '; waits: an open build holds ' + ', '.join(sorted(held & set(c['files'])))))
                continue
            pool = [a for a in builders if free.get(a, 0) > 0]
            note = ''
            if step in ('review', 'plan-review'):
                pool.sort(key=lambda a: 2 if a in authors else 1 if a in reviewed else 0)  # the author's model comes last
                if pool and (pool[0] in authors or pool[0] in reviewed):
                    note = f'; {pool[0]} wrote it, so use a new {pool[0]} session'
            failed = sum(verdict_of(t.get('result')) in ('FIX', 'FAIL') for t in hist)
            if step in ('fix', 'plan') and failed >= ESCALATE:
                out.append(dict(card=n, step=step, agent=escalate, why=why + f'; {failed} failed rounds, so {escalate} takes it (an extra worker if no slot)'))
                continue
            if step in ('fix', 'plan'):
                pool.sort(key=lambda a: a not in authors)  # the author fixes its own code or plan first
            if pool:
                free[pool[0]] -= 1
                reviewed.add(pool[0])  # the next review of this pass goes to another agent first
            nth = len(passed) + side.count('review') + i if step == 'review' else 0  # which review of the lane this is
            out.append(dict(card=n, step=step, agent=pool[0] if pool else None, why=why + note + ('' if pool else '; no free slot for it'), nth=nth))
    return out

def remember(state, found, now):
    """Add 'minutes' to each finding, move the findings that ended to the history and mark repeats. Returns the new state."""
    cur, hist = state.get('current', {}), [h for h in state.get('history', []) if now - h['first'] < REPEAT_H * 3600]
    for k, v in cur.items():
        if k not in {f['key'] for f in found}:
            hist.append(dict(key=k, kind=v['kind'], first=v['first'], last=now))
    new = {}
    for f in found:
        first = cur.get(f['key'], {}).get('first', now)
        f['minutes'] = int((now - first) // 60)
        new[f['key']] = dict(kind=f['kind'], first=first, evidence=f['evidence'])
        n = 1 + sum(h['kind'] == f['kind'] for h in hist)
        f['repeat'] = n if n >= 2 and f['kind'] not in ('free-slot', 'next-step', 'over-budget') else 0
    return dict(current=new, history=hist, checked=now)


def read_cards(folder):
    cards = {}
    for p in pathlib.Path(folder).rglob('*.md'):
        if not re.match(r'[a-z]+-\d+ - ', p.name, re.I):
            continue
        s = p.read_text(encoding='utf-8', errors='replace').replace('\r', '')
        head = s.split('\n---', 2)[0] if s.startswith('---') else ''
        v = {m[1]: m[2].strip().strip('\'"') for m in re.finditer(r'^(\w+):[ ]*(.*)$', head, re.M)}
        rev = re.search(r'^(?:Review|Revisão):\s*(.*)$', s, re.M)
        sit = re.search(r'^(?:Progress|Situação):\s*(.*)$', s, re.M)
        lane = re.search(r'^Lane:\s*(.*)$', s, re.M)
        missing = re.search(r'^Missing:\s*(.*)$', s, re.M)
        proof = re.search(r'^Lane proof:\s*(\S.*)$', s, re.M)
        risk = re.search(r'^Risk:\s*(\w+)', s, re.M)
        tm = re.search(r'^title:\s*(?:>-\s*\n((?:[ ]+.*\n)+)|(.*))', head + '\n', re.M)
        dm = re.search(r'^dependencies:(.*(?:\n[ ]+- .*)*)', head, re.M)
        deps = re.findall(r'(\d+)', dm[1]) if dm else []
        fm = re.search(r'(?:Files|Arquivos):\s*(.+?)(?:\.\s+[A-Z]|$)', s, re.M)  # shortcut: Arquivos is the Portuguese name of an older board, remove after migration
        files = [re.sub(r':\d+$', '', x.strip()) for x in fm[1].split(';') if x.strip()] if fm else []
        if 'id' in v:
            try:
                updated = iso(v.get('updated_date') or v.get('created_date'))
            except ValueError:  # a hand-edited date must not stop every pass; the file time below counts
                updated = 0
            cards[re.search(r'\d+', v['id'])[0]] = dict(status=v.get('status', '').lower(), updated=updated, archived='archive' in p.parts,
                                                        review=rev[1] if rev else '', situation=sit[1] if sit else '',
                                                        deps=deps, files=files, lane=lane[1].strip() if lane else '',
                                                        missing=missing[1] if missing else '', proof=proof[1] if proof else '', risk=risk[1].lower() if risk else '',
                                                        title=' '.join((tm[1] or tm[2] or '').split()).strip('\'"') if tm else '')
    return cards


def main(a):
    if a.watch:
        return watch(a)
    found, workers = collect(a)
    report(found, len(workers), a.json)
    return 1 if found else 0


def make_orca(a):
    exe = a.orca or os.environ.get('ORCA_CLI_COMMAND') or shutil.which('orca') or 'orca'
    native = pathlib.Path(exe).with_name('orca.exe')
    if exe.lower().endswith('.cmd') and native.exists():
        exe = str(native)  # cmd.exe runs newlines, '>' and '|' in an argument; message text must not pass through orca.cmd

    def orca(*args, timeout=60):
        env = ['--environment', a.environment] if a.environment else []
        r = subprocess.run([exe, *args, *env, '--json'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout, stdin=subprocess.DEVNULL)
        if r.returncode or not r.stdout.strip():
            raise RuntimeError(f'orca {args[0]} {args[1]}: ' + (r.stderr.strip() or r.stdout.strip() or f'exit {r.returncode}')[:300])
        return json.loads(r.stdout)['result']
    return orca


def load(path):
    """The state file, or {} when it is missing or broken (a process killed during a write)."""
    try:
        return json.loads(pathlib.Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def save(path, state):
    tmp = pathlib.Path(str(path) + '.tmp')
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)  # a kill during the write leaves the old file whole


def collect(a, orca=None):
    """Read the run and return (findings, workers). It also updates the state file."""
    orca = orca or make_orca(a)
    now = time.time()
    terms = {t['handle']: t for t in orca('terminal', 'list')['terminals']}
    tasks = {t['id']: t for t in orca('orchestration', 'task-list', '--run', a.run, '--full')['tasks']}
    raw = orca('orchestration', 'worker-list', '--run', a.run, '--terminal-state', 'active', '--limit', '100', '--full')['workers']

    def one(x):
        p, h = x['projection'], x['agentTerminalHandle']
        try:
            screen = orca('terminal', 'read', '--terminal', h)['terminal']['tail']
        except Exception:  # the terminal closed after the list
            screen = []
        t = tasks.get(x['taskId'], {})
        return dict(agent=(p.get('provider') or {}).get('id', '?'), terminal=h, dispatch=x['dispatchId'], task=x['taskId'], title=t.get('task_title') or '', screen=screen,
                    folder=((p.get('workspace') or {}).get('id') or '').split('::')[-1], created=t.get('created_at'),
                    open=p.get('outcome') == 'in_progress', requires_action=p.get('attention', {}).get('requiresAction'),
                    quiet_s=now - (terms.get(h, {}).get('lastOutputAt') or now * 1000) / 1000)

    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        workers = list(ex.map(one, raw))
    limits = {k: int(v) for k, v in (x.split('=') for x in a.limits.split(',') if x)} if a.limits else {}
    cards = read_cards(a.kanban) if a.kanban else {}
    found = [f for w in workers for f in worker_findings(w, now)]
    found += run_findings(workers, tasks.values(), cards, limits, now, tuple(a.builders.split(',')), a.escalate)
    state_file = pathlib.Path(a.state)
    old = load(state_file)
    qa = old.get('qa', {})
    # The QA folders: the ones given, and each folder where a QA worker ever ran (kept in the state, so a free copy counts).
    qa['folders'] = sorted({*qa.get('folders', []), *filter(None, (getattr(a, 'qa_folders', '') or '').split(',')),
                            *(w['folder'] for w in workers if w.get('folder') and step_of(w['title']) == 'qa')})
    if qa['folders']:
        found += qa_findings(workers, qa['folders'], process_lines(), cards, qa, now)
        found += brief_findings(workers, qa, lambda d: orca('orchestration', 'brief', '--dispatch', d)['preamble'])
        found += test_findings(scan_test_logs(qa['folders'], qa.setdefault('logs', {}), now),
                               read_known(getattr(a, 'known_tests', None) or KNOWN_TESTS), getattr(a, 'known_tests', None) or KNOWN_TESTS)
    if 'grok' in limits:
        folders = [t['worktreePath'] for t in terms.values() if t.get('worktreePath')] + ([a.lanes] if a.lanes else [])
        found += untrusted_findings(folders, read_trusted(pathlib.Path.home() / '.grok' / 'trusted_folders.toml'))
    found = list({f['key']: f for f in reversed(found)}.values())[::-1]  # one line for each key
    for spec in filter(None, (a.disk or '').split(',')):
        drive, need = spec.split('=')
        free = shutil.disk_usage(drive + os.sep).free / 2 ** 30
        if free < float(need):
            found.append(finding('disk', drive, f'{free:.0f} GB free, minimum {need} GB',
                                 'Stop new builds. Remove build folders of merged lanes and old logs until the space is above the minimum.'))
    state = remember(old, found, now)
    state['sweep'] = old.get('sweep', {})
    state['dispatched'] = old.get('dispatched', {})
    state['qa'] = qa
    save(state_file, state)
    return found, workers


def report(found, n, as_json):
    if as_json:
        print(json.dumps(found, ensure_ascii=False, indent=1))
    else:
        print(f'{n} workers, {len(found)} findings')
        for f in found:
            print(f"\n{f['kind'].upper()} {f['who']} ({f['minutes']} min): {f['evidence']}\n  -> {f['action']}")
            if f['repeat']:
                print(f"  REPEAT: {f['kind']} started {f['repeat']} times in {REPEAT_H} h. Make a permanent fix (a check, a spec line or a "
                      'profile rule), then add one line to .localdev/workflow/lessons.md.')


REMIND = ('Your turn ended, but your task is still open. Do one of these now:\n'
          '- You finished it: report the result to the coordinator, as your task brief says.\n'
          '- You cannot finish it: report that, with the reason, as your task brief says.\n'
          '- You wait for something (another worker, a build, an answer): say what in one line and end your turn.')


def plan_sends(found, sweep, coordinator_idle, now, max_reminders=2, gap=600, retell=1800):
    """Decide what to send in one pass. Returns ([(terminal or None for the coordinator, text)], new sweep state)."""
    sweep = {'reminded': dict(sweep.get('reminded', {})), 'told': dict(sweep.get('told', {}))}
    live = {f['key'] for f in found}
    sweep['reminded'] = {k: v for k, v in sweep['reminded'].items() if k in live}  # a fault that ended starts again at 0
    sweep['told'] = {k: v for k, v in sweep['told'].items() if k in live}
    sends, tell = [], []
    for f in found:
        n, last = sweep['reminded'].get(f['key'], [0, 0])
        if f['kind'] == 'idle' and f.get('terminal') and n < max_reminders:
            if now - last >= gap:
                sends.append((f['terminal'], REMIND))
                sweep['reminded'][f['key']] = [n + 1, now]
            continue
        if f['kind'] == 'idle' and n >= max_reminders:
            f = dict(f, evidence=f'reminded {n} times, still idle. ' + f['evidence'])
        if now - sweep['told'].get(f['key'], 0) >= retell:
            tell.append(f)
    if tell and coordinator_idle:
        lines = [f"- {f['kind']} {f['who']}: {f['evidence']} -> {f['action']}" for f in tell[:10]]
        sends.append((None, f'Health check ({len(tell)} findings). Do these first:\n' + '\n'.join(lines)))
        for f in tell[:10]:  # the rest goes in the next message
            sweep['told'][f['key']] = now
    return sends, sweep


DISPATCH = {'review': 'lane review', 'plan-review': 'plan review'}
REVIEW_SPEC = """Task #{n}: {step} of card {n}, "{title}". Read-only.
Workspace: {root}. Edit nothing. Do not push, merge, check out, build or delete.
{target}
Report every fault, small ones too, sorted as blocker, should fix or nit. For each one: file, line, the input or state
that makes it fail, and how sure you are. Check the callers, not only the diff. Say which claims you verified.
Project rules: AGENTS.md of the workspace. Settled decisions are in the plan and the card; do not reopen them.
Write the full report to {report}.
The first line of the report and of your final message is PASS or FIX, then "#{n}". PASS means no blocker and no should fix.
Do not wait in a command for another worker. Time budget: 45 minutes. When it passes, report what you have as partial.
"""


def lane_of(field):
    """The lane name of a card with one lane ('stairduck (D:/ut-wt/stairduck)' -> 'stairduck'), else None."""
    m = re.fullmatch(r'([\w-]+)(?:\s*\([^)]*\))?', field.strip())
    return m[1] if m and m[1] != '-' else None


def plan_of(n, folder):
    """The newest plan file of card n in folder (names like 2026-12-14-card-7-16-v5.md), else None."""
    hits = [p for p in pathlib.Path(folder).glob('*card-*.md') if 'review' not in p.name
            and (m := re.search(r'card-([\d-]+)', p.name)) and n in m[1].strip('-').split('-')]
    return max(hits, key=lambda p: p.stat().st_mtime) if hits else None


def plan_dispatch(found, cards, sent, now, root, plans, max_n=2, again=1800, base='main', lanes=''):
    """Stage 2: the read-only reviews to start in this pass. Returns [dict(key, title, agent, spec)]."""
    out = []
    for f in found:
        if f['kind'] != 'next-step' or f.get('step') not in DISPATCH or not f.get('agent') or len(out) >= max_n:
            continue
        n, c = f['who'].removeprefix('card '), cards.get(f['who'].removeprefix('card '), {})
        nth = f.get('nth', 0)  # the second review of a lane is not a repeat of the first
        key = f"{n}:{f['step']}:{nth}:{f['evidence'][:80]}"
        if now - sent.get(key, 0) < again:
            continue
        plan = plan_of(n, plans)
        if f['step'] == 'review':
            lane = lane_of(c.get('lane', ''))
            if not lane:
                continue  # several lanes or no lane: the coordinator decides
            folder = f'; the lane folder is {lanes}/{lane}' if lanes else ''
            target = (f'Review branch side/{lane} (its tip now) against its merge base with {base}. Read it with '
                      f'git log, git diff and git show in {root}{folder}.\n'
                      f"The plan: {plan or 'see the card'}. The card: notes of card {n} in .localdev/kanban.")
        else:
            if not plan:
                continue
            target = (f'Check the plan at {plan} against the code. Look for wrong causes, missing steps, callers it does not name, '
                      'tasks that change the same file, checks that pass when the work is wrong, and a simpler approach.')
        who = f['agent'].capitalize()
        twin = f'-{nth + 1}' if nth else ''  # two sessions of one agent write two files
        report = pathlib.Path(root, '.localdev/workflow/reviews', f"rv{n}-{f['agent']}-{time.strftime('%H%M', time.localtime(now))}{twin}.md")
        out.append(dict(key=key, card=n, agent=f['agent'], title=f"#{n} {DISPATCH[f['step']]} ({who}, auto)",
                        spec=REVIEW_SPEC.format(n=n, step=DISPATCH[f['step']], title=c.get('title', ''), root=root, target=target, report=report)))
    return out


def to_dispatch(a, found, state, now, again=1800):
    """Stage 2: the reviews to start in this pass, and the cards the watch owns (to start now, or started or failed in
    the last 30 min; the coordinator heard of a failure). The coordinator still hears of every other next step."""
    if not a.dispatch or pathlib.Path(a.state).with_name('dispatch-off').exists():
        return [], set()
    sent = state['dispatched'] = {k: v for k, v in state.get('dispatched', {}).items() if now - v < again}
    root = os.getcwd()
    todo = plan_dispatch(found, read_cards(a.kanban), sent, now, root, pathlib.Path(root, '.localdev/workflow/plans'),
                         a.dispatch, again, a.base, a.lanes)
    if a.dry_run:
        return todo, set()  # a preview owns nothing: the coordinator still hears of every review
    return todo, {d['card'] for d in todo} | {k.split(':')[0] for k in sent}


def dispatch(a, orca, todo, state, now):
    """Start the reviews of to_dispatch. Returns how many started. A failed start does not stop the pass."""
    sent, started = state.setdefault('dispatched', {}), 0
    for d in todo:
        if not a.dry_run:
            sent[d['key']] = now  # before the start: a start that timed out but worked must not start a second review
        spec = pathlib.Path(a.state).with_name('dispatch-spec.txt')
        spec.write_text(d['spec'], encoding='utf-8')
        try:
            if a.dry_run:
                print('would start:', d['title'], flush=True)
            else:
                orca('orchestration', 'worker-start', '--run', a.run, '--spec-file', str(spec), '--task-title', d['title'],
                     '--display-name', d['title'], '--agent', d['agent'], '--worktree', 'current', '--from', a.coordinator, timeout=240)
                print('started:', d['title'], flush=True)
            started += 1
        except Exception as e:
            print('start failed:', d['title'], e, flush=True)
            try:  # nobody reads the watch terminal at night: the coordinator must know
                orca('terminal', 'send', '--terminal', a.coordinator, '--enter', '--text',
                     f"Health watch stage 2 could not start {d['title']}: {e}. Start that review yourself.")
            except Exception:
                pass
    return started


def watch(a):
    orca = make_orca(a)
    state_file = pathlib.Path(a.state)
    me = pathlib.Path(__file__)
    born = me.stat().st_mtime
    while True:
        if me.stat().st_mtime != born:  # an old copy kept sending fixed findings for a day (2026-12-15)
            print(time.strftime('%H:%M'), 'health.py changed: exit, so the restart loop starts the new code', flush=True)
            return 0
        try:
            found, workers = collect(a, orca)
            screen = orca('terminal', 'read', '--terminal', a.coordinator)['terminal']['tail']
            idle = not BUSY.search('\n'.join(last_lines(screen)))
            state = load(state_file)
            todo, owned = to_dispatch(a, found, state, time.time())
            tell = [f for f in found if not (f['kind'] == 'next-step' and f.get('step') in DISPATCH and f['who'].removeprefix('card ') in owned)]
            sends, state['sweep'] = plan_sends(tell, state.get('sweep', {}), idle, time.time())
            for terminal, text in sends:
                orca('terminal', 'send', '--terminal', terminal or a.coordinator, '--enter', '--text', text)
            save(state_file, state)  # before dispatch: a failed start must not lose the reminder state
            started = dispatch(a, orca, todo, state, time.time())
            save(state_file, state)
            print(time.strftime('%H:%M'), f'{len(workers)} workers, {len(found)} findings, {len(sends)} sent, {started} started', flush=True)
        except Exception as e:  # one failed pass must not stop the watch
            print(time.strftime('%H:%M'), 'pass failed:', e, flush=True)
        time.sleep(a.watch)


def test():
    now = 1_000_000.0
    # an untrusted worker folder: the agent stops on a prompt and never becomes a worker
    trusted = ['C:\\Users\\Jean\\Documents\\Unreal Projects\\UnrealTarkov', 'D:\\ut-wt']
    u = untrusted_findings(['D:/ut-wt/newlane', 'D:\\Unreal Projects\\UnrealTarkov-check2'], trusted)
    assert [x['kind'] for x in u] == ['untrusted'] and 'check2' in u[0]['who'], u  # the lane is covered by its parent
    assert untrusted_findings(['D:\\ut-wt\\a', 'C:\\Users\\Jean\\Documents\\Unreal Projects\\UnrealTarkov'], trusted) == []
    assert [x['kind'] for x in untrusted_findings(['D:\\ut-wt\\a'], [])] == ['untrusted']  # no trust file: nothing is trusted
    base = dict(agent='claude', dispatch='ctx_1', task='task_1', title='#5 QA', open=True, requires_action=False, quiet_s=0, screen=[])
    idle = dict(base, quiet_s=900, screen=['● Waiting for QA-A to free the checkout.', '● full  $13.06  last $1.10  36m 45s   Review  Audit', '✻ Baked for 12s · done 09:18 · 1 shell still running', '❯'])
    f = worker_findings(idle, now)
    assert [x['kind'] for x in f] == ['idle'] and 'waits for another worker' in f[0]['evidence'], f
    busy = dict(base, quiet_s=900, screen=['✻ Cogitating… (10s · ↓ 455 tokens)', 'esc to interrupt'])
    assert worker_findings(busy, now) == [] and worker_findings(dict(busy, quiet_s=1500), now)[0]['kind'] == 'frozen'
    assert worker_findings(dict(base, screen=['Do you want to proceed?', ' 1. Yes']), now)[0]['kind'] == 'question'
    assert worker_findings(dict(base, screen=['  └ Tip: usage limit resets at 5', 'esc to interrupt']), now) == []
    assert worker_findings(dict(base, open=False, quiet_s=9999), now) == []
    grok = dict(base, agent='grok', screen=['♦ pre_tool_use hook (x) failed, ignored'] * 3 + ['- Thinking… 14s   [stop]'])
    assert [x['kind'] for x in worker_findings(grok, now)] == ['hooks']
    ws = [dict(base, title='#20 build', screen=['error LNK1120: 4 unresolved externals']), dict(base, title='#27 build', screen=['fatal error LNK1120'])]
    cards = {'20': dict(status='building', updated=now - 100, review=''), '9': dict(status='reviewing', updated=now - 4000, review='Grok FIX; Codex FIX; Grok FIX'),
             '7': dict(status='to do', updated=0, review=''), '3': dict(status='fixing', updated=now - 7200, review='')}
    ws.append(dict(base, title='QA-A (integration and proofs)'))
    cards['4'] = dict(status='corrigindo', updated=now - 7200, review='', situation='fixed, back to QA-A')
    tasks = [dict(id='task_9', task_title='#3 fix round 1', completed_at=datetime.fromtimestamp(now - 3000, timezone.utc).isoformat())]
    lost_task = dict(id='task_x', status='dispatched', task_title='#56 build',
                     created_at=datetime.fromtimestamp(now - 1800, timezone.utc).isoformat())
    nw = [x for x in run_findings(ws, tasks + [lost_task], cards, {'claude': 3, 'grok': 1}, now) if x['kind'] == 'no-worker']
    assert len(nw) == 1 and '#56 build' in nw[0]['who'], nw
    alive = [dict(base, task='task_x')]  # the same task with its worker registered
    assert not [x for x in run_findings(alive, [lost_task], {}, {}, now) if x['kind'] == 'no-worker']
    # a merged card left on the board, and a card on hold that needs no next step
    held = {'8': dict(status='to do', updated=0, review='', hold='merge yes or no?')}
    assert not [x for x in run_findings(ws, tasks, held, {'claude': 3, 'grok': 1}, now) if x['kind'] == 'next-step']
    merged = {'6': dict(status='ready', updated=now - 3600, review='', situation='merged abc1234')}
    assert [x['kind'] for x in run_findings([], [], merged, {}, now)] == ['archive']
    kinds = sorted((x['kind'], x['who']) for x in run_findings(ws, tasks, cards, {'claude': 3, 'grok': 1}, now))
    # card 3 after a fix: its two reviews start side by side
    assert kinds == [('free-slot', 'grok'), ('next-step', 'card 3'), ('next-step', 'card 3'), ('next-step', 'card 7'), ('orphan-card', 'card 9'), ('review-loop', 'card 9'), ('shared-error', 'LNK1120')], kinds
    # 2026-12-18: low-risk cards need one review; QA runs beside the reviews; a QA PASS never replaces a review
    def T2(i, title, verdict, ago):
        return dict(id=i, task_title=title, completed_at=datetime.fromtimestamp(now - ago, timezone.utc).isoformat(),
                    result=dict(subject=verdict or ''))
    built = [T2('b', '#9 build (Claude)', None, 900)]
    lane = lambda **k: {'9': dict(status='reviewing', deps=[], files=[], **k)}
    steps = lambda cs, ts, ws=(): sorted(x['step'] for x in next_steps(cs, ts, list(ws), {'claude': 2, 'grok': 2}, ('claude', 'grok')))
    assert steps(lane(), built) == ['review', 'review']  # no proof yet: two reviews, no QA
    assert steps(lane(proof='abc1234 build PASS'), built) == ['qa', 'review', 'review']
    assert steps(lane(proof='p', risk='low'), built) == ['qa', 'review']
    one = built + [T2('r', '#9 review (Grok)', 'PASS', 600)]
    assert steps(lane(risk='low'), one) == ['qa']
    assert steps(lane(risk='low'), one + [T2('q', '#9 QA', 'PASS', 300)]) == ['merge']
    assert steps(lane(), built + [T2('q', '#9 QA', 'PASS', 300)]) == ['review', 'review']  # QA passed, the reviews still run
    rw = [dict(base, agent='grok', title='#9 review (Grok)')]
    assert steps(lane(proof='p'), built, rw) == ['qa', 'review']  # one review runs: the second and QA start beside it
    assert steps(lane(proof='p'), built, rw + [dict(base, title='#9 QA')]) == ['review']
    assert steps(lane(), built, [dict(base, title='#9 fix (Claude)')]) == []  # a fix holds the card
    old_qa = [T2('q0', '#9 QA', 'PASS', 1200)] + built + [T2('r1', '#9 review (Grok)', 'PASS', 500), T2('r2', '#9 review (Claude)', 'PASS', 400)]
    assert steps(lane(), old_qa) == ['qa']  # a QA PASS before the last build does not count
    no = [T2('n', '#9 review (Grok)', 'FIX', 600), T2('y', '#9 review (Claude)', 'PASS', 500)]
    assert steps(lane(proof='p'), built + no) == ['fix']  # a PASS that ends after a FIX does not hide it
    assert steps(lane(proof='p'), built + no, [dict(base, title='#9 QA')]) == []  # the fix waits for the QA run
    assert steps(lane(), built + no + [T2('y2', '#9 review (Grok)', 'PASS', 400), T2('q', '#9 QA', 'PASS', 300)]) == ['fix']
    assert steps(lane(proof='p'), built + no + [T2('f', '#9 fix (Claude)', None, 200)]) == ['qa', 'review', 'review']
    ok2 = [T2('r1', '#9 review (Grok)', 'PASS', 500), T2('r2', '#9 review (Claude)', 'PASS', 400)]
    assert steps(lane(), built + [T2('q', '#9 QA', 'FAIL', 600)] + ok2) == ['fix']
    assert steps(lane(), built + [T2('q', '#9 QA', 'FAIL', 600)] + ok2 + [T2('q2', '#9 QA', 'PASS', 300)]) == ['merge']  # QA rerun
    # two reviews of one card, both by grok, with room for one start in a pass
    def go(sent, ws=(), max_n=1, at=now):
        fs = [dict(finding('next-step', 'card 9', x['why'], 'x'), step=x['step'], agent=x['agent'], nth=x['nth'])
              for x in next_steps(lane(), built, list(ws), {'grok': 3}, ('grok',))]
        got = plan_dispatch(fs, {'9': dict(lane='abc')}, sent, at, '/r', '/p', max_n)
        sent.update({d['key']: at for d in got})
        return got
    assert len({d['spec'] for d in go({}, max_n=2)}) == 2  # two report files
    for seen in ([], rw):  # the first review does not show as a worker yet, or it does
        sent = {}
        assert [len(go(sent)), len(go(sent, seen, at=now + 120)), len(go(sent, seen, at=now + 240))] == [1, 1, 0]
    # dispatcher
    two = [dict(id='b', task_title='#9 build (Grok)', result=None, completed_at=datetime.fromtimestamp(now - 3000, timezone.utc).isoformat())] + [
        dict(id=i, task_title=t, result={'subject': 'PASS'}, completed_at=datetime.fromtimestamp(now - m, timezone.utc).isoformat())
        for i, t, m in (('r1', '#9 lane review (Claude)', 2000), ('r2', '#9 lane review (Claude)', 1000))]
    assert next_steps({'9': dict(status='reviewing', deps=[], files=[])}, two, [], {'claude': 1})[0]['step'] == 'qa'  # no endless review
    two[2]['task_title'] = '#9 Grok attempt: Codex review FIX'
    assert next_steps({'9': dict(status='reviewing', deps=[], files=[])}, two, [], {'claude': 1})[0]['step'] == 'review'  # no agent, no reviewer
    with tempfile.TemporaryDirectory() as d:
        f = pathlib.Path(d, 'h.json')
        f.write_text('{"current": {')  # killed during a write
        assert load(f) == {}
        save(f, {'x': 1})
        assert load(f) == {'x': 1} and not pathlib.Path(d, 'h.json.tmp').exists()
    T = lambda i, title, v, m: dict(id=i, task_title=title, result={'subject': v} if v else None,
                                    completed_at=datetime.fromtimestamp(now - m * 60, timezone.utc).isoformat())
    cards2 = {'1': dict(status='to do', deps=['2'], files=[]), '2': dict(status='ready', deps=[], files=[]),
              '3': dict(status='planning', deps=[], files=[]), '4': dict(status='reviewing', deps=[], files=['A.cpp']),
              '5': dict(status='fixing', deps=[], files=['B.cpp']), '6': dict(status='building', deps=[], files=['B.cpp']),
              '7': dict(status='reviewing', deps=[], files=[]), '8': dict(status='to do', deps=['3'], files=[])}
    tasks2 = [T('t1', '#3 plan (Grok)', None, 50), T('t2', '#3 plan review (Codex)', 'FIX: two gaps', 40),
              T('t3', '#4 build (Codex)', None, 30), T('t4', '#4 lane review (Grok)', 'PASS card 4', 20),
              T('t5', '#5 build (Grok)', None, 30), T('t6', '#5 lane review (Codex)', 'FIX: 3 findings', 10),
              T('t7', '#7 build (Grok)', None, 30), T('t8', '#7 lane review (Codex)', 'PASS', 20), T('t9', '#7 review (Claude)', 'PASS 4 nits', 10)]
    ws2 = [dict(agent='grok', title='#6 build (Grok)', task='x', open=True, screen=[], quiet_s=0)]
    got = {x['card']: (x['step'], x['agent']) for x in next_steps(cards2, tasks2, ws2, {'codex': 2, 'grok': 3})}
    assert got == {'1': ('plan', 'codex'), '3': ('plan', 'grok'), '4': ('review', 'grok'), '5': ('fix', None), '7': ('qa', None)}, got
    assert '8' not in got  # its dependency 3 is not Ready
    qa_fix = next_steps({'9': dict(status='fixing', deps=[], files=[], situation='fixed, back to QA-A')},
                        [T('q1', '#9 integrated build fix (Grok)', 'PASS', 5)], [], {'grok': 1})
    assert [(x['step'], x['agent']) for x in qa_fix] == [('qa', None)], qa_fix
    assert next_steps({'9': dict(status='fixing', deps=[], files=[])}, [T('q1', '#9 fix (Grok)', None, 5)], [], {'grok': 1}, busy={'9'}) == []
    loop = [T(f'l{i}', f'#9 lane review (Codex)', 'FIX', 40 - i) for i in range(3)]
    assert [(x['step'], x['agent']) for x in next_steps({'9': dict(status='fixing', deps=[], files=[])}, loop, [], {'grok': 1})] == [('fix', 'claude')]
    assert next_steps({'1': dict(status='to do', deps=[], files=[])}, [], [], {'claude': 1, 'codex': 1}, ('claude', 'codex'))[0]['agent'] == 'claude'
    with tempfile.TemporaryDirectory() as d:
        pathlib.Path(d, '2026-12-14-card-7-16-v5.md').write_text('plan')
        pathlib.Path(d, '2026-12-14-card-7-review3-grok.md').write_text('review')
        pathlib.Path(d, 'notes-card-old.md').write_text('x')
        assert plan_of('16', d).name == '2026-12-14-card-7-16-v5.md' and plan_of('1', d) is None
        fs = [dict(finding('next-step', 'card 28', '#28 fix ended PASS (t1)', 'x'), step='review', agent='grok'),
              dict(finding('next-step', 'card 10', '#10 fix ended (t2)', 'x'), step='review', agent='codex'),
              dict(finding('next-step', 'card 16', '#16 plan ended (t3)', 'x'), step='plan-review', agent='codex'),
              dict(finding('next-step', 'card 5', '#5 build ended (t4)', 'x'), step='build', agent='claude')]
        cs = {'28': dict(lane='stairduck (D:/ut-wt/stairduck)', title='Stairs'), '10': dict(lane='limbstrength (10a), pronegap (10c)'),
              '16': dict(lane='-', title='Feet')}
        got = plan_dispatch(fs, cs, {}, now, 'C:/repo', d, base='dev', lanes='D:/wt')
        assert [x['title'] for x in got] == ['#28 lane review (Grok, auto)', '#16 plan review (Codex, auto)'], got
        assert 'side/stairduck' in got[0]['spec'] and 'base with dev' in got[0]['spec'] and 'D:/wt/stairduck' in got[0]['spec'] and 'card-7-16-v5' in got[1]['spec'] and step_of(got[0]['title']) == 'review'
        assert plan_dispatch(fs, cs, {x['key']: now for x in got}, now + 60, 'C:/repo', d) == []  # no second start in 30 min
        # 4. a failed start: no exception, key recorded (no retry next pass), old keys pruned, the pass goes on
        kb = pathlib.Path(d, 'kb'); kb.mkdir()
        (kb / 'ut-28 - Stairs.md').write_text('---\nid: UT-28\nstatus: Reviewing\nupdated_date: 2026-12-14 9:05\n---\nLane: stairduck (D:/ut-wt/stairduck)\n')
        assert read_cards(kb)['28']['updated'] == 0
        (kb / 'archive').mkdir()  # an archived card with an old finished task is not a lost result
        (kb / 'archive' / 'ut-47 - Old.md').write_text('---\nid: UT-47\nstatus: To Do\nupdated_date: 1970-01-01 00:00:00\n---\n')
        old47 = [dict(id='t47', task_title='#47 lane review (Grok)', completed_at=datetime.fromtimestamp(now - 3000, timezone.utc).isoformat())]
        assert read_cards(kb)['47']['archived'] and not [f for f in run_findings([], old47, read_cards(kb), {}, now) if f['kind'] == 'lost-result']

        told = []

        def bad_orca(*args, timeout=60):
            if args[:2] == ('terminal', 'send'):
                told.append(args[-1])
                raise OSError('send failed too')  # a failed notice must not stop the pass
            raise subprocess.TimeoutExpired('orca', timeout)
        args = argparse.Namespace(dispatch=2, state=str(pathlib.Path(d, 'h.json')), kanban=str(kb), base='dev', lanes='', dry_run=False, run='r', coordinator='c')
        st = {'dispatched': {'old': now - 4000}}
        todo, owned = to_dispatch(args, fs[:2], st, now)
        assert owned == {'28'}, owned  # card 10 has several lanes: the coordinator still hears of it
        assert dispatch(args, bad_orca, todo, st, now) == 0 and list(st['dispatched']) == ['28:review:0:#28 fix ended PASS (t1)'], st
        todo, owned = to_dispatch(args, fs[:1], st, now + 120)
        assert todo == [] and owned == {'28'}  # the same review is not tried again, and stays the watch's
        assert len(told) == 1 and '#28 lane review' in told[0], told
        pathlib.Path(d, 'dispatch-off').write_text('')
        assert to_dispatch(args, fs[:1], {}, now) == ([], set())
        pathlib.Path(d, 'dispatch-off').unlink()
        dry, st = argparse.Namespace(**{**vars(args), 'dry_run': True}), {}
        todo, owned = to_dispatch(dry, fs[:1], st, now)
        assert len(todo) == 1 and owned == set() and dispatch(dry, bad_orca, todo, st, now) == 1 and st['dispatched'] == {}
    assert lane_of('-') is None and lane_of('bodyfall (D:/ut-wt/bodyfall, on limbstrength 4f336f28f)') == 'bodyfall'
    assert next(x for x in next_steps(cards2, tasks2, ws2, {'codex': 2, 'grok': 3}) if x['card'] == '5')['why'].endswith('holds B.cpp')
    assert step_of('#19 conferência do plano v2 (Grok)') == 'plan-review' and step_of('#10c correção do QA (Codex)') == 'qa'
    assert step_of('#28 fix round 1') == 'fix' and agent_of('#4 lane review (Grok)') == 'grok'
    # time budget: a build open for 80 minutes passes the 75-minute default
    wb = [dict(agent='codex', title='#9 build (Codex)', task='tb', open=True, screen=[], quiet_s=0, terminal='term_b')]
    tb = [dict(id='tb', task_title='#9 build (Codex)', created_at=datetime.fromtimestamp(now - 80 * 60, timezone.utc).strftime('%Y-%m-%d %H:%M:%S'))]
    assert [f['kind'] for f in run_findings(wb, tb, {}, {}, now)] == ['over-budget']
    tb[0]['spec'] = 'Time budget: 120 minutes.'
    assert run_findings(wb, tb, {}, {}, now) == []
    f1 = finding('idle', 'qa', 'x', 'y', terminal='term_q')
    f2 = finding('lost-result', 'card 3', 'x', 'y')
    many = [finding('orphan-card', f'card {i}', 'x', 'y') for i in range(12)]
    first, sw12 = plan_sends(many, {}, True, now)
    assert 'card 11' not in first[0][1] and 'card 11' in plan_sends(many, sw12, True, now + 60)[0][0][1]
    sends, sw = plan_sends([f1, f2], {}, False, now)
    assert sends == [('term_q', REMIND)], sends  # the coordinator is busy: nothing typed into its turn
    sends, sw = plan_sends([f1, f2], sw, True, now + 60)
    assert [t for t, _ in sends] == [None] and 'card 3' in sends[0][1] and 'qa' not in sends[0][1], sends
    sends, sw = plan_sends([f1, f2], sw, True, now + 700)
    assert sends == [('term_q', REMIND)], sends  # second reminder; card 3 was told 11 min ago
    sends, sw = plan_sends([f1, f2], sw, True, now + 1900)
    assert [t for t, _ in sends] == [None] and 'reminded 2 times' in sends[0][1] and 'card 3' in sends[0][1], sends
    assert plan_sends([f2], sw, True, now + 2000)[1]['reminded'] == {}
    s = remember({}, [finding('idle', 'a', 'x', 'y')], now)
    s = remember(s, [], now + 60)
    later = [finding('idle', 'b', 'x', 'y'), finding('free-slot', 'grok', 'x', 'y')]
    s = remember(s, later, now + 120)
    assert later[0]['repeat'] == 2 and later[1]['repeat'] == 0 and later[0]['minutes'] == 0 and len(s['history']) == 1
    test_qa()
    print('ok')


def test_qa():
    """The QA checks: known tests by parent path, repeated failures across runs, held and free QA folders."""
    k = {'A.B': 'open-row', 'A.B.c': 'known-fail'}
    assert known_rule('A.B.d', k) == 'open-row' and known_rule('A.B.c.x', k) == 'known-fail' and known_rule('A.Bc', k) is None
    assert known_rule('A.B', k) == 'open-row'  # the 2026-12-17 fault: 'A.B' was matched only as the whole path
    with tempfile.TemporaryDirectory() as d:
        kf = pathlib.Path(d, 'known.txt')
        kf.write_text('# comment\nA.B   open-row   "row": fails\nA.C rerun-alone x\nbad\n', encoding='utf-8')
        assert read_known(kf) == {'A.B': 'open-row', 'A.C': 'rerun-alone'} and read_known(pathlib.Path(d, 'none')) == {}
        logs = pathlib.Path(d, 'check', 'Saved', 'Logs')
        logs.mkdir(parents=True)
        line = '[2026.12.17-14.12.34:208][134]LogAutomationController: Error: Test Completed. Result={%s} Name={x} Path={%s}\n'
        t0 = time.time()
        for i in range(3):  # three runs: X fails in each, Y passes, A.B.s (known by its parent) fails
            p = logs / f'headless_{i}.log'
            p.write_text(line % ('Fail', 'U.X') + line % ('Success', 'U.Y') + line % ('Fail', 'A.B.s'), encoding='utf-8')
        old = logs / 'old.log'
        old.write_text(line % ('Fail', 'U.Old'))
        os.utime(old, (t0 - 2 * 86400, t0 - 2 * 86400))
        cache = {}
        stats = scan_test_logs([str(pathlib.Path(d, 'check'))], cache, t0)
        assert stats['U.X'][:2] == [3, 3] and stats['U.Y'][:2] == [0, 3] and 'U.Old' not in stats, stats
        cache[str(logs / 'headless_0.log')]['res'] = {'U.Cached': 'P'}  # an unchanged log is not read again
        assert 'U.Cached' in scan_test_logs([str(pathlib.Path(d, 'check'))], cache, t0)
        tf = test_findings(stats, read_known(kf), 'known.txt')
        assert [(f['kind'], f['who']) for f in tf] == [('repeat-test-fail', 'U.X')], tf  # A.B.s is known through A.B
        healed = test_findings({'A.B.s': [0, 4, 'x']}, {'A.B': 'open-row'})
        assert [(f['kind'], f['evidence']) for f in healed] == [('known-test-passes', 'A.B')], healed
        assert test_findings({'A.B.s': [0, 4, 'x'], 'A.B.t': [1, 4, 'x']}, {'A.B': 'open-row'}) == []  # one variant still fails
        (logs / 'headless_tests.log').write_text(line % ('Fail', 'U.X'))  # the copy for people is not a run
        assert scan_test_logs([str(pathlib.Path(d, 'check'))], {}, t0)['U.X'][:2] == [3, 3]
        assert test_findings({'A.C': [0, 4, 'x']}, {'A.C': 'rerun-alone'}) == []  # a flaky test passes most runs: it stays
    lines = ['"c:/ue/unrealeditor-cmd.exe" "d:/unreal projects/ut-check2/ut.uproject" -execcmds=x',
             'gitnexus analyze --name ut@ut-check']
    assert not folder_busy('D:\\Unreal Projects\\UT-check', lines) and folder_busy('D:/Unreal Projects/UT-check2', lines)
    assert folder_busy('D:/Unreal Projects/UT-check', ['dotnet ubt.dll "-project=d:/unreal projects/ut-check/ut.uproject"'])
    now = 2_000_000.0
    w = dict(agent='claude', title='#46 fourth pass QA (Opus)', task='t', open=True, terminal='term_q',
             folder='D:/Unreal Projects/UT-check', created=datetime.fromtimestamp(now - 60, timezone.utc).isoformat())
    cards = {'46': dict(status='reviewing', missing='', proof=''), '7': dict(status='to do', missing='QA job 2 in check after card 46', proof=''),
             '9': dict(status='blocked', missing='QA when 10a lands', proof='')}
    st = {'proof_since': now - 3600}
    assert [f['kind'] for f in qa_findings([w], ['D:/Unreal Projects/UT-check'], [], cards, st, now)] == ['qa-no-proof']
    got = qa_findings([w], ['D:/Unreal Projects/UT-check'], [], cards, st, now + QA_QUIET_MIN * 60)
    assert sorted(f['kind'] for f in got) == ['qa-copy-held', 'qa-no-proof'] and got[0]['terminal'] == 'term_q', got
    busy = ['"d:/unreal projects/ut-check/binaries/x.exe"']
    assert [f['kind'] for f in qa_findings([w], ['D:/Unreal Projects/UT-check'], busy, cards, st, now + 2000)] == ['qa-no-proof']
    assert 'D:/Unreal Projects/UT-check' not in st['quiet']  # work in the folder starts the quiet clock again
    cards['46']['proof'] = 'lane log reaches the walk rows, fails on base: pose off clip'
    st2 = {'proof_since': now}  # a worker that started before the rule: no proof finding
    free = qa_findings([], ['D:/Unreal Projects/UT-check'], [], cards, st2, now)
    assert free == [] and qa_findings([], ['D:/Unreal Projects/UT-check'], [], cards, st2, now + QA_FREE_MIN * 60)[0]['kind'] == 'qa-copy-free'
    assert '7' in qa_findings([], ['D:/Unreal Projects/UT-check'], [], cards, st2, now + 700)[0]['evidence']  # blocked card 9 waits for nothing
    calls = []
    def fetch(d):
        calls.append(d)
        return {'ctx_new': 'QA. Known tests: x. Copy the logs, and report the copy free before', 'ctx_bad': 'QA rule: fix the verdict'}[d]
    new = dict(w, dispatch='ctx_new', title='#30 QA (Opus)'); bad = dict(w, dispatch='ctx_bad', title='#7 #16 QA fix (Opus)')
    older = dict(w, dispatch='ctx_old', created=datetime.fromtimestamp(now - 7200, timezone.utc).isoformat())
    qb = {'proof_since': now - 3600}
    got = brief_findings([new, bad, older], qb, fetch)
    assert [(f['kind'], f['who']) for f in got] == [('qa-brief-rules', '#7 #16 QA fix (Opus)')] and 'report the copy free' in got[0]['evidence'], got
    assert brief_findings([new, bad, older], qb, fetch) and calls == ['ctx_new', 'ctx_bad']  # each brief is read once
    assert brief_findings([new], qb, fetch) == [] and list(qb['briefs']) == ['ctx_new']  # a gone worker leaves the cache
    st3, none_wait = {}, {'7': dict(status='ready', missing='QA', proof='')}  # nothing waits for QA: a free copy is fine
    assert qa_findings([], ['D:/Unreal Projects/UT-check'], [], none_wait, st3, now) == []
    assert qa_findings([], ['D:/Unreal Projects/UT-check'], [], none_wait, st3, now + QA_FREE_MIN * 60) == []


if __name__ == '__main__':
    if sys.argv[1:] == ['test']:
        test()
    else:
        ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
        ap.add_argument('--run', required=True)
        ap.add_argument('--kanban')
        ap.add_argument('--limits')
        ap.add_argument('--builders', default='codex,grok', help='agents for plan, build and fix, first choice first')
        ap.add_argument('--escalate', default='claude', help='agent for a fix or plan after 3 failed rounds (the strongest model)')
        ap.add_argument('--disk')
        ap.add_argument('--state', default='.localdev/workflow/health.json')
        ap.add_argument('--environment')
        ap.add_argument('--orca')
        ap.add_argument('--json', action='store_true')
        ap.add_argument('--watch', type=int, help='seconds between passes; needs --coordinator')
        ap.add_argument('--coordinator', help='terminal handle of the coordinator')
        ap.add_argument('--dispatch', type=int, default=0, help='stage 2: start up to N read-only reviews per watch pass '
                        '(a file dispatch-off next to the state file stops it)')
        ap.add_argument('--dry-run', action='store_true', help='with --dispatch: print the reviews, start nothing')
        ap.add_argument('--base', default='main', help='with --dispatch: the branch a lane review compares against')
        ap.add_argument('--lanes', default='', help='with --dispatch: the folder that holds the lane worktrees')
        ap.add_argument('--qa-folders', default='', help='QA checkouts, comma-separated; each folder of a QA worker is added by itself')
        ap.add_argument('--known-tests', default=KNOWN_TESTS, help='file of known failing or flaky tests: <test path> <rule> <reason>')
        args = ap.parse_args()
        if args.watch and not args.coordinator:
            ap.error('--watch needs --coordinator')
        sys.exit(main(args))
