#!/usr/bin/env python3
"""State of an inspection: the areas of a repository, the audit findings of each area, the triage list and the
decisions. The files are in the git folder, so git never commits them. Dropped findings stay for later inspections.

Usage:
  inspection.py plan [--max-lines 4000]           suggests areas: folders of tracked files, big folders split
  inspection.py start --area <path>... [--rounds N] [--new]   areas in risk order; keeps the drops
  inspection.py next [--n 3]                      prints '<k> <area>' for the next areas not covered, or DONE: <reason>
  inspection.py round <area> <report.json>        records the findings of one area (--failed: closes it with none)
  inspection.py list                              writes and prints the triage list (dropped findings left out)
  inspection.py decide <id> fix|ticket|drop|done [--reason <text>]   done: the row was fixed or ticketed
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


def where(name):  # drops belong to the repository; the inspection and its reports belong to this worktree
    return pathlib.Path(git('rev-parse', '--path-format=absolute', '--git-common-dir')) if name == 'inspection-drops.json' else gdir()


def load(name, empty):
    p = where(name) / name
    return json.loads(p.read_text()) if p.exists() else empty


def save(name, data):
    p = where(name) / name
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
            if (k not in st.get('hidden', drops) or k in st['decisions']) and (k not in seen or rank < seen[k][0]):  # keep the most severe copy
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
        save('inspection.json', dict(areas=a.area, rounds=a.rounds or len(a.area), done=[], findings={}, decisions={},
                                     hidden=list(load('inspection-drops.json', {}))))  # drops made elsewhere later do not renumber this list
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
        failed = getattr(a, 'failed', False)
        st['failed'] = [y for y in st.get('failed', []) if y != a.area] + ([a.area] if failed else [])  # once, and only while it is true
        if failed:  # the audit failed twice: close the area with no findings, and say so in list
            st['findings'][a.area] = []
        else:
            st['findings'][a.area] = read_report(a.file)
        st['done'] = [x for x in st['done'] if x != a.area] + [a.area]
        save('inspection.json', st)
        if not failed:  # used once, after the save: a later missing report is refused, not read again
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
        before = st['decisions'].get(key(f))
        if a.what == 'drop' or (a.what == 'done' and before == 'ticket'):  # a ticket holds the fault: do not report it again
            drops[key(f)] = dict(title=f.get('title'), file=f.get('file'), reason=a.reason or ('ticketed' if a.what == 'done' else ''))
            save('inspection-drops.json', drops)
        elif a.what in ('fix', 'ticket') and drops.pop(key(f), None) is not None:  # the user changed a drop: report it again
            save('inspection-drops.json', drops)
        st['decisions'][key(f)] = a.what
        save('inspection.json', st)
        print(f"#{a.id} {a.what}: {f.get('title')}")


def test():
    t = {}  # one check for each round-1 finding; each runs alone, so one failure does not hide the others

    def check(name, fn):
        try:
            fn()
            t[name] = 'ok'
        except BaseException as e:  # SystemExit too: the report names the failing check
            t[name] = f'FAIL {type(e).__name__}: {e}'

    def f2():  # a folder with files and subareas: the direct files get their own area name
        got = plan([('b/r.py', 100), ('b/c/y.py', 900), ('b/d/z.py', 900), ('r.md', 5)], 1000)
        assert got == [('*', 1, 5), ('b/*', 1, 100), ('b/c', 1, 900), ('b/d', 1, 900)], got
    check('2 plan areas do not overlap', f2)

    def f6():
        assert cell('a | b\nc') == 'a \\| b c', cell('a | b\nc')
    check('6 table cells escaped', f6)

    def f13():  # the same finding in two areas: the merged row keeps the most severe copy
        st3 = dict(areas=['a', 'b'], done=['a', 'b'], decisions={}, findings={'a': [dict(group='nice', size='small', file='x.py', title='T')],
                                                           'b': [dict(group='must', size='small', file='x.py', title='T')]})
        rows = triage(st3, {})
        assert [(f['group'], f['area']) for f in rows] == [('must', 'b')], rows
    check('13 a duplicate keeps the most severe copy', f13)

    def f22():  # equal rows follow the risk order of the areas, not the order in which rounds ended
        st4 = dict(areas=['auth', 'docs'], done=['docs', 'auth'], decisions={},
                   findings={a: [dict(group='must', size='small', file=f'{a}.py', title='T')] for a in ('auth', 'docs')})
        assert [f['area'] for f in triage(st4, {})] == ['auth', 'docs'], triage(st4, {})
    check('22 equal rows follow the area order', f22)
    assert plan([('a/x.py', 10), ('b/c/y.py', 900), ('b/d/z.py', 900), ('r.md', 5)], 1000) == \
        [('*', 1, 5), ('a', 1, 10), ('b/c', 1, 900), ('b/d', 1, 900)]
    st = dict(areas=['a', 'b'], done=['a', 'b'], decisions={}, findings={
        'a': [dict(group='nice', size='small', file='x', title='T one'), dict(group='must', size='large', file='y', title='T two')],
        'b': [dict(group='must', size='small', file='y', title='t  TWO'), dict(group='should', size='small', file='z', title='T three')]})
    rows = triage(st, {})
    assert [(f['id'], f['title']) for f in rows] == [(1, 't  TWO'), (2, 'T three'), (3, 'T one')], rows  # one per key (the must/small copy), ranked
    assert [f['title'] for f in triage(st, {key(rows[0]): {}})] == ['T three', 'T one']  # a drop stays out
    old = os.getcwd()
    with tempfile.TemporaryDirectory() as d:
        os.chdir(d)
        try:
            git('init', '-q')
            r = pathlib.Path(d, 'r.json')
            r.write_text('```json\n{"findings": [{"group": "Must", "size": "Small", "file": "a.py", "title": "x"}, {"group": "nit", "file": "b.py", "title": "y"}]}\n```')
            assert [f['group'] for f in read_report(r)] == ['must', 'nice']
            run = lambda **k: main(argparse.Namespace(**k))
            run(cmd='start', area=['a', 'b'], rounds=None, new=True)
            run(cmd='round', area='a', file=str(r))
            run(cmd='decide', id=1, what='drop', reason='by design')
            run(cmd='start', area=['a'], rounds=None, new=True)  # a new inspection keeps the drop
            r.write_text('{"findings": [{"group": "must", "size": "small", "file": "a.py", "title": "x"}, {"group": "nit", "file": "b.py", "title": "y"}]}')
            run(cmd='round', area='a', file=str(r))
            assert [f.get('title') for f in triage(load('inspection.json', None), load('inspection-drops.json', {}))] == ['y']
            def f1():  # drop 1 then fix 3, in one answer: #3 is still the same row
                three = [dict(group='must', size='small', file=f'f{i}', title=f't{i}') for i in (1, 2, 3)]
                r.write_text(json.dumps({'findings': three}))
                run(cmd='start', area=['a'], rounds=None, new=True)
                run(cmd='round', area='a', file=str(r))
                run(cmd='decide', id=1, what='drop', reason='x')
                run(cmd='decide', id=3, what='fix', reason=None)
                st2 = load('inspection.json', None)
                assert st2['decisions'].get('f3|t3') == 'fix', st2['decisions']
            check('1 ids stay stable after a drop', f1)

            def f3():  # three auditors at once get three different areas
                run(cmd='start', area=['x', 'y', 'z', 'w'], rounds=3, new=True)
                import contextlib, io
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    run(cmd='next', n=3)
                assert out.getvalue().split() == ['1', 'x', '2', 'y', '3', 'z'], out.getvalue()  # k is the place in the area list
            check('3 next gives several areas', f3)

            def f4():  # plan in a subfolder prints paths from the repository root
                pathlib.Path(d, 'src', 'api').mkdir(parents=True)
                pathlib.Path(d, 'src', 'api', 'h.py').write_text('x\n')
                git('add', '-A')
                import contextlib, io
                out = io.StringIO()
                os.chdir(pathlib.Path(d, 'src', 'api'))
                try:
                    with contextlib.redirect_stdout(out):
                        run(cmd='plan', max_lines=4000)
                finally:
                    os.chdir(d)
                assert out.getvalue().split() == ['1', 'lines', '1', 'files', 'src/api'], out.getvalue()  # not all of src
            check('4 plan paths are repository paths', f4)

            def f5():  # a binary file counts no lines, and a non-ASCII name still counts
                pathlib.Path(d, 'img').mkdir()
                pathlib.Path(d, 'img', 'a.bin').write_bytes(b'\0\n' * 50000)
                pathlib.Path(d, 'café').mkdir()
                pathlib.Path(d, 'café', 'x.py').write_text('x\n')
                git('add', '-A')
                import contextlib, io
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    run(cmd='plan', max_lines=4000)
                areas = [line.split()[-1] for line in out.getvalue().splitlines()]
                assert 'café' in areas and 'img' not in areas, out.getvalue()
            check('5 plan skips binary files and reads any name', f5)

            def f6():  # an area whose audit failed twice is closed, so next moves on and list names it
                import contextlib, io
                run(cmd='start', area=['x', 'y'], rounds=None, new=True)
                run(cmd='round', area='x', file=None, failed=True)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    run(cmd='next', n=1)
                    run(cmd='list')
                assert out.getvalue().split('\n')[0] == '2 y' and 'Not audited: x' in out.getvalue(), out.getvalue()
            check('6 a failed area does not loop', f6)

            def f7():  # the user changes a drop to fix: later inspections see the finding again
                r.write_text(json.dumps({'findings': [dict(group='must', size='small', file='q', title='undo me')]}))
                run(cmd='start', area=['a'], rounds=None, new=True)
                run(cmd='round', area='a', file=str(r))
                run(cmd='decide', id=1, what='drop', reason='x')
                run(cmd='decide', id=1, what='fix', reason=None)
                assert 'q|undo me' not in load('inspection-drops.json', {}), load('inspection-drops.json', {})
            check('7 a changed drop leaves the drops', f7)

            def f8():  # start again by mistake, for example after a context reset: the rounds stay
                r.write_text(json.dumps({'findings': []}))
                run(cmd='start', area=['a', 'b'], rounds=None, new=True)
                run(cmd='round', area='a', file=str(r))
                try:
                    run(cmd='start', area=['a'], rounds=None, new=False)
                    assert False, 'start replaced an inspection in progress'
                except SystemExit as e:
                    assert '--new' in str(e), e
                assert load('inspection.json', None)['done'] == ['a']
            check('8 start keeps an inspection in progress', f8)

            def f9():  # a report is used once: a missing report later is refused, not read from an old batch
                r.write_text(json.dumps({'findings': []}))
                run(cmd='start', area=['a', 'b'], rounds=None, new=True)
                run(cmd='round', area='a', file=str(r))
                try:
                    run(cmd='round', area='b', file=str(r))
                    assert False, 'read an old report'
                except SystemExit as e:
                    assert 'run the audit of this area again' in str(e), e
            check('9 a report is read once', f9)

            def f10():  # a finished inspection does not block the next one
                r.write_text(json.dumps({'findings': []}))
                run(cmd='start', area=['a'], rounds=None, new=True)
                run(cmd='round', area='a', file=str(r))
                run(cmd='start', area=['b'], rounds=None, new=False)
                assert load('inspection.json', None)['areas'] == ['b']
            check('10 a finished inspection allows start', f10)

            def f11():  # an area audited again after a failure is no longer listed as not audited
                run(cmd='start', area=['x', 'y'], rounds=None, new=True)
                run(cmd='round', area='x', file=None, failed=True)
                run(cmd='round', area='x', file=None, failed=True)
                r.write_text(json.dumps({'findings': []}))
                run(cmd='round', area='x', file=str(r))
                assert load('inspection.json', None).get('failed', []) == [], load('inspection.json', None)
            check('11 a failed area audited again leaves the list', f11)

            def f12():  # a big file on one line (a minified bundle) counts by its size, not as zero lines
                pathlib.Path(d, 'dist').mkdir()
                pathlib.Path(d, 'dist', 'app.min.js').write_text('x' * 800000)
                git('add', '-A')
                import contextlib, io
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    run(cmd='plan', max_lines=4000)
                line = next(x for x in out.getvalue().splitlines() if x.endswith(' dist'))
                assert int(line.split()[0]) >= 10000, line
            check('12 a one-line bundle counts by size', f12)

            def f14():  # a drop made in a linked worktree is a drop of the whole repository
                subprocess.run(['git', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'w'], check=True, capture_output=True)
                wt = pathlib.Path(d).parent / (pathlib.Path(d).name + '-wt')
                git('worktree', 'add', '-q', str(wt))
                os.chdir(wt)
                try:
                    r.write_text(json.dumps({'findings': [dict(group='must', size='small', file='w', title='in wt')]}))
                    run(cmd='start', area=['a'], rounds=None, new=True)
                    run(cmd='round', area='a', file=str(r))
                    run(cmd='decide', id=1, what='drop', reason='x')
                finally:
                    os.chdir(d)
                    git('worktree', 'remove', '--force', str(wt))
                assert 'w|in wt' in load('inspection-drops.json', {}), 'the drop stayed in the worktree'
            check('14 drops are shared by all worktrees', f14)

            def f15():  # the state cannot be saved: the report stays, so no findings are lost
                r.write_text(json.dumps({'findings': []}))
                run(cmd='start', area=['a'], rounds=None, new=True)
                g = globals()
                real = g['save']
                g['save'] = lambda name, data: (_ for _ in ()).throw(OSError('disk full'))
                try:
                    run(cmd='round', area='a', file=str(r))
                except OSError:
                    pass
                finally:
                    g['save'] = real
                assert r.exists(), 'the report was deleted before the state was saved'
            check('15 the report stays until the state is saved', f15)

            def f16():  # a row that was fixed or ticketed is marked done, so it is not acted on again
                r.write_text(json.dumps({'findings': [dict(group='must', size='small', file='m', title='ticketed')]}))
                run(cmd='start', area=['a'], rounds=None, new=True)
                run(cmd='round', area='a', file=str(r))
                run(cmd='decide', id=1, what='ticket', reason=None)
                subprocess.run([sys.executable, os.path.abspath(__file__), 'decide', '1', 'done'], check=True, capture_output=True)  # the real CLI
                assert load('inspection.json', None)['decisions'] == {'m|ticketed': 'done'}
            check('16 an acted-on row is marked done', f16)

            def f17():  # a drop made elsewhere after start does not change this list
                r.write_text(json.dumps({'findings': [dict(group='must', size='small', file=f'h{i}', title='x') for i in (1, 2)]}))
                run(cmd='start', area=['a'], rounds=None, new=True)
                run(cmd='round', area='a', file=str(r))
                save('inspection-drops.json', dict(load('inspection-drops.json', {}), **{'h1|x': {}}))
                assert [f['file'] for f in triage(load('inspection.json', None), load('inspection-drops.json', {}))] == ['h1', 'h2']
            check('17 drops are fixed at start', f17)

            def f18():  # a write that fails half-way leaves the earlier state readable
                run(cmd='start', area=['a', 'b'], rounds=None, new=True)
                real = pathlib.Path.write_text
                def half(self, text, *k, **kw):
                    real(self, text[:5])
                    raise OSError('disk full')
                pathlib.Path.write_text = half
                try:
                    save('inspection.json', dict(load('inspection.json', None), done=['a']))
                except OSError:
                    pass
                finally:
                    pathlib.Path.write_text = real
                assert load('inspection.json', None)['areas'] == ['a', 'b']
            check('18 a failed save keeps the old state', f18)

            def f19():  # a report left by an earlier batch is gone when next gives a new batch
                run(cmd='start', area=['x', 'y'], rounds=None, new=True)
                old = gdir() / 'inspection-report-1.json'
                old.write_text(json.dumps({'findings': [dict(group='must', size='small', file='x', title='of x')]}))
                import contextlib, io
                with contextlib.redirect_stdout(io.StringIO()):
                    run(cmd='next', n=2)
                assert not old.exists(), 'an old report survived next'
            check('19 next clears old report files', f19)

            def f20():  # a finding with no file or no title is refused, so it cannot merge with others
                for bad in ({'group': 'must', 'title': 'Missing test'}, {'group': 'must', 'file': 'a.py', 'title': ' '}):
                    r.write_text(json.dumps({'findings': [bad]}))
                    try:
                        read_report(str(r))
                        assert False, f'accepted {bad}'
                    except SystemExit as e:
                        assert 'run the audit of this area again' in str(e), e
            check('20 a finding needs a file and a title', f20)

            def f21():  # a ticketed row marked done is not reported again; a dropped row marked done stays dropped
                r.write_text(json.dumps({'findings': [dict(group='must', size='small', file='t', title='ticketed'),
                                                      dict(group='must', size='small', file='u', title='dropped')]}))
                run(cmd='start', area=['a'], rounds=None, new=True)
                run(cmd='round', area='a', file=str(r))
                run(cmd='decide', id=1, what='ticket', reason=None)
                run(cmd='decide', id=1, what='done', reason=None)
                run(cmd='decide', id=2, what='drop', reason='x')
                run(cmd='decide', id=2, what='done', reason=None)
                drops = load('inspection-drops.json', {})
                assert 't|ticketed' in drops and 'u|dropped' in drops, list(drops)
            check('21 done keeps ticketed and dropped rows out', f21)

            for bad in ('{"findings": [{"group": "major"}]}', '{"findings": [{"group": "must", "size": "huge"}]}', 'none'):
                r.write_text(bad)
                try:
                    read_report(r)
                    assert False, bad
                except SystemExit as e:
                    assert 'run the audit of this area again' in str(e), e
        finally:
            os.chdir(old)
    bad = {k: v for k, v in t.items() if v != 'ok'}
    assert not bad, bad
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
    d.add_argument('what', choices=('fix', 'ticket', 'drop', 'done'))  # done: acted on, so never acted on again
    d.add_argument('--reason')
    try:
        main(ap.parse_args())
    except subprocess.CalledProcessError as e:
        sys.exit(f"git {' '.join(e.cmd[1:])}: {e.stderr.strip()}")
