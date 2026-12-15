#!/usr/bin/env python3
"""State and stop rules of the polishing loop. The state is in <git dir>/polishing.json, so git never commits it.

Usage:
  loop.py start --base <ref> [--max 4] [--check "<command>"]   refuses the base branch and a dirty tree
  loop.py round <findings.json>   records one review, prints DONE, CONTINUE, LAST: <reason> or STOP: <reason>
                                  LAST: fix these findings and record them; the loop then ends with no new review
  loop.py fixed [--skip "<title>: <evidence>"]...   ends the fix step: records its commits and the rejected findings
  loop.py status                  prints the settings and every round (use it to resume, and for the reviewer)
  loop.py test                    self-check

findings.json: {"findings": [{"group": "must|should|nice|pre-existing", "file": "a.py", "line": 3,
                              "title": "...", "reverses": null}]}
"""
import argparse
import json
import os
import pathlib
import subprocess
import sys
import tempfile


def git(*args):
    return subprocess.run(['git', *args], capture_output=True, text=True, check=True).stdout.strip()


def state_path():
    return pathlib.Path(git('rev-parse', '--absolute-git-dir'), 'polishing.json')


MAX_ROUNDS = 4  # the late rounds of a long loop found edge cases, and each fix added code to review again
QUIET_FROM = 2  # from this round, a round with no must and at most 2 should findings is the last one
FIX = {'must', 'should', 'nice'}  # polishing fixes the nits too; only pre-existing faults stay out


def read_report(path):
    """The findings of a reviewer report, with each group as must, should, nice or pre-existing.
    A model can fence the JSON or write 'Must' or 'nice-to-have': accept that. Exit on anything else."""
    try:
        text = pathlib.Path(path).read_text()
        findings = json.loads(text[text.index('{'):text.rindex('}') + 1])['findings']
    except (OSError, ValueError, KeyError, TypeError) as e:
        sys.exit(f'report missing or not valid JSON ({e}): run the review of this round again')
    if not (isinstance(findings, list) and all(isinstance(f, dict) for f in findings)):
        sys.exit('report "findings" is not a list of objects: run the review of this round again')
    for f in findings:
        word = (str(f.get('group') or '').lower().replace('-', ' ').split() or [''])[0]
        word = 'nice' if word == 'nit' else word
        f['group'] = 'pre-existing' if word.startswith('pre') else word
        if f['group'] not in FIX | {'pre-existing'}:
            sys.exit(f"report has an unknown group {f.get('group')!r} in {f.get('file')}: run the review of this round again")
    return findings


def decide(st, findings):
    """The stop rules. st: max, rounds (each with a count). Returns DONE, CONTINUE, 'LAST: <reason>' or 'STOP: <reason>'."""
    counted = [f for f in findings if f.get('group') in FIX]
    counts = [r['count'] for r in st['rounds']] + [len(counted)]
    if not counted:
        return 'DONE'
    back = [f"{f.get('file')}: {f.get('title')} (round {f['reverses']})" for f in counted if f.get('reverses')]
    if back:
        return 'STOP: a finding undoes an earlier fix, so the reviews go in a circle: ' + '; '.join(back)
    groups = [f['group'] for f in counted]
    if len(counts) >= QUIET_FROM and 'must' not in groups and groups.count('should') <= 2:
        return f'LAST: a quiet round ({len(counted)} small findings): fix them, then the loop ends'
    if len(counts) > st['max']:
        return f"STOP: {st['max']} rounds done and {len(counted)} findings are still open"
    if len(counts) >= 3 and counts[-1] >= counts[-2] >= counts[-3]:
        return f'STOP: the finding count did not go down in two rounds ({counts[-3]}, {counts[-2]}, {counts[-1]})'
    return 'CONTINUE'


def main(a):
    p = state_path()
    if a.cmd == 'start':
        branch = git('rev-parse', '--abbrev-ref', 'HEAD')
        remote, _, rest = a.base.partition('/')
        base_name = rest if remote in git('remote').split() else a.base  # origin/release/1.2 -> release/1.2
        if branch in ('HEAD', base_name, 'main', 'master', 'develop'):
            sys.exit(f'refused: the loop commits, and {branch} is not a work branch. Make a branch first.')
        if git('status', '--porcelain', '--untracked-files=no'):
            sys.exit('refused: the tree has changes. Commit or stash them, so each loop commit holds only its own fixes.')
        git('rev-parse', '--verify', a.base)  # fails on a wrong base
        p.write_text(json.dumps(dict(branch=branch, base=a.base, max=a.max, check=a.check, rounds=[]), indent=1))
        print(f'started on {branch}, base {a.base}, at most {a.max} rounds')
        return
    if not p.exists():
        sys.exit('no polishing state on this branch: run loop.py start first')
    st = json.loads(p.read_text())
    branch = git('rev-parse', '--abbrev-ref', 'HEAD')
    if a.cmd != 'status' and st['branch'] != branch:
        sys.exit(f"refused: the state belongs to {st['branch']}, not {branch}. Run loop.py start.")
    if a.cmd == 'round':
        last = st['rounds'][-1] if st['rounds'] else None
        if last and last['verdict'] == 'CONTINUE' and not last.get('fixed'):
            sys.exit('refused: the last round has no recorded fix step. Fix, commit, then run loop.py fixed first.')
        if last and last['verdict'] != 'CONTINUE':
            sys.exit(f"refused: this loop already ended ({last['verdict'][:40]}). Run loop.py start for a new loop.")
        findings = read_report(a.file)
        verdict = decide(st, findings)
        st['rounds'].append(dict(head=git('rev-parse', 'HEAD'), verdict=verdict, commits=[],
                                 count=sum(f.get('group') in FIX for f in findings),
                                 findings=[{k: f.get(k) for k in ('group', 'file', 'line', 'title')} for f in findings]))
        p.write_text(json.dumps(st, indent=1))
        print(verdict)
    elif a.cmd == 'fixed':
        if not st['rounds']:
            sys.exit('no round yet: run loop.py round first')
        r = st['rounds'][-1]
        r['commits'] = git('rev-list', '--reverse', f"{r['head']}..HEAD").split()
        r['skipped'], r['fixed'] = a.skip or [], True  # a round can end with no commit: every finding was wrong
        p.write_text(json.dumps(st, indent=1))
        print(f"round {len(st['rounds'])}: {len(r['commits'])} commits, {len(r['skipped'])} findings rejected"
              + ('; the loop ended' if r['verdict'].startswith('LAST') else ''))
    else:
        print(json.dumps(st, indent=1))


def test():
    st = dict(max=3, rounds=[])
    must, nice = dict(group='must', file='a.py', title='x'), dict(group='nice', file='a.py', title='y')
    assert decide(st, [dict(group='pre-existing')]) == 'DONE'
    assert decide(st, [nice]) == 'CONTINUE'  # a nit is fixed too; round 1 is never the last
    assert decide(st, [must]) == 'CONTINUE'
    one = dict(st, rounds=[{'count': 5}])
    should = dict(group='should', file='a.py', title='z')
    assert decide(one, [should, should, nice]).startswith('LAST: a quiet round')  # round 2, no must, 2 should
    assert decide(one, [should] * 3) == 'CONTINUE' and decide(one, [must]) == 'CONTINUE'
    assert decide(st, [dict(must, reverses=1)]).startswith('STOP: a finding undoes')
    assert decide(dict(st, rounds=[{'count': 3}, {'count': 2}, {'count': 1}]), [must]).startswith('STOP: 3 rounds')
    assert decide(dict(st, max=20, rounds=[{'count': 3}, {'count': 2}]), [must, must]) == 'CONTINUE'
    assert decide(dict(st, max=20, rounds=[{'count': 2}, {'count': 2}]), [must, must]).startswith('STOP: the finding count')
    assert decide(dict(st, max=9, rounds=[{'count': 4}, {'count': 2}]), [must]) == 'CONTINUE'
    # reports as a model writes them
    with tempfile.TemporaryDirectory() as d:
        r = pathlib.Path(d, 'r.json')
        r.write_text('```json\n{"findings": [{"group": "Must", "file": "a.py"}, {"group": "nice-to-have"}, {"group": "Pre-existing"}, {"group": "nit"}]}\n```')
        got = read_report(r)
        assert [f['group'] for f in got] == ['must', 'nice', 'pre-existing', 'nice'] and decide(st, got) == 'CONTINUE', got
        for bad in ('{"findings": [{"group": "major"}]}', 'no json here', '{"items": []}',
                    '{"findings": {"group": "must"}}', '{"findings": ["must: x"]}'):
            r.write_text(bad)
            try:
                read_report(r)
                assert False, bad
            except SystemExit as e:
                assert 'run the review of this round again' in str(e), e
        try:
            read_report(pathlib.Path(d, 'missing.json'))
            assert False, 'missing'
        except SystemExit:
            pass
    # the commands, in a throwaway repository
    old = os.getcwd()
    with tempfile.TemporaryDirectory() as d:
        os.chdir(d)
        try:
            for c in (['init', '-q', '-b', 'main'], ['-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', 'commit', '-q', '--allow-empty', '-m', 'base'],
                      ['remote', 'add', 'origin', d], ['branch', 'release/1.2'], ['fetch', '-q', 'origin'], ['checkout', '-q', '-b', 'feat']):
                git(*c)
            run = lambda *x, skip=None: main(argparse.Namespace(skip=skip, **dict(zip(('cmd', 'base', 'max', 'check', 'file'), x))))
            git('checkout', '-q', 'release/1.2')
            try:
                run('start', 'origin/release/1.2', 3, '')
                assert False, 'started on the base branch'
            except SystemExit as e:
                assert 'not a work branch' in str(e), e
            git('checkout', '-q', 'feat')
            run('start', 'origin/release/1.2', 3, '')
            assert json.loads(state_path().read_text())['max'] == 3  # the user's --max, not raised
            try:
                run('fixed')
                assert False, 'fixed before a round'
            except SystemExit as e:
                assert 'no round yet' in str(e), e
            pathlib.Path(d, 'r.json').write_text(json.dumps({'findings': [must]}))
            run('round', None, None, None, str(pathlib.Path(d, 'r.json')))
            for bad in ('again', 'other branch'):
                if bad == 'other branch':  # after a recorded fix, so only the branch check can refuse
                    git('-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', 'commit', '-q', '--allow-empty', '-m', 'fix')
                    run('fixed')
                    git('checkout', '-q', '-b', 'feat-b')
                try:
                    run('round', None, None, None, str(pathlib.Path(d, 'r.json')))
                    assert False, bad
                except SystemExit as e:
                    assert 'refused' in str(e), e
            git('checkout', '-q', 'feat')  # a round whose only finding was wrong: no commit, the loop goes on
            run('start', 'origin/release/1.2', 3, '')
            run('round', None, None, None, str(pathlib.Path(d, 'r.json')))
            run('fixed', skip=['a.py: x: the input is never empty'])
            assert json.loads(state_path().read_text())['rounds'][0]['skipped'] == ['a.py: x: the input is never empty']
            pathlib.Path(d, 'quiet.json').write_text(json.dumps({'findings': [nice]}))
            run('round', None, None, None, str(pathlib.Path(d, 'quiet.json')))  # round 2 is quiet: the last round
            run('fixed')
            try:
                run('round', None, None, None, str(pathlib.Path(d, 'r.json')))
                assert False, 'round after LAST'
            except SystemExit as e:
                assert 'already ended' in str(e), e
            run('start', 'origin/release/1.2', 3, '')  # a clean review ends the loop
            pathlib.Path(d, 'clean.json').write_text('{"findings": []}')
            run('round', None, None, None, str(pathlib.Path(d, 'clean.json')))
            try:
                run('round', None, None, None, str(pathlib.Path(d, 'r.json')))
                assert False, 'round after DONE'
            except SystemExit as e:
                assert 'already ended' in str(e), e
        finally:
            os.chdir(old)
    print('ok')


if __name__ == '__main__':
    if sys.argv[1:] == ['test']:
        test()
        sys.exit()
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('start')
    s.add_argument('--base', required=True)
    s.add_argument('--max', type=int, default=MAX_ROUNDS)
    s.add_argument('--check', default='')
    sub.add_parser('round').add_argument('file')
    sub.add_parser('fixed').add_argument('--skip', action='append', help='a rejected finding and its evidence')
    sub.add_parser('status')
    try:
        main(ap.parse_args())
    except subprocess.CalledProcessError as e:
        sys.exit(f"git {' '.join(e.cmd[1:])}: {e.stderr.strip()}")
