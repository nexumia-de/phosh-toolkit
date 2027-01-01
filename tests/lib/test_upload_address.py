"""The upload folder's login is stored with its address and goes to no
other one (#321). Needs a display for the form. What this does not show: a
real keyring that refuses a save; here the entry it is left with is put
there directly."""
import json
from types import SimpleNamespace

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from phosh_toolkit.http import Client  # noqa: E402
from phosh_toolkit.keyring import KeyringUnavailable  # noqa: E402
from phosh_toolkit.testing import run_until  # noqa: E402
from phosh_toolkit.upload_channel import (ADDRESSED, KIND,  # noqa: E402
                                          Credentials, OtherAddress,
                                          set_address)
from phosh_toolkit.upload_form import UploadForm  # noqa: E402
from prompting_keyring import saved  # noqa: E402

URL = "https://media.example.org/dav"
OTHER = "https://other.example.org/dav"
# As Ephyra up to 0.8.0 and Nauta up to 0.7.2 stored it.
OLD = json.dumps({"user": "anna", "password": "secret"})


@pytest.fixture
def keyring(prompting_keyring):
    return prompting_keyring


def entry(keyring):
    return json.loads(saved(keyring, KIND) or "null")


def form_for(keyring, account):
    form = UploadForm(account, keyring, lambda: Client("test/1"),
                      description="Where")
    run_until(lambda: form.reading.arrived)
    return form


def login(form):
    return form.user.get_text(), form.password.get_text()


def apply(form, account):
    done = []
    form.apply(account, done.append)
    run_until(lambda: done)
    assert done == [None]


# Credentials

def test_the_entry_has_the_address_beside_the_login(keyring):
    """The format released apps write and read."""
    Credentials(keyring, URL).set("anna", "secret")
    assert entry(keyring) == {"user": "anna", "password": "secret",
                              "address": URL}
    assert Credentials(keyring, URL).read() == ("anna", "secret")


@pytest.mark.parametrize("address", [OTHER, ""])
def test_a_login_of_another_address_is_not_given(keyring, address):
    Credentials(keyring, URL).set("anna", "secret")
    other = Credentials(keyring, address, unaddressed=True)
    with pytest.raises(OtherAddress):
        other.read()
    assert other.get() == ("", "")
    assert issubclass(OtherAddress, KeyringUnavailable)
    assert entry(keyring)["address"] == URL


def test_no_login_is_none_not_unknown(keyring):
    assert Credentials(keyring, URL).read() == ("", "")


@pytest.mark.parametrize("text", ["no JSON", "[]", '"text"'])
def test_an_unreadable_entry_belongs_to_no_address(keyring, text):
    keyring.store(KIND, text)
    with pytest.raises(OtherAddress):
        Credentials(keyring, URL, unaddressed=True).read()
    assert Credentials(keyring).read() == ("", "")


def test_an_entry_without_address_needs_the_apps_word(keyring):
    keyring.store(KIND, OLD)
    with pytest.raises(OtherAddress):
        Credentials(keyring, URL).read()
    assert Credentials(keyring, URL, unaddressed=True).read() \
        == ("anna", "secret")
    with pytest.raises(OtherAddress):       # uploads are off
        Credentials(keyring, "", unaddressed=True).read()


@pytest.mark.parametrize("name", ADDRESSED)
def test_the_accounts_field_says_whether_an_old_entry_is_read(keyring, name):
    """Both names are in users' account files."""
    keyring.store(KIND, OLD)
    account = SimpleNamespace(upload_url=URL, **{name: False})
    assert Credentials.of(keyring, account).read() == ("anna", "secret")
    set_address(account, URL)       # the same one: nothing to note
    assert getattr(account, name) is False
    set_address(account, OTHER)
    assert account == SimpleNamespace(upload_url=OTHER, **{name: True})
    assert Credentials.of(keyring, account).get() == ("", "")
    set_address(account, URL)       # noted once, for good
    assert Credentials.of(keyring, account).get() == ("", "")


def test_an_account_without_the_field_does_not_read_an_old_entry(keyring):
    keyring.store(KIND, OLD)
    account = SimpleNamespace(upload_url=URL)
    assert Credentials.of(keyring, account).get() == ("", "")
    set_address(account, OTHER)
    assert account == SimpleNamespace(upload_url=OTHER)


def test_names_are_the_ones_in_the_account_files():
    assert ADDRESSED == ("upload_login_addressed", "upload_login_named")


# UploadForm

def test_the_form_does_not_show_or_remove_another_folders_login(keyring):
    """What a keyring that refused the last save is left with."""
    Credentials(keyring, OTHER).set("anna", "secret")
    account = SimpleNamespace(upload_url=URL)
    form = form_for(keyring, account)
    assert login(form) == ("", "") and not form.unsaved
    apply(form, account)
    assert entry(keyring)["address"] == OTHER
    form.user.set_text("bob")
    apply(form, account)
    assert entry(keyring) == {"user": "bob", "password": "", "address": URL}


def test_the_form_stores_the_address_it_saves(keyring):
    Credentials(keyring, URL).set("anna", "secret")
    account = SimpleNamespace(upload_url=URL)
    form = form_for(keyring, account)
    form.address.set_text(OTHER + "/")      # kept without the slash
    apply(form, account)
    assert account.upload_url == entry(keyring)["address"] == OTHER
    assert Credentials.of(keyring, account).read() == ("anna", "secret")


@pytest.mark.parametrize("name", ADDRESSED)
def test_the_form_takes_an_old_entry_along(keyring, name):
    keyring.store(KIND, OLD)
    account = SimpleNamespace(upload_url=URL, **{name: False})
    form = form_for(keyring, account)
    assert login(form) == ("anna", "secret") and not form.unsaved
    form.address.set_text(OTHER)
    apply(form, account)
    assert getattr(account, name) is True
    assert entry(keyring) == {"user": "anna", "password": "secret",
                              "address": OTHER}


def test_an_old_entry_that_was_not_read_does_not_go_to_a_new_address(
        keyring, monkeypatch):
    """The unlock prompt is dismissed while the form reads, then the
    address changes: the next start must not take the login for its own."""
    keyring.store(KIND, OLD)

    def dismissed(kind):
        raise KeyringUnavailable("dismissed")

    account = SimpleNamespace(upload_url=URL, upload_login_named=False)
    with monkeypatch.context() as patch:
        patch.setattr(keyring, "read", dismissed)
        form = form_for(keyring, account)
        form.address.set_text(OTHER)
        apply(form, account)
    assert saved(keyring, KIND) == OLD
    assert Credentials.of(keyring, account).get() == ("", "")


def test_turning_uploads_off_removes_another_folders_login(keyring):
    Credentials(keyring, OTHER).set("anna", "secret")
    account = SimpleNamespace(upload_url=URL)
    form = form_for(keyring, account)
    form.address.set_text("")
    apply(form, account)
    assert account.upload_url == "" and entry(keyring) is None
