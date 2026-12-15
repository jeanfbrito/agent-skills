#!/usr/bin/env python3
"""Turns the sources appendix of a highlights canvas artboard into a markdown record.

The artboard keeps its appendix as `groups` in renderVals(): items of
{ text: '...', links: [pr(N), jr('KEY'), ln('label', url), tx('plain')] }.
Usage: export-record.py <Main.dc.html> <repo-url> <jira-base-url> <title> > record.md
"""
import re
import sys

src, repo, jira, title = sys.argv[1:5]
s = open(src, encoding="utf-8").read()


def link(tok):
    tok = tok.strip()
    if m := re.fullmatch(r"pr\((\d+)\)", tok):
        return f"[#{m[1]}]({repo}/pull/{m[1]})"
    if m := re.fullmatch(r"jr\('([^']+)'\)", tok):
        return f"[{m[1]}]({jira}/browse/{m[1]})"
    if m := re.fullmatch(r"ln\('([^']+)',\s*(.+)\)", tok):
        parts = re.findall(r"'([^']*)'|\bR\b", m[2])
        url = "".join(p if p else repo for p in parts) if "R" in m[2] else m[2].strip("'")
        return f"[{m[1]}]({url})"
    if m := re.fullmatch(r"tx\('([^']+)'\)", tok):
        return f"`{m[1]}`"
    return tok


out = [f"# {title}", "", "Facts only. Each item has its source.", ""]
groups = list(re.finditer(r"\{ title: '([^']+)', items: \[(.*?)\n\s*\] \}", s, re.S))
if not groups:
    sys.exit("no groups found: check the artboard keeps its appendix in renderVals()")
for g in groups:
    out += [f"## {g[1]}", ""]
    for it in re.finditer(r"\{ text: '((?:[^'\\]|\\.)*)', links: \[(.*?)\] \}", g[2]):
        toks = re.findall(r"(?:pr|jr|tx)\([^)]*\)|ln\('[^']*',\s*[^)]*\)", it[2])
        out.append(f"- {it[1]} " + " ".join(link(t) for t in toks))
    out.append("")
print("\n".join(out))
