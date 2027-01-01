"""The upload part of the connection page with real widgets (needs a
display; CI runs it under xvfb-run)."""
import time
from types import SimpleNamespace

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402

from phosh_toolkit import upload_channel  # noqa: E402
from phosh_toolkit.http import Client, basic_auth  # noqa: E402
from phosh_toolkit.keyring import Keyring  # noqa: E402
from phosh_toolkit.testing import run_until  # noqa: E402
from phosh_toolkit.upload_form import UploadForm  # noqa: E402
from webdav_server import WebDavServer  # noqa: E402


@pytest.fixture
def dav(tmp_path):
    server = WebDavServer(tmp_path).start()
    yield server
    server.stop()


@pytest.fixture
def keyring():
    return Keyring("de.nexumia.Test", {upload_channel.KIND: "x"},
                   memory_env="PHOSH_TOOLKIT_TEST_KEYRING")


def make(keyring, url=""):
    Adw.init()
    account = SimpleNamespace(upload_url=url)
    form = UploadForm(account, keyring, lambda: Client("test/1"),
                      description="The folder new songs are copied to")
    return form, account


def test_test_shows_ready_for_a_folder(dav, keyring, tmp_path):
    (tmp_path / "music").mkdir()
    form, _ = make(keyring, dav.url + "/music")
    results = []
    assert form.check(results.append)
    run_until(lambda: results)
    assert results == [True]
    assert form.message.text == "The upload folder is ready"
    assert form.test.get_sensitive()
    assert dav.requests[-1][0] == "PROPFIND"


def test_wrong_login_marks_the_login_rows(dav, keyring):
    dav.auth = basic_auth("anna", "secret")
    form, _ = make(keyring, dav.url)
    form.user.set_text("anna")
    form.password.set_text("wrong")
    results = []
    form.check(results.append)
    run_until(lambda: results)
    assert results == [False]
    assert "user name or password" in form.message.text
    assert form.password.has_css_class("error")
    form.password.set_text("secret")    # an edit clears the message
    assert form.message.text == ""
    form.check(results.append)
    run_until(lambda: len(results) == 2)
    assert results[1] is True


def test_an_edit_during_the_test_drops_its_answer(dav, keyring):
    form, _ = make(keyring, dav.url)
    results = []
    form.check(results.append)
    assert not form.test.get_sensitive()
    form.password.set_text("new")
    assert form.test.get_sensitive()
    end = time.monotonic() + 1      # time for an answer to come back
    run_until(lambda: time.monotonic() > end)
    assert results == []
    assert form.message.text == ""


def test_a_missing_folder_and_a_bad_address_are_shown(dav, keyring):
    form, _ = make(keyring, dav.url + "/none")
    results = []
    form.check(results.append)
    run_until(lambda: results)
    assert form.message.text == "There is no folder at this address"
    assert form.address.has_css_class("error")
    form.address.set_text("ftp://example.org")
    assert form.check() is False
    assert form.address.has_css_class("error")
    form.address.set_text("")
    assert form.check() is False
    assert form.message.text == "Enter the upload address"


def test_apply_saves_the_address_and_the_login(keyring):
    form, account = make(keyring)
    form.address.set_text("media.example.org/dav/music/")
    form.user.set_text(" anna ")
    form.password.set_text("pass word")
    form.apply(account)
    assert account.upload_url == "https://media.example.org/dav/music"
    assert form.address.get_text() == account.upload_url
    assert upload_channel.Credentials(keyring).get() == ("anna", "pass word")
    again, _ = make(keyring, account.upload_url)
    run_until(lambda: again.reading.arrived)
    assert again.user.get_text() == "anna"
    assert again.password.get_text() == "pass word"
    again.address.set_text("")
    again.apply(account)
    assert account.upload_url == ""
    assert upload_channel.Credentials(keyring).get() == ("", "")
