#!/usr/bin/env bash
# Makes Claude Code load the owner's core agent rules in every session of
# this user: a marked block in the user memory file (~/.claude/CLAUDE.md,
# or $CLAUDE_CONFIG_DIR/CLAUDE.md) imports agents/core.md of this checkout
# by absolute path. The repositories' own "@../phosh-toolkit/..." line is
# an import from outside the project, which Claude Code loads only after
# an approval dialog, and not at all without the toolkit beside them; user
# memory imports need no approval (docs/agent-rules-loading.md).
#
# Usage: claude-memory.sh
#
# Idempotent: rewrites only its own block and keeps everything else.
set -euo pipefail

begin='<!-- phosh-toolkit:begin (written by scripts/claude-memory.sh) -->'
end='<!-- phosh-toolkit:end -->'
core=$(cd "$(dirname "${BASH_SOURCE[0]}")/../agents" && pwd)/core.md
[[ -f $core ]] || { echo "claude-memory: $core is missing" >&2; exit 1; }
memory=${CLAUDE_CONFIG_DIR:-$HOME/.claude}/CLAUDE.md
mkdir -p "$(dirname "$memory")"
[[ -e $memory ]] || : >"$memory"

# A marker without its partner would make the rewrite drop the owner's
# text, so leave such a file alone.
if ! awk -v b="$begin" -v e="$end" '
    $0 == b { if (open) bad = 1; open = 1 }
    $0 == e { if (!open) bad = 1; open = 0 }
    END { exit bad || open }' "$memory"; then
  echo "claude-memory: unpaired phosh-toolkit markers in $memory; not changed" >&2
  exit 1
fi

new=$(mktemp)
trap 'rm -f "$new"' EXIT
awk -v b="$begin" -v e="$end" '
  $0 == b { skip = 1 }
  !skip { print }
  $0 == e { skip = 0 }' "$memory" >"$new"
# An "@" path ends at the first space unless it is escaped.
printf '%s\n@%s\n%s\n' "$begin" "${core// /\\ }" "$end" >>"$new"
if cmp -s "$new" "$memory"; then
  echo "claude-memory: $memory already imports $core"
else
  # Written into the file, not moved over it: keeps a symlink and the mode.
  cat "$new" >"$memory"
  echo "claude-memory: $memory now imports $core"
fi
