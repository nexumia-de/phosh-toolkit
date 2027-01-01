#!/usr/bin/env bash
# Run an app's pytest suite inside the GNOME runtime its Flatpak ships
# with: the installed app's own sandbox, modules and library versions, the
# tests of the checkout in the current directory (docs/runtime-tests.md).
# Exits with pytest's status.
#
# Usage: test-in-runtime.sh [--toolkit PATH] APP-ID [PYTEST-ARGUMENT...]
#
#   --toolkit  test the app with the phosh_toolkit of this phosh-toolkit
#              checkout instead of the one the app ships or pins; the run
#              fails if the tests had another one
#
# The app must be installed (flatpak install, or flatpak-builder --install).
# Its data in ~/.var/app is neither read nor changed, the checkout is
# mounted read-only. Stopped by a signal, the script ends every process of
# the run first.
set -euo pipefail

usage() {
  echo "usage: test-in-runtime.sh [--toolkit PATH] APP-ID [PYTEST-ARGUMENT...]" >&2
  exit 2
}

scripts=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
toolkit=
if [[ ${1:-} == --toolkit ]]; then
  [[ $# -ge 2 ]] || usage
  if [[ ! -f $2/lib/phosh_toolkit/__init__.py ]]; then
    echo "test-in-runtime: $2 is no phosh-toolkit checkout" >&2
    exit 2
  fi
  toolkit=$(cd "$2" && pwd -P)
  shift 2
fi
[[ $# -gt 0 && $1 != -* ]] || usage
app_id=$1
shift
tests=${toolkit:-$(dirname "$scripts")}/tests/lib

if ! flatpak info "$app_id" >/dev/null 2>&1; then
  echo "test-in-runtime: $app_id is not installed" >&2
  exit 2
fi

"$scripts/apt-install.sh" flatpak dbus xvfb xauth python3-venv

work=$(mktemp -d)
# Every process of the run inherits this. Their process group is not
# enough: GTK's image loaders and the services of the run's bus have
# sessions of their own.
export RUNTIME_TEST_RUN=$work
child=
unpacked=

processes() {
  grep -lszxF "RUNTIME_TEST_RUN=$work" /proc/[0-9]*/environ |
    cut -d/ -f3 || true
}

cleanup() {
  trap '' HUP INT TERM
  # What cleans up is not part of the run.
  export -n RUNTIME_TEST_RUN
  local pids signal=TERM
  # A child that was not a program of its own yet has the script's
  # environment.
  [[ -z $child ]] || kill "$child" 2>/dev/null || true
  # Two seconds to end by themselves, so that Xvfb removes its lock and a
  # portal its mount; then by force.
  for attempt in {1..40}; do
    mapfile -t pids < <(processes)
    [[ ${#pids[@]} -gt 0 ]] || break
    [[ $attempt -lt 20 ]] || signal=KILL
    if [[ $attempt -eq 1 || $signal == KILL ]]; then
      kill "-$signal" "${pids[@]}" 2>/dev/null || true
    fi
    sleep 0.1
  done
  [[ -z $unpacked ]] || rm -rf "$unpacked"
  # test-session.sh says why --one-file-system, and that a folder left
  # behind fails no check.
  rm -rf --one-file-system "${work:?}" 2>/dev/null ||
    echo "test-in-runtime: $work is still in use, not removed" >&2
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

# In the background, because bash answers a signal only after a command in
# the foreground has ended. Background commands ignore Ctrl+C; env undoes
# that, as tests may use the signal.
stoppable() {
  local status=0
  env --default-signal=INT,QUIT "$@" <&0 &
  child=$!
  wait "$child" || status=$?
  child=
  return "$status"
}

# The runtime has no pytest. Only pure Python wheels, so the host's pip can
# unpack them for the runtime's Python. Kept for the next run, which then
# needs no network; other requirements get another folder.
requirements=$scripts/runtime-test/requirements.txt
cache=${XDG_CACHE_HOME:-$HOME/.cache}/phosh-toolkit/runtime-test
read -r checksum _ < <(sha256sum <"$requirements")
pytest=$cache/$checksum
if [[ ! -d $pytest ]]; then
  mkdir -p "$cache"
  unpacked=$(mktemp -d "$cache/new.XXXXXX")
  stoppable python3 -m venv "$work/venv"
  stoppable "$work/venv/bin/pip" install -q --disable-pip-version-check \
    --no-deps --only-binary=:all: --require-hashes --target "$unpacked" \
    -r "$requirements"
  # A run at the same time may have been faster.
  mv -T "$unpacked" "$pytest" 2>/dev/null || [[ -d $pytest ]]
fi

# flatpak run stops without a system bus, and a container has none. An
# empty one of our own, always: the tests never reach the host's services.
exec 8< <(exec dbus-daemon --session --nofork --print-address=1)
read -r DBUS_SYSTEM_BUS_ADDRESS <&8
export DBUS_SYSTEM_BUS_ADDRESS

# An empty home: flatpak keeps the app's data in $HOME/.var/app. The
# installation of this user stays where it is.
export FLATPAK_USER_DIR=${FLATPAK_USER_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/flatpak}
mkdir "$work/home" "$work/tmp"
unset XDG_DATA_HOME XDG_CONFIG_HOME XDG_CACHE_HOME XDG_STATE_HOME
export HOME=$work/home
# What a killed helper leaves behind goes with the work folder.
export TMPDIR=$work/tmp

python_path=$pytest:$scripts/runtime-test
options=()
if [[ -n $toolkit ]]; then
  # In PYTHONPATH also for the programs a test starts.
  python_path=$toolkit/lib:$python_path
  options=(--filesystem="$toolkit/lib:ro"
    --env=RUNTIME_TEST_TOOLKIT="$toolkit/lib/phosh_toolkit")
fi

# The whole session bus (a private one): tests register their own names.
# PHOSH_TOOLKIT_TESTS: the toolkit's stand-in servers, which the installed
# package does not have.
# X11: the private display is an Xvfb. GTK's own input method instead of the
# one the runtime picks on X11: that one keeps every text field in memory
# after its page closed, and Phosh (Wayland) does not use it.
stoppable "$scripts/test-session.sh" flatpak run \
  --command=python3 --cwd="$PWD" \
  --filesystem="$PWD:ro" --filesystem="$pytest:ro" \
  --filesystem="$scripts/runtime-test:ro" \
  --filesystem="$tests:ro" --env=PHOSH_TOOLKIT_TESTS="$tests" \
  --socket=session-bus --socket=x11 --nosocket=wayland \
  --env=PYTHONPATH="$python_path" --env=PYTHONDONTWRITEBYTECODE=1 \
  --env=PHOSH_TOOLKIT_TEST_KEYRING=memory --env=GDK_BACKEND=x11 \
  --env=GTK_IM_MODULE=gtk-im-context-simple "${options[@]}" \
  "$app_id" -m pytest -p no:cacheprovider -p keep_icons \
  -p phosh_toolkit_used "$@"
