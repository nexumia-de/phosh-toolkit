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
# pins, and with --base at that commit: "failed" is only what passes
# with the pin (and at the base) and fails here. One line per app:
#
#   consumer owner/repo: passed
#   consumer owner/repo: failed (LOG)
#   consumer owner/repo: skipped: REASON
#
# Exit status: 1 when an app failed, 0 otherwise, 2 for a wrong call,
# 130 or 143 when stopped by a signal (no line for the app it was at).
#
# Environment:
#   CHECK_CONSUMERS_BASE     where "owner/repo" is cloned from
#                            (default https://github.com)
#   CHECK_CONSUMERS_TIMEOUT  seconds one run of an app's check may take
#                            (default 2400)
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source-path=SCRIPTDIR
source "$root/scripts/consumer-pins.sh"
base=${CHECK_CONSUMERS_BASE:-https://github.com}
limit=${CHECK_CONSUMERS_TIMEOUT:-2400}

# The apps, from the one list there is: the table under "# Used by".
consumers() {
  sed -n '/^# Used by$/,/^# Modules$/s/^| \[[^]]*\](https:\/\/github\.com\/\([^)]*\)).*/\1/p' \
    "$root/docs/shared-connection.md"
}

usage() {
  sed -n '/^# Usage:/,/^#   --keep/s/^# \{0,1\}//p' "${BASH_SOURCE[0]}" >&2
  exit 2
}

list=0 keep=0 parent='' base_ref=''
while [[ ${1:-} == --* ]]; do
  case $1 in
    --list) list=1 ;;
    --keep) keep=1 ;;
    --work | --base)
      [[ $# -ge 2 ]] || usage
      if [[ $1 == --work ]]; then parent=$2; else base_ref=$2; fi
      shift
      ;;
    *) usage ;;
  esac
  shift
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

if [[ -n $base_ref ]] && ! git -C "$root" rev-parse -q --verify "$base_ref^{commit}" >/dev/null; then
  echo "check-consumers: --base $base_ref is no commit of this repository" >&2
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
  trap '' INT TERM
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
    find "$work" -mindepth 1 -maxdepth 1 ! -name '*.log' -exec rm -rf {} +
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

# run APP-DIR LOG TITLE [LIB]: the app's check, then the toolkit names it
# uses, looked up in LIB or else in the toolkit the check fetched. Two
# results in one status: 1 the check failed, 2 a name is missing, 3 both.
run() {
  local app=$1 log=$2 lib=${4:-} status=0 names=0 toolkit
  local -a check
  read -r -a check <<<"$(check_of "$app")"
  {
    echo "== $3: ${check[*]}"
    # In the background, in a process group of its own: a signal to this
    # script is answered at once and cleanup can stop all of the check.
    set -m
    (cd "$app" && exec timeout "$limit" "${check[@]}") &
    child=$!
    set +m
    wait "$child" || status=$?
    child=''
    [[ $status -ne 124 ]] || echo "check-consumers: stopped after $limit s"
    if [[ -z $lib ]]; then
      toolkit=$(toolkit_of "$app")
      lib=${toolkit:+$toolkit/lib}
    fi
    echo "== $3: names in ${lib:-no toolkit folder}"
    if [[ -z $lib ]]; then
      names=1
    else
      python3 "$root/scripts/consumer_names.py" "$app" "$lib" || names=1
    fi
  } >>"$log" 2>&1 </dev/null
  return "$(((status > 0) + 2 * names))"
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
  local slug=$1 log=$work/$2.log here=$work/$2
  local now=0 pin=0 old=0 broke
  : >"$log"
  if ! git clone -q --depth 1 "$base/$slug" "$here" >>"$log" 2>&1; then
    report "$slug" "skipped: clone of $base/$slug failed ($log)"
    return
  fi
  if [[ ! -f $here/scripts/check.sh ]]; then
    report "$slug" "skipped: no scripts/check.sh"
    return
  fi
  # The app as it is, before its pins are changed.
  cp -a "$here" "$here.pinned"
  [[ -z $base_ref ]] || cp -a "$here" "$here.base"
  if ! use_toolkit "$here" "$snapshot" "$commit" >>"$log" 2>&1; then
    report "$slug" "skipped: pins no phosh-toolkit (no submodule, no module in a manifest)"
    return
  fi
  run "$here" "$log" "with this checkout" "$snapshot/lib" || now=$?
  if [[ $now -eq 0 ]]; then
    report "$slug" "passed"
    return
  fi
  run "$here.pinned" "$log" "with the pinned toolkit" || pin=$?
  # What passes with the pin and fails here: the check, the names or both.
  broke=$((now & ~pin))
  if [[ $broke -eq 0 ]]; then
    report "$slug" "skipped: fails with the toolkit it pins too ($log)"
    return
  fi
  if [[ -n $base_ref ]]; then
    use_toolkit "$here.base" "$base_snapshot" "$base_commit" >>"$log" 2>&1
    run "$here.base" "$log" "with the toolkit at $base_ref" "$base_snapshot/lib" || old=$?
    if [[ $((broke & ~old)) -eq 0 ]]; then
      report "$slug" "skipped: already broken at the base $base_ref, not by this change ($log)"
      return
    fi
  fi
  report "$slug" "failed ($log)"
  failed=1
}

for slug in "${apps[@]}"; do
  name=${slug##*/}
  judge "$slug" "$name"
  if [[ $keep -eq 0 ]]; then
    # The clones of this app; the logs stay.
    find "$work" -mindepth 1 -maxdepth 1 \
      \( -name "$name" -o -name "$name.pinned" -o -name "$name.base" \) -exec rm -rf {} +
  fi
done
exit "$failed"
