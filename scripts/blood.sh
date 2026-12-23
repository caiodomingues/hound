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
  lock) blood pkg lock && cp package.lock "$src"/ ;;
  *) exec blood "$@" ;;
esac
