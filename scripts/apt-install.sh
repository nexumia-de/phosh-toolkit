#!/usr/bin/env bash
# Install apt packages on a CI runner or a development host: waits for
# the dpkg lock, retries failed downloads and installs without
# recommended packages. Does nothing when all of them are installed, so
# scripts/check.sh can call it on every run. Works as root without sudo.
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

missing=()
for package in "$@"; do
  # A pinned version (name=version) never matches here and goes to apt.
  status=$(dpkg-query -W -f='${Status}' "$package" 2>/dev/null || true)
  [[ $status == "install ok installed" ]] || missing+=("$package")
done
if [[ ${#missing[@]} -eq 0 ]]; then
  echo "apt-install: all packages are already installed."
  exit 0
fi

sudo=()
[[ $EUID -eq 0 ]] || sudo=(sudo)
apt=("${sudo[@]}" env DEBIAN_FRONTEND=noninteractive apt-get
  -o DPkg::Lock::Timeout=120 -o Acquire::Retries=5)
"${apt[@]}" update -q
"${apt[@]}" install -y -q --no-install-recommends "${missing[@]}"
