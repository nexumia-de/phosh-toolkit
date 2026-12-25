"""Preferences group for the media folders of folders.FolderList
(phosh-toolkit docs/folders.md): one row per folder, **Add Folder…**,
remove with an Undo toast, a missing folder shown as missing."""
from gi.repository import Adw, GObject, Gtk

from phosh_toolkit import folder_picker
from phosh_toolkit.widgets import weakly

MISSING = "Not available"


def toast_target(widget):
    """The nearest ancestor that can show a toast (preferences dialog,
    toast overlay, window) or None."""
    parent = widget
    while parent is not None:
        if hasattr(parent, "add_toast"):
            return parent
        parent = parent.get_parent()
    return None


class FolderGroup(Adw.PreferencesGroup):
    """`folders` is a FolderList; the app saves `folders.paths` and
    `folders.default_on` when "changed" is emitted."""

    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self, folders, title="Folders", description="",
                 add_label="Add Folder…"):
        super().__init__(title=title, description=description)
        self.folders = folders
        self._rows = []
        button = Gtk.Button(label=add_label, valign=Gtk.Align.CENTER)
        button.add_css_class("flat")
        button.connect("clicked", weakly(self._on_add))
        self.set_header_suffix(button)
        self.add_button = button
        self.rebuild()

    def rebuild(self):
        for row in self._rows:
            self.remove(row)
        self._rows = []
        for folder in self.folders.folders():
            row = self._row(folder)
            self.add(row)
            self._rows.append(row)

    def _row(self, folder):
        row = Adw.ActionRow(title=folder.name, subtitle=folder.path,
                            subtitle_lines=2, title_lines=1,
                            use_markup=False)
        row.folder = folder
        if folder.missing:
            row.set_subtitle(f"{MISSING}: {folder.path}")
            row.add_css_class("warning")
            icon = Gtk.Image.new_from_icon_name("dialog-warning-symbolic")
            icon.set_tooltip_text(MISSING)
            row.add_prefix(icon)
        if folder.default:
            switch = Gtk.Switch(active=folder.enabled,
                                valign=Gtk.Align.CENTER)
            switch.update_property([Gtk.AccessibleProperty.LABEL],
                                   [f"Use {folder.name}"])
            switch.connect("notify::active", weakly(self._on_switch))
            row.add_suffix(switch)
            row.set_activatable_widget(switch)
            row.switch = switch
        else:
            button = Gtk.Button(icon_name="user-trash-symbolic",
                                valign=Gtk.Align.CENTER,
                                tooltip_text="Remove Folder")
            button.add_css_class("flat")
            button.update_property([Gtk.AccessibleProperty.LABEL],
                                   [f"Remove {folder.name}"])
            button.connect("clicked", weakly(self._on_remove), folder.path)
            row.add_suffix(button)
            row.remove_button = button
        return row

    def row_for(self, path):
        return next((r for r in self._rows if r.folder.path == path), None)

    # -- actions ------------------------------------------------------

    def _on_add(self, _button):
        folder_picker.choose_folders(self.get_root(), "Add Folder",
                                     self.add_paths)

    def add_paths(self, paths):
        """Add folders (what the picker returned); True if any is new."""
        added = [p for p in paths if self.folders.add(p)]
        if added:
            self.rebuild()
            self.emit("changed")
        return bool(added)

    def _on_remove(self, _button, path):
        self.remove_folder(path)

    def remove_folder(self, path):
        index = self.folders.remove(path)
        if index is None:
            return
        self.rebuild()
        self.emit("changed")
        target = toast_target(self)
        if target is not None:
            toast = Adw.Toast(title="Folder removed", button_label="Undo")
            toast.connect("button-clicked", lambda *_: self.undo(path, index))
            target.add_toast(toast)

    def undo(self, path, index):
        self.folders.restore(path, index)
        self.rebuild()
        self.emit("changed")

    def _on_switch(self, switch, _pspec):
        self.folders.set_default_on(switch.get_active())
        self.emit("changed")
