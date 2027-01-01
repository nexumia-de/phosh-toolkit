#!/usr/bin/env bash
# The test and lint steps of this repository's CI, in one command: run it
# before every push. The jobs validate and lib of
# .github/workflows/selftest.yml call it, so both run the same.
#
# Usage: check.sh [validate|lib] [PYTEST-ARGUMENT...]
#
#   validate   pre-commit hooks, tests of the scripts, release.py check
#   lib        tests of lib/phosh_toolkit with real widgets (Xvfb)
#   (none)     both
#
# Arguments after the job go to pytest, e.g.
#   scripts/check.sh lib -k keyring
#
# A skipped test fails the run, except for the reasons listed in
# tests/skip_guard.py (none in CI).
#
# Installs missing apt packages. Only in CI: the external data checker's
# image, the demo screenshots and the Flatpak build
# (docs/check-command.md).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# PyGObject and pytest come from apt and belong to the distribution's
# Python; the cloud hosts point python3 at another one.
python=/usr/bin/$(sed -n 's/^default-version = //p' /usr/share/python3/debian_defaults)

# shellcheck disable=SC2120  # arguments only when called through "$@"
validate() {
  scripts/apt-install.sh pre-commit shellcheck appstream desktop-file-utils \
    git python3-pytest
  # Metadata, shellcheck and reuse lint: .pre-commit-config.yaml.
  pre-commit run --all-files --show-diff-on-failure
  PYTHONPATH=$PWD/tests "$python" -m pytest -p skip_guard -v tests --ignore=tests/lib "$@"
  "$python" scripts/release.py --root examples check
}

# shellcheck disable=SC2120
lib() {
  scripts/apt-install.sh \
    python3-pytest python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 \
    gir1.2-soup-3.0 gir1.2-secret-1 glib-networking \
    gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base \
    gstreamer1.0-plugins-good gir1.2-webkit-6.0 bubblewrap \
    gir1.2-xdp-1.0 gir1.2-xdpgtk4-1.0 openssl xvfb xauth dbus \
    gnome-keyring gir1.2-gcr-4 fonts-inter
  PYTHONPATH=$PWD/tests scripts/test-session.sh \
    "$python" -m pytest -p skip_guard -v tests/lib "$@"
}

case ${1:-} in
  validate | lib) "$@" ;;
  '')
    # shellcheck disable=SC2119  # both jobs, no arguments
    validate
    # shellcheck disable=SC2119
    lib
    ;;
  *)
    echo "usage: check.sh [validate|lib] [PYTEST-ARGUMENT...]" >&2
    exit 2
    ;;
esac
echo "check: passed."
