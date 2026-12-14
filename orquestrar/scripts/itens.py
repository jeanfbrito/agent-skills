#!/usr/bin/env python3
"""Check that no item of a long source is lost between the item list and the board.
Usage: itens.py <itens.tsv> <kanban folder>   Exit 1 if an item has no task, or names a task that is not on the board.   Self-check: itens.py test"""
import pathlib, re, sys

def check(tsv, tasks):
    """(items with no decision, items whose task is not on the board, board tasks that no item names)"""
    rows = [(l.split('\t') + [''] * 4)[:4] for l in tsv.splitlines()[1:] if l.strip()]
    task = {r[0]: r[3].strip() for r in rows}
    assert len(task) == len(rows), 'an id is repeated'
    named = {i: t for i, t in task.items() if t and not re.match(r'out: \S', t)}
    return [i for i, t in task.items() if not t], [f'{i} -> {t}' for i, t in named.items() if t not in tasks], sorted(tasks - set(named.values()), key=int)

if sys.argv[1:] == ['test']:
    tsv = 'id\tpage\ttitle\ttask\nA\tp\tx\t1\nB\tp\tx\t\nC\tp\tx\t9\nD\tp\tx\tout: limit\nE\tp\tx\tout:\n'
    assert check(tsv, {'1', '2'}) == (['B'], ['C -> 9', 'E -> out:'], ['2'])
    print('self-check ok')
else:
    cards = {m[1] for f in pathlib.Path(sys.argv[2]).rglob('*.md') if (m := re.match(r'[a-z]+-(\d+) - ', f.name))}
    if not cards:
        sys.exit(f'no cards in {sys.argv[2]}')
    free, lost, empty = check(open(sys.argv[1], encoding='utf-8-sig').read(), cards)
    print(f'{len(free)} items with no task: {" ".join(free)}\n{len(lost)} items with a wrong task: {", ".join(lost)}\n{len(empty)} tasks with no item: {" ".join(empty)}')
    sys.exit(bool(free or lost))
