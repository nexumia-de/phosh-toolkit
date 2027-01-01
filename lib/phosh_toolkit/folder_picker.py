"""The folder chooser: Gtk.FileDialog, which in the Flatpak is the file
chooser portal, so no filesystem permission is needed and the app gets a
document portal path (/run/user/…/doc/…) (phosh-toolkit
docs/folders.md)."""
import logging

from gi.repository import Gio, GLib, Gtk

log = logging.getLogger("phosh_toolkit.folder_picker")


def choose_folders(parent, title, done, multiple=True, initial=None):
    """Ask for folders; `done(paths)` gets the chosen paths (a list; not
    called when the dialog was cancelled or failed; a failure is
    logged)."""
    dialog = Gtk.FileDialog(title=title, modal=True)
    if initial:
        dialog.set_initial_folder(Gio.File.new_for_path(initial))

    def finished(dialog, result):
        try:
            if multiple:
                chosen = dialog.select_multiple_folders_finish(result)
                files = [chosen.get_item(i) for i in range(chosen.get_n_items())]
            else:
                files = [dialog.select_folder_finish(result)]
        except GLib.Error as e:
            if not _closed(e):
                log.warning("The folder chooser failed: %s", e.message)
            return
        paths = [f.get_path() for f in files if f is not None and f.get_path()]
        if paths:
            done(paths)

    if multiple:
        dialog.select_multiple_folders(parent, None, finished)
    else:
        dialog.select_folder(parent, None, finished)


def _closed(error):
    """True when the user or the app closed the dialog without a choice."""
    quark = Gtk.dialog_error_quark()
    return error.matches(quark, Gtk.DialogError.DISMISSED) or \
        error.matches(quark, Gtk.DialogError.CANCELLED)
