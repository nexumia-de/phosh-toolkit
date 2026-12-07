"""A message line under a group of a form (phosh-toolkit
docs/shared-connection.md#form-messages): the whole reason of a failed
step, wrapped over as many lines as it needs. A toast is one line, cut off
at 360 px, and goes away while the person is still fixing the field."""
from gi.repository import GLib, Gtk, Pango


class FormMessage:
    """A wrapping caption label added to `group` (an
    Adw.PreferencesGroup), hidden until show() or note()."""

    def __init__(self, group):
        self.label = Gtk.Label(wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                               xalign=0, margin_top=12, visible=False,
                               selectable=True)
        self.label.add_css_class("caption")
        # Adw.PreferencesGroup puts a widget that is no row below its rows.
        group.add(self.label)
        self.rows = []

    def show(self, message, *rows):
        """Show `message` as an error; `rows` get the `error` class until
        clear()."""
        self._set(message, "error")
        for row in rows:
            row.add_css_class("error")
        self.rows = list(rows)

    def note(self, message):
        """Show `message` as information, not as an error."""
        self._set(message, "dim-label")

    def clear(self):
        self.label.set_visible(False)
        self.label.set_label("")
        for row in self.rows:
            row.remove_css_class("error")
        self.rows = []

    @property
    def text(self):
        return self.label.get_label() if self.label.get_visible() else ""

    def _set(self, message, css):
        self.clear()
        for name in ("error", "dim-label"):
            self.label.remove_css_class(name)
        self.label.add_css_class(css)
        self.label.set_label(message)
        self.label.set_visible(True)
        # A label that appears is not read out by itself, unlike a toast.
        self.label.announce(message, Gtk.AccessibleAnnouncementPriority.HIGH
                            if css == "error" else
                            Gtk.AccessibleAnnouncementPriority.MEDIUM)
        # The button that failed is below the group, often far enough down
        # on a phone that the group is scrolled away.
        tries = iter(range(50))
        GLib.timeout_add(20, self._reveal, tries)

    def _reveal(self, tries):
        viewport = self.label.get_ancestor(Gtk.Viewport)
        if viewport is None or not self.label.get_visible():
            return GLib.SOURCE_REMOVE
        if self.label.get_height() == 0 and next(tries, None) is not None:
            return GLib.SOURCE_CONTINUE   # not laid out yet
        # Scrolled up just enough: the rows stay above the message.
        viewport.scroll_to(self.label, None)
        return GLib.SOURCE_REMOVE
