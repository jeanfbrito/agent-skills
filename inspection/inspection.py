#!/usr/bin/env python3
"""State of an inspection: the areas of a repository, the audit findings of each area, the triage list and the
decisions. The files are in the git folder, so git never commits them. Dropped findings stay for later inspections.

Usage:
  inspection.py plan [--max-lines 4000]           suggests areas: folders of tracked files, big folders split
  inspection.py start --area <path>... [--rounds N]   areas in risk order; a new inspection keeps the drops
  inspection.py next                              prints the next area, or DONE: <reason>
  inspection.py round <area> <report.json>        records the findings of one area
  inspection.py list                              writes and prints the triage list (dropped findings left out)
  inspection.py decide <id> fix|ticket|drop [--reason <text>]
  inspection.py test                              self-check

report.json: {"findings": [{"group": "must|should|nice", "size": "small|medium|large", "file": "a.py", "line": 3,
                            "title": "...", "case": "...", "fix": "..."}]}
"""
import argparse
import collections
import json
import os
import pathlib
import subprocess
import sys
import tempfile

GROUPS = ('must', 'should', 'nice')
SIZES = ('small', 'medium', 'large')


def git(*args):
    return subprocess.run(['git', *args], capture_output=True, text=True, check=True).stdout.strip()


def gdir():
    return pathlib.Path(git('rev-parse', '--absolute-git-dir'))


def load(name, empty):
    p = gdir() / name
    return json.loads(p.read_text()) if p.exists() else empty


def save(name, data):
    (gdir() / name).write_text(json.dumps(data, indent=1))


def key(f):
    """Same file and same claim: one finding, also across inspections (used for drops)."""
    return f"{f.get('file')}|{' '.join(str(f.get('title', '')).lower().split())}"


def plan(files, max_lines):
    """[(area, files, lines)]: top folders, and the subfolders of a folder above max_lines."""
    def split(paths, depth):
        groups = collections.defaultdict(list)
        for p, n in paths:
            parts = p.split('/')
            groups['/'.join(parts[:depth]) if len(parts) > depth else '/'.join(parts[:depth - 1]) or '.'].append((p, n))
        out = []
        for area, items in sorted(groups.items()):
            lines = sum(n for _, n in items)
            deeper = any(len(p.split('/')) > depth + 1 for p, _ in items)
            out += split(items, depth + 1) if lines > max_lines and deeper and area != '.' else [(area, len(items), lines)]
        return out
    return split(files, 1)


def read_report(path):
    try:
        text = pathlib.Path(path).read_text()
        findings = json.loads(text[text.index('{'):text.rindex('}') + 1])['findings']
    except (OSError, ValueError, KeyError, TypeError) as e:
        sys.exit(f'report missing or not valid JSON ({e}): run the audit of this area again')
    if not (isinstance(findings, list) and all(isinstance(f, dict) for f in findings)):
        sys.exit('report "findings" is not a list of objects: run the audit of this area again')
    for f in findings:
        g = (str(f.get('group') or '').lower().replace('-', ' ').split() or [''])[0]
        f['group'] = 'nice' if g == 'nit' else g
        f['size'] = str(f.get('size') or 'medium').lower()
        if f['group'] not in GROUPS or f['size'] not in SIZES:
            sys.exit(f"report has group {f['group']!r} or size {f['size']!r} in {f.get('file')}: run the audit of this area again")
    return findings


def triage(st, drops):
    """Merged findings of all areas: one per key, dropped keys left out, ranked by group then size."""
    seen = {}
    for area in st['done']:
        for f in st['findings'].get(area, []):
            k = key(f)
            if k not in drops and k not in seen:
                seen[k] = dict(f, area=area)
    rows = sorted(seen.values(), key=lambda f: (GROUPS.index(f['group']), SIZES.index(f['size'])))
    for i, f in enumerate(rows, 1):
        f['id'] = i
        f['decision'] = st['decisions'].get(key(f), '')
    return rows


def main(a):
    if a.cmd == 'plan':
        files = []
        for p in git('ls-files').splitlines():
            try:
                files.append((p, sum(1 for _ in open(p, errors='replace'))))
            except OSError:
                pass
        for area, n, lines in plan(files, a.max_lines):
            print(f'{lines:7} lines {n:5} files  {area}')
        return
    if a.cmd == 'start':
        save('inspection.json', dict(areas=a.area, rounds=a.rounds or len(a.area), done=[], findings={}, decisions={}))
        print(f"inspection of {len(a.area)} areas, at most {a.rounds or len(a.area)} rounds; {len(load('inspection-drops.json', {}))} drops kept")
        return
    st, drops = load('inspection.json', None), load('inspection-drops.json', {})
    if st is None:
        sys.exit('no inspection here: run inspection.py start first')
    if a.cmd == 'next':
        left = [x for x in st['areas'] if x not in st['done']]
        print('DONE: every area is covered' if not left else
              f"DONE: {st['rounds']} rounds done, not covered: {', '.join(left)}" if len(st['done']) >= st['rounds'] else left[0])
    elif a.cmd == 'round':
        if a.area not in st['areas']:
            sys.exit(f'{a.area} is not an area of this inspection')
        st['findings'][a.area] = read_report(a.file)
        st['done'] = [x for x in st['done'] if x != a.area] + [a.area]
        save('inspection.json', st)
        print(f"{a.area}: {len(st['findings'][a.area])} findings; {len(st['done'])} of {len(st['areas'])} areas covered")
    elif a.cmd == 'list':
        rows = triage(st, drops)
        lines = ['| # | Group | Size | Where | Finding | Case | Fix | Decision |', '| --- | --- | --- | --- | --- | --- | --- | --- |']
        lines += [f"| {f['id']} | {f['group']} | {f['size']} | `{f.get('file')}:{f.get('line')}` | {f.get('title')} | {f.get('case', '')} | {f.get('fix', '')} | {f['decision']} |"
                  for f in rows]
        (gdir() / 'inspection-list.md').write_text('\n'.join(lines) + '\n')
        print('\n'.join(lines))
    elif a.cmd == 'decide':
        rows = {f['id']: f for f in triage(st, drops)}
        if a.id not in rows:
            sys.exit(f'no finding #{a.id} in the triage list')
        f = rows[a.id]
        if a.what == 'drop':
            drops[key(f)] = dict(title=f.get('title'), file=f.get('file'), reason=a.reason or '')
            save('inspection-drops.json', drops)
        st['decisions'][key(f)] = a.what
        save('inspection.json', st)
        print(f"#{a.id} {a.what}: {f.get('title')}")


def test():
    assert plan([('a/x.py', 10), ('b/c/y.py', 900), ('b/d/z.py', 900), ('r.md', 5)], 1000) == \
        [('.', 1, 5), ('a', 1, 10), ('b/c', 1, 900), ('b/d', 1, 900)]
    st = dict(done=['a', 'b'], decisions={}, findings={
        'a': [dict(group='nice', size='small', file='x', title='T one'), dict(group='must', size='large', file='y', title='T two')],
        'b': [dict(group='must', size='small', file='y', title='t  TWO'), dict(group='should', size='small', file='z', title='T three')]})
    rows = triage(st, {})
    assert [(f['id'], f['title']) for f in rows] == [(1, 'T two'), (2, 'T three'), (3, 'T one')], rows  # one per key, ranked
    assert [f['title'] for f in triage(st, {key(rows[0]): {}})] == ['T three', 'T one']  # a drop stays out
    old = os.getcwd()
    with tempfile.TemporaryDirectory() as d:
        os.chdir(d)
        try:
            git('init', '-q')
            r = pathlib.Path(d, 'r.json')
            r.write_text('```json\n{"findings": [{"group": "Must", "size": "Small", "file": "a.py", "title": "x"}, {"group": "nit"}]}\n```')
            assert [f['group'] for f in read_report(r)] == ['must', 'nice']
            run = lambda **k: main(argparse.Namespace(**k))
            run(cmd='start', area=['a', 'b'], rounds=None)
            run(cmd='round', area='a', file=str(r))
            run(cmd='decide', id=1, what='drop', reason='by design')
            run(cmd='start', area=['a'], rounds=None)  # a new inspection keeps the drop
            run(cmd='round', area='a', file=str(r))
            assert [f.get('title') for f in triage(load('inspection.json', None), load('inspection-drops.json', {}))] == [None]
            for bad in ('{"findings": [{"group": "major"}]}', '{"findings": [{"group": "must", "size": "huge"}]}', 'none'):
                r.write_text(bad)
                try:
                    read_report(r)
                    assert False, bad
                except SystemExit as e:
                    assert 'run the audit of this area again' in str(e), e
        finally:
            os.chdir(old)
    print('ok')


if __name__ == '__main__':
    if sys.argv[1:] == ['test']:
        test()
        sys.exit()
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('plan').add_argument('--max-lines', type=int, default=4000)
    s = sub.add_parser('start')
    s.add_argument('--area', action='append', required=True)
    s.add_argument('--rounds', type=int)
    sub.add_parser('next')
    r = sub.add_parser('round')
    r.add_argument('area')
    r.add_argument('file')
    sub.add_parser('list')
    d = sub.add_parser('decide')
    d.add_argument('id', type=int)
    d.add_argument('what', choices=('fix', 'ticket', 'drop'))
    d.add_argument('--reason')
    try:
        main(ap.parse_args())
    except subprocess.CalledProcessError as e:
        sys.exit(f"git {' '.join(e.cmd[1:])}: {e.stderr.strip()}")
