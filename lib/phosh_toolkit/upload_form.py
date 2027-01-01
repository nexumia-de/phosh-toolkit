"""The connection page's "Uploads" part: the address of the server folder
the app copies files into, its user name and password, and a test
(phosh-toolkit docs/uploads.md)."""
from gi.repository import Adw, Gio, Gtk

from phosh_toolkit import route, tasks, upload_channel
from phosh_toolkit.connection_check import describe_error
from phosh_toolkit.form_message import FormMessage
from phosh_toolkit.http import AUTH
from phosh_toolkit.keyring import KeyringUnavailable
from phosh_toolkit.webdav import UploadError
from phosh_toolkit.weak import weakly
from phosh_toolkit.widgets import button_row


class UploadForm:
    """Groups for the upload folder, filled from and saved to `account`.

    - `account.upload_url` is the folder's address ("": uploads off).
    - `keyring` (keyring.Keyring) keeps user name and password with the
      address they are for (upload_channel.Credentials; add
      upload_channel.KIND to its labels). A login of another address is
      not shown, and not removed either.
    - `client()` returns the app's http.Client as it is set up for the
      server: client certificate, certificate hosts, proxy cookies and
      proxy login, since the folder sits behind the same proxy.
    - `description` is the group's description, e.g. "The folder on your
      server that new songs are copied to".

    Errors and the test's result are shown under the group until a field
    is edited. Whoever makes the form keeps it: its rows do not.

    The login is read in a worker, since the keyring's unlock prompt
    blocks: the form shows at once and fills itself when `reading` (a
    tasks.Answer) has arrived. check() and apply(account, done) wait for
    that. `unsaved` says whether the person changed something; filling
    the form does not."""

    def __init__(self, account, keyring, client, *, description):
        self.client = client
        self.credentials = upload_channel.Credentials.of(keyring, account)
        self.group = Adw.PreferencesGroup(title="Uploads",
                                          description=description)
        url = getattr(account, "upload_url", "")
        self.address = Adw.EntryRow(title="Upload Address", text=url,
                                    input_purpose=Gtk.InputPurpose.URL)
        self.user = Adw.EntryRow(title="Upload User Name")
        self.password = Adw.PasswordEntryRow(title="Upload Password")
        for row in (self.address, self.user, self.password):
            self.group.add(row)
            row.connect("changed", weakly(self._on_edited))
        self.message = FormMessage(self.group)
        self.actions = Adw.PreferencesGroup()
        self.test = button_row("Test Upload Folder")
        self.test.connect("activated", weakly(self._on_test))
        self.actions.add(self.test)
        self._cancellable = None
        # (address, user, password) as they are kept.
        self._saved = (url, "", "")
        self._filled = self._filling = False
        # The keyring could not be asked, or has the login of another
        # address: whether there is one for this folder is unknown.
        self._unread = False
        self._writing = None
        self.reading = tasks.Answer(_read, weakly(self._fill),
                                    self.credentials)

    @property
    def groups(self):
        return [self.group, self.actions]

    @property
    def unsaved(self):
        """Whether apply() would change what is kept. Without an address
        that is no login, whatever its fields say."""
        url = self.address.get_text().strip()
        return ((url, *self._login()) if url else ("", "", "")) != self._saved

    def _login(self):
        return self.user.get_text().strip(), self.password.get_text()

    def _fill(self, login, _error):
        """What _read() found, beside what the person typed meanwhile: the
        user name completes a new password, but the password goes only
        with its own user name."""
        if self._filled:
            return
        self._filled = True
        self._unread = login is None
        user, password = login or ("", "")
        if self._saved[0]:
            self._saved = (self._saved[0], user, password)
        typed_user, typed_password = self._login()
        if typed_user not in ("", user):
            return
        self._filling = True
        try:
            self.user.set_text(user)
            if not typed_password:
                self.password.set_text(password)
        finally:
            self._filling = False

    def _on_test(self, _row):
        self.check()

    def _on_edited(self, *_):
        if self._filling:
            return
        if self._cancellable is not None:
            # A running test asked about the old values: its answer would
            # be wrong for the new ones.
            self._cancellable.cancel()
            self._cancellable = None
            self.test.set_sensitive(True)
        self.message.clear()
        self.address.remove_css_class("error")

    def values(self):
        """(address, user, password); raises route.AddressError with the
        address row marked. The address is shown as it is used."""
        self.address.remove_css_class("error")
        try:
            url = upload_channel.normalize(self.address.get_text())
        except route.AddressError:
            self.address.add_css_class("error")
            raise
        if url and url != self.address.get_text():
            self.address.set_text(url)
        return (url, *self._login())

    def apply(self, account, done=None):
        """Write the address into `account` (upload_channel.set_address())
        and keep the login with it. Raises route.AddressError.

        With `done` the keyring is written in a worker, then done(error) is
        called on the main loop, error None when the login is kept: read it
        there, not before. Without `done` it is kept on return, after
        blocking on the keyring, for callers that read it right away."""
        url = self.values()[0]
        upload_channel.set_address(account, url)
        if done is not None:
            self.reading.then(lambda: self._keep(url, done))
            return
        if not self._filled:
            self._fill(_read(self.credentials), None)
        write, saved = self._change(url)
        write()
        self._saved = saved

    def _keep(self, url, done):
        """The keyring's part of apply(), once the form knows what is in
        it: a login it has not read would be forgotten."""
        write, saved = self._change(url)

        def written(_result, error):
            if error is None:
                self._saved = saved
            done(error)
        # After an earlier one: the last save wins.
        self._writing = tasks.Answer(write, written, after=self._writing)

    def _change(self, url):
        """(write, saved): what puts the login into the keyring, and what
        is kept afterwards."""
        # Uploads off: no login left behind.
        user, password = self._login() if url else ("", "")
        if url and self._unread and not (user or password):
            # Empty because the login is not known, not to forget it.
            return lambda: None, (url, "", "")
        self._unread = False
        return (lambda: self.credentials.at(url).set(user, password),
                (url, user, password))

    def check(self, done=None):
        """Ask the folder; the result is shown under the group, then
        done(ok) on the main loop. False when nothing was sent. Before the
        keyring has answered it waits for it, and returns True."""
        try:
            url = self.values()[0]
        except route.AddressError as e:
            self.message.show(str(e), self.address)
            return False
        if not url:
            self.message.show("Enter the upload address", self.address)
            return False
        if self._cancellable is not None:
            self._cancellable.cancel()
        cancellable = self._cancellable = Gio.Cancellable()
        self.test.set_sensitive(False)
        self.message.note("Testing…")
        self.reading.then(lambda: self._ask(cancellable, url, done))
        return True

    def _ask(self, cancellable, url, done):
        """check() once the login is here."""
        if cancellable is not self._cancellable:
            return      # edited meanwhile, or a newer test
        folder = upload_channel.Folder(self.client(), url, *self._login())

        def tested(_result, error):
            if cancellable is not self._cancellable:
                return      # a newer test runs
            self._cancellable = None
            self.test.set_sensitive(True)
            if error is None:
                self.message.note("The upload folder is ready")
            elif isinstance(error, UploadError):
                self.message.show(str(error), self.address)
            elif getattr(error, "kind", None) == AUTH:
                self.message.show("Wrong upload user name or password",
                                  self.user, self.password)
            else:
                self.message.show(describe_error(error), self.address)
            if done is not None:
                done(error is None)

        tasks.run(folder.check, tested, cancellable)


def _read(credentials):
    """In a worker: the saved (user, password), or None when the keyring
    could not be asked or has that of another address."""
    try:
        return credentials.read()
    except KeyringUnavailable:
        return None
