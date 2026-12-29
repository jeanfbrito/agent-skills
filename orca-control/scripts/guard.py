#!/usr/bin/env python3
"""Watch and steer any project that an Orca server runs. The settings come from the project folder on that server.

  guard.py                                 every project of every machine, and whether a coordinator runs
  guard.py <project>                       its folder, coordinator, branch, card count, and the settings files it has
  guard.py <project> rules                 the text of its limits file and its run profile: read them first
  guard.py <project> cards [30,53|blocked] count per status and open cards; the notes of some cards; the blocked ones.
                                           With no cards: the rows of the file that the profile names (`Task list: <path>`)
  guard.py <project> coord                 the coordinator's screen
  guard.py <project> coord "message"       send "Night guard. message", wait until it is idle, print the screen
  guard.py <project> connect [<task file>] make the cards of the board from the project's own task file, and load the Orca text only
                                           inside Orca. The project works without Orca as before. `connect remove` takes the hooks away
  guard.py <project> ps '<PowerShell>'     one command in the project folder
  guard.py test                            self-check, no network

<project> is a name from the list, or <machine>/<name> when two machines have it. --terminal <handle> picks the
coordinator when no terminal of the project has a title that starts with "Coord".

Only the machines are configured on this computer, in ~/.config/orquestra/board.json (the board plugin reads it too):
  [{"machine": "pc1", "orca": "<name in `orca environment list`>", "ssh": ["user@host"]}]
A project is found with `orca repo list` on its server. So a project that moves to another machine needs no change here:
copy the folder with its .localdev, and add it to Orca there (`orca repo add`).
"""
# shortcut: Windows hosts only (PowerShell over SSH), add a sh variant when a project runs on Linux
import base64
import collections
import concurrent.futures
import json
import os
import re
import subprocess
import sys

CONFIG = os.environ.get('BOARD_DATA') or os.path.expanduser('~/.config/orquestra')
OLD = dict(maquina='machine')  # the board reads the Portuguese key too
RULES = '.claude/rules/limits.md', '.claude/limits.md', '.localdev/workflow/orquestra.md'
HAS = 'CLAUDE.md', 'AGENTS.md', *RULES, '.localdev/workflow/plans', '.localdev/kanban/backlog/tasks', '.localdev/awesomeness'
TASK_FILE = '=== task list '
CARDS = r'''$k='.localdev\kanban\backlog\tasks'; if(-not(Test-Path $k)){$f='.localdev\workflow\orquestra.md'
 $l=if(Test-Path $f){Get-Content $f -Encoding UTF8|Select-String '^\W*Task list:\W*([^`\s]+)'|select -First 1}
 if(-not $l){'no cards: '+$k+' does not exist, and '+$f+' has no "Task list: <path>" line';exit}
 $p=$l.Matches.Groups[1].Value; if(-not(Test-Path -LiteralPath $p)){'no cards: the task list '+$p+' does not exist';exit}
 '=== task list '+$p; Get-Content -LiteralPath $p -Encoding UTF8; exit}
$want=@(WANT); $c=Get-ChildItem $k -File -Filter *.md|%{$t=@(Get-Content -LiteralPath $_.FullName -Encoding UTF8)
 $s="$(($t|Select-String '^status: *(.*)'|select -First 1).Matches.Groups[1].Value)"
 [pscustomobject]@{Id=($_.Name -replace '^[A-Za-z]+-([0-9a-z.]+) .*','$1');Status=$s;Name=$_.BaseName;Text=$t}}
if($want){$show=$c|?{$want -contains $_.Id -or ($want -contains 'blocked' -and $_.Status -match '^(Blocked|Waiting)')}
 $show|%{"=== $($_.Name)";$_.Text|Select-String '^(status|title|updated_date|dependencies):|^(Progress|Missing|Review|Effort|Exception|Lane|Commit):'|%{$_.Line.Substring(0,[Math]::Min(700,$_.Line.Length))}}
}else{$c|group Status|%{'{0,4} {1}' -f $_.Count,$_.Name};'';$c|?{$_.Status -ne 'Done'}|sort Status|%{'{0,-16} {1}' -f $_.Status,$_.Name}}'''


def fail(text):
    sys.exit(f'guard: {text}')


def orca(m, *a, timeout=40):
    r = subprocess.run(['orca', *a, '--environment', m['orca'], '--json'], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    try:
        return json.loads(r.stdout)['result']
    except (ValueError, KeyError, TypeError):
        raise RuntimeError(((r.stdout + r.stderr).strip() or 'no answer')[:300]) from None


def machines():
    """One entry per Orca server: board.json can name the same server once per project."""
    try:
        entries = json.load(open(os.path.join(CONFIG, 'board.json')))
    except OSError as e:
        fail(f'{e}: write it as `guard.py --help` shows')
    out = {}
    for e in entries:
        e = {OLD.get(k, k): v for k, v in e.items()}
        out.setdefault(e['orca'], dict(machine=e.get('machine') or e['orca'], orca=e['orca'], ssh=e['ssh']))
    return list(out.values())


def norm(path):
    return norm_slash(path or '').lower()


def projects(ms):
    """([project], [error line]). One server that does not answer does not hide the others."""
    def one(m):
        try:
            terms = orca(m, 'terminal', 'list')['terminals']
            return [dict(m, name=r['displayName'], root=r['path'], coord=coordinator(terms, r['path'])) for r in orca(m, 'repo', 'list')['repos']], ''
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            return [], f"{m['machine']}: no answer from Orca ({' '.join(str(e).split())[:160]})"
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        got = list(ex.map(one, ms))
    return [p for ps, _ in got for p in ps], [e for _, e in got if e]


def coordinator(terms, root):
    """The handle of the coordinator of this project: another project on the same server has its own."""
    return next((t['handle'] for t in terms if norm(t.get('worktreePath')) == norm(root) and (t.get('title') or '').startswith('Coord')), None)


def pick(ps, errors, want):
    hit = [p for p in ps if want.lower() in (p['name'].lower(), f"{p['machine']}/{p['name']}".lower())]
    if len(hit) == 1:
        return hit[0]
    names = ', '.join(f"{p['machine']}/{p['name']}" for p in (hit or ps)) or 'none'
    fail(f"{'more than one project' if hit else 'no project'} {want!r}. Known: {names}" + ''.join(f'\n  {e}' for e in errors))


def quote(s):
    return "'" + s.replace("'", "''") + "'"


def ps(p, script):
    script = ("$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
              f"Set-Location -LiteralPath {quote(p['root'])} -ErrorAction Stop;{script}")
    enc = base64.b64encode(script.encode('utf-16le')).decode()
    r = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', '-o', 'LogLevel=ERROR', *p['ssh'],
                        'powershell -NoProfile -EncodedCommand ' + enc], capture_output=True, timeout=300, stdin=subprocess.DEVNULL)
    out = r.stdout.decode('utf-8', 'replace').replace('\r', '')
    if r.returncode:
        print(out, end='')
        fail(f"{p['machine']}: exit {r.returncode}. {r.stderr.decode('utf-8', 'replace').strip()[:600]}")
    return out


def info(p):
    print(f"{p['machine']}/{p['name']}\n  folder: {p['root']}\n  coordinator: {p['coord'] or 'none running'}")
    print(ps(p, "'  '+(git log -1 --format='last commit: %h %ad %s' --date=iso);'  branch: '+(git branch --show-current);"
             f"foreach($f in {','.join(quote(h) for h in HAS)}){{if(Test-Path $f){{'  has '+$f}}}};"
             "$k='.localdev/kanban/backlog/tasks';if(Test-Path $k){'  cards: '+@(Get-ChildItem $k -Filter *.md).Count};exit 0"), end='')


def rules(p):
    print(ps(p, f"$n=0;foreach($f in {','.join(quote(r) for r in RULES)}){{if(Test-Path $f){{$n++;'=== '+$f;Get-Content $f -Encoding UTF8}}}};"
             "if(-not $n){'no limits file and no run profile in this project'};exit 0"), end='')


def task_rows(text, want):
    """The rows of the tables with a State or Status column: open rows cut to one line, or whole rows by number or state."""
    rows, col = [], None
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip('|').split('|')] if line.lstrip().startswith('|') else []
        head = [i for i, c in enumerate(cells) if c.lower() in ('state', 'status')]
        if not cells or head:
            col = head[0] if head else None
        elif col is not None and len(cells) > col and cells[col].strip('-: '):
            rows.append((cells[0], cells[col].strip('`*'), line.strip()))
    if not rows:
        return 'no table with a State or Status column'
    if want:
        want = [w.lower() for w in want]
        return '\n'.join(r[2] for r in rows if r[0].lower() in want or r[1].lower() in want) or 'no row with that number or state'
    count = collections.Counter(r[1] for r in rows)
    return '\n'.join([f'{n:4} {s}' for s, n in count.most_common()] + [''] + [r[2][:200] for r in rows if r[1].lower() != 'done'])


def cards(p, want):
    ids = [w.lstrip('-') for w in re.split(r'[,\s]+', want) if w]
    out = ps(p, CARDS.replace('WANT', ','.join(quote(i) for i in ids)) + '\nexit 0')
    if out.startswith(TASK_FILE):
        name, _, text = out.partition('\n')
        out = f'{name}\n{task_rows(text, ids)}\n'
    print(out, end='')


def coord(p, terminal, text):
    h = terminal or p['coord']
    if not h:
        fail(f"no terminal of {p['name']} has a title that starts with \"Coord\". Give --terminal <handle> from "
             f"`orca terminal list --environment {p['orca']}`")
    if text:
        try:
            sent = orca(p, 'terminal', 'send', '--terminal', h, '--enter', '--wait-submit', '30', '--text', 'Night guard. ' + text, timeout=60)
        except (RuntimeError, subprocess.TimeoutExpired) as e:  # it can have arrived: do not send it twice
            fail(f'send failed. Before you send again, read the screen, or use the --retry-request ID if the text has one.\n{e}')
        print('sent:', json.dumps(sent)[:300])
        r = subprocess.run(['orca', 'terminal', 'wait', '--environment', p['orca'], '--terminal', h, '--for', 'tui-idle', '--timeout-ms', '400000'], capture_output=True)
        if r.returncode:
            print('WARNING: not idle after 400 s; the screen below is from the middle of its work')
    tail = orca(p, 'terminal', 'read', '--terminal', h, '--screen')['terminal']['tail']
    print('\n'.join(line for line in tail if line.strip(' ─')))


def connect(p, what):
    src = os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', 'connect')
    run = "python -I '.localdev/kanban/cards.py' "
    if what != 'remove':
        ps(p, "New-Item -ItemType Directory -Force '.localdev/kanban' | Out-Null; exit 0")
        files = [os.path.join(src, f) for f in ('cards.py', 'orca.md')]
        r = subprocess.run(['scp', '-q', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', *p['ssh'][:-1], *files,
                            f"{p['ssh'][-1]}:{norm_slash(p['root'])}/.localdev/kanban/"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if r.returncode:
            fail(f"copy failed: {r.stderr.strip()[:300]}")
    print(ps(p, f"{run}{'remove' if what == 'remove' else 'install' + (f' --tasks {quote(what)}' if what else '')} 2>&1 | % {{ \"$_\" }}; exit $LASTEXITCODE"), end='')


def norm_slash(path):
    return path.replace('\\', '/').rstrip('/')


def test():
    a, b = dict(handle='t1', title='Coordenador', worktreePath='C:\\Dev\\One'), dict(handle='t2', title='Coordinator', worktreePath='D:/two')
    assert coordinator([a, b], 'D:/two') == 't2' and coordinator([a, b], 'c:/dev/one/') == 't1'  # two projects, one server
    assert coordinator([dict(a, title='worker')], 'C:/Dev/One') is None
    ps_ = [dict(machine='m1', name='Game'), dict(machine='m2', name='game'), dict(machine='m1', name='Sim')]
    assert pick(ps_, [], 'sim') is ps_[2] and pick(ps_, [], 'm2/game') is ps_[1]
    for bad, text in (('game', 'more than one'), ('x', 'm3: no answer')):
        try:
            pick(ps_, ['m3: no answer'], bad)
            assert False, bad
        except SystemExit as e:
            assert text in str(e), e
    assert quote("D:/it's") == "'D:/it''s'"
    table = '| Number | Task | State | Note |\n| --- | :-: | --- | --- |\n| 1.1 | walk | done | |\n| 1.2 | run | `ready` | a \\| b |\n| 1.3 | fly | ok? | x |\n'
    other = '\n| Key | Value |\n| --- | --- |\n| 1.2 | no task |\n'
    assert task_rows(table + other, []).split('\n\n')[1].splitlines() == ['| 1.2 | run | `ready` | a \\| b |', '| 1.3 | fly | ok? | x |']
    assert task_rows(table + other, ['1.2']).startswith('| 1.2 | run') and '\n' not in task_rows(table + other, ['1.2'])
    assert task_rows(table, ['OK?']) == '| 1.3 | fly | ok? | x |' and 'no row' in task_rows(table, ['9']) and 'no table' in task_rows(other, [])
    print('ok')


def main(a):
    if a in (['-h'], ['--help']):
        return print(__doc__.strip())
    if a == ['test']:
        return test()
    terminal = None
    if '--terminal' in a:
        i = a.index('--terminal')
        terminal = a[i + 1] if len(a) > i + 1 else fail('--terminal needs a handle')
        del a[i:i + 2]
    found, errors = projects(machines())
    if not a:
        for p in found:
            print(f"{p['machine']}/{p['name']:24} {'coordinator ' + p['coord'] if p['coord'] else 'no coordinator':52} {p['root']}")
        print('\n'.join(errors), end='\n' if errors else '')
        return
    p, cmd, rest = pick(found, errors, a[0]), a[1] if len(a) > 1 else 'info', ' '.join(a[2:])
    if cmd == 'info':
        info(p)
    elif cmd == 'rules':
        rules(p)
    elif cmd == 'cards':
        cards(p, rest)
    elif cmd == 'connect':
        connect(p, rest)
    elif cmd == 'coord':
        coord(p, terminal, rest)
    elif cmd == 'ps' and rest:
        print(ps(p, rest), end='')
    else:
        fail(f'no command {cmd!r}. See guard.py --help')


if __name__ == '__main__':
    main(sys.argv[1:])
