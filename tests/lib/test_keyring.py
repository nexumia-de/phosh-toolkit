"""Keyring.session_only: a secret the keyring did not take is only kept in
memory, and the app can tell the user so. Keyring.read: "the keyring could
not be asked" is not "it has no such secret". Keyring.clear: whether the
secret is gone."""
import pytest

from phosh_toolkit.keyring import Keyring, KeyringUnavailable

ENV = "PHOSH_TOOLKIT_TEST_KEYRING"


class GLibError(Exception):
    pass


class Entry:
    def __init__(self, schema="de.nexumia.Test"):
        self.schema = schema

    def get_attributes(self):
        return {"kind": "token", "xdg:schema": self.schema}


class LockedSecret:
    """libsecret with a keyring that refuses every store (no daemon, no
    portal, dismissed unlock prompt)."""
    COLLECTION_DEFAULT = "default"

    class SearchFlags:
        ALL = 2

    def __init__(self):
        self.stored = {}
        self.refuse = True
        self.dismissed = False
        self.locked = set()     # kinds the Secret Service left locked

    def password_store_sync(self, schema, attributes, collection, label, value, cancellable):
        if self.refuse:
            raise GLibError("Cannot autolaunch D-Bus without X11 $DISPLAY")
        self.stored[attributes["kind"]] = value

    def password_lookup_sync(self, schema, attributes, cancellable):
        if self.dismissed:
            raise GLibError("Couldn't retrieve the secret from the portal")
        if attributes["kind"] in self.locked:
            return None
        return self.stored.get(attributes["kind"])

    def password_search_sync(self, schema, attributes, flags, cancellable):
        assert flags == self.SearchFlags.ALL  # no unlock, no prompt
        return [Entry()] if attributes["kind"] in self.locked else []

    def password_clear_sync(self, schema, attributes, cancellable):
        if self.dismissed:
            raise GLibError("Couldn't retrieve the secret from the portal")
        if attributes["kind"] in self.locked:
            return False        # as for an entry that does not exist
        return self.stored.pop(attributes["kind"], None) is not None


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


def test_read_tells_an_unavailable_keyring_from_a_missing_secret(monkeypatch):
    secret = LockedSecret()
    secret.stored["token"] = "abc"
    k = keyring(secret, monkeypatch)
    assert k.read("other") is None
    secret.dismissed = True
    with pytest.raises(KeyringUnavailable, match="from the portal"):
        k.read("token")
    assert k.lookup("token") is None
    secret.dismissed = False
    assert k.read("token") == "abc"


def test_read_of_an_entry_that_stayed_locked_is_unavailable(monkeypatch):
    secret = LockedSecret()
    secret.stored["token"] = "abc"
    secret.locked.add("token")
    k = keyring(secret, monkeypatch)
    with pytest.raises(KeyringUnavailable, match="locked"):
        k.read("token")
    assert k.lookup("token") is None
    assert k.read("other") is None
    secret.locked.clear()
    assert k.read("token") == "abc"


def test_read_gives_the_copy_in_memory_of_a_locked_keyring(monkeypatch):
    secret = LockedSecret()
    secret.dismissed = True
    k = keyring(secret, monkeypatch)
    k.store("token", "abc")
    assert k.read("token") == "abc"


def test_read_without_libsecret_is_unavailable(monkeypatch):
    k = keyring(None, monkeypatch)
    with pytest.raises(KeyringUnavailable):
        k.read("token")
    assert k.lookup("token") is None


def test_read_in_test_mode_is_a_keyring_without_the_secret(monkeypatch):
    monkeypatch.setenv(ENV, "memory")
    assert Keyring("de.nexumia.Test", {}, memory_env=ENV).read("token") is None


def test_read_of_an_entry_unlocked_after_the_lookup_is_unavailable(monkeypatch):
    """Another app unlocks the keyring between the dismissed prompt and
    the search: the entry is there, so None would be wrong."""
    secret = LockedSecret()
    secret.locked.add("token")
    monkeypatch.setattr(secret, "password_search_sync", lambda *args: [Entry()])
    with pytest.raises(KeyringUnavailable):
        keyring(secret, monkeypatch).read("token")


def test_read_ignores_the_same_kind_of_another_app(monkeypatch):
    secret = LockedSecret()
    monkeypatch.setattr(secret, "password_search_sync",
                        lambda *args: [Entry("de.nexumia.Other")])
    assert keyring(secret, monkeypatch).read("token") is None


def test_clear_says_that_the_entry_is_gone(monkeypatch):
    secret = LockedSecret()
    secret.stored["token"] = "abc"
    k = keyring(secret, monkeypatch)
    assert k.clear("token") is True
    assert secret.stored == {}
    assert k.clear("token") is True     # nothing there


def test_clear_reports_a_keyring_that_could_not_be_asked(monkeypatch):
    secret = LockedSecret()
    secret.stored["token"] = "abc"
    secret.dismissed = True
    k = keyring(secret, monkeypatch)
    assert k.clear("token") is False
    secret.dismissed = False
    assert k.clear("token") is True


def test_clear_reports_an_entry_that_stayed_locked(monkeypatch):
    secret = LockedSecret()
    secret.stored["token"] = "abc"
    secret.locked.add("token")
    k = keyring(secret, monkeypatch)
    assert k.clear("token") is False
    assert k.clear("other") is True
    secret.locked.clear()
    assert k.clear("token") is True
    assert secret.stored == {}


def test_clear_reports_a_failed_search_for_what_is_left(monkeypatch):
    secret = LockedSecret()

    def search(*args):
        raise GLibError("The connection is closed")

    monkeypatch.setattr(secret, "password_search_sync", search)
    assert keyring(secret, monkeypatch).clear("token") is False


def test_clear_that_fails_still_drops_the_copy_in_memory(monkeypatch):
    secret = LockedSecret()
    k = keyring(secret, monkeypatch)
    k.store("token", "abc")
    secret.dismissed = True
    assert k.clear("token") is False
    assert not k.session_only("token")


def test_clear_without_libsecret_does_not_know(monkeypatch):
    """An earlier run may have had libsecret and stored the secret."""
    k = keyring(None, monkeypatch)
    k.store("token", "abc")
    assert k.clear("token") is False
    assert not k.session_only("token")


def test_clear_in_test_mode_is_a_working_keyring(monkeypatch):
    monkeypatch.setenv(ENV, "memory")
    k = Keyring("de.nexumia.Test", {}, memory_env=ENV)
    k.store("token", "abc")
    assert k.clear("token") is True
    assert k.read("token") is None
