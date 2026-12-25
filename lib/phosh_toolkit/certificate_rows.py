"""The client certificate rows: choose a file, remove it, the password of
a PKCS #12 file (phosh-toolkit docs/shared-connection.md). Shared by
connection_form.ConnectionForm and by apps that need only the
certificate, not the rest of the connection form."""
from gi.repository import Adw, Gio, GLib, Gtk

from phosh_toolkit import tls
from phosh_toolkit.widgets import weakly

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
    - `apply(account)` saves the chosen file or deletes the saved one and
      sets `account.certificate`."""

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
        self.refresh(has_certificate and certificates.describe())

    def add_to(self, group):
        group.add(self.row)
        group.add(self.password)

    @property
    def has(self):
        return self.has_certificate or self.data is not None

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
        tls.CertificateError or OSError."""
        if self.data is not None:
            return tls.load(self.data, self.password.get_text())
        if self.has_certificate:
            return self.certificates.load()
        return None

    def apply(self, account):
        """Keep the choice: save a newly chosen file, delete a removed
        one, and set `account.certificate`."""
        if self.data is not None:
            self.certificates.save(self.data, self.password.get_text())
            account.certificate = True
        elif not self.has_certificate:
            self.certificates.delete()
            account.certificate = False
