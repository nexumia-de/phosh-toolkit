#!/usr/bin/env bash
# Self-check for an agent at session start: are the owner's core agent
# rules there, and does Claude Code's user memory import them?
#
# Usage, from a repository: bash ../phosh-toolkit/scripts/rules-check.sh
#
# Exit 0: the user memory imports an existing core.md. Exit 1: it does
# not; read the printed file before anything else. A script cannot see the
# agent's context: without the heading "Core agent rules" in it, read the
# file whatever the exit status says.
set -euo pipefail

core=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/agents/core.md
if [[ ! -f $core ]]; then
  echo "rules-check: MISSING $core"
  exit 1
fi
echo "rules-check: core.md present: $core"

memory=${CLAUDE_CONFIG_DIR:-$HOME/.claude}/CLAUDE.md
if [[ -f $memory ]]; then
  while IFS= read -r line; do
    [[ $line == @*/agents/core.md ]] || continue
    target=${line#@}
    target=${target//\\ / }
    # shellcheck disable=SC2088  # a literal "~/" written by hand
    [[ $target == "~/"* ]] && target=$HOME/${target#"~/"}
    if [[ -f $target ]]; then
      echo "rules-check: user memory $memory imports $target"
      exit 0
    fi
    echo "rules-check: user memory $memory imports the missing $target"
  done <"$memory"
fi
echo "rules-check: user memory does not load the rules; read $core now." \
  "To load them in later sessions: bash ${core%/agents/core.md}/scripts/claude-memory.sh"
exit 1
