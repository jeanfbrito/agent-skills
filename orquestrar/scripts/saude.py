#!/usr/bin/env python3
"""Find stuck workers and other faults of an Orca run, and name the action for each one. Run it at the start of each round.

Usage: saude.py --run <run_id> [--kanban <folder>] [--limits codex=5,grok=10,claude=2] [--disk C:=20,D:=40]
                [--state <file>] [--environment <env>] [--orca <command>] [--json]
Exit 0: no finding. Exit 1: one or more findings.   Self-check: saude.py test

It only reads. It keeps the first time it saw each finding in --state (default .localdev/workflow/saude.json), and it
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
import time
from datetime import datetime, timezone

PROMPT = re.compile(r'Do you want to|Do you trust|Enter to select|Esc to cancel|\(y/n\)|Allow once|Press enter to (?:confirm|continue)|Would you like to', re.I)
LIMIT = re.compile(r"hit your .{0,20}limit|usage limit|rate.?limit (?:exceeded|reached|hit)|you(?:.re| are) (?:being )?rate.?limited|out of credits|quota exceeded", re.I)
NET = re.compile(r'API Error.{0,40}(?:connection|lost|timed? ?out|overloaded|5\d\d)', re.I)
BUSY = re.compile(r'esc to interrupt|\[stop\]|…\s*\(\d')  # Claude and Codex spinners, the stop button of Grok
HOOK = re.compile(r'hook.{0,40}(?:failed|timed out)|Hook failed', re.I)
WAITS = re.compile(r'\bwait(?:ing)? for\b|\bwaits for\b|\besperando\b|\baguardando\b', re.I)
ERROR = re.compile(r'\b(LNK\d{4}|C\d{4}|MSB\d{4})\b')
ACTIVE = {'planejando', 'construindo', 'revisando', 'corrigindo'}
IDLE_MIN, FROZEN_MIN, CARD_MIN, LOST_MIN, REPEAT_H = 10, 20, 30, 10, 24


def iso(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp() if s else 0


def numbers(title):
    """Card numbers of a worker title: '#5 revisão', '#5 #6 ...'."""
    return re.findall(r'#(\d+)', title or '')


def last_lines(lines, n=14):
    return [l.rstrip() for l in lines if l.strip()][-n:]


def finding(kind, who, evidence, action):
    return dict(kind=kind, who=who, evidence=evidence[:220], action=action, key=f'{kind}:{who}')


def worker_findings(w, now):
    """Findings of one worker. w: agent, dispatch, task, title, open, quiet_s, screen (lines), requires_action."""
    out, tail = [], '\n'.join(last_lines(w['screen']))
    who = f"{w['agent']} {w['title'] or w['task']}"
    show = f"orca orchestration worker-show --dispatch {w['dispatch']}"
    if w.get('requires_action') or PROMPT.search(tail):
        out.append(finding('question', who, (PROMPT.search(tail) or [''])[0] or 'Orca: requiresAction',
                           f'Run `{show}`. Answer with the command of its escalation, or set the card to Esperando você.'))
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
        said = next((l.strip(' ●•✻') for l in reversed(last_lines(w['screen'], 40)) if re.match(r'\s*[●•]\s', l)), '')
        why = 'waits for another worker' if WAITS.search(said) else 'stopped with its task open'
        out.append(finding('idle', who, f'{why}, {q:.0f} min: {said}',
                           'Read its last message. If it waits for another worker, give it work that it can stop, such as a review. '
                           'If it finished, read the result and start the next step. If it asks something, answer it.'))
    elif w['open'] and busy and q >= FROZEN_MIN:
        out.append(finding('frozen', who, f'the screen did not change for {q:.0f} min', f'Follow "A silent worker" in workers.md, starting with `{show}`.'))
    return out


def run_findings(workers, tasks, cards, limits, now):
    """Findings that need more than one worker: free slots, shared errors, cards with no worker, lost results, review loops."""
    out = []
    count = {}
    for w in workers:
        count[w['agent']] = count.get(w['agent'], 0) + 1
    for agent, limit in limits.items():
        if count.get(agent, 0) < limit:
            out.append(finding('free-slot', agent, f'{count.get(agent, 0)} of {limit} slots in use',
                               f'Start {limit - count.get(agent, 0)} {agent} workers on the next ready cards: backlog task list -s "A fazer" --ready --plain.'))
    seen = {}
    for w in workers:
        for code in {m for l in w['screen'] if re.search(r'(?i)error', l) for m in ERROR.findall(l)}:
            seen.setdefault(code, []).append(w['title'] or w['task'])
    for code, who in seen.items():
        if len(who) >= 2:
            out.append(finding('shared-error', code, f'{code} in {len(who)} workers: {", ".join(who)}',
                               'Find the cause that the lanes share. Write a check that finds it and run it on every lane. See "Do not wait on a fault" in review.md.'))
    busy_cards = {n for w in workers for n in numbers(w['title'])}
    # A worker with no card number in its title, such as 'QA-A (provas)', covers each card whose situation names it.
    names = {re.split(r'\s+\(', w['title'])[0].strip() for w in workers if w['title'] and not numbers(w['title'])}
    busy_cards |= {n for n, c in cards.items() if any(len(x) >= 3 and x in c.get('situation', '') for x in names)}
    lost = set()
    for t in tasks:
        for n in numbers(t.get('task_title')):
            c = cards.get(n)
            done = iso(t.get('completed_at'))
            if c and done and n not in busy_cards and done - c['updated'] > LOST_MIN * 60 and now - done > LOST_MIN * 60 and c['status'] != 'pronta':
                lost.add(n)
                out.append(finding('lost-result', f'card {n}', f'{t["task_title"]} finished {int((now - done) // 60)} min ago, after the last change of the card',
                                   f'Read the result of {t["id"]} (task-list --full) and start the next step of card {n}.'))
    for n, c in cards.items():
        if c['status'] in ACTIVE and n not in busy_cards and n not in lost and now - c['updated'] > CARD_MIN * 60:
            out.append(finding('orphan-card', f'card {n}', f'{c["status"]} with no worker for {int((now - c["updated"]) // 60)} min',
                               f'Start the next step of card {n}, or move it to the status that is true.'))
        fails = re.findall(r'\b(FIX|FAIL|PASS)\b', c.get('review', ''))
        if c['status'] in ACTIVE and fails.count('FIX') + fails.count('FAIL') >= 3 and fails[-1] != 'PASS':
            out.append(finding('review-loop', f'card {n}', f'{fails.count("FIX") + fails.count("FAIL")} failed reviews',
                               'Give it to another agent or a stronger model, or split it. After one more failure, set Bloqueada with a question for the user.'))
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
        f['repeat'] = n if n >= 2 and f['kind'] != 'free-slot' else 0
    return dict(current=new, history=hist, checked=now)


def read_cards(folder):
    cards = {}
    for p in pathlib.Path(folder).rglob('*.md'):
        if not re.match(r'[a-z]+-\d+ - ', p.name, re.I):
            continue
        s = p.read_text(encoding='utf-8', errors='replace').replace('\r', '')
        head = s.split('\n---', 2)[0] if s.startswith('---') else ''
        v = {m[1]: m[2].strip().strip('\'"') for m in re.finditer(r'^(\w+):[ ]*(.*)$', head, re.M)}
        rev = re.search(r'^Revisão:\s*(.*)$', s, re.M)
        sit = re.search(r'^Situação:\s*(.*)$', s, re.M)
        if 'id' in v:
            cards[re.search(r'\d+', v['id'])[0]] = dict(status=v.get('status', '').lower(), updated=iso(v.get('updated_date') or v.get('created_date')),
                                                        review=rev[1] if rev else '', situation=sit[1] if sit else '')
    return cards


def main(a):
    exe = a.orca or os.environ.get('ORCA_CLI_COMMAND') or shutil.which('orca') or 'orca'

    def orca(*args):
        env = ['--environment', a.environment] if a.environment else []
        r = subprocess.run([exe, *args, *env, '--json'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60, stdin=subprocess.DEVNULL)
        return json.loads(r.stdout)['result']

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
        return dict(agent=p['provider']['id'], dispatch=x['dispatchId'], task=x['taskId'], title=t.get('task_title') or '', screen=screen,
                    open=p.get('outcome') == 'in_progress', requires_action=p.get('attention', {}).get('requiresAction'),
                    quiet_s=now - (terms.get(h, {}).get('lastOutputAt') or now * 1000) / 1000)

    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        workers = list(ex.map(one, raw))
    limits = {k: int(v) for k, v in (x.split('=') for x in a.limits.split(',') if x)} if a.limits else {}
    found = [f for w in workers for f in worker_findings(w, now)]
    found += run_findings(workers, tasks.values(), read_cards(a.kanban) if a.kanban else {}, limits, now)
    found = list({f['key']: f for f in reversed(found)}.values())[::-1]  # one line for each key
    for spec in filter(None, (a.disk or '').split(',')):
        drive, need = spec.split('=')
        free = shutil.disk_usage(drive + os.sep).free / 2 ** 30
        if free < float(need):
            found.append(finding('disk', drive, f'{free:.0f} GB free, minimum {need} GB',
                                 'Stop new builds. Remove build folders of merged lanes and old logs until the space is above the minimum.'))
    state_file = pathlib.Path(a.state)
    old = json.loads(state_file.read_text(encoding='utf-8')) if state_file.exists() else {}
    state = remember(old, found, now)
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding='utf-8')
    if a.json:
        print(json.dumps(found, ensure_ascii=False, indent=1))
    else:
        print(f'{len(workers)} workers, {len(found)} findings')
        for f in found:
            print(f"\n{f['kind'].upper()} {f['who']} ({f['minutes']} min): {f['evidence']}\n  -> {f['action']}")
            if f['repeat']:
                print(f"  REPEAT: {f['kind']} started {f['repeat']} times in {REPEAT_H} h. Make a permanent fix (a check, a spec line or a "
                      'profile rule), then add one line to .localdev/workflow/licoes.md.')
    return 1 if found else 0


def test():
    now = 1_000_000.0
    base = dict(agent='claude', dispatch='ctx_1', task='task_1', title='#5 QA', open=True, requires_action=False, quiet_s=0, screen=[])
    idle = dict(base, quiet_s=900, screen=['● Waiting for QA-A to free the checkout.', '✻ Baked for 12s · done 09:18 · 1 shell still running', '❯'])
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
    cards = {'20': dict(status='construindo', updated=now - 100, review=''), '9': dict(status='revisando', updated=now - 4000, review='Grok FIX; Codex FIX; Grok FIX'),
             '7': dict(status='a fazer', updated=0, review=''), '3': dict(status='corrigindo', updated=now - 7200, review='')}
    ws.append(dict(base, title='QA-A (integração e provas)'))
    cards['4'] = dict(status='corrigindo', updated=now - 7200, review='', situation='corrigido, de volta ao QA-A')
    tasks = [dict(id='task_9', task_title='#3 fix round 1', completed_at=datetime.fromtimestamp(now - 3000, timezone.utc).isoformat())]
    kinds = sorted((x['kind'], x['who']) for x in run_findings(ws, tasks, cards, {'claude': 3, 'grok': 1}, now))
    assert kinds == [('free-slot', 'grok'), ('lost-result', 'card 3'), ('orphan-card', 'card 9'), ('review-loop', 'card 9'), ('shared-error', 'LNK1120')], kinds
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
        ap.add_argument('--disk')
        ap.add_argument('--state', default='.localdev/workflow/saude.json')
        ap.add_argument('--environment')
        ap.add_argument('--orca')
        ap.add_argument('--json', action='store_true')
        sys.exit(main(ap.parse_args()))
