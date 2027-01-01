#!/usr/bin/env bash
# Tests this toolkit checkout against the apps that use it, before a
# change is tagged and the apps adopt it (docs/consumer-check.md).
#
# Usage: scripts/check-consumers.sh [--list] [--keep] [--work DIR] [APP...]
#
#   APP       an app of the "Used by" table in docs/shared-connection.md,
#             as "owner/repo" or "repo"; without one, all of them
#   --list    only print the apps, one "owner/repo" per line
#   --work    where the clones and logs go (default: a new temporary folder)
#   --keep    keep the clones, not only the logs
#
# For each app: clone its default branch, point its toolkit pins (the
# submodule, the phosh-toolkit module of the Flatpak manifest, the same
# commit in its workflows) at a snapshot of this checkout with its
# uncommitted changes, then run
# consumer_names.py and the app's own scripts/check.sh. An app that fails
# is run once more as it is, with the toolkit it pins: only an app that
# passes there and fails here is "failed". One line per app:
#
#   consumer owner/repo: passed
#   consumer owner/repo: failed (LOG)
#   consumer owner/repo: skipped: REASON
#
# Exit status: 1 when an app failed, 0 otherwise, 2 for a wrong call.
#
# Environment:
#   CHECK_CONSUMERS_BASE     where "owner/repo" is cloned from
#                            (default https://github.com)
#   CHECK_CONSUMERS_TIMEOUT  seconds one run of an app's check may take
#                            (default 2400)
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
base=${CHECK_CONSUMERS_BASE:-https://github.com}
limit=${CHECK_CONSUMERS_TIMEOUT:-2400}
identity=(-c user.name=check-consumers -c user.email=check-consumers@localhost)

# The apps, from the one list there is: the table under "# Used by".
consumers() {
  sed -n '/^# Used by$/,/^# Modules$/s/^| \[[^]]*\](https:\/\/github\.com\/\([^)]*\)).*/\1/p' \
    "$root/docs/shared-connection.md"
}

usage() {
  sed -n '/^# Usage:/,/^#   --keep/s/^# \{0,1\}//p' "${BASH_SOURCE[0]}" >&2
  exit 2
}

list=0 keep=0 work=''
while [[ ${1:-} == --* ]]; do
  case $1 in
    --list) list=1 ;;
    --keep) keep=1 ;;
    --work)
      [[ $# -ge 2 ]] || usage
      work=$2
      shift
      ;;
    *) usage ;;
  esac
  shift
done

known=$(consumers)
if [[ -z $known ]]; then
  echo "check-consumers: no app found under \"# Used by\" in docs/shared-connection.md" >&2
  exit 2
fi
if [[ $list -eq 1 ]]; then
  echo "$known"
  exit 0
fi

apps=()
for app in "$@"; do
  slug=$(grep -ix -e "$app" -e "[^/]*/$app" <<<"$known" || true)
  if [[ -z $slug ]]; then
    echo "check-consumers: $app is not in the \"Used by\" table of docs/shared-connection.md" >&2
    exit 2
  fi
  apps+=("$slug")
done
[[ ${#apps[@]} -gt 0 ]] || mapfile -t apps <<<"$known"

# A Git hook inherits GIT_DIR, which would win over "git -C".
# shellcheck disable=SC2046  # a list of names
unset $(git -C "$root" rev-parse --local-env-vars)

work=${work:-$(mktemp -d -t check-consumers.XXXXXX)}
mkdir -p "$work"
work=$(cd "$work" && pwd)

# This checkout as one commit of a repository of its own: the files Git
# tracks or would add, as they are now.
snapshot=$work/toolkit
rm -rf "$snapshot"
git init -q "$snapshot"
(cd "$root" && git ls-files -co --exclude-standard -z |
  while IFS= read -r -d '' file; do
    if [[ -e $file || -L $file ]]; then printf '%s\0' "$file"; fi
  done | tar --null --no-recursion -T - -cf -) | tar -C "$snapshot" -xf -
git -C "$snapshot" add -A
git -C "$snapshot" "${identity[@]}" commit -q -m "The checkout under test"
commit=$(git -C "$snapshot" rev-parse HEAD)

# Writes the snapshot's commit wherever the app's files name the commit
# it pinned (workflows, docs): apps test that all their pins are one.
repin() {
  local app=$1 old=$2 file
  [[ $old =~ ^[0-9a-f]{40}$ ]] || return 0
  while IFS= read -r -d '' file; do
    sed -i "s/$old/$commit/g" "$app/$file"
  done < <(git -C "$app" grep -lzF "$old" || true)
}

# Points the app's pins at the snapshot. Fails when the app has none.
use_checkout() {
  local app=$1 found=1 key name path manifest old
  while read -r key _; do
    name=${key#submodule.}
    name=${name%.url}
    path=$(git -C "$app" config -f .gitmodules "submodule.$name.path")
    old=$(git -C "$app" rev-parse -q --verify ":$path" || true)
    git -C "$app" submodule --quiet init "$path"
    git -C "$app" config "submodule.$name.url" "$snapshot"
    git -C "$app" update-index --cacheinfo "160000,$commit,$path"
    git -C "$app" -c protocol.file.allow=always submodule --quiet update "$path"
    repin "$app" "$old"
    found=0
  done < <(git -C "$app" config -f .gitmodules --get-regexp \
    '^submodule\..*\.url$' 'phosh-toolkit' 2>/dev/null || true)
  for manifest in "$app"/*.yml "$app"/*.yaml "$app"/*.json; do
    [[ -f $manifest ]] || continue
    grep -q -- '- name: phosh-toolkit' "$manifest" || continue
    old=$(sed -n '/- name: phosh-toolkit/,/commit:/s/^ *commit: *//p' "$manifest")
    sed -i "/- name: phosh-toolkit/,/commit:/{
      s|^\( *url: *\).*|\1$snapshot|
      s|^\( *commit: *\).*|\1$commit|
    }" "$manifest"
    repin "$app" "$old"
    found=0
  done
  return "$found"
}

# The toolkit an app's check used: the folder with lib/phosh_toolkit.
toolkit_of() {
  local folder
  for folder in "$1/.phosh-toolkit" "$1"/*/; do
    if [[ -d $folder/lib/phosh_toolkit ]]; then
      echo "${folder%/}"
      return
    fi
  done
}

# The app's check: its tests only, where it can tell them from lint.
check_of() {
  if grep -q '^# Usage: scripts/check.sh \[test\b' "$1/scripts/check.sh"; then
    echo "scripts/check.sh test"
  else
    echo "scripts/check.sh"
  fi
}

# run APP-DIR LOG TITLE: the app's check, then the names it imports.
run() {
  local app=$1 log=$2 status=0 toolkit
  local -a check
  read -r -a check <<<"$(check_of "$app")"
  {
    echo "== $3: ${check[*]}"
    (cd "$app" && timeout "$limit" "${check[@]}") || status=$?
    [[ $status -ne 124 ]] || echo "check-consumers: stopped after $limit s"
    toolkit=$(toolkit_of "$app")
    echo "== $3: names in ${toolkit:-no toolkit folder}"
    if [[ -z $toolkit ]]; then
      status=1
    else
      python3 "$root/scripts/consumer_names.py" "$app" "$toolkit/lib" || status=1
    fi
  } >>"$log" 2>&1 </dev/null
  return "$status"
}

failed=0
report() { echo "consumer $1: $2"; }

for slug in "${apps[@]}"; do
  name=${slug##*/}
  log=$work/$name.log
  here=$work/$name
  pinned=$work/$name.pinned
  rm -rf "$here" "$pinned"
  : >"$log"
  if ! git clone -q --depth 1 "$base/$slug" "$here" >>"$log" 2>&1; then
    report "$slug" "skipped: clone of $base/$slug failed ($log)"
    continue
  fi
  if [[ ! -f $here/scripts/check.sh ]]; then
    report "$slug" "skipped: no scripts/check.sh"
    continue
  fi
  # The app as it is, before its pins are changed.
  cp -a "$here" "$pinned"
  if ! use_checkout "$here" >>"$log" 2>&1; then
    report "$slug" "skipped: pins no phosh-toolkit (no submodule, no module in a manifest)"
    continue
  fi
  if run "$here" "$log" "with this checkout"; then
    report "$slug" "passed"
  elif run "$pinned" "$log" "with the pinned toolkit"; then
    report "$slug" "failed ($log)"
    failed=1
  else
    report "$slug" "skipped: fails with the toolkit it pins too ($log)"
  fi
  [[ $keep -eq 1 ]] || rm -rf "$here" "$pinned"
done

[[ $keep -eq 1 ]] || rm -rf "$snapshot"
exit "$failed"
