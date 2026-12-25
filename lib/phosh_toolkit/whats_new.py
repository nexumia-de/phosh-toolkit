"""What an update brought: a toast on the first start of a newer version
and the action `app.whats-new` with the notes of the missed releases
(docs/shared-connection.md, "After an update"). install() adds the
action, announce() shows the toast."""
import logging
from dataclasses import dataclass, field

from gi.repository import Adw, Gio, Gtk, Pango

from phosh_toolkit import release_notes
from phosh_toolkit.i18n import _
from phosh_toolkit.settings import JsonStore, app_dir
from phosh_toolkit.whats_new_dialog import WhatsNewDialog

__all__ = ["WhatsNew", "WhatsNewDialog", "install"]

log = logging.getLogger("phosh_toolkit.whats_new")

# Releases the dialog lists when none is new.
RECENT = 5
# Seconds; longer than the default 5, as the app is still loading.
TOAST_TIMEOUT = 10


@dataclass
class Seen:
    """The newest release the user has had, and the entries of the
    development release (nightly app)."""
    version: str = ""
    entries: list = field(default_factory=list)


def update_toast(title):
    """The toast with the button What's New. With Large Text the last word
    of `title`, the version, goes on a second line: a toast's own title is
    always one line, cut off at 360 px (#215)."""
    toast = Adw.Toast(title=title, button_label=_("What's New"),
                      action_name="app.whats-new", timeout=TOAST_TIMEOUT)
    # In 1024ths of a dot per inch; 96 is the normal text size.
    if Gtk.Settings.get_default().props.gtk_xft_dpi > 96 * 1024:
        # A fixed break, not `wrap`: the toast is given the height for the
        # width a label asks for, so a line that wraps later is cramped
        # and squeezes the button.
        toast.set_custom_title(Gtk.Label(
            label="\n".join(title.rsplit(" ", 1)), xalign=0,
            ellipsize=Pango.EllipsizeMode.END, css_classes=["heading"]))
    return toast


class WhatsNew:
    """`path` is the app's metainfo or None, `state` the file that keeps
    what the user has had."""

    def __init__(self, path, state):
        self.releases = release_notes.releases(path)
        self.store = JsonStore(state, Seen)
        self.new = []
        self._announced = False

    def shown(self):
        """The releases for the dialog."""
        return self.new or self.releases[:RECENT]

    def announce(self, add_toast):
        """Call with the window's `Adw.ToastOverlay.add_toast` whenever
        the window was presented: after an update that brought a feature it
        shows one toast. Not from a start without a window, which would
        use the toast up unseen. Returns whether there was a toast."""
        # The flag, not only the file: a file that cannot be written would
        # bring the toast back with every activation.
        if self._announced or not self.releases:
            return False
        self._announced = True
        seen = self._load()
        now = self._current()
        if seen == now:
            return False
        self._save(now)
        if not seen.version:
            # A fresh install, or the first version with this module.
            return False
        self.new = release_notes.new_since(self.releases, seen.version,
                                           seen.entries)
        if not release_notes.worth_a_toast(self.new, seen.entries):
            return False
        newest = self.new[0]
        # The title is cut off at 360 px next to the button: "Updated to
        # Nightly 1.5" lost its version there (#203).
        add_toast(update_toast(newest.name if newest.development
                               else _("Updated to {version}").format(
                                   version=newest.name)))
        return True

    def _current(self):
        newest = max(self.releases,
                     key=lambda r: release_notes.version_key(r.version))
        return Seen(newest.version, [e for r in self.releases
                                     if r.development for e in r.entries])

    def _load(self):
        try:
            seen = self.store.load()
        except OSError as error:
            log.warning("What's New: cannot read the last version: %s", error)
            return Seen()
        if not isinstance(seen.version, str) or \
                not isinstance(seen.entries, list) or \
                not all(isinstance(e, str) for e in seen.entries):
            return Seen()
        return seen

    def _save(self, seen):
        try:
            self.store.save(seen)
        except OSError as error:
            log.warning("What's New: cannot keep the version: %s", error)


def install(app, *, source=None, state=None):
    """Add `app.whats-new` to the Gtk.Application `app`; it opens the
    dialog over the active window and is disabled when the metainfo of the
    app's id has no notes. `source` is as for release_notes.find(),
    `state` the file for the last version (default: whats-new.json in the
    app's data directory). Returns the WhatsNew; call its announce()."""
    app_id = app.get_application_id()
    if state is None:
        state = app_dir("data", app_id) / "whats-new.json"
    whats_new = WhatsNew(release_notes.find(app_id, source), state)
    action = Gio.SimpleAction.new("whats-new", None)
    action.set_enabled(bool(whats_new.releases))
    action.connect("activate", lambda *_: WhatsNewDialog(
        whats_new.shown()).present(app.get_active_window()))
    app.add_action(action)
    return whats_new
