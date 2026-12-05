"""The connection form with real widgets (needs a display; CI runs it under
xvfb-run)."""
import json
from types import SimpleNamespace

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402

from phosh_toolkit import connection_form  # noqa: E402
from phosh_toolkit.certificate import CertificateFile  # noqa: E402
from phosh_toolkit.http import HttpError  # noqa: E402
from phosh_toolkit.keyring import CERTIFICATE_PASSWORD, Keyring  # noqa: E402
from phosh_toolkit.route import LOCAL, REMOTE  # noqa: E402
from phosh_toolkit.testing import P12_PASSWORD, run_until  # noqa: E402


@pytest.fixture
def form(tmp_path, monkeypatch, trust):
    Adw.init()
    monkeypatch.setattr(connection_form.network, "current_ssids", lambda: {"Home"})
    keyring = Keyring("de.nexumia.Test", {}, memory_env="PHOSH_TOOLKIT_TEST_KEYRING")
    toasts = []
    window = SimpleNamespace(toast=toasts.append)
    account = SimpleNamespace(remote_url="", local_url="", home_networks=[],
                              certificate=False)

    def probe(http):
        http.tls_database = trust

        def ask(url, timeout):
            answer = json.loads(http.request("GET", url + "/info",
                                             timeout=timeout).body)
            return answer["id"], answer
        return ask

    f = connection_form.ConnectionForm(
        window, account, CertificateFile(tmp_path / "cert", keyring), probe,
        "Test/1.0", server_description="Where", home_description="Home")
    f.toasts, f.account, f.keyring = toasts, account, keyring
    yield f
    keyring.forget_memory()


def check(form):
    done = []
    assert form.check(lambda answers, http: done.append((answers, http)))
    run_until(lambda: done)
    return done[0]


def test_address_is_normalized_and_required(form):
    assert not form.check(lambda *a: None)
    assert form.remote.has_css_class("error")
    form.remote.set_text("media.example.org/")
    assert form.addresses() == ("https://media.example.org", "")
    assert form.remote.get_text() == "https://media.example.org"


def test_current_wifi_is_offered(form):
    assert form.add_current.get_sensitive()
    form._on_add_current()
    assert form.networks == ["Home"] and not form.add_current.get_sensitive()


def test_certificate_is_asked_for_and_kept(form, mtls_server, pki):
    form.remote.set_text(mtls_server.url)
    form.local.set_text("http://127.0.0.1:9")
    assert check(form) == (None, None)
    assert form.cert_row.has_css_class("error")
    assert "client certificate" in form.toasts[-1]
    form.choose_data((pki / "client.p12").read_bytes(), "client.p12")
    assert form.password.get_visible()
    form.password.set_text(P12_PASSWORD)
    answers, http = check(form)
    assert answers[REMOTE] == {"id": "server-a"}
    assert isinstance(answers[LOCAL], HttpError)
    assert "tried again at home" in form.toasts[-1]
    assert form.reachable_url(answers) == mtls_server.url
    assert form.answer(answers) == {"id": "server-a"}
    assert http.certificate is not None
    form.apply(form.account)
    assert form.account.certificate and form.certificates.path.exists()
    assert form.keyring.lookup(CERTIFICATE_PASSWORD) == P12_PASSWORD
    form._on_remove_certificate()
    form.apply(form.account)
    assert not form.account.certificate and not form.certificates.path.exists()


def test_wrong_certificate_password(form, mtls_server, pki):
    form.remote.set_text(mtls_server.url)
    form.choose_data((pki / "client.p12").read_bytes(), "client.p12")
    form.password.set_text("nope")
    assert not form.check(lambda *a: None)
    assert form.password.has_css_class("error")


@pytest.mark.skipif(
    not __import__("phosh_toolkit.proxy_login", fromlist=["x"]).available()
    or not __import__("phosh_toolkit.testing", fromlist=["x"]).webkit_sandbox_works(),
    reason="needs WebKitGTK 6 and a working bubblewrap sandbox")
def test_proxy_login_from_the_form(form, pki):
    from gi.repository import Gio

    from conftest import FakeServer
    from phosh_toolkit import testing
    from phosh_toolkit.http import origin
    server = FakeServer(context=testing.server_context(pki))
    server.login = True
    server.start()
    try:
        form.window.nav = Adw.NavigationView()
        setup = Adw.NavigationPage(title="Setup", tag="setup")
        form.window.nav.push(setup)
        form.trusted = [(Gio.TlsCertificate.new_from_file(str(pki / "server.pem")),
                         "127.0.0.1")]
        form.remote.set_text(server.url)
        form.choose_data((pki / "client.p12").read_bytes(), "client.p12")
        form.password.set_text(P12_PASSWORD)
        answers, http = check(form)
        assert answers[REMOTE] == {"id": "server-a"}
        assert "own login" in form.toasts[0]
        assert http.cookies == {origin(server.url): "proxy-session=ok"}
        assert form.window.nav.get_visible_page() is setup
        form.apply(form.account)
        assert form.cookies.load() == {origin(server.url): "proxy-session=ok"}
    finally:
        server.stop()


def test_proxy_login_gets_the_other_certificate_hosts(form, monkeypatch):
    """The setup's login page hands the certificate to the hosts typed
    into "Other Certificate Hosts", and apply() keeps them
    (nexumia-de/phosh-toolkit#52)."""
    from phosh_toolkit import proxy_login
    from phosh_toolkit.http import PROXY_LOGIN
    calls = []

    def make_page(*args, **kwargs):
        calls.append(kwargs)
        return Adw.NavigationPage(title="Login")

    monkeypatch.setattr(proxy_login, "available", lambda: True)
    monkeypatch.setattr(proxy_login, "make_page", make_page)
    form.window.nav = Adw.NavigationView()
    form.window.nav.push(Adw.NavigationPage(title="Setup", tag="setup"))
    assert not form.hosts.get_visible()
    form.choose_data(b"-----BEGIN CERTIFICATE-----", "client.pem")
    assert form.hosts.get_visible()
    form.hosts_entry.set_text("Auth.Example.org, https://id.example.net/x auth.example.org")
    error = HttpError(PROXY_LOGIN, "login", url="https://cloud.example.org/login")
    assert form._proxy_login(error, None, "https://cloud.example.org", lambda *a: None)
    assert calls[0]["certificate_hosts_extra"] == ["auth.example.org", "id.example.net"]
    form.remote.set_text("https://cloud.example.org")
    form.certificate_data = None
    form.apply(form.account)
    assert form.account.certificate_hosts == ["auth.example.org", "id.example.net"]


def test_proxy_basic_fields(tmp_path, monkeypatch, trust):
    """With proxy_basic the form asks for the proxy's user name and
    password when the proxy challenges, and keeps them in the keyring."""
    from conftest import FakeServer
    from phosh_toolkit import proxy_login
    from phosh_toolkit.http import origin
    Adw.init()
    monkeypatch.setattr(connection_form.network, "current_ssids", lambda: None)
    server = FakeServer()
    server.basic = "phone:s3cret"
    server.start()
    keyring = Keyring("de.nexumia.Test", {}, memory_env="PHOSH_TOOLKIT_TEST_KEYRING")
    toasts = []
    window = SimpleNamespace(toast=toasts.append)
    account = SimpleNamespace(remote_url="", local_url="", home_networks=[],
                              certificate=False)

    def probe(http):
        def ask(url, timeout):
            answer = json.loads(http.request("GET", url + "/info",
                                             {"Accept": "application/json"},
                                             timeout=timeout).body)
            return answer["id"], answer
        return ask

    try:
        form = connection_form.ConnectionForm(
            window, account, CertificateFile(tmp_path / "cert", keyring), probe,
            "Test/1.0", server_description="Where", home_description="Home",
            proxy_basic=True)
        assert not form.proxy.get_expanded()
        form.remote.set_text(server.url)
        answers, http = check(form)
        assert answers is None and "Proxy Login" in toasts[-1]
        assert form.proxy.get_expanded() and form.proxy_user.has_css_class("error")
        form.proxy_user.set_text("phone")
        form.proxy_password.set_text("s3cret")
        answers, http = check(form)
        assert answers is not None
        assert http.proxy_auth == {origin(server.url): proxy_login.basic_auth("phone", "s3cret")}
        form.apply(account)
        creds = proxy_login.ProxyCredentials(keyring)
        assert creds.get(server.url) == ("phone", "s3cret")
        # Shown again in a new form; emptied, it is forgotten.
        again = connection_form.ConnectionForm(
            window, account, CertificateFile(tmp_path / "cert", keyring), probe,
            "Test/1.0", server_description="Where", home_description="Home",
            proxy_basic=True)
        assert again.proxy_user.get_text() == "phone" and again.proxy.get_expanded()
        again.proxy_user.set_text("")
        again.apply(account)
        assert creds.load() == {}
        # Credentials and the proxy's session go with the address they
        # belong to, also when the remote address is only cleared.
        creds.set(server.url, "phone", "s3cret")
        gone = connection_form.ConnectionForm(
            window, account, CertificateFile(tmp_path / "cert", keyring), probe,
            "Test/1.0", server_description="Where", home_description="Home",
            proxy_basic=True)
        gone.proxy_cookies = {origin(server.url): "proxy-session=ok",
                              "https://192.168.1.5:443": "proxy-session=home"}
        gone.remote.set_text("")
        gone.local.set_text("https://192.168.1.5")
        gone.apply(account)
        assert creds.load() == {}
        assert proxy_login.CookieJar(keyring).load() == {
            "https://192.168.1.5:443": "proxy-session=home"}
        # Without proxy_basic there are no such rows.
        plain = connection_form.ConnectionForm(
            window, account, CertificateFile(tmp_path / "cert", keyring), probe,
            "Test/1.0", server_description="Where", home_description="Home")
        assert plain.proxy is None and plain.proxy_credentials() == ("", "")
    finally:
        server.stop()
        keyring.forget_memory()


def test_certificate_error_is_shown_in_the_row(form):
    # The toast is cut off at 360 px (phosh-toolkit issue #69)
    form.remote.set_text("https://media.example.org")
    form.choose_data(b"not a certificate", "photo.jpg")
    assert not form.check(lambda *a: None)
    assert form.toasts[-1] == "Not a certificate file"
    assert form.cert_row.has_css_class("error")
    assert form.cert_row.get_subtitle() == "Can't be used: Not a certificate file"
    form.choose_data(b"-----BEGIN CERTIFICATE-----", "client.pem")
    assert form.cert_row.get_subtitle() == "client.pem"
