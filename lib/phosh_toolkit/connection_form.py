"""Where the server is: its address, the client certificate and the home
network (phosh-toolkit docs/shared-connection.md). The same groups serve
the first-run setup page and the "Connection" page of the preferences."""
from gi.repository import Adw, Gtk

from phosh_toolkit import (connection_check, network, proxy_login, route,
                           tasks)
from phosh_toolkit.certificate_rows import CertificateRows, keep
# describe_error is imported from here by apps.
from phosh_toolkit.connection_check import describe_error  # noqa: F401
from phosh_toolkit.form_message import FormMessage
from phosh_toolkit.home_networks import HomeNetworks
from phosh_toolkit.http import Client, HttpError, origin
from phosh_toolkit.weak import weakly


class ConnectionForm:
    """Groups for the remote address, client certificate and home network,
    filled from and saved to an account.

    Whoever makes the form keeps it (`self.form = …` on the page): its
    rows do not, so that it goes with the page. A running check() keeps
    it until the answer.

    What is in the keyring (certificate password, proxy cookies, proxy
    login) is read in a worker, since its unlock prompt blocks: the form
    shows at once and fills itself when `reading` (a tasks.Answer) has
    arrived. check() and apply(account, done) wait for that.

    - `account` has `remote_url`, `local_url`, `home_networks` (list) and
      `certificate` (bool: a certificate is saved).
    - `certificates` is a certificate.CertificateFile.
    - `probe(http)` returns a callable(url, timeout) -> (server id, info)
      that asks the server through the http.Client `http` (see
      router.Router.probe).
    - `user_agent` is used for the probe's http.Client.
    - `server_description` and `home_description` are the group
      descriptions, e.g. "The address you use to reach MyServer from
      anywhere".
    - `proxy_basic` adds "Proxy Login" (user name and password of a
      proxy's HTTP Basic auth, such as Pangolin's header authentication),
      kept in the keyring for the remote address (ProxyCredentials). Only
      for servers that don't use the Authorization header themselves.
    - `account.certificate_hosts` (optional, list of host names): hosts
      besides the server's that the proxy's login page may hand the
      client certificate to, e.g. an identity provider behind the same
      mutual TLS. The form edits them under "Other Certificate Hosts"
      and passes them to proxy_login.make_page(); apply() writes them
      back. Apps pass the same list to proxy_login.sign_in().

    A proxy's own login page is pushed where the form is: as a subpage
    when the form's groups are in an Adw.PreferencesDialog, otherwise
    onto `window.nav` (an Adw.NavigationView).

    Errors are shown under the group they concern (FormMessage), with the
    row marked, until the person edits a field; `server_message` is the
    Server group's line, for the app's own errors about the address.
    `toast` is ignored; it is accepted so older callers keep working."""

    def __init__(self, window, account, certificates, probe, user_agent, *,
                 server_description, home_description, toast=None,
                 proxy_basic=False):
        self.window = window
        self.certificates = certificates
        self.probe = probe
        self.user_agent = user_agent
        # Proxy login (proxy_login.py): the stored cookies, plus new ones
        # from a login in this form, saved by apply().
        self.cookies = proxy_login.CookieJar(certificates.keyring)
        self.proxy_cookies = {}
        # Tests: (Gio.TlsCertificate, host) pairs the login view trusts.
        self.trusted = ()

        self.server = Adw.PreferencesGroup(title="Server",
                                           description=server_description)
        self.remote = Adw.EntryRow(title="Server Address",
                                   text=account.remote_url,
                                   input_purpose=Gtk.InputPurpose.URL)
        self.server.add(self.remote)
        self.certificate_rows = CertificateRows(
            window, certificates, account.certificate,
            on_edit=self.clear_messages,
            on_refresh=self._certificate_changed,
            on_error=lambda text, row: self.server_message.show(text, row))
        self.certificate_rows.add_to(self.server)
        self.credentials = proxy_login.ProxyCredentials(certificates.keyring)
        self.proxy = None
        if proxy_basic:
            self.proxy = Adw.ExpanderRow(
                title="Proxy Login",
                subtitle="Only if the proxy in front of the server asks for "
                         "a user name and password")
            self.proxy_user = Adw.EntryRow(title="Proxy User Name")
            self.proxy_password = Adw.PasswordEntryRow(title="Proxy Password")
            self.proxy.add_row(self.proxy_user)
            self.proxy.add_row(self.proxy_password)
            self.server.add(self.proxy)
        # Hosts besides the server's that get the certificate in the
        # proxy's login page (proxy_login.certificate_hosts).
        hosts = list(getattr(account, "certificate_hosts", None) or ())
        self.hosts = Adw.ExpanderRow(
            title="Other Certificate Hosts",
            subtitle="Only if the proxy's login page is on another host "
                     "behind the same client certificate")
        self.hosts_entry = Adw.EntryRow(title="Host Names, e.g. auth.example.org",
                                        text=", ".join(hosts),
                                        input_purpose=Gtk.InputPurpose.URL)
        self.hosts.add_row(self.hosts_entry)
        self.hosts.set_expanded(bool(hosts))
        self.server.add(self.hosts)
        self.hosts.set_visible(self.certificate_rows.has)
        self.server_message = FormMessage(self.server)
        self._remote_at_start = account.remote_url

        self.home = Adw.PreferencesGroup(title="Home Network",
                                         description=home_description)
        self.local = Adw.EntryRow(title="Local Address", text=account.local_url,
                                  input_purpose=Gtk.InputPurpose.URL)
        self.home.add(self.local)
        self.home_message = FormMessage(self.home)
        self.home_networks = HomeNetworks(self.home, account.home_networks,
                                          network.current_ssids())
        self._rewriting = False
        for entry in (self.remote, self.password, self.hosts_entry, self.local):
            entry.connect("changed", weakly(self._on_edited))
        if self.proxy is not None:
            self.proxy_user.connect("changed", weakly(self._on_edited))
            self.proxy_password.connect("changed", weakly(self._on_edited))
        self._filled = False
        # The keyring could not be asked: whether it has (other) cookies or
        # a login is unknown.
        self._cookies_unread = self._login_unread = False
        self.reading = tasks.Answer(
            _read, weakly(self._fill), self.cookies, self.credentials,
            account.remote_url, after=self.certificate_rows.reading)

    @property
    def groups(self):
        return [self.server, self.home]

    def _fill(self, result, _error):
        """What _read() found, beside what the person did meanwhile."""
        if self._filled:
            return
        self._filled = True
        (cookies, complete), login = result or (({}, False), None)
        self._cookies_unread = not complete
        self._login_unread = login is None
        user, password = login or ("", "")
        self.proxy_cookies = {**cookies, **self.proxy_cookies}
        if user and self.proxy is not None \
                and self.proxy_credentials() == ("", ""):
            self._rewrite(self.proxy_user, user)
            self._rewrite(self.proxy_password, password)
            self.proxy.set_expanded(True)

    @property
    def unread(self):
        """Whether check() has to read() first: the keyring has not
        answered, or the saved certificate could not be read."""
        return not self.reading.arrived or self.certificate_rows.unread

    def read(self):
        """The tasks.Answer after which everything from the keyring is
        here: the first reading, or else another one of the certificate."""
        if not self.reading.arrived:
            return self.reading
        return self.certificate_rows.read()

    def clear_messages(self):
        self.server_message.clear()
        self.home_message.clear()

    def address_message(self, text, local):
        """An error about the remote address under Server, or about the
        local one under Home Network."""
        if local:
            self.home_message.show(text, self.local)
        else:
            self.server_message.show(text, self.remote)

    def _on_edited(self, *_):
        if not self._rewriting:
            self.clear_messages()

    def _rewrite(self, row, text):
        """Set a field's text from the form itself: not an edit that would
        clear the messages."""
        self._rewriting = True
        try:
            row.set_text(text)
        finally:
            self._rewriting = False

    # --- certificate (certificate_rows.py) -----------------------------

    def _certificate_changed(self, has):
        # Also called while the rows are built, before the hosts exist.
        if hasattr(self, "hosts"):
            self.hosts.set_visible(has)

    @property
    def cert_row(self):
        return self.certificate_rows.row

    @property
    def cert_remove(self):
        return self.certificate_rows.remove_button

    @property
    def password(self):
        return self.certificate_rows.password

    @property
    def certificate_data(self):
        """The newly chosen certificate file, or None."""
        return self.certificate_rows.data

    @certificate_data.setter
    def certificate_data(self, data):
        self.certificate_rows.data = data

    @property
    def has_certificate(self):
        return self.certificate_rows.has_certificate

    def choose_data(self, data, name):
        """Use the certificate file `data` (also for tests)."""
        self.certificate_rows.choose_data(data, name)

    def _on_remove_certificate(self, *_):
        self.certificate_rows.remove()

    def certificate(self):
        """The chosen Gio.TlsCertificate, the saved one, or None. Raises
        tls.CertificateError or OSError."""
        return self.certificate_rows.certificate()

    # --- home networks (home_networks.py) -------------------------------

    @property
    def networks(self):
        return self.home_networks.networks

    @property
    def network_rows(self):
        return self.home_networks.rows

    @property
    def add_current(self):
        return self.home_networks.add_current

    @property
    def add_named(self):
        return self.home_networks.add_named

    def _add(self, ssid):
        # Ephyra's tests add a network this way.
        self.home_networks.add(ssid)

    def _on_add_current(self, *_):
        self.home_networks.on_add_current()


    # --- values ------------------------------------------------------------

    def addresses(self):
        """(remote, local) normalized; raises route.AddressError with the
        offending row marked."""
        values = []
        for row in (self.remote, self.local):
            row.remove_css_class("error")
            text = row.get_text().strip()
            if not text:
                values.append("")
                continue
            try:
                url = route.normalize(text)
            except route.AddressError:
                row.add_css_class("error")
                raise
            # Show what is used, e.g. with the added "https://".
            if url != text:
                self._rewrite(row, url)
            values.append(url)
        if not any(values):
            self.remote.add_css_class("error")
            raise route.AddressError("Enter the server address")
        return tuple(values)

    def proxy_credentials(self):
        """(user, password) from the Proxy Login rows, or ("", "")."""
        if self.proxy is None:
            return "", ""
        return (self.proxy_user.get_text().strip(),
                self.proxy_password.get_text())

    def certificate_hosts(self):
        """The other certificate hosts typed into the form."""
        return proxy_login.parse_hosts(self.hosts_entry.get_text())

    def apply(self, account, done=None):
        """Write the form into `account` and keep the certificate and the
        proxy's login. Raises route.AddressError.

        With `done` the keyring is written in a worker, then done(error) is
        called on the main loop, error None when everything is kept. Save
        the account and read the certificate and the proxy's login there,
        not before. Without `done` all is kept on return, after blocking
        on the keyring, for callers that read it right away."""
        account.remote_url, account.local_url = self.addresses()
        account.home_networks = list(self.networks)
        account.certificate_hosts = self.certificate_hosts()
        self._rewrite(self.hosts_entry, ", ".join(account.certificate_hosts))
        if done is not None:
            self.reading.then(lambda: self._keep(account, done))
            return
        if not self._filled:
            self._fill(_read(self.cookies, self.credentials,
                             self._remote_at_start), None)
        self._keep(account, None)

    def _keep(self, account, done):
        """The keyring's part of apply(), once the form knows what is in
        it: what it has not read would be forgotten. What the keyring did
        not tell it (_cookies_unread, _login_unread) stays as it is, unless
        the person signed in on the proxy's page or typed a login."""
        # The proxy's sessions and credentials go with their address.
        used = {origin(url) for url in (account.remote_url, account.local_url)
                if url}
        self.proxy_cookies = {key: value for key, value
                              in self.proxy_cookies.items() if key in used}
        logins = []
        user, password = self.proxy_credentials()
        if self.proxy is not None and (user or not self._login_unread):
            self._login_unread = False
            old = self._remote_at_start
            if old and origin(old) not in used:
                logins.append((old, "", ""))
            if account.remote_url:
                logins.append((account.remote_url, user, password))
            self._remote_at_start = account.remote_url
        write_certificate, has = self.certificate_rows.writing()
        cookies, jar, credentials = \
            dict(self.proxy_cookies), self.cookies, self.credentials
        unread = self._cookies_unread

        def work():
            if not unread:
                jar.save(cookies)
            elif cookies:
                jar.update(cookies)
            for login in logins:
                credentials.set(*login)
            write_certificate()
        keep(work, account, has, done)

    # --- check (connection_check.py) --------------------------------------

    def check(self, done):
        """Validate, load the certificate and ask the server(s).
        done(answers, http) on success (see router.probe_addresses), or
        done(None, None) after an error shown in the form. Returns False
        when nothing was sent and done() is not called. Before the keyring
        has answered it waits for it, and returns True."""
        return connection_check.check(self, done)

    def new_client(self):
        """The http.Client of one check."""
        # Looked up here: apps' tests replace connection_form.Client.
        return Client(self.user_agent)

    def show_proxy_login(self, error, http, remote, local, done):
        """Show the proxy's login page; afterwards check() again. False if
        it can't be shown."""
        return connection_check.show_proxy_login(self, error, http, remote,
                                                 local, done)

    def page_stack(self):
        """(push, pop) for a page shown where the form is, or None:
        connection_check.page_stack()."""
        return connection_check.page_stack(self)

    # The names these four had before connection_check used them.
    _address_message = address_message
    _client = new_client
    _proxy_login = show_proxy_login
    _page_stack = page_stack

    def reachable_url(self, answers):
        """The address that answered, local preferred, after check()."""
        remote, local = self.addresses()
        answer = answers.get(route.LOCAL)
        return local if answer is not None and not isinstance(answer, HttpError) \
            else remote

    def answer(self, answers):
        """The server info of the address that answered."""
        return next(a for a in answers.values() if not isinstance(a, HttpError))


def _read(cookies, credentials, remote_url):
    """In a worker: the proxy's (cookies, complete), and its (user,
    password) at `remote_url` or None when the keyring does not tell."""
    return cookies.read(), credentials.read(remote_url)
