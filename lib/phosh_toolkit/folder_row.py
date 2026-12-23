"""One folder the user chooses, e.g. the download folder (phosh-toolkit
docs/folders.md): an action row with the path and the file chooser, and
a button back to the placeholder with an Undo toast."""
from gi.repository import Adw, GObject, Gtk

from phosh_toolkit import folder_group, folder_picker
from phosh_toolkit.folders import is_missing
from phosh_toolkit.widgets import weakly


class FolderRow(Adw.ActionRow):
    """Shows `path` (None: `placeholder`, e.g. "In the App"); activating
    it opens the folder chooser; "changed" is emitted with the new path.
    A path that is not there is shown with a warning, not dropped; the
    reset button (shown while a path is set) goes back to the
    placeholder, e.g. when the card is gone for good."""

    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, title="Folder", path=None,
                 placeholder="In the App", choose_title="Choose Folder",
                 reset_label="Use App Folder"):
        super().__init__(title=title, activatable=True, subtitle_lines=2,
                         use_markup=False)
        self.placeholder = placeholder
        self.choose_title = choose_title
        self.path = None
        self._icon = Gtk.Image.new_from_icon_name("dialog-warning-symbolic")
        self._icon.set_tooltip_text("Not available")
        self._icon_shown = False
        button = Gtk.Button(icon_name="edit-clear-symbolic",
                            valign=Gtk.Align.CENTER,
                            tooltip_text=reset_label)
        button.add_css_class("flat")
        button.update_property([Gtk.AccessibleProperty.LABEL],
                               [reset_label])
        button.connect("clicked", weakly(self._on_reset))
        self.add_suffix(button)
        self.reset_button = button
        self.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        self.connect("activated", self._on_activated)
        self.set_path(path)

    def set_path(self, path):
        """Show `path` without emitting "changed"."""
        self.path = path or None
        missing = bool(self.path) and is_missing(self.path)
        self.set_subtitle(
            self.placeholder if not self.path else
            f"Not available: {self.path}" if missing else self.path)
        # Added only while missing: a hidden prefix still indents the
        # title, so the row would not line up with the rows around it.
        if missing != self._icon_shown:
            if missing:
                self.add_prefix(self._icon)
            else:
                self.remove(self._icon)
            self._icon_shown = missing
        if missing:
            self.add_css_class("warning")
        else:
            self.remove_css_class("warning")
        self.reset_button.set_visible(self.path is not None)

    def choose(self, path):
        """The user chose `path` (or None for the placeholder)."""
        if (path or None) != self.path:
            self.set_path(path)
            self.emit("changed")

    def reset(self):
        """Back to the placeholder, with an Undo toast where the row has
        an ancestor that shows toasts (the preferences dialog)."""
        old = self.path
        if old is None:
            return
        self.choose(None)
        target = folder_group.toast_target(self)
        if target is not None:
            toast = Adw.Toast(title="Folder reset", button_label="Undo")
            toast.connect("button-clicked", lambda *_: self.choose(old))
            target.add_toast(toast)

    def _on_reset(self, _button):
        self.reset()

    def _on_activated(self, _row):
        folder_picker.choose_folders(
            self.get_root(), self.choose_title,
            lambda paths: self.choose(paths[0]), multiple=False,
            initial=self.path)
