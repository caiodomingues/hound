#!/bin/sh
# Runs a Blood command on a mirror of this checkout in the Linux home directory.
# Blood locks the file modes of mounted packages, which a Windows drive under /mnt cannot hold.
set -eu
src=$(cd "$(dirname "$0")/.." && pwd)
work="$HOME/.cache/hound-build"
if [ -f "$HOME/.local/blood-env" ]; then . "$HOME/.local/blood-env"; fi
mkdir -p "$work"
rm -f "${work:?}"/*.blood
cp "$src"/*.blood "$work"/
if [ -f "$src/package.lock" ]; then cp "$src/package.lock" "$work"/; fi
cd "$work"
case "${1:-}" in
  build)
    mkdir -p "$src/dist"
    blood build hound.main -o "$src/dist/hound"
    blood build hound.main --target windows-x64 -o "$src/dist/hound.exe"
    ;;
  # Everything a commit needs. The type check comes first so its errors are not printed four times.
  verify)
    blood check
    mkdir -p "$src/dist"
    blood test > .verify-test 2>&1 & test=$!
    blood lint > .verify-lint 2>&1 & lint=$!
    # Two builds of one source cancel each other, so they run in turn.
    { blood build hound.main -o "$src/dist/hound" && blood build hound.main --target windows-x64 -o "$src/dist/hound.exe"; } > .verify-build 2>&1 & build=$!
    failed=0
    wait $test || failed=1
    wait $lint || failed=1
    wait $build || failed=1
    # The advice on the packages is not ours to act on.
    grep -vE '^(\.blood/pkgs/|regex\.|walk\.)' .verify-lint || true
    tail -n 40 .verify-test .verify-build
    exit $failed
    ;;
  lock) blood pkg lock && cp package.lock "$src"/ ;;
  *) exec blood "$@" ;;
esac
