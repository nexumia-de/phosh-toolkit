#!/usr/bin/env bash
# Run a command, normally the tests, in a desktop session of its own: a
# new session bus, a virtual display (Xvfb) and an empty runtime
# directory. Exits with the command's status.
#
# Usage: test-session.sh COMMAND [ARGUMENT...]
#
# dbus-run-session alone keeps the real XDG_RUNTIME_DIR. Its bus can start
# a second document portal, which works on the mount of the user's own
# session, /run/user/<uid>/doc: Flatpak apps then stop starting
# (docs/check-command.md).
set -euo pipefail

if [[ $# -eq 0 ]]; then
  echo "usage: test-session.sh COMMAND [ARGUMENT...]" >&2
  exit 2
fi

runtime=$(mktemp -d) # mode 700, as the specification wants
# --one-file-system: while a portal's mount is still there, it shows the
# user's documents below this folder, and deleting them there deletes the
# originals. The portal unmounts shortly after its bus ended, so try again
# for two seconds; a folder left after that fails no check.
cleanup() {
  for _ in {1..20}; do
    rm -rf --one-file-system "${runtime:?}" 2>/dev/null && return
    sleep 0.1
  done
  echo "test-session: $runtime is still in use, not removed" >&2
}
trap cleanup EXIT

XDG_RUNTIME_DIR=$runtime dbus-run-session -- xvfb-run -a "$@"
