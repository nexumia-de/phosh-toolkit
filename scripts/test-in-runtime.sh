#!/usr/bin/env bash
# Run an app's pytest suite inside the GNOME runtime its Flatpak ships
# with: the installed app's own sandbox, modules and library versions, the
# tests of the checkout in the current directory (docs/runtime-tests.md).
# Exits with pytest's status.
#
# Usage: test-in-runtime.sh APP-ID [PYTEST-ARGUMENT...]
#
# The app must be installed (flatpak install, or flatpak-builder --install).
# Its data in ~/.var/app is neither read nor changed.
set -euo pipefail

if [[ $# -eq 0 || $1 == -* ]]; then
  echo "usage: test-in-runtime.sh APP-ID [PYTEST-ARGUMENT...]" >&2
  exit 2
fi
app_id=$1
shift
scripts=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
tests=$(dirname "$scripts")/tests/lib

if ! flatpak info "$app_id" >/dev/null 2>&1; then
  echo "test-in-runtime: $app_id is not installed" >&2
  exit 2
fi

"$scripts/apt-install.sh" flatpak dbus xvfb xauth python3-venv

work=$(mktemp -d)
bus=
cleanup() {
  [[ -z $bus ]] || kill "$bus" 2>/dev/null || true
  rm -rf --one-file-system "${work:?}"
}
trap cleanup EXIT

# The runtime has no pytest. Only pure Python wheels, so the host's pip can
# unpack them for the runtime's Python.
python3 -m venv "$work/venv"
"$work/venv/bin/pip" install -q --disable-pip-version-check --no-deps \
  --only-binary=:all: --require-hashes --target "$work/pytest" \
  -r "$scripts/runtime-test/requirements.txt"

# flatpak run stops without a system bus, and a container has none. An
# empty one of our own, always: the tests never reach the host's services.
exec 8< <(exec dbus-daemon --session --nofork --print-address=1 --print-pid=1)
read -r DBUS_SYSTEM_BUS_ADDRESS <&8
read -r bus <&8
export DBUS_SYSTEM_BUS_ADDRESS

# An empty home: flatpak keeps the app's data in $HOME/.var/app. The
# installation of this user stays where it is.
export FLATPAK_USER_DIR=${FLATPAK_USER_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/flatpak}
mkdir "$work/home"
unset XDG_DATA_HOME XDG_CONFIG_HOME XDG_CACHE_HOME XDG_STATE_HOME
export HOME=$work/home

# The whole session bus (a private one): tests register their own names.
# PHOSH_TOOLKIT_TESTS: the toolkit's stand-in servers, which the installed
# package does not have.
# X11: the private display is an Xvfb. GTK's own input method instead of the
# one the runtime picks on X11: that one keeps every text field in memory
# after its page closed, and Phosh (Wayland) does not use it.
"$scripts/test-session.sh" flatpak run \
  --command=python3 --cwd="$PWD" \
  --filesystem="$PWD" --filesystem="$work/pytest:ro" \
  --filesystem="$tests:ro" --env=PHOSH_TOOLKIT_TESTS="$tests" \
  --socket=session-bus --socket=x11 --nosocket=wayland --share=network \
  --env=PYTHONPATH="$work/pytest" --env=PYTHONDONTWRITEBYTECODE=1 \
  --env=PHOSH_TOOLKIT_TEST_KEYRING=memory --env=GDK_BACKEND=x11 \
  --env=GTK_IM_MODULE=gtk-im-context-simple \
  "$app_id" -m pytest -p no:cacheprovider "$@"
