#!/usr/bin/env python3
"""State of an inspection: the areas of a repository, the audit findings of each area, the triage list and the
decisions. The files are in the git folder, so git never commits them. Dropped findings stay for later inspections.

Usage:
  inspection.py plan [--max-lines 4000]           suggests areas: folders of tracked files, big folders split
  inspection.py start --area <path>... [--rounds N] [--new]   areas in risk order; keeps the drops
  inspection.py next [--n 3]                      prints '<k> <area>' for the next areas not covered, or DONE: <reason>
  inspection.py round <area> <report.json>        records the findings of one area (--failed: closes it with none)
  inspection.py list                              writes and prints the triage list (dropped findings left out)
  inspection.py decide <id> fix|ticket|drop [--reason <text>]   ticket and drop: later inspections skip it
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
    p = gdir() / name
    tmp = p.with_name(p.name + '.tmp')
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, p)  # a failed write leaves the old file whole


def key(f):
    """Same file and same claim: one finding, also across inspections (used for drops)."""
    return f"{f.get('file')}|{' '.join(str(f.get('title', '')).lower().split())}"


def plan(files, max_lines, depth=1):
    """[(area, files, lines)]: top folders, and the subfolders of a folder above max_lines. An area that ends in '*'
    holds only the files directly in that folder, so no two areas overlap."""
    def split(paths, depth):
        groups = collections.defaultdict(list)
        for p, n in paths:
            parts = p.split('/')
            groups['/'.join(parts[:depth]) if len(parts) > depth else '/'.join(parts[:depth - 1] + ['*'])].append((p, n))
        out = []
        for area, items in sorted(groups.items()):
            lines = sum(n for _, n in items)
            deeper = any(len(p.split('/')) > depth + 1 for p, _ in items)
            out += split(items, depth + 1) if lines > max_lines and deeper and not area.endswith('*') else [(area, len(items), lines)]
        return out
    return split(files, depth)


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
        if not (str(f.get('file') or '').strip() and str(f.get('title') or '').strip()):  # the key: one per file and claim
            sys.exit(f'report has a finding with no "file" or no "title" ({f}): run the audit of this area again')
    return findings


def cell(v):
    return str('' if v is None else v).replace('|', '\\|').replace('\n', ' ')


def triage(st, drops):
    """Merged findings of all areas: one per key, dropped keys left out, ranked by group then size."""
    seen = {}
    for area in st['done']:
        for f in st['findings'].get(area, []):
            k = key(f)
            rank = (GROUPS.index(f['group']), SIZES.index(f['size']))
            if (k not in drops or k in st['decisions']) and (k not in seen or rank < seen[k][0]):  # keep the most severe copy
                seen[k] = (rank, dict(f, area=area))
    rows = [f for _, f in sorted(seen.values(), key=lambda x: (x[0], st['areas'].index(x[1]['area'])))]  # ties: area risk order
    for i, f in enumerate(rows, 1):
        f['id'] = i
        f['decision'] = st['decisions'].get(key(f), '')
    return rows


def main(a):
    if a.cmd == 'plan':
        files = []
        top, prefix = git('rev-parse', '--show-toplevel'), git('rev-parse', '--show-prefix').strip('/')
        for p in filter(None, git('ls-files', '-z', '--full-name').split('\0')):  # -z: no quoting of non-ASCII names
            try:
                with open(os.path.join(top, p), 'rb') as fh:
                    head = fh.read(8192)
                    if b'\0' in head:  # a binary file holds no code to audit; do not read the rest of it
                        continue
                    data = head + fh.read()
            except OSError:
                continue
            files.append((p, max(data.count(b'\n'), len(data) // 80)))  # a one-line bundle counts by its size
        for area, n, lines in plan(files, a.max_lines, len(prefix.split('/')) if prefix else 1):  # from the folder you are in
            print(f'{lines:7} lines {n:5} files  {area}')
        return
    if a.cmd == 'start':
        old = load('inspection.json', None)
        left = [x for x in old['areas'] if x not in old['done']] if old else []
        if old and old['done'] and left and len(old['done']) < old['rounds'] and not getattr(a, 'new', False):  # rounds left
            sys.exit(f"refused: an inspection is in progress ({len(old['done'])} of {len(old['areas'])} areas). "
                     'Continue it with next, or give --new to throw it away.')
        save('inspection.json', dict(areas=a.area, rounds=a.rounds or len(a.area), done=[], findings={}, decisions={}))
        print(f"inspection of {len(a.area)} areas, at most {a.rounds or len(a.area)} rounds; {len(load('inspection-drops.json', {}))} drops kept")
        return
    st, drops = load('inspection.json', None), load('inspection-drops.json', {})
    if st is None:
        sys.exit('no inspection here: run inspection.py start first')
    if a.cmd == 'next':
        left = [x for x in st['areas'] if x not in st['done']]
        room = st['rounds'] - len(st['done'])
        for old in gdir().glob('inspection-report-*.json'):  # a new batch starts with no report: a missing one is refused
            old.unlink()
        print('DONE: every area is covered' if not left else
              f"DONE: {st['rounds']} rounds done, not covered: {', '.join(left)}" if room <= 0 else '\n'.join(f"{st['areas'].index(x) + 1} {x}" for x in left[:min(a.n, room)]))  # k: the area's own report slot
    elif a.cmd == 'round':
        if a.area not in st['areas']:
            sys.exit(f'{a.area} is not an area of this inspection')
        if a.failed:  # the audit failed twice: close the area with no findings, and say so in list
            st['findings'][a.area] = []
            st.setdefault('failed', []).append(a.area)
        else:
            st['findings'][a.area] = read_report(a.file)
        st['done'].append(a.area)
        save('inspection.json', st)
        if not a.failed:  # used once, after the save: a later missing report is refused, not read again
            pathlib.Path(a.file).unlink()
        print(f"{a.area}: {len(st['findings'][a.area])} findings; {len(st['done'])} of {len(st['areas'])} areas covered")
    elif a.cmd == 'list':
        rows = triage(st, drops)
        lines = ['| # | Group | Size | Where | Finding | Case | Fix | Decision |', '| --- | --- | --- | --- | --- | --- | --- | --- |']
        lines += [f"| {f['id']} | {f['group']} | {f['size']} | `{cell(f.get('file'))}:{cell(f.get('line'))}` | {cell(f.get('title'))} | {cell(f.get('case'))} | {cell(f.get('fix'))} | {f['decision']} |"
                  for f in rows]
        if st.get('failed'):
            lines += ['', 'Not audited: ' + ', '.join(st['failed'])]
        (gdir() / 'inspection-list.md').write_text('\n'.join(lines) + '\n')
        print('\n'.join(lines))
    elif a.cmd == 'decide':
        rows = {f['id']: f for f in triage(st, drops)}
        if a.id not in rows:
            sys.exit(f'no finding #{a.id} in the triage list')
        f = rows[a.id]
        if a.what in ('drop', 'ticket'):  # a ticket holds the fault, so later inspections skip it too
            drops[key(f)] = dict(title=f.get('title'), file=f.get('file'), reason=a.reason or a.what)
        else:  # fix: if it was dropped before, later inspections report it again
            drops.pop(key(f), None)
        save('inspection-drops.json', drops)
        st['decisions'][key(f)] = a.what
        save('inspection.json', st)
        print(f"#{a.id} {a.what}: {f.get('title')}")


def test():
    import contextlib
    import io
    assert plan([('b/r.py', 100), ('b/c/y.py', 900), ('b/d/z.py', 900), ('r.md', 5)], 1000) == \
        [('*', 1, 5), ('b/*', 1, 100), ('b/c', 1, 900), ('b/d', 1, 900)]  # no two areas overlap
    assert cell('a | b\nc') == 'a \\| b c'
    st = dict(areas=['a', 'b'], done=['b', 'a'], decisions={}, findings={
        'a': [dict(group='nice', size='small', file='x', title='T one'), dict(group='must', size='small', file='w', title='W')],
        'b': [dict(group='must', size='small', file='y', title='t  TWO'), dict(group='nice', size='small', file='x', title='T ONE'),
              dict(group='must', size='large', file='w', title='W')]})
    rows = triage(st, {})
    assert [(f['title'], f['area']) for f in rows] == [('W', 'a'), ('t  TWO', 'b'), ('T ONE', 'b')], rows  # merged, ranked, area order
    assert [f['title'] for f in triage(st, {key(rows[0]): {}})] == ['t  TWO', 'T ONE']  # a drop stays out
    old = os.getcwd()
    with tempfile.TemporaryDirectory() as d:
        os.chdir(d)
        try:
            git('init', '-q')
            r = pathlib.Path(d, 'r.json')
            run = lambda **k: main(argparse.Namespace(**{'failed': False, 'new': True, 'rounds': None, **k}))

            def out(**k):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    run(**k)
                return buf.getvalue()

            def report(*titles):
                r.write_text(json.dumps({'findings': [dict(group='must', size='small', file=t, title=t) for t in titles]}))

            def refused(text, **k):
                try:
                    run(**k)
                    assert False, f'not refused: {k}'
                except SystemExit as e:
                    assert text in str(e), e

            r.write_text('```json\n{"findings": [{"group": "Must", "size": "Small", "file": "a.py", "title": "x"}, {"group": "nit", "file": "b", "title": "y"}]}\n```')
            assert [f['group'] for f in read_report(r)] == ['must', 'nice']  # fences and model words are accepted
            for bad in ('{"findings": [{"group": "major", "file": "a", "title": "x"}]}', '{"findings": [{"group": "must", "title": "no file"}]}', 'none'):
                r.write_text(bad)
                try:
                    read_report(r)
                    assert False, bad
                except SystemExit as e:
                    assert 'run the audit of this area again' in str(e), e
            # drops: ids stay stable after a drop; fix undoes a drop; ticket and drop are kept by a new inspection
            report('f1', 'f2', 'f3')
            run(cmd='start', area=['a', 'b'])
            run(cmd='round', area='a', file=str(r))
            refused('run the audit of this area again', cmd='round', area='b', file=str(r))  # a report is read once
            run(cmd='decide', id=1, what='drop', reason='x')
            run(cmd='decide', id=3, what='ticket', reason=None)
            run(cmd='decide', id=2, what='drop', reason='x')
            run(cmd='decide', id=2, what='fix', reason=None)  # the user changed their mind: no longer dropped
            assert load('inspection.json', None)['decisions'] == {'f1|f1': 'drop', 'f2|f2': 'fix', 'f3|f3': 'ticket'}
            assert list(load('inspection-drops.json', {})) == ['f1|f1', 'f3|f3']
            refused('--new', cmd='start', area=['a'], new=False)  # an inspection in progress stays
            report('f1', 'f2', 'f3')
            run(cmd='start', area=['a'])
            run(cmd='round', area='a', file=str(r))
            assert [f['file'] for f in triage(load('inspection.json', None), load('inspection-drops.json', {}))] == ['f2']
            run(cmd='start', area=['b'], new=False)  # a finished inspection allows start
            # next: several areas, each with its own report slot; a failed area closes; old reports go
            run(cmd='start', area=['x', 'y', 'z', 'w'], rounds=3)
            (gdir() / 'inspection-report-9.json').write_text('{}')
            assert out(cmd='next', n=3).split() == ['1', 'x', '2', 'y', '3', 'z']
            assert not (gdir() / 'inspection-report-9.json').exists()
            run(cmd='round', area='x', file=None, failed=True)
            assert out(cmd='next', n=1).split() == ['2', 'y'] and 'Not audited: x' in out(cmd='list')
            # plan: repository paths from a subfolder, binary files skipped, any name, a one-line bundle counts by size
            for path, data in (('src/api/h.py', b'x\n'), ('img/a.bin', b'\0\n' * 50000), ('caf\u00e9/x.py', b'x\n'), ('dist/app.min.js', b'x' * 800000)):
                pathlib.Path(d, path).parent.mkdir(parents=True, exist_ok=True)
                pathlib.Path(d, path).write_bytes(data)
            git('add', '-A')
            areas = {line.split()[-1]: int(line.split()[0]) for line in out(cmd='plan', max_lines=4000).splitlines()}
            assert 'img' not in areas and 'caf\u00e9' in areas and areas['dist'] >= 10000, areas
            os.chdir(pathlib.Path(d, 'src', 'api'))
            assert out(cmd='plan', max_lines=4000).split() == ['1', 'lines', '1', 'files', 'src/api']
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
    s.add_argument('--new', action='store_true', help='throw away an inspection in progress')
    sub.add_parser('next').add_argument('--n', type=int, default=1, help='areas for auditors that run at the same time')
    r = sub.add_parser('round')
    r.add_argument('area')
    r.add_argument('file', nargs='?')
    r.add_argument('--failed', action='store_true', help='the audit of this area failed twice: close it with no findings')
    sub.add_parser('list')
    d = sub.add_parser('decide')
    d.add_argument('id', type=int)
    d.add_argument('what', choices=('fix', 'ticket', 'drop'))
    d.add_argument('--reason')
    try:
        main(ap.parse_args())
    except subprocess.CalledProcessError as e:
        sys.exit(f"git {' '.join(e.cmd[1:])}: {e.stderr.strip()}")
