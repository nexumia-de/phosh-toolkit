#!/usr/bin/env bash
# Tests this toolkit checkout against the apps that use it, before a
# change is tagged and the apps adopt it (docs/consumer-check.md).
#
# Usage: scripts/check-consumers.sh [--list] [--keep] [--work DIR] [--base REF] [APP...]
#
#   APP       an app of the "Used by" table in docs/shared-connection.md,
#             as "owner/repo" or "repo"; without one, all of them
#   --list    only print the apps, one "owner/repo" per line
#   --base    a commit of the toolkit before the change, e.g. origin/main:
#             an app that is broken there already is not a failure
#   --work    the folder in which a new folder for clones and logs is
#             made (default: the temporary folder)
#   --keep    keep the clones, not only the logs
#
# For each app: clone its default branch, point its toolkit pins (the
# submodule, the phosh-toolkit module of the Flatpak manifest, the same
# commit in its workflows) at a snapshot of this checkout with its
# uncommitted changes, then run the app's own scripts/check.sh and
# consumer_names.py. What fails runs once more with the toolkit the app
# pins, and with --base at that commit: "failed" is only a check that
# passes with the pin (and at the base) and fails here, or a name that
# only this checkout lacks. The app's check has no terminal and no
# input: a password prompt fails at once. One line per app:
#
#   consumer owner/repo: passed
#   consumer owner/repo: failed (LOG)
#   consumer owner/repo: skipped: REASON
#
# Exit status: 1 when an app failed, 0 otherwise, 2 for a wrong call,
# 3 when the script itself could not do its work: a tool is missing, or
# a snapshot, a copy or pointing an app's pins failed (no verdict), 130 or
# 143 when stopped by a signal (no line for the app it was at).
#
# Environment:
#   CHECK_CONSUMERS_BASE     where "owner/repo" is cloned from
#                            (default https://github.com)
#   CHECK_CONSUMERS_TIMEOUT  seconds one run of an app's check may take
#                            (default 2400)
set -Eeuo pipefail
# Also inside $(...): a snapshot that fails must not go on as an empty one.
shopt -s inherit_errexit
# To the script's own stderr, also from a step whose output goes to a log.
exec 3>&2
current_log=''
trap 'echo "check-consumers: could not go on (${BASH_SOURCE[0]##*/}:$LINENO)${current_log:+, see $current_log}; no verdict" >&3; exit 3' ERR

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck disable=SC1091  # the hook checks that file on its own
source "$root/scripts/consumer-pins.sh"
base=${CHECK_CONSUMERS_BASE:-https://github.com}
limit=${CHECK_CONSUMERS_TIMEOUT:-2400}
clone_limit=300

# The apps, from the one list there is: the table under "# Used by".
consumers() {
  sed -n '/^# Used by$/,/^# Modules$/s/^| \[[^]]*\](https:\/\/github\.com\/\([^)]*\)).*/\1/p' \
    "$root/docs/shared-connection.md"
}

usage() {
  sed -n '/^# Usage:/,/^#   --keep/s/^# \{0,1\}//p' "${BASH_SOURCE[0]}" >&2
  exit 2
}

list=0 keep=0 parent='' base_ref='' based=0
while [[ ${1:-} == --* ]]; do
  case $1 in
    --list) list=1 ;;
    --keep) keep=1 ;;
    --work | --base)
      [[ $# -ge 2 ]] || usage
      if [[ $1 == --work ]]; then parent=$2; else base_ref=$2 based=1; fi
      shift
      ;;
    *) usage ;;
  esac
  shift
done

for tool in setsid timeout python3; do
  if ! command -v "$tool" >/dev/null; then
    echo "check-consumers: $tool is missing; no verdict" >&2
    exit 3
  fi
done

mapfile -t known < <(consumers)
if [[ ${#known[@]} -eq 0 ]]; then
  echo "check-consumers: no app found under \"# Used by\" in docs/shared-connection.md" >&2
  exit 2
fi
if [[ $list -eq 1 ]]; then
  printf '%s\n' "${known[@]}"
  exit 0
fi

apps=()
for app in "$@"; do
  found=''
  for slug in "${known[@]}"; do
    if [[ ${slug,,} == "${app,,}" || ${slug,,} == */"${app,,}" ]]; then found=$slug; fi
  done
  if [[ -z $found ]]; then
    echo "check-consumers: $app is not in the \"Used by\" table of docs/shared-connection.md" >&2
    exit 2
  fi
  apps+=("$found")
done
[[ ${#apps[@]} -gt 0 ]] || apps=("${known[@]}")

# A Git hook inherits GIT_DIR, which would win over "git -C".
# shellcheck disable=SC2046  # a list of names
unset $(git -C "$root" rev-parse --local-env-vars)

if [[ $based -eq 1 ]] && { [[ -z $base_ref ]] ||
  ! git -C "$root" rev-parse -q --verify "$base_ref^{commit}" >/dev/null; }; then
  echo "check-consumers: --base \"$base_ref\" is no commit of this repository" >&2
  exit 2
fi

# Everything is made in a new folder of its own, so that nothing is ever
# removed that this run did not make.
parent=${parent:-${TMPDIR:-/tmp}}
mkdir -p "$parent"
work=$(mktemp -d "$(cd "$parent" && pwd)/check-consumers.XXXXXX")

# The running check of an app: its process group.
child=''
# shellcheck disable=SC2317  # called by the trap
cleanup() {
  trap '' INT TERM ERR
  if [[ -n $child ]]; then
    kill -TERM -- "-$child" 2>/dev/null || true
    for _ in {1..50}; do
      kill -0 -- "-$child" 2>/dev/null || break
      sleep 0.1
    done
    kill -KILL -- "-$child" 2>/dev/null || true
  fi
  if [[ $keep -eq 0 ]]; then
    # All but the logs; the folder too when it has none.
    # "|| true": the exit status stays the run's.
    find "$work" -mindepth 1 -maxdepth 1 ! -name '*.log' -exec rm -rf {} + || true
    rmdir "$work" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

snapshot=$work/toolkit
commit=$(snapshot_of "$root" "$snapshot")
if [[ -n $base_ref ]]; then
  base_snapshot=$work/toolkit.base
  base_commit=$(snapshot_of "$root" "$base_snapshot" "$base_ref")
fi

# The app's check: its tests only, where it can tell them from lint.
check_of() {
  if grep -q '^# Usage: scripts/check.sh \[test\b' "$1/scripts/check.sh"; then
    echo "scripts/check.sh test"
  else
    echo "scripts/check.sh"
  fi
}

# guarded SECONDS FOLDER COMMAND...: the command in FOLDER, stopped after
# SECONDS. In the background and in a session of its own: a signal to
# this script is answered at once, cleanup can stop everything the
# command started, and there is no terminal to ask for a password on.
guarded() {
  local seconds=$1 folder=$2 status=0
  # Without descriptor 3: a process the command leaves behind would keep
  # the caller's stderr open.
  (cd "$folder" && exec setsid timeout "$seconds" "${@:3}" 3>&-) </dev/null &
  child=$!
  wait "$child" || status=$?
  child=''
  [[ $status -ne 124 ]] || echo "check-consumers: stopped after $seconds s"
  return "$status"
}

# check APP-DIR LOG TITLE: the app's own check.
check() {
  local -a command
  read -r -a command <<<"$(check_of "$1")"
  {
    echo "== $3: ${command[*]}"
    guarded "$limit" "$1" "${command[@]}"
  } >>"$2" 2>&1
}

# names APP-DIR LOG TITLE LIB LIST: the toolkit names the app uses that
# LIB lacks, one per line in LIST.
names() {
  local output
  output=$(python3 "$root/scripts/consumer_names.py" "$1" "$4" 2>&1) || true
  printf '== %s: names in %s\n%s\n' "$3" "$4" "$output" >>"$2"
  # Its last line, or it did not get to the end: no list then, no verdict.
  grep -q '^names: [0-9]* missing in ' <<<"$output"
  # Only its findings: a warning of Python among them is no name.
  { grep '^names: ' <<<"$output" | grep -v '^names: [0-9]* missing in ' || true; } | sort -u >"$5"
}

failed=0
report() {
  # In a GitHub job a skipped app is a warning on the run.
  if [[ -n ${GITHUB_ACTIONS:-} && $2 == skipped* ]]; then
    echo "::warning title=consumer $1::$2"
  fi
  echo "consumer $1: $2"
}

# judge SLUG NAME: one app, one line.
judge() {
  local slug=$1 log=$work/$2.log here=$work/$2 lists=$work/$2.names
  local now=0 pin=0 old=0 pins pinned lost='' uncompared=''
  : >"$log"
  current_log=$log
  if ! guarded "$clone_limit" "$work" git clone -q --depth 1 "$base/$slug" "$here" >>"$log" 2>&1; then
    report "$slug" "skipped: clone of $base/$slug failed ($log)"
    return
  fi
  if [[ ! -f $here/scripts/check.sh ]]; then
    report "$slug" "skipped: no scripts/check.sh"
    return
  fi
  pins=$(toolkit_pins "$here")
  if [[ -z $pins ]]; then
    report "$slug" "skipped: pins no phosh-toolkit (no submodule, no module in a manifest)"
    return
  fi
  # Everything is prepared here, before any check runs and outside any
  # condition: a step that fails ends the run (status 3), and an app's
  # check cannot change the clone another run starts from.
  cp -a "$here" "$here.pinned"
  if [[ -n $base_ref ]]; then
    cp -a "$here" "$here.base"
    use_toolkit "$here.base" "$base_snapshot" "$base_commit" >>"$log" 2>&1
  fi
  use_toolkit "$here" "$snapshot" "$commit" >>"$log" 2>&1
  mkdir "$lists"

  check "$here" "$log" "with this checkout" || now=$?
  names "$here.pinned" "$log" "with this checkout" "$snapshot/lib" "$lists/now"
  if [[ $now -eq 0 && ! -s $lists/now ]]; then
    report "$slug" "passed"
    return
  fi

  check "$here.pinned" "$log" "with the pinned toolkit" || pin=$?
  # The names: those only this checkout lacks. The pinned toolkit is the
  # folder the app's check fetched; without one nothing can be compared.
  pinned=$(toolkit_of "$here.pinned")
  if [[ -s $lists/now && -z $pinned ]]; then
    uncompared="names not compared: the pinned toolkit was not fetched"
  elif [[ -s $lists/now ]]; then
    names "$here.pinned" "$log" "with the pinned toolkit" "$pinned/lib" "$lists/pin"
    : >"$lists/base"
    if [[ -n $base_ref ]]; then
      names "$here.pinned" "$log" "with the toolkit at $base_ref" "$base_snapshot/lib" "$lists/base"
    fi
    lost=$(sort -u "$lists/pin" "$lists/base" | comm -23 "$lists/now" -)
  fi
  if [[ -n $lost ]]; then
    printf '== only this checkout lacks:\n%s\n' "$lost" >>"$log"
    report "$slug" "failed ($log)"
    failed=1
    return
  fi

  # The check: a yes or no each time, so only "passes with the pin,
  # passes at the base, fails here" proves anything.
  if [[ $now -ne 0 && $pin -eq 0 && -n $base_ref ]]; then
    check "$here.base" "$log" "with the toolkit at $base_ref" || old=$?
  fi
  if [[ $now -eq 0 ]]; then
    report "$slug" "skipped: ${uncompared:-the names it misses here, it misses with the toolkit it pins or at the base too} ($log)"
  elif [[ $pin -ne 0 ]]; then
    report "$slug" "skipped: fails with the toolkit it pins too${uncompared:+; $uncompared} ($log)"
  elif [[ $old -ne 0 ]]; then
    report "$slug" "skipped: fails at the base $base_ref too: no verdict on this change${uncompared:+; $uncompared} ($log)"
  else
    report "$slug" "failed ($log)"
    failed=1
  fi
}

for slug in "${apps[@]}"; do
  name=${slug##*/}
  judge "$slug" "$name"
  current_log=''
  if [[ $keep -eq 0 ]]; then
    # The clones of this app; the logs stay.
    find "$work" -mindepth 1 -maxdepth 1 \
      \( -name "$name" -o -name "$name.pinned" -o -name "$name.base" -o -name "$name.names" \) \
      -exec rm -rf {} + ||
      echo "check-consumers: could not remove all clones of $name; going on" >&2
  fi
done
exit "$failed"
