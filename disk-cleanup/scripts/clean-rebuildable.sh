#!/usr/bin/env bash
# Delete unused npx packages and the per-checkout yarn caches that yarn does not read.
# -n prints what it would delete and changes nothing.
set -u
shopt -s nullglob
DRY=; [ "${1:-}" = -n ] && DRY=1
del() { if [ -n "$DRY" ]; then echo "would delete $1"; else rm -rf "$1" && echo "deleted $1"; fi; }

running=$(ps axww -o command)
for d in ~/.npm/_npx/*/; do
  d=${d%/}
  case "$running" in *"_npx/${d##*/}"*) echo "keep $d: in use" ;; *) del "$d" ;; esac
done

if [ "${YARN_ENABLE_GLOBAL_CACHE:-}" != true ]; then
  echo "keep .yarn/cache folders: YARN_ENABLE_GLOBAL_CACHE is not true"
  exit 0
fi
for c in ~/Github/*/.yarn/cache ~/Github/*/*/.yarn/cache; do
  r=${c%/.yarn/cache}
  if [ -L "$c" ]; then echo "keep $c: symlink"
  elif [ -e "$r/.pnp.cjs" ]; then echo "keep $c: Plug'n'Play reads it"
  elif [ -n "$(git -C "$r" ls-files .yarn/cache | head -1)" ]; then echo "keep $c: tracked by git"
  elif ! git -C "$r" check-ignore -q .yarn/cache; then echo "keep $c: not ignored by git"
  else del "$c"; fi
done
