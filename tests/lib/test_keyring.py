"""Keyring.session_only: a secret the keyring did not take is only kept in
memory, and the app can tell the user so."""
from phosh_toolkit.keyring import Keyring

ENV = "PHOSH_TOOLKIT_TEST_KEYRING"


class GLibError(Exception):
    pass


class LockedSecret:
    """libsecret with a keyring that refuses every store (no daemon, no
    portal, dismissed unlock prompt)."""
    COLLECTION_DEFAULT = "default"

    def __init__(self):
        self.stored = {}
        self.refuse = True

    def password_store_sync(self, schema, attributes, collection, label, value, cancellable):
        if self.refuse:
            raise GLibError("Cannot autolaunch D-Bus without X11 $DISPLAY")
        self.stored[attributes["kind"]] = value

    def password_lookup_sync(self, schema, attributes, cancellable):
        return self.stored.get(attributes["kind"])

    def password_clear_sync(self, schema, attributes, cancellable):
        self.stored.pop(attributes["kind"], None)


def keyring(secret, monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    k = Keyring("de.nexumia.Test", {}, memory_env=ENV)
    monkeypatch.setattr(k, "_secret", lambda: secret)
    return k


def test_refused_store_is_session_only(monkeypatch):
    k = keyring(LockedSecret(), monkeypatch)
    k.store("token", "abc")
    assert k.lookup("token") == "abc"
    assert k.session_only("token")
    assert not k.session_only("other")


def test_later_store_the_keyring_takes_is_kept(monkeypatch):
    secret = LockedSecret()
    k = keyring(secret, monkeypatch)
    k.store("token", "abc")
    secret.refuse = False
    k.store("token", "def")
    assert secret.stored == {"token": "def"}
    assert not k.session_only("token")


def test_without_libsecret_is_session_only(monkeypatch):
    k = keyring(None, monkeypatch)
    k.store("token", "abc")
    assert k.session_only("token")
    k.clear("token")
    assert not k.session_only("token")


def test_test_mode_stands_for_a_working_keyring(monkeypatch):
    monkeypatch.setenv(ENV, "memory")
    k = Keyring("de.nexumia.Test", {}, memory_env=ENV)
    k.store("token", "abc")
    assert k.lookup("token") == "abc"
    assert not k.session_only("token")
