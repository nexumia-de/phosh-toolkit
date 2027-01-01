#!/usr/bin/env bash
# Self-check for an agent at session start: are the owner's agent rules
# there, and does Claude Code's user memory import them? core.md always,
# gtk-app.md where an AGENTS.md of the repository imports it.
#
# Usage, from a repository: bash ../phosh-toolkit/scripts/rules-check.sh
#
# It prints "read this file now: <path>" for a needed file the user memory
# does not import. A script cannot see the agent's context: without the
# heading "Core agent rules" (GTK app also "Agent rules for Phosh GTK
# apps") in it, read the file whatever the script says.
#
# Exit 0: every needed file is there and readable. Exit 1: one is missing
# or not readable.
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

# core.md, and gtk-app.md if a tracked AGENTS.md of the repository, at any
# depth, imports it. Outside Git: the folder's and its subfolders'.
needed=(core.md)
gtk='^@.*agents/gtk-app\.md'
if root=$(git rev-parse --show-toplevel 2>/dev/null); then
  if git -C "$root" grep -q "$gtk" -- AGENTS.md '*/AGENTS.md'; then needed+=(gtk-app.md); fi
elif grep -qs "$gtk" AGENTS.md ./*/AGENTS.md; then
  needed+=(gtk-app.md)
fi

status=0
for name in "${needed[@]}"; do
  if [[ ! -f $agents/$name || ! -r $agents/$name ]]; then
    echo "rules-check: MISSING $agents/$name"
    status=1
  elif ! imported "$name"; then
    echo "rules-check: read this file now: $agents/$name" \
      "(the user memory does not load it; skip it if its heading is in your context)"
  fi
done
if ! grep -qs 'agents/core\.md' "$memory"; then
  echo "rules-check: to load core.md in later sessions: bash ${agents%/agents}/scripts/claude-memory.sh"
fi
exit "$status"
