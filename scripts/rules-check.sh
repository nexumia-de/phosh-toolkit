#!/usr/bin/env bash
# Self-check for an agent at session start: are the owner's agent rules
# there, and does Claude Code's user memory import them? core.md always,
# gtk-app.md where an AGENTS.md of the repository imports it.
#
# Usage, from a repository: bash ../phosh-toolkit/scripts/rules-check.sh
#
# Exit 0: the user memory imports every file the repository needs. Exit 1:
# read the printed files before anything else. A script cannot see the
# agent's context: without the heading "Core agent rules" (GTK app also
# "Agent rules for Phosh GTK apps") in it, read the file whatever the exit
# status says.
set -euo pipefail

agents=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/agents
memory=${CLAUDE_CONFIG_DIR:-${HOME:-}/.claude}/CLAUDE.md

# Whether the user memory imports an existing file of that name.
imported() {
  local line target
  [[ -f $memory ]] || return 1
  while IFS= read -r line || [[ -n $line ]]; do
    line=${line%$'\r'}
    [[ $line == @*/agents/"$1" ]] || continue
    target=${line#@}
    target=${target//\\ / }
    # shellcheck disable=SC2088  # a literal "~/" written by hand
    [[ $target == "~/"* ]] && target=${HOME:-}/${target#"~/"}
    if [[ -f $target ]]; then
      echo "rules-check: user memory $memory imports $target"
      return 0
    fi
    echo "rules-check: user memory $memory imports the missing $target"
  done <"$memory"
  return 1
}

# core.md, and gtk-app.md if an AGENTS.md of the repository (the root's or
# a folder's) imports it.
needed=(core.md)
root=$(git rev-parse --show-toplevel 2>/dev/null) || root=$PWD
if grep -qs '^@.*agents/gtk-app\.md' "$root"/AGENTS.md "$root"/*/AGENTS.md; then
  needed+=(gtk-app.md)
fi

status=0
for name in "${needed[@]}"; do
  if [[ ! -f $agents/$name ]]; then
    echo "rules-check: MISSING $agents/$name"
    status=1
  elif ! imported "$name"; then
    echo "rules-check: user memory does not load $name; read $agents/$name now" \
      "unless its heading is in your context."
    status=1
  fi
done
if ! grep -qs 'agents/core\.md' "$memory"; then
  echo "rules-check: to load core.md in later sessions: bash ${agents%/agents}/scripts/claude-memory.sh"
fi
exit "$status"
