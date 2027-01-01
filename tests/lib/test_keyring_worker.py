"""The report dialog and the connection form never ask the keyring on the
main thread, where its unlock prompt would freeze the window (#279).
Needs a display. What this does not show: a real keyring's prompt; the
stand-in only waits like one."""
import gc
import json
import threading
import weakref
from types import SimpleNamespace

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from phosh_toolkit import connection_form, feedback_dialog  # noqa: E402
from phosh_toolkit import feedback_github as github  # noqa: E402
from phosh_toolkit.certificate import CertificateFile  # noqa: E402
from phosh_toolkit.certificate_rows import NONE_SUBTITLE  # noqa: E402
from phosh_toolkit.http import Client, origin  # noqa: E402
from phosh_toolkit.keyring import (CERTIFICATE_PASSWORD,  # noqa: E402
                                   KeyringUnavailable)
from phosh_toolkit.proxy_login import CookieJar, ProxyCredentials  # noqa: E402
from phosh_toolkit.testing import P12_PASSWORD, run_until  # noqa: E402
from prompting_keyring import saved, settle  # noqa: E402

TOKEN = feedback_dialog.GITHUB_TOKEN
REMOTE, OLD = "https://media.example.org", "https://old.example.org"


@pytest.fixture
def keyring(prompting_keyring):
    return prompting_keyring


# Report a Problem

def report_dialog(keyring):
    return feedback_dialog.ReportDialog(
        repo="o/r", app_name="Demo", version="1", keyring=keyring,
        client=Client("test/1"), opener=lambda window, url: None)


def write(dialog):
    dialog.title_row.set_text("Title")
    dialog.text.get_buffer().set_text("Text")


def test_report_dialog_opens_while_the_keyring_prompts(keyring):
    keyring.store(TOKEN, "good")
    keyring.strict = True
    keyring.answered.clear()
    dialog = report_dialog(keyring)
    write(dialog)
    assert dialog.form_button.get_sensitive()
    assert not dialog.saved_row.get_visible()
    keyring.answered.set()
    run_until(dialog.saved_row.get_visible)
    assert dialog.token() == "good" and dialog.send_button.get_sensitive()
    assert keyring.calls == [("read", TOKEN)]


def test_report_dialog_forgets_the_token_in_a_worker(keyring):
    keyring.store(TOKEN, "good")
    keyring.strict = True
    dialog = report_dialog(keyring)
    run_until(dialog.saved_row.get_visible)
    keyring.answered.clear()
    dialog.forget_token()
    assert dialog.saved_row.get_visible()       # not yet forgotten
    assert not dialog.forget_button.get_sensitive()
    keyring.answered.set()
    run_until(dialog.token_row.get_visible)
    assert saved(keyring, TOKEN) is None and dialog.token() == ""
    assert dialog.forget_button.get_sensitive()


def test_report_dialog_keeps_a_sent_token_in_a_worker(keyring, monkeypatch):
    monkeypatch.setattr(github, "create_issue",
                        lambda *args: "https://github.com/o/r/issues/1")
    keyring.strict = True
    dialog = report_dialog(keyring)
    dialog.token_row.set_text("good")
    write(dialog)
    keyring.answered.clear()
    dialog.send()
    # "Thank You" does not wait for the keyring.
    run_until(lambda: dialog.issue_url)
    assert saved(keyring, TOKEN) is None
    keyring.answered.set()
    run_until(lambda: saved(keyring, TOKEN) == "good")


def test_report_dialog_saves_a_token_while_the_first_read_waits(
        keyring, monkeypatch):
    """The late answer of the first read ("no token") does not undo the
    token saved meanwhile."""
    monkeypatch.setattr(github, "check_token", lambda *args: None)
    lookup, asked = keyring.lookup, []
    first, answered = threading.Event(), threading.Event()

    def slow_first(kind):
        asked.append(kind)
        if len(asked) > 1:
            return lookup(kind)
        value = lookup(kind)
        assert first.wait(10)
        answered.set()
        return value

    monkeypatch.setattr(keyring, "lookup", slow_first)
    dialog = report_dialog(keyring)
    run_until(lambda: asked)
    dialog.token_row.set_text("good")
    dialog.save_token()
    run_until(dialog.saved_row.get_visible)
    first.set()
    assert answered.wait(10)
    settle()
    assert dialog.token() == "good" and dialog.saved_row.get_visible()


def test_a_late_answer_does_not_allow_sending_twice(keyring, monkeypatch):
    sent, go_on = [], threading.Event()

    def create_issue(*args):
        sent.append(args)
        assert go_on.wait(10)
        return "https://github.com/o/r/issues/1"

    monkeypatch.setattr(github, "create_issue", create_issue)
    keyring.store(TOKEN, "saved")
    keyring.strict = True
    keyring.answered.clear()
    dialog = report_dialog(keyring)
    dialog.token_row.set_text("typed")
    write(dialog)
    dialog.send()
    keyring.answered.set()
    run_until(dialog.saved_row.get_visible)
    assert not dialog.send_button.get_sensitive()
    go_on.set()
    run_until(lambda: dialog.issue_url)
    assert len(sent) == 1


def test_a_closed_report_dialog_drops_the_late_answer(keyring):
    keyring.strict = True
    keyring.answered.clear()
    dialog = report_dialog(keyring)
    run_until(lambda: keyring.calls)
    ref = weakref.ref(dialog)
    del dialog
    gc.collect()
    assert ref() is None        # the waiting call does not keep it
    keyring.answered.set()


# Connection form

@pytest.fixture
def make_form(keyring, tmp_path, monkeypatch):
    monkeypatch.setattr(connection_form.network, "current_ssids", lambda: None)
    files = CertificateFile(tmp_path / "cert", keyring)
    account = SimpleNamespace(remote_url=REMOTE, local_url="",
                              home_networks=[], certificate=False)

    def make(probe=lambda http: lambda url, timeout: ("server", {})):
        account.certificate = files.path.exists()
        return connection_form.ConnectionForm(
            SimpleNamespace(), account, files, probe, "Test/1",
            server_description="Where", home_description="Home",
            proxy_basic=True)
    make.files, make.account = files, account
    return make


@pytest.fixture
def full(keyring, make_form, pki):
    """A keyring with a certificate password, cookies and proxy logins."""
    make_form.files.save((pki / "client.p12").read_bytes(), P12_PASSWORD)
    CookieJar(keyring).save({origin(REMOTE): "s=1", origin(OLD): "s=2"})
    ProxyCredentials(keyring).set(REMOTE, "phone", "s3cret")
    ProxyCredentials(keyring).set(OLD, "old", "login")
    keyring.strict = True
    return keyring


def test_form_fills_itself_once_the_keyring_answers(full, make_form):
    full.answered.clear()
    form = make_form()
    assert form.remote.get_text() == REMOTE
    assert form.cert_row.get_subtitle() == "Saved"
    assert form.proxy_credentials() == ("", "")
    full.answered.set()
    run_until(lambda: form.reading.arrived)
    assert form.cert_row.get_subtitle().startswith("Robin's phone")
    assert form.proxy_credentials() == ("phone", "s3cret")
    assert form.proxy.get_expanded()
    assert form.proxy_cookies[origin(REMOTE)] == "s=1"
    # One after the other: each may open a prompt.
    assert [kind for _name, kind in full.calls] == [
        CERTIFICATE_PASSWORD, "proxy-cookies", "proxy-credentials"]


def test_late_answer_keeps_what_was_typed(full, make_form):
    full.answered.clear()
    form = make_form()
    form.proxy_user.set_text("me")
    form.server_message.show("Wrong", form.remote)
    full.answered.set()
    run_until(lambda: form.reading.arrived)
    assert form.proxy_credentials() == ("me", "")
    assert form.server_message.text == "Wrong"


def test_late_answer_does_not_bring_a_removed_certificate_back(
        full, make_form):
    full.answered.clear()
    form = make_form()
    form.cert_remove.emit("clicked")
    full.answered.set()
    run_until(lambda: form.reading.arrived)
    assert form.certificate() is None
    assert form.cert_row.get_subtitle() == NONE_SUBTITLE


def test_check_waits_for_the_keyring(full, make_form):
    """Without freezing, and with the saved certificate and login."""
    full.answered.clear()
    form, done = make_form(), []
    assert form.check(lambda answers, http: done.append((answers, http)))
    full.answered.set()
    run_until(lambda: done)
    answers, http = done[0]
    assert answers == {"remote": {}} and http.certificate is not None
    assert http.cookies[origin(REMOTE)] == "s=1"
    assert list(http.proxy_auth) == [origin(REMOTE)]


def test_check_asks_again_for_a_certificate_it_could_not_read(
        full, make_form):
    """After a dismissed prompt: a worker asks again, and a second refusal
    is shown in the form."""
    password = full._memory.pop(CERTIFICATE_PASSWORD)
    form, done = make_form(), []
    run_until(lambda: form.reading.arrived)
    assert form.cert_row.get_subtitle().startswith("Can't be used")
    assert form.check(lambda *args: done.append(args))
    run_until(lambda: done)
    assert done == [(None, None)]
    assert "needs its password" in form.server_message.text
    full._memory[CERTIFICATE_PASSWORD] = password
    assert form.check(lambda *args: done.append(args))
    run_until(lambda: len(done) == 2)
    assert done[1][1].certificate is not None
    assert form.cert_row.get_subtitle().startswith("Robin's phone")


def test_apply_writes_in_a_worker(full, make_form, pki):
    form, done = make_form(), []
    run_until(lambda: form.reading.arrived)
    form.proxy_password.set_text("new")
    form.choose_data((pki / "client.p12").read_bytes(), "client.p12")
    form.password.set_text(P12_PASSWORD)
    full.answered.clear()
    form.apply(make_form.account, done.append)
    full.answered.set()
    run_until(lambda: done)
    assert done == [None] and make_form.account.certificate
    full.strict = False
    assert CookieJar(full).load() == {origin(REMOTE): "s=1"}
    assert ProxyCredentials(full).get(REMOTE) == ("phone", "new")


def test_apply_before_the_answer_loses_nothing(full, make_form):
    """The fields are still empty then, which must not read as "forget"."""
    full.answered.clear()
    form, done = make_form(), []
    form.apply(make_form.account, done.append)
    full.answered.set()
    run_until(lambda: done)
    full.strict = False
    assert CookieJar(full).load() == {origin(REMOTE): "s=1"}
    assert ProxyCredentials(full).get(REMOTE) == ("phone", "s3cret")
    assert make_form.account.certificate and make_form.files.path.exists()


@pytest.fixture
def dismissed(full, monkeypatch):
    """The keyring of `full` behind a dismissed prompt until .clear()."""
    flag, read = threading.Event(), full.read
    flag.set()

    def refuse(kind):
        if flag.is_set():
            raise KeyringUnavailable("dismissed")
        return read(kind)

    monkeypatch.setattr(full, "read", refuse)
    return flag


def save(form, account, wait=True):
    """apply() in the way of new and of older callers."""
    if not wait:
        form.certificates.keyring.strict = False
        form.apply(account)
        return
    done = []
    run_until(lambda: form.reading.arrived)
    form.apply(account, done.append)
    run_until(lambda: done)
    assert done == [None]


def kept(keyring):
    """(cookies, logins) in the keyring."""
    keyring.strict = False
    return CookieJar(keyring).load(), {
        key: value["user"]
        for key, value in ProxyCredentials(keyring).load().items()}


BOTH = ({origin(REMOTE): "s=1", origin(OLD): "s=2"},
        {origin(REMOTE): "phone", origin(OLD): "old"})


@pytest.mark.parametrize("wait", [True, False])
@pytest.mark.parametrize("address", [REMOTE, "https://new.example.org"])
def test_apply_leaves_what_could_not_be_read(
        full, make_form, dismissed, wait, address):
    """The prompt was dismissed while the form read, and the keyring works
    again when the person saves (#297)."""
    form = make_form()
    if wait:
        run_until(lambda: form.reading.arrived)
        assert form.proxy_credentials() == ("", "")
        dismissed.clear()
    form.remote.set_text(address)
    save(form, make_form.account, wait)
    dismissed.clear()
    assert kept(full) == BOTH


def test_apply_replaces_an_unread_login_with_a_typed_one(
        full, make_form, dismissed):
    form = make_form()
    run_until(lambda: form.reading.arrived)
    form.proxy_password.set_text("a password alone is no login")
    dismissed.clear()
    save(form, make_form.account)
    assert kept(full) == BOTH
    full.strict = True
    form.proxy_user.set_text("anna")
    save(form, make_form.account)
    assert kept(full)[1] == {origin(REMOTE): "anna", origin(OLD): "old"}
    # Now the form knows the login: empty fields forget it again.
    full.strict = True
    form.proxy_user.set_text("")
    form.proxy_password.set_text("")
    save(form, make_form.account)
    assert kept(full) == (BOTH[0], {origin(OLD): "old"})


def test_apply_adds_a_new_sign_in_to_unread_cookies(
        full, make_form, dismissed):
    """connection_check.show_proxy_login() puts it into proxy_cookies."""
    form = make_form()
    run_until(lambda: form.reading.arrived)
    form.proxy_cookies[origin(REMOTE)] = "s=new"
    dismissed.clear()
    save(form, make_form.account)
    assert kept(full) == (
        {origin(REMOTE): "s=new", origin(OLD): "s=2"}, BOTH[1])


def test_apply_with_a_keyring_that_stays_locked_loses_nothing(
        full, make_form, dismissed):
    """What the person typed is used for the session."""
    form = make_form()
    run_until(lambda: form.reading.arrived)
    form.proxy_user.set_text("anna")
    save(form, make_form.account)
    full.strict = False
    assert ProxyCredentials(full).get(REMOTE) == ("anna", "")
    assert json.loads(saved(full, "proxy-credentials")).keys() \
        == BOTH[1].keys()
    dismissed.clear()
    assert kept(full) == (BOTH[0], {**BOTH[1], origin(REMOTE): "anna"})


def test_apply_without_done_has_written_when_it_returns(full, make_form):
    """Callers that read the keyring right after it."""
    full.strict = False
    form = make_form()
    form.apply(make_form.account)
    assert ProxyCredentials(full).get(REMOTE) == ("phone", "s3cret")
    assert CookieJar(full).load() == {origin(REMOTE): "s=1"}


def test_apply_tells_why_it_could_not_write(full, make_form, monkeypatch):
    def refuse(data, password=""):
        raise OSError("disk full")

    form, done = make_form(), []
    run_until(lambda: form.reading.arrived)
    monkeypatch.setattr(make_form.files, "save", refuse)
    make_form.account.certificate = False
    form.choose_data(b"-----BEGIN CERTIFICATE-----", "client.pem")
    form.apply(make_form.account, done.append)
    run_until(lambda: done)
    assert isinstance(done[0], OSError) and not make_form.account.certificate


def test_a_closed_form_drops_the_late_answer(full, make_form):
    full.answered.clear()
    form = make_form()
    run_until(lambda: full.calls)
    ref = weakref.ref(form)
    del form
    gc.collect()
    assert ref() is None
    full.answered.set()
