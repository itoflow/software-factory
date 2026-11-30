#!/bin/sh
# Link the skills where Claude Code and Codex look for them, and put the factory command on PATH.
# Safe to rerun. Uninstall: ./install.sh --remove
set -eu
here=$(cd "$(dirname "$0")" && pwd)
targets="$HOME/.claude/skills $HOME/.codex/skills"
bin="$HOME/.local/bin"

if [ "${1:-}" = "--remove" ]; then
  for t in $targets; do
    for s in "$here"/skills/*/; do
      n=$(basename "$s"); [ -L "$t/$n" ] && rm "$t/$n" && echo "removed $t/$n"
    done
  done
  [ -L "$bin/factory" ] && rm "$bin/factory" && echo "removed $bin/factory"
  exit 0
fi

python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || { echo "factory needs Python 3.11 or newer as python3 (or set FACTORY_PYTHON)"; exit 1; }
command -v tmux >/dev/null || echo "warning: tmux not found; threads, the watcher and runs need it"

for t in $targets; do
  mkdir -p "$t"
  for s in "$here"/skills/*/; do
    n=$(basename "$s")
    if [ -e "$t/$n" ] && [ ! -L "$t/$n" ]; then echo "skip $t/$n (a real folder is there)"; continue; fi
    ln -sfn "${s%/}" "$t/$n"
  done
  echo "linked skills into $t"
done
mkdir -p "$bin"
ln -sf "$here/bin/factory" "$bin/factory"
echo "linked $bin/factory"
case ":$PATH:" in *":$bin:"*) ;; *) echo "add $bin to your PATH";; esac
