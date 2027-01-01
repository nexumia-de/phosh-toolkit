"""The connection page's "Uploads" part: the address of the server folder
the app copies files into, its user name and password, and a test
(phosh-toolkit docs/uploads.md)."""
from gi.repository import Adw, Gio, Gtk

from phosh_toolkit import route, tasks, upload_channel
from phosh_toolkit.connection_check import describe_error
from phosh_toolkit.form_message import FormMessage
from phosh_toolkit.http import AUTH
from phosh_toolkit.webdav import UploadError
from phosh_toolkit.weak import weakly
from phosh_toolkit.widgets import button_row


class UploadForm:
    """Groups for the upload folder, filled from and saved to `account`.

    - `account.upload_url` is the folder's address ("": uploads off).
    - `keyring` (keyring.Keyring) keeps user name and password
      (upload_channel.Credentials; add upload_channel.KIND to its
      labels).
    - `client()` returns the app's http.Client as it is set up for the
      server: client certificate, certificate hosts, proxy cookies and
      proxy login, since the folder sits behind the same proxy.
    - `description` is the group's description, e.g. "The folder on your
      server that new songs are copied to".

    Errors and the test's result are shown under the group until a field
    is edited. Whoever makes the form keeps it: its rows do not."""

    def __init__(self, account, keyring, client, *, description):
        self.client = client
        self.credentials = upload_channel.Credentials(keyring)
        user, password = self.credentials.get()
        self.group = Adw.PreferencesGroup(title="Uploads",
                                          description=description)
        self.address = Adw.EntryRow(title="Upload Address",
                                    text=getattr(account, "upload_url", ""),
                                    input_purpose=Gtk.InputPurpose.URL)
        self.user = Adw.EntryRow(title="Upload User Name", text=user)
        self.password = Adw.PasswordEntryRow(title="Upload Password",
                                             text=password)
        for row in (self.address, self.user, self.password):
            self.group.add(row)
            row.connect("changed", weakly(self._on_edited))
        self.message = FormMessage(self.group)
        self.actions = Adw.PreferencesGroup()
        self.test = button_row("Test Upload Folder")
        self.test.connect("activated", weakly(self._on_test))
        self.actions.add(self.test)
        self._cancellable = None

    @property
    def groups(self):
        return [self.group, self.actions]

    def _on_test(self, _row):
        self.check()

    def _on_edited(self, *_):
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
        return url, self.user.get_text().strip(), self.password.get_text()

    def apply(self, account):
        """Write the address into `account` and keep the login."""
        url, user, password = self.values()
        account.upload_url = url
        if not url:     # uploads off: no login left behind
            user = password = ""
        self.credentials.set(user, password)

    def check(self, done=None):
        """Ask the folder; the result is shown under the group, then
        done(ok) on the main loop. False when nothing was sent."""
        try:
            url, user, password = self.values()
        except route.AddressError as e:
            self.message.show(str(e), self.address)
            return False
        if not url:
            self.message.show("Enter the upload address", self.address)
            return False
        if self._cancellable is not None:
            self._cancellable.cancel()
        cancellable = self._cancellable = Gio.Cancellable()
        folder = upload_channel.Folder(self.client(), url, user, password)
        self.test.set_sensitive(False)
        self.message.note("Testing…")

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
        return True
