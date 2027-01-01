#!/usr/bin/env bash
# Makes Claude Code load the owner's core agent rules in every session of
# this user: a marked block in the user memory file (~/.claude/CLAUDE.md,
# or $CLAUDE_CONFIG_DIR/CLAUDE.md) imports agents/core.md of this checkout
# by absolute path. The repositories' own "@../phosh-toolkit/..." line is
# an import from outside the project, which Claude Code loads only after
# an approval dialog, and not at all without the toolkit beside them; user
# memory imports need no approval (docs/agent-rules-loading.md).
# gtk-app.md is not imported, it holds for GTK apps only; the block says
# when to read it.
#
# Usage: claude-memory.sh
#
# Idempotent: rewrites only its own block and keeps everything else.
set -euo pipefail

begin='<!-- phosh-toolkit:begin (written by scripts/claude-memory.sh) -->'
end='<!-- phosh-toolkit:end -->'
core=$(cd "$(dirname "${BASH_SOURCE[0]}")/../agents" && pwd)/core.md
[[ -f $core ]] || { echo "claude-memory: $core is missing" >&2; exit 1; }
if [[ -z ${CLAUDE_CONFIG_DIR:-} && -z ${HOME:-} ]]; then
  echo "claude-memory: HOME is empty; not writing /.claude" >&2
  exit 1
fi
memory=${CLAUDE_CONFIG_DIR:-$HOME/.claude}/CLAUDE.md
mkdir -p "$(dirname "$memory")"
[[ -e $memory ]] || : >"$memory"

# A marker without its partner would make the rewrite drop the owner's
# text, so leave such a file alone.
# A file with CRLF line ends has a "\r" after its markers.
if ! awk -v b="$begin" -v e="$end" '
    { sub(/\r$/, "") }
    $0 == b { if (open) bad = 1; open = 1 }
    $0 == e { if (!open) bad = 1; open = 0 }
    END { exit bad || open }' "$memory"; then
  echo "claude-memory: unpaired phosh-toolkit markers in $memory; not changed" >&2
  exit 1
fi

new=$(mktemp)
trap 'rm -f "$new"' EXIT
awk -v b="$begin" -v e="$end" '
  { line = $0; sub(/\r$/, "", line) }
  line == b { skip = 1 }
  !skip { print }
  line == e { skip = 0 }' "$memory" >"$new"
# An "@" path ends at the first space unless it is escaped.
gtk=${core%/core.md}/gtk-app.md
{
  echo "$begin"
  echo "The rules imported below apply in nexumia-de repositories and in any repository"
  echo "whose AGENTS.md imports them; in any other project ignore them."
  echo "Where a repository's AGENTS.md imports"
  echo "agents/gtk-app.md and no heading \"Agent rules for Phosh GTK apps\" is in"
  echo "context, read \`$gtk\` first."
  echo "@${core// /\\ }"
  echo "$end"
} >>"$new"
if cmp -s "$new" "$memory"; then
  echo "claude-memory: $memory already imports $core"
else
  # Written into the file, not moved over it: keeps a symlink and the mode.
  cat "$new" >"$memory"
  echo "claude-memory: $memory now imports $core"
fi
