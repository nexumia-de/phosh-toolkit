"""The client certificate rows: choose a file, remove it, the password of
a PKCS #12 file (phosh-toolkit docs/shared-connection.md). Shared by
connection_form.ConnectionForm and by apps that need only the
certificate, not the rest of the connection form."""
import copy

from gi.repository import Adw, Gio, GLib, Gtk

from phosh_toolkit import tasks, tls
from phosh_toolkit.weak import weakly

NONE_SUBTITLE = "None, only needed if the server asks for one"


class CertificateRows:
    """`add_to(group)` puts `row` (Client Certificate, with the choose and
    remove buttons) and `password` into an Adw.PreferencesGroup. The rows
    do not keep this object: whoever made it does.

    - `certificates` is a certificate.CertificateFile; `has_certificate`
      says whether one is saved.
    - `on_edit()` is called when the user chose or removed a file (the
      form clears its messages); `on_refresh(has)` after every redraw of
      the rows; `on_error(text, row)` when the file could not be read.
    - `data` is the newly chosen file (bytes) or None; `has` is true while
      a certificate is saved or chosen.
    - `apply(account, done)` saves the chosen file or deletes the saved
      one and sets `account.certificate`.
    - `reading` is the tasks.Answer that reads the saved certificate, whose
      password is in the keyring, in a worker; None without one."""

    def __init__(self, window, certificates, has_certificate, *,
                 on_edit=None, on_refresh=None, on_error=None):
        self.window = window
        self.certificates = certificates
        self.data = None
        self.has_certificate = has_certificate
        self.on_edit = on_edit or (lambda: None)
        self.on_refresh = on_refresh or (lambda has: None)
        self.on_error = on_error or (lambda text, row: None)

        self.row = Adw.ActionRow(title="Client Certificate")
        choose = Gtk.Button(label="Choose…", valign=Gtk.Align.CENTER)
        choose.add_css_class("flat")
        choose.connect("clicked", weakly(self._on_choose))
        self.remove_button = Gtk.Button(icon_name="user-trash-symbolic",
                                        valign=Gtk.Align.CENTER,
                                        tooltip_text="Remove Certificate")
        self.remove_button.add_css_class("flat")
        self.remove_button.update_property([Gtk.AccessibleProperty.LABEL],
                                           ["Remove Certificate"])
        self.remove_button.connect("clicked", weakly(self.remove))
        self.row.add_suffix(self.remove_button)
        self.row.add_suffix(choose)
        self.password = Adw.PasswordEntryRow(title="Certificate Password")
        # The saved certificate or why it can't be used; None: not read yet.
        self._saved = None
        self.reading = None
        self.refresh(has_certificate and "Saved")
        if has_certificate:
            self.read()

    def add_to(self, group):
        group.add(self.row)
        group.add(self.password)

    @property
    def has(self):
        return self.has_certificate or self.data is not None

    def read(self):
        """Read the saved certificate in a worker. Returns `reading`."""
        self.reading = tasks.Answer(self.certificates.examine,
                                    weakly(self._on_read))
        return self.reading

    def _on_read(self, result, error):
        self._saved, line = result or (error, f"Can't be used: {error}")
        if self.has_certificate and self.data is None:  # still the one to use
            self.refresh(line)

    @property
    def unread(self):
        """The saved certificate is to be used, but it was not read yet or
        that failed, e.g. because the unlock prompt was dismissed."""
        return (self.data is None and self.has_certificate
                and not isinstance(self._saved, Gio.TlsCertificate))

    def refresh(self, subtitle=None):
        has = self.has
        self.row.set_subtitle(GLib.markup_escape_text(
            subtitle or ("Chosen" if has else NONE_SUBTITLE)))
        self.remove_button.set_visible(has)
        self.password.set_visible(self.data is not None
                                  and not tls.is_pem(self.data))
        self.on_refresh(has)

    def _on_choose(self, *_):
        dialog = Gtk.FileDialog(title="Choose Client Certificate")
        certs = Gtk.FileFilter(name="Certificates (.p12, .pfx, .pem)")
        for pattern in ("*.p12", "*.pfx", "*.pem", "*.crt"):
            certs.add_pattern(pattern)
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(certs)
        dialog.set_filters(filters)
        dialog.open(self.window, None, self._on_chosen)

    def _on_chosen(self, dialog, result):
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return  # cancelled
        try:
            data = file.load_bytes(None)[0].get_data()
        except GLib.Error as e:
            self.on_error(e.message, self.row)
            return
        self.choose_data(data, file.get_basename())

    def choose_data(self, data, name):
        """Use the certificate file `data` (also for tests)."""
        self.data = data
        self.row.remove_css_class("error")
        self.on_edit()
        self.refresh(name)
        if self.password.get_visible():
            self.password.grab_focus()

    def remove(self, *_):
        self.data = None
        self.has_certificate = False
        self.password.set_text("")
        self.on_edit()
        self.refresh()

    def certificate(self):
        """The chosen Gio.TlsCertificate, the saved one, or None. Raises
        tls.CertificateError or OSError. Before `reading` has arrived this
        asks the keyring itself and blocks on its prompt."""
        if self.data is not None:
            return tls.load(self.data, self.password.get_text())
        if not self.has_certificate:
            return None
        if self._saved is None:
            return self.certificates.load()
        if isinstance(self._saved, Exception):
            # A copy: a raised exception keeps the frames it went through.
            raise copy.copy(self._saved)
        return self._saved

    def writing(self):
        """(work, has): work() keeps the choice as it is now, in any
        thread, and blocks on the keyring's prompt; `has` is then the value
        for `account.certificate`."""
        if self.data is not None:
            data, password = self.data, self.password.get_text()
            return lambda: self.certificates.save(data, password), True
        if not self.has_certificate:
            return self.certificates.delete, False
        return lambda: None, True

    def apply(self, account, done=None):
        """Keep the choice: save a newly chosen file, delete a removed
        one, and set `account.certificate`. With `done` in a worker, then
        done(error) on the main loop, error None when it is kept; without
        it, it is kept on return, after blocking on the keyring."""
        work, has = self.writing()
        keep(work, account, has, done)


def keep(work, account, has, done):
    """Run `work()`, then set `account.certificate` to `has`: in a worker
    with done(error) at the end, or right here when `done` is None."""
    if done is None:
        work()
        account.certificate = has
        return

    def written(_result, error):
        if error is None:
            account.certificate = has
        done(error)
    tasks.run(work, written)
