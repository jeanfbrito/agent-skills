#!/usr/bin/env python3
"""Connects a project to Orca, and leaves the project as it is. Its own task file stays the only list: the cards of the board are made
from it. `guard.py <project> connect` copies this file to <project>/.localdev/kanban/ and runs `install` there.

  cards.py sync                                    make the cards again (a git hook does it after each commit and merge)
  cards.py set 8.21 Reviewing [--lane L] [--note T] the live step of a task that runs
  cards.py list                                    the open cards
  cards.py start                                   for the SessionStart hook: prints orca.md, only inside an Orca terminal
  cards.py install [--tasks docs/TASKS.md]         the first sync, the SessionStart hook and the git hooks. Safe to run again
  cards.py remove                                  takes the hooks away; the cards stay
  cards.py test                                    self-check

The task file holds Markdown tables with a State or Status column. The first column is the number (`12`, `8.21`, `AB-12`).
cards.json next to this file, each key optional:
  {"tasks": "docs/TASKS.md", "name": "my project", "prefix": "task",
   "states": {"ok?": "Waiting for you"},          more words of the State column: "To do", "Waiting for you", "Running" or "Done"
   "done": "docs/TASKS_DONE.md",                 a second file, when the project moves its finished rows there
   "waits": "<regex>", "later": "<regex>"}       a note that matches puts an open task in "Waiting for you", or keeps it in "To do"
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
STEPS = ['Planning', 'Building', 'Reviewing', 'Fixing', 'Waiting for you', 'Blocked', 'Ready']
STATES = {'ready': 'To do', 'todo': 'To do', 'to do': 'To do', 'open': 'To do', 'waiting': 'Waiting for you', 'doing': 'Running',
          'in progress': 'Running', 'done': 'Done'}
MARK = '<!-- made by cards.py: do not edit -->'
OLD_MARK = '<!-- made by cards.py from '  # cards of the first version
HOOK_MARK = '# cards.py of the Orchestra board'
START = 'python -I "$CLAUDE_PROJECT_DIR/.localdev/kanban/cards.py" start'
HOOK = f'''#!/bin/sh
{HOOK_MARK}: makes the cards again from the task file of the main folder. It never stops a commit.
d=$(cd "$(git rev-parse --git-common-dir)/.." && pwd)
[ -f "$d/.localdev/kanban/cards.py" ] && (cd "$d" && env -u GIT_DIR -u GIT_INDEX_FILE python -I .localdev/kanban/cards.py sync >.localdev/kanban/hook.log 2>&1)
exit 0
'''
CONFIG = '''project_name: "%s"
default_status: "To do"
statuses: ["To do", "Planning", "Building", "Reviewing", "Fixing", "Waiting for you", "Blocked", "Ready", "Done"]
labels: []
date_format: "yyyy-mm-dd"
auto_open_browser: false
remote_operations: false
auto_commit: false
filesystem_only: true
check_active_branches: false
task_prefix: "%s"
'''


def load(home, name):
    try:
        with open(os.path.join(home, name), encoding='utf-8-sig') as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def put(path, text):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix='.tmp')  # the board can read at any moment
    with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    os.replace(tmp, path)


def rows(text, cfg):
    """The task rows of each table with a State or Status column. A row that cannot be read stops everything: no card changes."""
    states, part, col, out, keys = {**STATES, **{k.lower(): v for k, v in cfg.get('states', {}).items()}}, '', None, [], {}
    for line in text.splitlines():
        if line.startswith('#'):
            part = line.lstrip('# ').strip()
        if not line.lstrip().startswith('|'):
            col = None
            continue
        f = [x.strip().replace('\\|', '|') for x in re.split(r'(?<!\\)\|', line.strip().removeprefix('|').removesuffix('|'))]
        low = [x.lower() for x in f]
        if col is None:  # the head of a table
            find = lambda *names: next((low.index(n) for n in names if n in low), None)
            s, t = find('state', 'status'), find('task', 'title', 'name')
            col = dict(n=0, state=s, title=1 if t is None else t, size=find('size'), note=find('note', 'notes'), width=len(f)) if s is not None else {}
            continue
        if not col or not low[0].strip('-: '):
            continue
        if len(f) != col['width']:
            sys.exit(f'refused, no card changed: row {f[0]} has {len(f)} cells and its table has {col["width"]}')
        word, num = low[col['state']].strip('`* '), re.fullmatch(r'\D*?(\d+)(?:\.(\d+))?', f[0].strip('`* '))
        if word not in states or not num:
            sys.exit(f'refused, no card changed: row {f[0]}: ' + (f'the state "{word}" is unknown, add it to "states" in cards.json' if num else 'the first cell is not a number'))
        key = f'{int(num[1])}{int(num[2]):02d}' if num[2] else str(int(num[1]))  # 8.21 -> 821, 10.7 -> 1007
        if keys.setdefault(key, f[0]) != f[0]:
            sys.exit(f'refused, no card changed: the numbers {keys[key]} and {f[0]} give the same card')
        get = lambda k: f[col[k]] if col[k] is not None else ''
        out.append(dict(n=f[0].strip('`* '), key=key, title=get('title'), size=get('size'), state=states[word], note=get('note'), part=part))
    if not out:
        sys.exit('refused, no card changed: no table with a State or Status column')
    return out


def status(r, live, cfg):
    hit = lambda k: bool(cfg.get(k)) and re.search(cfg[k], r['note'], re.I)
    if r['state'] == 'Done':
        return 'Done'
    if r['state'] == 'Running':
        return live.get('step') or 'To do'  # started earlier, and no lane works on it now
    if live.get('step') == 'Waiting for you' or hit('waits') or r['state'] == 'Waiting for you' and not hit('later'):
        return 'Waiting for you'
    return 'To do'


def tasks_file(home, cfg):
    return os.path.join(home, '..', '..', cfg.get('tasks') or 'docs/TASKS.md')


def read_rows(home, cfg):
    with open(tasks_file(home, cfg), encoding='utf-8-sig') as f:
        out = rows(f.read(), cfg)
    path = cfg.get('done') and os.path.join(home, '..', '..', cfg['done'])
    if path and os.path.exists(path):
        with open(path, encoding='utf-8-sig') as f:
            have = {r['key'] for r in out}
            out += [r for r in rows(f.read(), cfg) if r['key'] not in have]
    return out


def sync(home):
    cfg, live = load(home, 'cards.json'), load(home, 'live.json')
    prefix, tasks = cfg.get('prefix', 'task'), read_rows(home, cfg)
    folder, have, changed = os.path.join(home, 'backlog', 'tasks'), {}, 0
    os.makedirs(folder, exist_ok=True)
    for f in os.listdir(folder):
        with open(os.path.join(folder, f), encoding='utf-8') as h:
            t = h.read()
        if MARK not in t and OLD_MARK not in t:
            sys.exit(f'refused, no card changed: {f} was not made by this tool. This project has its own cards, so it needs no connection')
        have[f.split(' - ')[0]] = (f, t)
    put(os.path.join(home, 'backlog', 'config.yml'), CONFIG % (cfg.get('name', 'project'), prefix))
    now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    for i, r in enumerate(tasks):
        key = f"{prefix}-{r['key']}"
        old, l = have.pop(key, None), live.get(r['n'], {})
        if r['state'] == 'Done' and not old:
            continue  # done before the board existed
        name = key + ' - ' + re.sub(r'[^A-Za-z0-9]+', '-', r['title']).strip('-')[:70] + '.md'
        title = f"{r['n']} {r['title']}".replace("'", "''")
        notes = [f'{k}: {l[v]}' for k, v in (('Progress', 'note'), ('Lane', 'lane')) if l.get(v)]
        if r['state'] == 'Running' and not l:
            notes = ['Progress: started earlier, no lane works on it now']
        body = (f"---\nid: {key.upper()}\ntitle: '{title}'\nstatus: {status(r, l, cfg)}\nassignee: []\nupdated_date: '@@'\nlabels: []\ndependencies: []\n"
                f"ordinal: {i + 1}\n---\n\n{MARK}\n\n## Description\n\n<!-- SECTION:DESCRIPTION:BEGIN -->\nTask {r['n']} of {cfg.get('tasks') or 'docs/TASKS.md'}, "
                f"part \"{r['part']}\"." + (f" Size {r['size']}." if r['size'] else '') + f"\n\n{r['note']}\n<!-- SECTION:DESCRIPTION:END -->\n\n## Implementation Notes\n\n"
                '<!-- SECTION:NOTES:BEGIN -->\n' + '\n'.join(notes if r['state'] != 'Done' else []) + '\n<!-- SECTION:NOTES:END -->\n')
        if old and old[0] == name and re.sub(r"updated_date: '[^']*'", "updated_date: '@@'", old[1], count=1) == body:
            continue
        put(os.path.join(folder, name), body.replace("'@@'", f"'{now}'", 1))
        if old and old[0] != name:
            os.remove(os.path.join(folder, old[0]))
        changed += 1
    for f, _ in have.values():  # the row is gone from the task file
        os.remove(os.path.join(folder, f))
        changed += 1
    print(f'{changed} cards changed')


def set_step(home, a):
    cfg = load(home, 'cards.json')
    r = next((r for r in read_rows(home, cfg) if r['n'] == a.task), None)
    if not r:
        sys.exit(f'no task {a.task} in the task file: add its row first')
    if r['state'] != 'Running' and a.step != 'Waiting for you':
        sys.exit(f'task {a.task} is not marked as running (for example `doing`) in the task file: mark it there first')
    live = load(home, 'live.json')
    live.setdefault(a.task, {}).update(step=a.step, **{k: re.sub(r'\s+', ' ', v) for k, v in (('lane', a.lane), ('note', a.note)) if v is not None})
    put(os.path.join(home, 'live.json'), json.dumps(live, indent=1, ensure_ascii=False))
    sync(home)


def git(root, *a):
    return subprocess.run(['git', *a], cwd=root, capture_output=True, text=True).stdout.strip()


def hooks(home, on):
    """The SessionStart hook in settings.local.json, and the two git hooks. A hook of somebody else stays as it is."""
    root = os.path.abspath(os.path.join(home, '..', '..'))
    os.makedirs(os.path.join(root, '.claude'), exist_ok=True)
    for p in ('.localdev/x', '.claude/settings.local.json') if on else ():
        if not git(root, 'check-ignore', p):
            with open(os.path.join(root, git(root, 'rev-parse', '--git-path', 'info/exclude')), 'a', encoding='utf-8', newline='\n') as f:
                f.write('\n' + ('.localdev/' if p.endswith('x') else p) + '\n')
    s = load(root, '.claude/settings.local.json')
    old = json.dumps(s)
    groups = [g for g in s.get('hooks', {}).get('SessionStart', []) if not any(h.get('command') == START for h in g.get('hooks', []))]
    if on:
        groups.append({'hooks': [{'type': 'command', 'command': START}]})
    s.setdefault('hooks', {})['SessionStart'] = groups
    if not groups:
        del s['hooks']['SessionStart']
    if not s['hooks']:
        del s['hooks']
    if json.dumps(s) != old:
        put(os.path.join(root, '.claude', 'settings.local.json'), json.dumps(s, indent=2, ensure_ascii=False) + '\n')
    folder = os.path.join(root, git(root, 'rev-parse', '--git-path', 'hooks'))
    os.makedirs(folder, exist_ok=True)
    for n in ('post-commit', 'post-merge'):
        p = os.path.join(folder, n)
        text = open(p, encoding='utf-8', errors='replace').read() if os.path.exists(p) else ''
        if text and 'cards.py' not in text:
            if on:
                print(f'{n}: the project has its own hook, so I left it. Add this line to it: python -I .localdev/kanban/cards.py sync')
        elif on:
            put(p, HOOK)
            os.chmod(p, 0o755)
        elif text:
            os.remove(p)


def install(home, tasks):
    cfg = load(home, 'cards.json')
    if tasks:
        cfg['tasks'] = tasks
    cfg.setdefault('tasks', 'docs/TASKS.md')
    cfg.setdefault('name', os.path.basename(os.path.abspath(os.path.join(home, '..', '..'))))
    if not os.path.exists(tasks_file(home, cfg)):
        sys.exit(f"no task file {cfg['tasks']}: give its path from the project folder")
    put(os.path.join(home, 'cards.json'), json.dumps(cfg, indent=1, ensure_ascii=False))
    sync(home)  # it refuses before a hook is made
    hooks(home, True)
    put(os.path.join(os.path.dirname(os.path.abspath(home)), 'Quadro.orquestra'), 'Orca opens this file with the board plugin.\n')  # the plugin opens this fixed name
    print('connected: the Orca text loads only inside an Orca terminal, from the next session or /clear')


def main(argv, home=HERE):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest='cmd', required=True)
    for c in ('sync', 'list', 'start', 'remove', 'test'):
        s.add_parser(c)
    s.add_parser('install').add_argument('--tasks')
    q = s.add_parser('set')
    q.add_argument('task'); q.add_argument('step', choices=STEPS); q.add_argument('--lane'); q.add_argument('--note')
    a = p.parse_args(argv)
    if a.cmd == 'test':
        test()
    elif a.cmd == 'start':
        if os.environ.get('ORCA_TERMINAL_HANDLE'):
            with open(os.path.join(home, 'orca.md'), encoding='utf-8') as f:
                print(f.read())
    elif a.cmd == 'set':
        set_step(home, a)
    elif a.cmd == 'list':
        cfg, live = load(home, 'cards.json'), load(home, 'live.json')
        for r in read_rows(home, cfg):
            if r['state'] != 'Done':
                print(f"{status(r, live.get(r['n'], {}), cfg):16} {r['n']:7} {r['title']}")
    elif a.cmd == 'install':
        install(home, a.tasks)
    elif a.cmd == 'remove':
        hooks(home, False)
        print('the hooks are gone; the cards stay in .localdev/kanban')
    else:
        sync(home)


def test():
    def refused(text, *a):
        try:
            main(list(a), home)
        except SystemExit as e:
            assert text in str(e), e
        else:
            raise AssertionError(f'{a} must refuse: {text}')
    with tempfile.TemporaryDirectory() as d:
        home, folder = os.path.join(d, '.localdev', 'kanban'), os.path.join(d, '.localdev', 'kanban', 'backlog', 'tasks')
        os.makedirs(home)
        subprocess.run(['git', 'init', '-q', d], check=True)
        def w(*r, head='| Number | Task | Size | State | Note |'):
            put(os.path.join(d, 'T.md'), f'# x\n## 8. Release\n\n{head}\n| --- | --- | --- | --- | --- |\n' + '\n'.join(r) + '\n\n| Key | Value |\n| --- | --- |\n| a | b |\n')
        def cards():
            return {f.split(' - ')[0]: open(os.path.join(folder, f), encoding='utf-8').read() for f in os.listdir(folder)}
        row = "| {} | It's a \\| b | S | {} | {} |".format
        put(os.path.join(home, 'cards.json'), json.dumps(dict(prefix='ms', states={'ok?': 'Waiting for you'}, waits='user says so', later='not now')))
        put(os.path.join(home, 'orca.md'), 'orca text')
        shutil.copy(os.path.abspath(__file__), os.path.join(home, 'cards.py'))
        os.makedirs(os.path.join(d, '.claude'))
        put(os.path.join(d, '.claude', 'settings.local.json'), '{"permissions": {"allow": ["x"]}}')
        w(row('8.1', 'done', ''), row('8.2', 'ready', 'n'), row('8.21', 'ready', 'Not before the user says so.'), row('8.3', 'ok?', 'n'), row('8.4', 'ok?', 'Not now'))
        main(['install', '--tasks', 'T.md'], home)
        assert os.path.exists(os.path.join(d, '.localdev', 'Quadro.orquestra'))
        c = cards()
        assert sorted(c) == ['ms-802', 'ms-803', 'ms-804', 'ms-821'] and "title: '8.2 It''s a | b'" in c['ms-802'], c
        assert [c[f'ms-8{k}'].split('status: ')[1].split('\n')[0] for k in ('02', '21', '03', '04')] == ['To do', 'Waiting for you', 'Waiting for you', 'To do']
        main(['install'], home)  # a second time changes nothing and adds no second hook
        s = load(d, '.claude/settings.local.json')
        assert s['permissions'] == {'allow': ['x']} and len(s['hooks']['SessionStart']) == 1 and cards() == c
        assert not git(d, 'status', '--short', '--', '.localdev', '.claude'), 'git must not see the Orca part'
        refused('marked as running', 'set', '8.2', 'Reviewing')
        w(row('8.2', 'doing', 'n'))
        main(['sync'], home)
        assert 'status: To do' in cards()['ms-802'] and 'no lane works' in cards()['ms-802']
        main(['set', '8.2', 'Reviewing', '--lane', 'go', '--note', 'two\nlines'], home)
        assert list(cards()) == ['ms-802'] and 'status: Reviewing' in cards()['ms-802'] and 'Progress: two lines\nLane: go' in cards()['ms-802']
        w(row('8.2', 'done', 'n'))
        subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'x'], cwd=d, check=True)
        if os.name == 'nt' or subprocess.run(['sh', '-c', 'command -v python'], capture_output=True).returncode == 0:
            assert 'status: Done' in cards()['ms-802'], 'the git hook must make the cards again'
        main(['sync'], home)
        for bad, text in ((row('8.2', 'dong', 'n'), '"dong" is unknown'), ('| 8.2 | a | S | done |', '4 cells'), (row('x', 'done', 'n'), 'not a number')):
            w(bad)
            refused(text, 'sync')
        w(row('8.02', 'ready', 'n'), row('8.2', 'ready', 'n'))
        refused('same card', 'sync')
        w('| AB-12 | plain | S | Open | n |', head='| Id | Title | Size | Status | Notes |')
        main(['sync'], home)
        assert list(cards()) == ['ms-12'], cards()  # the other row is gone, its card too
        put(os.path.join(d, 'D.md'), '| Id | Title | State |\n| --- | --- | --- |\n| 12 | plain | done |\n| 7 | old | done |\n')
        put(os.path.join(home, 'cards.json'), json.dumps({**load(home, 'cards.json'), 'done': 'D.md'}))
        w('| 13 | next | S | Open | n |', head='| Id | Title | Size | Status | Notes |')
        main(['sync'], home)
        assert sorted(cards()) == ['ms-12', 'ms-13'] and 'status: Done' in cards()['ms-12']  # moved to the done file: the card stays
        main(['remove'], home)
        assert 'hooks' not in load(d, '.claude/settings.local.json') and not os.path.exists(os.path.join(d, '.git', 'hooks', 'post-commit'))
        put(os.path.join(folder, 'ut-1 - own.md'), '---\nid: UT-1\n---\n')
        refused('its own cards', 'sync')
    print('ok')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main(sys.argv[1:])
