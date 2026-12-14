#!/usr/bin/env python3
"""Show how much of its time Grok waits for hooks, and which hooks fail. Run it on the machine where the workers run.
Usage: grok_hooks.py [hours]   (default 3)   Self-check: grok_hooks.py test"""
import collections
import glob
import json
import os
import sys
import time


def phases(lines):
    """Milliseconds of each phase in ~/.grok/logs/unified.jsonl."""
    c = collections.Counter()
    for l in lines:
        if 'turn.phase_transition' in l:
            try:
                x = json.loads(l)['ctx']
                c[x['from']] += x['phase_elapsed_ms']
            except (ValueError, KeyError):
                pass  # a line that Grok still writes
    return c


def hooks(lines):
    """{(event, hook): [milliseconds, runs, failures]} of one session file."""
    d = {}
    for l in lines:
        if '"hook_execution"' not in l:
            continue
        try:
            u = json.loads(l)['params']['update']
        except (ValueError, KeyError):
            continue
        for r in u.get('runs', []) if u.get('sessionUpdate') == 'hook_execution' else []:
            x = d.setdefault((u['event_name'], r['name']), [0, 0, 0])
            x[0] += r['status'].get('elapsed_ms') or 0
            x[1] += 1
            x[2] += r['status']['status'] not in ('success', 'skipped')
    return d


def main(hours):
    home = os.environ.get('GROK_HOME') or os.path.expanduser('~/.grok')
    log = os.path.join(home, 'logs', 'unified.jsonl')
    if os.path.exists(log):
        with open(log, encoding='utf-8', errors='replace') as f:
            c = phases(f)
        if c:
            print(f'Waiting for hooks: {c["waiting_hooks"] / sum(c.values()):.0%} of {sum(c.values()) / 60000:.0f} min')
    total = {}
    for p in glob.glob(os.path.join(home, 'sessions', '**', 'updates.jsonl'), recursive=True):
        if time.time() - os.path.getmtime(p) < hours * 3600:
            with open(p, encoding='utf-8', errors='replace') as f:
                for k, v in hooks(f).items():
                    total[k] = [a + b for a, b in zip(total.get(k, [0, 0, 0]), v)]
    for (ev, name), (ms, n, bad) in sorted(total.items(), key=lambda x: -x[1][0])[:20]:
        print(f'{ms / 60000:7.1f} min {n:6} runs {ms / n:6.0f} ms {bad:6} failed  {ev}  {name}')
    if not total:
        print(f'No hook ran in the last {hours:g} h.')


if __name__ == '__main__':
    if sys.argv[1:] == ['test']:
        assert phases(['{"msg":"turn.phase_transition","ctx":{"from":"waiting_hooks","phase_elapsed_ms":5}}', 'turn.phase_transition {']) == {'waiting_hooks': 5}
        u = {'params': {'update': {'sessionUpdate': 'hook_execution', 'event_name': 'stop', 'runs': [{'name': 'a', 'status': {'status': 'failed', 'elapsed_ms': 7}}]}}}
        assert hooks([json.dumps(u, separators=(',', ':'))] * 2) == {('stop', 'a'): [14, 2, 2]}
        print('ok')
    else:
        main(float(sys.argv[1]) if len(sys.argv) > 1 else 3)
