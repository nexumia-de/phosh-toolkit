"""One folder the user chooses, e.g. the download folder (phosh-toolkit
docs/folders.md): an action row with the path and the file chooser."""
from gi.repository import Adw, GObject, Gtk

from phosh_toolkit import folder_picker
from phosh_toolkit.folders import is_missing


class FolderRow(Adw.ActionRow):
    """Shows `path` (None: `placeholder`, e.g. "In the App"); activating
    it opens the folder chooser; "changed" is emitted with the new path.
    A path that is not there is shown with a warning, not dropped."""

    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, title="Folder", path=None,
                 placeholder="In the App", choose_title="Choose Folder"):
        super().__init__(title=title, activatable=True, subtitle_lines=2,
                         use_markup=False)
        self.placeholder = placeholder
        self.choose_title = choose_title
        self.path = None
        self._icon = Gtk.Image.new_from_icon_name("dialog-warning-symbolic")
        self._icon.set_tooltip_text("Not available")
        self._icon.set_visible(False)
        self.add_prefix(self._icon)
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
        self._icon.set_visible(missing)

    def choose(self, path):
        """The user chose `path` (or None for the placeholder)."""
        if (path or None) != self.path:
            self.set_path(path)
            self.emit("changed")

    def _on_activated(self, _row):
        folder_picker.choose_folders(
            self.get_root(), self.choose_title,
            lambda paths: self.choose(paths[0]), multiple=False,
            initial=self.path)
