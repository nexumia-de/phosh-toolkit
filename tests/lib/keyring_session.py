"""Run by test_keyring_daemon.py on a private bus: Keyring against a real
gnome-keyring. "store" fills the login keyring; "answered" and "dismissed"
read it from a daemon that never unlocked it, with that answer to the
password prompt; "relocked" dismisses it for a keyring that was unlocked
and locked again. "clear" and "clear-relocked" remove an entry in these two
states and again after an answered prompt. Each prints one line of JSON. One daemon per process:
libsecret does not follow the service to another one."""
import ctypes
import json
import os
import subprocess
import sys
import time

import gi

gi.require_version("Gcr", "4")
from gi.repository import Gcr, Gio, GLib  # noqa: E402

from phosh_toolkit.keyring import Keyring, KeyringUnavailable  # noqa: E402

PASSWORD = b"correct horse"
OWN = Keyring("de.nexumia.Own", {})
OTHER = Keyring("de.nexumia.Other", {})


def start(prompter, unlock):
    """gnome-keyring with libgcr's mock prompter instead of a dialog."""
    daemon = subprocess.Popen(
        ["gnome-keyring-daemon", "--foreground", "--components=secrets",
         *(["--unlock"] if unlock else [])],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={**os.environ, "GNOME_KEYRING_TEST_PROMPTER": prompter})
    daemon.stdin.write(PASSWORD if unlock else b"")
    daemon.stdin.close()
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    deadline = time.monotonic() + 10
    while not bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus", "NameHasOwner",
            GLib.Variant("(s)", ("org.freedesktop.secrets",)),
            None, Gio.DBusCallFlags.NONE, -1, None).unpack()[0]:
        if time.monotonic() > deadline:
            raise TimeoutError("gnome-keyring did not start")
        time.sleep(0.02)
    return daemon


def expect(answer):
    if answer == "answered":
        # Variadic, so not in the introspection data.
        ctypes.CDLL("libgcr-4.so.4").gcr_mock_prompter_expect_password_ok(
            ctypes.c_char_p(PASSWORD), None)
    else:
        Gcr.mock_prompter_expect_password_cancel()


def read(keyring, kind):
    try:
        return keyring.read(kind)
    except KeyringUnavailable as e:
        return f"unavailable: {e}"


def fill():
    OWN.store("token", "own secret")
    OTHER.store("token", "other secret")
    OTHER.store("password", "other password")
    return {"stored": not (OWN.session_only("token")
                           or OTHER.session_only("password"))}


def lock():
    Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
        "org.freedesktop.secrets", "/org/freedesktop/secrets",
        "org.freedesktop.Secret.Service", "Lock",
        GLib.Variant("(ao)", (["/org/freedesktop/secrets/collection/login"],)),
        None, Gio.DBusCallFlags.NONE, -1, None)


def read_all(answer):
    expect(answer)
    result = {"none": read(OWN, "none"),
              "kind of another app": read(OWN, "password"),
              "prompted for nothing": not Gcr.mock_prompter_is_expecting()}
    result["token"] = read(OWN, "token")
    result["prompted"] = not Gcr.mock_prompter_is_expecting()
    return result


def clear_all():
    expect("answered")
    result = {"none": OWN.clear("none"),
              "kind of another app": OWN.clear("password"),
              "locked": OWN.clear("token"),
              "prompted": not Gcr.mock_prompter_is_expecting()}
    result["left"] = read(OWN, "token")     # takes the prompt's answer
    result["unlocked"] = OWN.clear("token")
    result["after"] = read(OWN, "token")
    result["other apps"] = [read(OTHER, "token"), read(OTHER, "password")]
    return result


def main(step):
    daemon = start(Gcr.mock_prompter_start(),
                   unlock=step in ("store", "relocked", "clear-relocked"))
    try:
        if step.endswith("relocked"):
            lock()
        if step == "store":
            result = fill()
        elif step.startswith("clear"):
            result = clear_all()
        else:
            result = read_all(step)
        print(json.dumps(result))
    finally:
        daemon.terminate()
        daemon.wait(10)
        Gcr.mock_prompter_stop()


main(sys.argv[1])
