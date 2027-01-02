#!/bin/sh
# Links agent-run, its routing file, the codex profiles and the agy default-model shim into $HOME.
# Nothing is copied or overwritten: existing real files, and symlinks that point anywhere but into this
# checkout, are skipped with a message.
#
#   scripts/install-agent-run.sh [--dry-run] [--set-codex-default]
#
# --set-codex-default also changes the top "model" line of ~/.codex/config.toml from the stale
# gpt-6.1-sol to gpt-6.2-sol (only that exact line; a backup is kept). It is off by default.
# The script never edits shell rc files. Add "$HOME/.local/shims" to PATH ahead of the real agy if
# you want a bare "agy" to default to Neon.
set -e

dry=0
set_codex=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry=1 ;;
    --set-codex-default) set_codex=1 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

root=$(cd "$(dirname "$0")/.." && pwd -P)

do_run() {
  if [ "$dry" = 1 ]; then echo "[dry-run] $*"; else "$@"; fi
}

link() {
  src="$1"; dst="$2"
  [ -e "$src" ] || { echo "missing source $src" >&2; return 1; }
  if [ -e "$dst" ] && [ ! -L "$dst" ]; then
    echo "Skipping $dst because it already exists and is not a symlink." >&2
    return 0
  fi
  if [ -L "$dst" ] && [ "$(readlink "$dst")" = "$src" ]; then
    echo "ok $dst"
    return 0
  fi
  if [ -L "$dst" ]; then
    target=$(readlink -f "$dst" 2>/dev/null || readlink "$dst")
    case "$target" in
      "$root"/*) ;;
      *) echo "Skipping $dst because it is a symlink to $target, not to this checkout." >&2; return 0 ;;
    esac
  fi
  do_run mkdir -p "$(dirname "$dst")"
  do_run ln -snf "$src" "$dst"
  echo "linked $dst -> $src"
}

link "$root/scripts/agent-run" "$HOME/.local/bin/agent-run"
link "$root/config/spark-agents/routing.toml" "$HOME/.config/spark-agents/routing.toml"
link "$root/config/shims/agy" "$HOME/.local/shims/agy"
codex_home=$HOME/.codex
[ -n "$CODEX_HOME" ] && codex_home=$CODEX_HOME
for profile in sol astra; do
  link "$root/config/codex/$profile.config.toml" "$codex_home/$profile.config.toml"
done

if [ "$set_codex" = 1 ]; then
  cfg="$codex_home/config.toml"
  if [ -L "$cfg" ]; then
    echo "codex default left alone: $cfg is a symlink; edit its target by hand" >&2
    cfg=/dev/null
  fi
  tmp=$(mktemp)
  # Only the top-level model line, before the first [table]; project tables keep theirs.
  # Lines inside a multi-line string ("""...""" or triple single quotes) are never touched.
  [ -f "$cfg" ] && [ "$cfg" != /dev/null ] && awk 'BEGIN { done = 0; intable = 0; inml = 0 }
    { if (!inml && $0 ~ /^[ \t]*\[/) intable = 1
      if (!inml && !done && !intable && $0 == "model = \"gpt-6.1-sol\"") { print "model = \"gpt-6.2-sol\""; done = 1; next }
      print
      t = $0; n = gsub(/"""/, "", t); m = gsub(/\047\047\047/, "", t)
      if (n % 2 == 1 || m % 2 == 1) inml = !inml }' "$cfg" > "$tmp"
  if [ -f "$cfg" ] && [ "$cfg" != /dev/null ] && ! cmp -s "$tmp" "$cfg"; then
    if [ "$dry" = 1 ]; then
      echo "[dry-run] would set model = \"gpt-6.2-sol\" in $cfg"
    else
      cp "$cfg" "$cfg.bak-agent-run"
      cat "$tmp" > "$cfg"
      echo "set model = \"gpt-6.2-sol\" in $cfg (backup: $cfg.bak-agent-run)"
    fi
  else
    [ "$cfg" = /dev/null ] || echo "codex default left alone: $cfg has no top-level 'model = \"gpt-6.1-sol\"' line"
  fi
  rm -f "$tmp"
fi

case ":$PATH:" in
  *":$HOME/.local/shims:"*) ;;
  *) echo "note: add \$HOME/.local/shims to PATH ahead of the real agy for a Neon default" ;;
esac
