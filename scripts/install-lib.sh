#!/usr/bin/env bash
# Install the shared Python package lib/phosh_toolkit into a prefix: the
# build command of the phosh-toolkit module in an app's Flatpak manifest
# (docs/toolkit-usage.md, 3c). The toolkit says here which files belong
# to the package, so its layout can change without a change in every
# app's manifest.
#
# Usage: install-lib.sh [PREFIX]
#
#   PREFIX   where the package goes, into the site-packages of python3
#            below it (default: /app)
set -euo pipefail

if [[ $# -gt 1 || ${1:-} == -* ]]; then
  echo "usage: install-lib.sh [PREFIX]" >&2
  exit 2
fi
prefix=${1:-/app}
source=$(cd "$(dirname "${BASH_SOURCE[0]}")/../lib" && pwd)

site=$(python3 -c 'import sys, sysconfig
print(sysconfig.get_path("purelib", vars={"base": sys.argv[1]}))' "$prefix")

# Every module, also in a folder module; nothing else (no __pycache__).
count=0
while IFS= read -r -d '' file; do
  install -Dm644 "$source/$file" "$site/$file"
  count=$((count + 1))
done < <(cd "$source" && find phosh_toolkit -name '*.py' -print0 | sort -z)
if (( count == 0 )); then
  echo "install-lib: no modules in $source/phosh_toolkit" >&2
  exit 1
fi
echo "install-lib: $count modules in $site/phosh_toolkit"
