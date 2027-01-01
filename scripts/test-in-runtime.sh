#!/usr/bin/env bash
# Runs an app's tests inside its installed Flatpak: with the GTK,
# libadwaita and Python of the runtime and the libraries the bundle
# ships, not those of the host's distribution (docs/runtime-tests.md).
#
# Usage: scripts/test-in-runtime.sh [--toolkit DIR] APP-ID [PYTEST-ARGUMENT...]
#
#   APP-ID     the installed app (or its .Devel build) to run in, e.g.
#              de.nexumia.Cirro
#   --toolkit  a phosh-toolkit checkout whose lib/ is used instead of the
#              phosh_toolkit in the bundle and of the one the app's
#              pytest settings name; the run fails if it was not
#
# Run it in the app's checkout: the tests and the app's Python code come
# from there (read-only), everything below them from the Flatpak. The
# installed app's own data (~/.var/app/<id>) is not used. The last line
# says which phosh_toolkit the tests imported. pytest itself is
# not in the runtime; the versions of runtime-test/requirements.txt are
# downloaded once per user (needs pip and the package index).
#
# Environment:
#   TEST_IN_RUNTIME_PYTEST  a folder with pytest already in it; nothing is
#                           downloaded then
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

usage() {
  echo "usage: test-in-runtime.sh [--toolkit DIR] APP-ID [PYTEST-ARGUMENT...]" >&2
  exit 2
}

toolkit=''
if [[ ${1:-} == --toolkit ]]; then
  [[ $# -ge 2 ]] || usage
  toolkit=$(cd "$2" && pwd)
  if [[ ! -d $toolkit/lib/phosh_toolkit ]]; then
    echo "test-in-runtime: no lib/phosh_toolkit in $toolkit" >&2
    exit 2
  fi
  shift 2
fi
[[ $# -ge 1 && $1 != -* ]] || usage
app=$1
shift

if ! flatpak info "$app" >/dev/null 2>&1; then
  echo "test-in-runtime: $app is not installed (flatpak install; docs/runtime-tests.md)" >&2
  exit 1
fi
# flatpak run asks the system bus; a bare container has none, or only
# the socket a stopped one left behind.
if ! dbus-send --system --dest=org.freedesktop.DBus --print-reply=literal \
  /org/freedesktop/DBus org.freedesktop.DBus.GetId >/dev/null 2>&1; then
  echo "test-in-runtime: no system bus answers; start one with" >&2
  echo "  mkdir -p /run/dbus && rm -f /run/dbus/pid && dbus-daemon --system --fork" >&2
  exit 1
fi

pytest=${TEST_IN_RUNTIME_PYTEST:-}
if [[ -z $pytest ]]; then
  requirements=$here/runtime-test/requirements.txt
  pytest=${XDG_CACHE_HOME:-$HOME/.cache}/phosh-toolkit/runtime-test-$(sha256sum <"$requirements" | cut -c1-12)
  if [[ ! -d $pytest ]]; then
    mkdir -p "$(dirname "$pytest")"
    rm -rf "$pytest.new"
    # --no-deps: exactly the pinned versions or an error.
    python3 -m pip install --quiet --no-cache-dir --disable-pip-version-check \
      --no-deps --only-binary=:all: --implementation py --abi none --platform any \
      --target "$pytest.new" -r "$requirements"
    mv -T "$pytest.new" "$pytest" 2>/dev/null || rm -rf "$pytest.new"
  fi
fi
if [[ ! -d $pytest/pytest ]]; then
  echo "test-in-runtime: no pytest in $pytest" >&2
  exit 1
fi

path=$pytest
share=(--filesystem="$PWD:ro" --filesystem="$pytest:ro" --filesystem="$here/runtime-test:ro")
given=()
if [[ -n $toolkit ]]; then
  path=$toolkit/lib:$path
  share+=(--filesystem="$toolkit:ro")
  given=(TEST_IN_RUNTIME_TOOLKIT="$toolkit/lib")
fi

# An own runtime directory, session bus and X server, as for the tests on
# the host; the sandbox gets that display and, through the app's own
# permissions, what it may reach on that bus. The checkout is read-only.
# "env" inside the sandbox, because flatpak sets the XDG folders after
# --env: the app's real data in ~/.var/app/<id> is neither read nor
# written; /tmp is the sandbox's own and goes with it.
exec "$here/test-session.sh" flatpak run \
  --socket=x11 "${share[@]}" --cwd="$PWD" \
  --env=PYTHONPATH="$path" --env=PYTHONDONTWRITEBYTECODE=1 \
  --env=PHOSH_TOOLKIT_TEST_KEYRING=memory \
  --command=env "$app" \
  XDG_DATA_HOME=/tmp/home/data XDG_CONFIG_HOME=/tmp/home/config \
  XDG_CACHE_HOME=/tmp/home/cache XDG_STATE_HOME=/tmp/home/state \
  "${given[@]}" \
  python3 "$here/runtime-test/run_pytest.py" -p no:cacheprovider "$@"
