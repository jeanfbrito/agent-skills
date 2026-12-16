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
            if c and done and n not in busy_cards and not c.get('hold') and done - c['updated'] > LOST_MIN * 60 and now - done > LOST_MIN * 60 and c['status'] not in DONE:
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
        out.append(dict(finding('next-step', f"card {x['card']}", x['why'], what), step=x['step'], agent=x['agent']))
    return out


NEXT = {('plan', None): 'plan-review', ('plan', 'PASS'): 'plan-review', ('plan-review', 'PASS'): 'build',
        ('plan-review', 'FIX'): 'plan', ('plan-review', 'FAIL'): 'plan', ('build', None): 'review', ('build', 'PASS'): 'review',
        ('fix', None): 'review', ('fix', 'PASS'): 'review', ('review', 'PASS'): 'review', ('review', 'FIX'): 'fix',
        ('review', 'FAIL'): 'fix', ('qa', 'PASS'): 'merge', ('qa', 'FAIL'): 'fix', ('qa', 'FIX'): 'fix'}
OPEN_STATUS = ACTIVE | {'to do', 'a fazer'}


def next_steps(cards, tasks, workers, limits, builders=('codex', 'grok'), reviews=2, busy=None, escalate='claude'):
    """Stage 1 dispatcher, advice only. For each card with no open worker, the next pipeline step and a free agent for it.

    Rules (after orca-ensemble's dispatchPlan): a card is ready when its dependencies are Ready; a reviewer is never an
    agent that wrote the plan or the code it reviews; a build or fix waits while another open build or fix holds one of
    its files; a lane needs `reviews` PASS reviews from different agents after its last build or fix. QA takes Ready
    cards by itself, and a merge stays with the coordinator. Returns a list of dicts: card, step, agent, why."""
    free = {a: limits.get(a, 0) - sum(w['agent'] == a for w in workers) for a in limits}
    busy = set(busy or ()) | {n for w in workers for n in numbers(w['title'])}  # also cards that a QA worker covers
    held = {f for n in busy if n in cards for w in workers if n in numbers(w['title']) and step_of(w['title']) in ('build', 'fix')
            for f in cards[n].get('files', ())}
    done = [t for t in tasks if t.get('completed_at')]
    out = []
    for n, c in sorted(cards.items(), key=lambda kv: int(kv[0])):
        if c['status'] not in OPEN_STATUS or n in busy or c.get('hold'):
            continue
        hist = sorted((t for t in done if n in numbers(t.get('task_title')) and step_of(t.get('task_title'))),
                      key=lambda t: iso(t['completed_at']))
        if not hist:
            if c['status'] in ('to do', 'a fazer') and all(cards.get(d, {}).get('status') in DONE for d in c.get('deps', ())):
                step, why, authors, reviewed = 'plan', 'no task yet, dependencies are Ready', set(), set()
            else:
                continue
        else:
            last = hist[-1]
            ls, lv = step_of(last['task_title']), verdict_of(last.get('result'))
            step = NEXT.get((ls, lv))
            if not step:
                continue
            why = f"{last['task_title']} ended {lv or 'without a verdict'} ({last['id']})"
            since = [t for t in hist if step_of(t['task_title']) in ('build', 'fix')]
            reviewed = set()
            authors = {agent_of(t['task_title']) for t in hist if step_of(t['task_title']) in ('plan', 'build', 'fix')} - {None}
            if step == 'review' and ls == 'fix' and re.search(r'(?i)\bqa\b|integra', last['task_title'] + ' ' + c.get('situation', '')):
                step = 'qa'  # a fix for a QA failure goes back to QA
            if step == 'review':
                after = [t for t in hist if not since or iso(t['completed_at']) > iso(since[-1]['completed_at'])]
                passed = [agent_of(t['task_title']) for t in after if step_of(t['task_title']) == 'review' and verdict_of(t.get('result')) == 'PASS']
                passed = [x for x in passed if x]  # a title with no agent, such as a send-back fix that names a review, is no reviewer
                if len(passed) >= reviews:  # tasks, not agents: a second session of the same model counts
                    step = 'qa'
                reviewed = set(passed)
        if step in ('qa', 'merge'):
            out.append(dict(card=n, step=step, agent=None, why=why))
            continue
        if step in ('build', 'fix') and held & set(c.get('files', ())):
            out.append(dict(card=n, step=step, agent=None, why=why + '; waits: an open build holds ' + ', '.join(sorted(held & set(c['files'])))))
            continue
        pool = [a for a in builders if free.get(a, 0) > 0]
        if step in ('review', 'plan-review'):
            pool.sort(key=lambda a: 2 if a in authors else 1 if a in reviewed else 0)  # the author's model comes last
            if pool and (pool[0] in authors or pool[0] in reviewed):
                why += f'; {pool[0]} wrote it, so use a new {pool[0]} session'
        failed = sum(verdict_of(t.get('result')) in ('FIX', 'FAIL') for t in hist)
        if step in ('fix', 'plan') and failed >= ESCALATE:
            out.append(dict(card=n, step=step, agent=escalate, why=why + f'; {failed} failed rounds, so {escalate} takes it (an extra worker if no slot)'))
            continue
        if step in ('fix', 'plan'):
            pool.sort(key=lambda a: a not in authors)  # the author fixes its own code or plan first
        if pool:
            free[pool[0]] -= 1
        out.append(dict(card=n, step=step, agent=pool[0] if pool else None, why=why + ('' if pool else '; no free slot for it')))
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
            cards[re.search(r'\d+', v['id'])[0]] = dict(status=v.get('status', '').lower(), updated=updated,
                                                        review=rev[1] if rev else '', situation=sit[1] if sit else '',
                                                        deps=deps, files=files, lane=lane[1].strip() if lane else '',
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
                    open=p.get('outcome') == 'in_progress', requires_action=p.get('attention', {}).get('requiresAction'),
                    quiet_s=now - (terms.get(h, {}).get('lastOutputAt') or now * 1000) / 1000)

    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        workers = list(ex.map(one, raw))
    limits = {k: int(v) for k, v in (x.split('=') for x in a.limits.split(',') if x)} if a.limits else {}
    found = [f for w in workers for f in worker_findings(w, now)]
    found += run_findings(workers, tasks.values(), read_cards(a.kanban) if a.kanban else {}, limits, now,
                           tuple(a.builders.split(',')), a.escalate)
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
    state_file = pathlib.Path(a.state)
    old = load(state_file)
    state = remember(old, found, now)
    state['sweep'] = old.get('sweep', {})
    state['dispatched'] = old.get('dispatched', {})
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
        key = f"{n}:{f['step']}:{f['evidence'][:80]}"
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
        report = pathlib.Path(root, '.localdev/workflow/reviews', f"rv{n}-{f['agent']}-{time.strftime('%H%M', time.localtime(now))}.md")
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
    assert kinds == [('free-slot', 'grok'), ('next-step', 'card 3'), ('next-step', 'card 7'), ('orphan-card', 'card 9'), ('review-loop', 'card 9'), ('shared-error', 'LNK1120')], kinds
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
        assert dispatch(args, bad_orca, todo, st, now) == 0 and list(st['dispatched']) == ['28:review:#28 fix ended PASS (t1)'], st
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
    print('ok')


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
        args = ap.parse_args()
        if args.watch and not args.coordinator:
            ap.error('--watch needs --coordinator')
        sys.exit(main(args))
