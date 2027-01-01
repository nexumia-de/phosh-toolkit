"""The upload form and the proxy sign-in never ask the keyring on the main
thread, where its unlock prompt would freeze the window (#286). Needs a
display. What this does not show: a real keyring's prompt, and a real
login page (test_proxy_login.py has one)."""
import gc
import json
import threading
import weakref
from types import SimpleNamespace

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402

from phosh_toolkit import proxy_login, upload_channel  # noqa: E402
from phosh_toolkit.http import Client, basic_auth, origin  # noqa: E402
from phosh_toolkit.keyring import KeyringUnavailable  # noqa: E402
from phosh_toolkit.route import AddressError  # noqa: E402
from phosh_toolkit.testing import run_until  # noqa: E402
from phosh_toolkit.upload_form import UploadForm  # noqa: E402
from prompting_keyring import saved, settle  # noqa: E402
from webdav_server import WebDavServer  # noqa: E402

URL = "https://media.example.org/dav"


def have_login(keyring, url):
    """`keyring` has the login anna / secret for `url`."""
    keyring.strict = False
    upload_channel.Credentials(keyring, url).set("anna", "secret")
    keyring.strict = True


@pytest.fixture
def keyring(prompting_keyring):
    have_login(prompting_keyring, URL)
    return prompting_keyring


@pytest.fixture
def dav(tmp_path):
    server = WebDavServer(tmp_path).start()
    server.auth = basic_auth("anna", "secret")
    yield server
    server.stop()


def make(keyring, url=URL):
    account = SimpleNamespace(upload_url=url)
    return UploadForm(account, keyring, lambda: Client("test/1"),
                      description="Where"), account


def login(form):
    return form.user.get_text(), form.password.get_text()


def stored(keyring, url=URL):
    """(user, password) in the keyring, which has them for `url`."""
    value = json.loads(saved(keyring, upload_channel.KIND) or "null")
    assert value is None or value["address"] == url
    return value and (value["user"], value["password"])


def test_form_fills_itself_once_the_keyring_answers(keyring):
    keyring.answered.clear()
    form, _ = make(keyring)
    filled = []
    form.reading.then(lambda: filled.append(login(form)))
    assert form.address.get_text() == URL and login(form) == ("", "")
    assert not form.unsaved
    keyring.answered.set()
    run_until(lambda: filled)
    assert filled == [("anna", "secret")]
    assert not form.unsaved
    assert keyring.calls == [("read", upload_channel.KIND)]


def test_filling_is_never_seen_as_an_unsaved_change(keyring):
    """By an app that asks whenever a field changes."""
    form, _ = make(keyring)
    seen = []
    for row in (form.user, form.password):
        row.connect("changed", lambda *_: seen.append(form.unsaved))
    form.message.show("Wrong", form.address)
    run_until(lambda: form.reading.arrived)
    assert seen[-1] is False
    assert form.message.text == "Wrong"     # filling is no edit


@pytest.mark.parametrize("typed, filled", [
    (("bob", ""), ("bob", "")),         # anna's password is not bob's
    (("", "new"), ("anna", "new")),     # or saving would forget the name
    (("anna", ""), ("anna", "secret")),
    (("bob", "new"), ("bob", "new")),
])
def test_late_answer_keeps_what_was_typed(keyring, typed, filled):
    keyring.answered.clear()
    form, _ = make(keyring)
    form.user.set_text(typed[0])
    form.password.set_text(typed[1])
    keyring.answered.set()
    run_until(lambda: form.reading.arrived)
    assert login(form) == filled
    assert form.unsaved == (filled != ("anna", "secret"))


def test_check_waits_for_the_keyring(keyring, dav):
    have_login(keyring, dav.url)
    keyring.answered.clear()
    form, _ = make(keyring, dav.url)
    results = []
    assert form.check(results.append)
    assert not form.test.get_sensitive()
    assert form.message.text == "Testing…"
    settle()
    assert dav.requests == [] and results == []
    keyring.answered.set()
    run_until(lambda: results)
    assert results == [True]
    assert form.message.text == "The upload folder is ready"


def test_check_refuses_a_bad_address_at_once(keyring):
    keyring.answered.clear()
    form, _ = make(keyring, "")
    assert form.check() is False
    form.address.set_text("ftp://example.org")
    assert form.check() is False


def test_an_edit_while_check_waits_drops_it(keyring, dav):
    have_login(keyring, dav.url)
    keyring.answered.clear()
    form, _ = make(keyring, dav.url)
    results = []
    form.check(results.append)
    form.user.set_text("bob")
    assert form.test.get_sensitive() and form.message.text == ""
    keyring.answered.set()
    run_until(lambda: form.reading.arrived)
    settle()
    assert dav.requests == [] and results == []


def test_apply_writes_in_a_worker(keyring):
    form, account = make(keyring)
    run_until(lambda: form.reading.arrived)
    form.password.set_text("new")
    done = []
    keyring.answered.clear()
    form.apply(account, done.append)
    settle()
    assert done == [] and form.unsaved and stored(keyring) == ("anna", "secret")
    keyring.answered.set()
    run_until(lambda: done)
    assert done == [None] and not form.unsaved
    assert stored(keyring) == ("anna", "new")


def test_apply_before_the_answer_loses_nothing(keyring):
    """The fields are still empty then, which must not read as "forget"."""
    keyring.answered.clear()
    form, account = make(keyring)
    form.address.set_text("media.example.org/new/")
    done = []
    form.apply(account, done.append)
    assert account.upload_url == "https://media.example.org/new"
    keyring.answered.set()
    run_until(lambda: done)
    assert stored(keyring, account.upload_url) == ("anna", "secret")
    assert not form.unsaved


def test_apply_raises_for_a_bad_address(keyring):
    form, account = make(keyring)
    form.address.set_text("ftp://example.org")
    with pytest.raises(AddressError):
        form.apply(account, lambda error: None)
    assert account.upload_url == URL


def test_apply_without_an_address_forgets_the_login(keyring):
    form, account = make(keyring)
    form.address.set_text("")
    done = []
    form.apply(account, done.append)
    run_until(lambda: done)
    assert account.upload_url == "" and stored(keyring) is None
    assert login(form) == ("anna", "secret") and not form.unsaved


def test_two_saves_are_written_in_their_order(keyring, monkeypatch):
    """The first one waits longer than the second would need."""
    form, account = make(keyring)
    run_until(lambda: form.reading.arrived)
    store, first = keyring.store, threading.Event()

    def slow_first(kind, value):
        if "one" in value:
            assert first.wait(10)
        store(kind, value)

    monkeypatch.setattr(keyring, "store", slow_first)
    done = []
    form.password.set_text("one")
    form.apply(account, lambda error: done.append(1))
    form.password.set_text("two")
    form.apply(account, lambda error: done.append(2))
    settle()
    first.set()
    run_until(lambda: len(done) == 2)
    assert done == [1, 2] and stored(keyring) == ("anna", "two")


def test_apply_without_done_has_written_when_it_returns(keyring):
    """Callers that read the keyring right after it."""
    keyring.strict = False
    form, account = make(keyring)
    form.address.set_text(URL + "/new")
    form.apply(account)
    assert stored(keyring, URL + "/new") == ("anna", "secret")
    assert not form.unsaved
    form.password.set_text("new")
    form.apply(account)
    assert stored(keyring, URL + "/new") == ("anna", "new")
    settle()        # the late first answer changes nothing
    assert login(form) == ("anna", "new")


@pytest.mark.parametrize("wait", [True, False])
def test_a_login_that_could_not_be_read_is_not_forgotten(
        keyring, monkeypatch, wait):
    """After a dismissed prompt the fields are empty; saving another
    address leaves the login alone, typing one replaces it."""
    def dismissed(kind):
        raise KeyringUnavailable("dismissed")

    monkeypatch.setattr(keyring, "read", dismissed)
    form, account = make(keyring)
    if wait:
        run_until(lambda: form.reading.arrived)
    done = []
    form.address.set_text(URL + "/new")
    form.apply(account, done.append)
    run_until(lambda: done)
    assert done == [None] and stored(keyring) == ("anna", "secret")
    form.user.set_text("bob")
    form.apply(account, done.append)
    run_until(lambda: len(done) == 2)
    assert stored(keyring, URL + "/new") == ("bob", "")


def test_a_closed_form_drops_the_late_answer(keyring):
    keyring.answered.clear()
    form, _ = make(keyring)
    run_until(lambda: keyring.calls)
    ref = weakref.ref(form)
    del form
    gc.collect()
    assert ref() is None        # the waiting call does not keep it
    keyring.answered.set()


# The proxy's login page

@pytest.fixture
def sign_in(prompting_keyring, monkeypatch):
    """sign_in() with a page whose login the test finishes: page.finish()."""
    def make_page(server, url, http, probe, finished, *_args):
        page = Adw.NavigationPage(title="Login", tag="proxy-login")
        page.finish = finished
        return page

    monkeypatch.setattr(proxy_login, "make_page", make_page)
    monkeypatch.setattr(proxy_login, "available", lambda: True)
    rig = SimpleNamespace(jar=proxy_login.CookieJar(prompting_keyring),
                          http=Client("test/1"), nav=Adw.NavigationView(),
                          resolved=[], done=[])
    rig.nav.push(Adw.NavigationPage(title="Library"))

    def start(server):
        router = SimpleNamespace(base_url=server, proxy_error=None,
                                 resolve=lambda: rig.resolved.append(server))
        return proxy_login.sign_in(rig.nav, router, rig.http, rig.jar, None,
                                   done=lambda: rig.done.append(server))
    rig.start = start
    return rig


def test_sign_in_stores_the_cookies_in_a_worker(prompting_keyring, sign_in):
    """The session goes on without waiting for the keyring."""
    one, two = "https://one.example.org", "https://two.example.org"
    sign_in.jar.save({origin(two): "t=1"})
    prompting_keyring.strict = True
    prompting_keyring.answered.clear()
    sign_in.start(one).finish("s=1")
    assert sign_in.http.cookies == {origin(one): "s=1"}
    assert sign_in.resolved == [one] and sign_in.done == [one]
    assert sign_in.nav.get_visible_page().get_title() == "Library"
    prompting_keyring.answered.set()
    run_until(lambda: "s=1" in saved(prompting_keyring, proxy_login.COOKIES))
    prompting_keyring.strict = False
    assert sign_in.jar.load() == {origin(one): "s=1", origin(two): "t=1"}


def test_two_sign_ins_keep_both_sessions(prompting_keyring, sign_in):
    """Each adds to what is stored, one after the other."""
    one, two = "https://one.example.org", "https://two.example.org"
    prompting_keyring.strict = True
    prompting_keyring.answered.clear()
    sign_in.start(one).finish("s=1")
    sign_in.start(two).finish("t=1")
    settle()
    prompting_keyring.answered.set()
    run_until(lambda: len(prompting_keyring.calls) == 4)
    settle()
    prompting_keyring.strict = False
    assert sign_in.jar.load() == {origin(one): "s=1", origin(two): "t=1"}
