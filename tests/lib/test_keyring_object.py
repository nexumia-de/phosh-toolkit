"""Changing one entry of a secret that holds several, such as the proxy
logins of every origin: a keyring that could not be asked loses none of the
others (#297). What this does not show: a real keyring's prompt; the
stand-in only refuses like a dismissed one."""
import json

import pytest

from phosh_toolkit.proxy_login import (COOKIES, CREDENTIALS, CookieJar,
                                       ProxyCredentials)
from test_keyring import LockedSecret, keyring

ONE, TWO, THREE = (f"https://{name}.example.org:443"
                   for name in ("one", "two", "three"))
LOGIN = {"user": "anna", "password": "pw"}


@pytest.fixture
def secret():
    """A keyring with a login and cookies of ONE and TWO."""
    secret = LockedSecret()
    secret.refuse = False
    secret.stored = {CREDENTIALS: json.dumps({ONE: LOGIN, TWO: LOGIN}),
                     COOKIES: json.dumps({ONE: "s=1", TWO: "s=2"})}
    return secret


def stored(secret, kind):
    return json.loads(secret.stored.get(kind, "{}"))


def test_a_login_is_set_and_removed_beside_the_others(secret, monkeypatch):
    k = keyring(secret, monkeypatch)
    logins = ProxyCredentials(k)
    logins.set(THREE, "bob", "x")
    logins.set(ONE, "", "")
    assert stored(secret, CREDENTIALS) == {
        TWO: LOGIN, THREE: {"user": "bob", "password": "x"}}
    logins.set(TWO, "", "")
    logins.set(THREE, "", "")
    assert CREDENTIALS not in secret.stored


def test_set_keeps_the_logins_it_could_not_read(secret, monkeypatch):
    k = keyring(secret, monkeypatch)
    logins = ProxyCredentials(k)
    secret.dismissed = True
    logins.set(THREE, "bob", "x")
    logins.set(ONE, "", "")
    assert stored(secret, CREDENTIALS) == {ONE: LOGIN, TWO: LOGIN}
    # Used for the session, also by the app's own ProxyCredentials.
    assert ProxyCredentials(k).get(THREE) == ("bob", "x")
    assert k.session_only(CREDENTIALS)
    assert logins.read(THREE) == ("bob", "x") and logins.read(TWO) is None
    secret.dismissed = False
    assert logins.read(ONE) == ("", "") and logins.get(TWO) == ("anna", "pw")
    # The next change the keyring answers stores the earlier ones too.
    logins.set(TWO, "anna", "new")
    assert stored(secret, CREDENTIALS) == {
        TWO: {"user": "anna", "password": "new"},
        THREE: {"user": "bob", "password": "x"}}
    assert not k.session_only(CREDENTIALS)


def test_add_keeps_the_cookies_it_could_not_read(secret, monkeypatch):
    k = keyring(secret, monkeypatch)
    jar = CookieJar(k)
    secret.dismissed = True
    jar.add(THREE, "s=3")
    assert stored(secret, COOKIES) == {ONE: "s=1", TWO: "s=2"}
    assert CookieJar(k).read() == ({THREE: "s=3"}, False)
    secret.dismissed = False
    assert jar.read() == ({ONE: "s=1", TWO: "s=2", THREE: "s=3"}, True)
    jar.add(ONE, "s=4")
    assert stored(secret, COOKIES) == {ONE: "s=4", TWO: "s=2", THREE: "s=3"}


@pytest.mark.parametrize("replace", [
    lambda jar: jar.save({ONE: "s=9"}), lambda jar: jar.save({})])
def test_replacing_all_drops_what_was_kept_in_memory(
        secret, monkeypatch, replace):
    k = keyring(secret, monkeypatch)
    jar = CookieJar(k)
    secret.dismissed = True
    jar.add(THREE, "s=3")
    secret.dismissed = False
    replace(jar)
    assert THREE not in jar.load() and TWO not in jar.load()
    assert not k.session_only(COOKIES)


def test_without_libsecret_a_login_lasts_for_the_session(monkeypatch):
    k = keyring(None, monkeypatch)
    logins = ProxyCredentials(k)
    logins.set(ONE, "anna", "pw")
    logins.set(TWO, "bob", "x")
    assert sorted(logins.headers()) == [ONE, TWO]
    assert k.session_only(CREDENTIALS)
    k.forget_memory()
    assert logins.headers() == {}
