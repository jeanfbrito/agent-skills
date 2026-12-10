#!/usr/bin/env bash
# Gives a worktree copy-on-write clones of the main checkout's installed
# dependencies: node_modules, the node_modules of each workspace, and the Yarn
# install state. On APFS a clone takes about a second and almost no disk,
# because the files share their blocks until one of them changes.
#
# As a git post-checkout hook, it acts only when `git worktree add` makes a new
# tree (the old HEAD is the null id). Run it with no arguments inside an
# existing worktree to give that worktree its dependencies again.
# It never fails the checkout: on any problem it does nothing.

[ $# -eq 0 ] || [ "$1" = 0000000000000000000000000000000000000000 ] || exit 0
cd "$(git rev-parse --show-toplevel 2>/dev/null)" 2>/dev/null || exit 0
[ ! -e node_modules ] || exit 0
main=$(cd "$(git rev-parse --git-common-dir)/.." 2>/dev/null && pwd -P) || exit 0

# Source: a checkout installed from this same yarn.lock, else the newest Yarn
# install, else the main checkout. The main checkout's node_modules can be
# weeks older than its lockfile.
src="" newest=""
while IFS= read -r wt; do
	[ -d "$wt/node_modules" ] && [ ! -L "$wt/node_modules" ] && [ -f "$wt/.yarn/install-state.gz" ] || continue
	if [ "$wt/.yarn/install-state.gz" -nt "$wt/yarn.lock" ] && cmp -s "$wt/yarn.lock" yarn.lock; then src=$wt; break; fi
	[ -z "$newest" ] || [ "$wt/.yarn/install-state.gz" -nt "$newest/.yarn/install-state.gz" ] && newest=$wt
done < <(git worktree list --porcelain | sed -n 's/^worktree //p')
src=${src:-${newest:-$main}}
[ -d "$src/node_modules" ] || exit 0

# clonefile(2) clones a whole tree in one call. cp -cR clones file by file:
# 19 s against 1.2 s for the 1.2 GB node_modules of Rocket.Chat.Electron.
clone() {
	/usr/bin/python3 -c 'import ctypes, sys; sys.exit(ctypes.CDLL(None).clonefile(sys.argv[1].encode(), sys.argv[2].encode(), 0))' \
		"$src/$1" "$1" 2>/dev/null
}

clone node_modules || { echo "worktree-deps: cannot clone $src/node_modules; run the install" >&2; exit 0; }

# Workspace node_modules, cloned only where the workspace exists in this tree.
while IFS= read -r dir; do
	rel=${dir#"$src/"}
	[ -f "$(dirname "$rel")/package.json" ] && [ ! -e "$rel" ] && clone "$rel"
done < <(find "$src" -maxdepth 3 \( -name .git -o -path "$src/node_modules" \) -prune -o -name node_modules -type d -print -prune)

hint=""
for lock in yarn.lock package-lock.json pnpm-lock.yaml; do
	[ -f "$lock" ] && ! cmp -s "$lock" "$src/$lock" && hint="; $lock differs from the source, so run the install"
done
# The install state describes the source's lockfile. Without it, this tree is
# no source for a later worktree until yarn install writes its own.
[ -z "$hint" ] && [ -f "$src/.yarn/install-state.gz" ] && [ -d .yarn ] && [ ! -e .yarn/install-state.gz ] && clone .yarn/install-state.gz
echo "worktree-deps: cloned node_modules from $src$hint"

count=$(git worktree list | wc -l | tr -d ' ')
[ "$count" -gt 40 ] && echo "worktree-deps: this repo has $count worktrees; /worktree-gc removes the merged ones"
exit 0
