#!/usr/bin/env bash
# Install apt packages on a CI runner: waits for the dpkg lock, retries
# failed downloads and installs without recommended packages.
#
# Usage: apt-install.sh PACKAGE...
#
# The one place of the retry settings; the composite action
# .github/actions/apt-install and the reusable workflows call it
# (docs/ci-apt-install.md).
set -euo pipefail

if [[ $# -eq 0 ]]; then
  echo "usage: apt-install.sh PACKAGE..." >&2
  exit 2
fi

apt=(sudo env DEBIAN_FRONTEND=noninteractive apt-get
  -o DPkg::Lock::Timeout=120 -o Acquire::Retries=5)
"${apt[@]}" update -q
"${apt[@]}" install -y -q --no-install-recommends "$@"
