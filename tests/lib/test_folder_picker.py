"""folder_picker.choose_folders with a Gtk.FileDialog that answers by
itself. The portal is not part of this, and GTK's own chooser window,
shown without one, is not opened: GTK 4.14 sometimes crashes when it is
closed while it still reads the folder (gtk_box_remove in the path bar)."""
import logging

import gi
import pytest

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from phosh_toolkit import folder_picker  # noqa: E402


@pytest.fixture
def dialogs(monkeypatch):
    """Call with the answer, a list of Gio.File or a GLib.Error; returns
    the list of (dialog, method, parent) opened from then on."""
    def answer_with(answer):
        opened = []

        class Dialog(Gtk.FileDialog):
            def _finish(self, result):
                assert result is opened[-1]
                if isinstance(answer, GLib.Error):
                    raise answer
                return answer

            def select_folder(self, parent, cancellable, callback):
                opened.append((self, "one", parent))
                callback(self, opened[-1])

            def select_multiple_folders(self, parent, cancellable, callback):
                opened.append((self, "several", parent))
                callback(self, opened[-1])

            def select_folder_finish(self, result):
                return self._finish(result)[0]

            def select_multiple_folders_finish(self, result):
                files = Gio.ListStore(item_type=Gio.File)
                for file in self._finish(result):
                    files.append(file)
                return files
        monkeypatch.setattr(folder_picker.Gtk, "FileDialog", Dialog)
        return opened
    return answer_with


def choose(**kwargs):
    chosen = []
    folder_picker.choose_folders(None, "Add Folder", chosen.append, **kwargs)
    return chosen


def test_several_folders_arrive_as_paths(dialogs):
    opened = dialogs([Gio.File.new_for_path("/music"),
                      Gio.File.new_for_path("/more")])
    assert choose() == [["/music", "/more"]]
    [(dialog, kind, _parent)] = opened
    assert kind == "several" and dialog.props.title == "Add Folder"
    assert dialog.props.modal and dialog.props.initial_folder is None


def test_one_folder_arrives_as_a_list_too(dialogs):
    opened = dialogs([Gio.File.new_for_path("/music")])
    assert choose(multiple=False, initial="/old") == [["/music"]]
    [(dialog, kind, _parent)] = opened
    assert kind == "one"
    assert dialog.props.initial_folder.get_path() == "/old"


def test_a_folder_without_a_path_is_left_out(dialogs):
    remote = Gio.File.new_for_uri("resource:///folder")
    assert remote.get_path() is None
    dialogs([remote, Gio.File.new_for_path("/music")])
    assert choose() == [["/music"]]
    dialogs([remote])
    assert choose() == [] and choose(multiple=False) == []


def error(quark, code):
    return GLib.Error.new_literal(quark, "what went wrong", code)


@pytest.mark.parametrize("multiple", [True, False])
@pytest.mark.parametrize("failure, logged", [
    (error(Gtk.dialog_error_quark(), Gtk.DialogError.FAILED), True),
    (error(Gio.dbus_error_quark(), Gio.DBusError.ACCESS_DENIED), True),
    # Another domain with the number of DISMISSED is not a dismissal.
    (error(Gio.io_error_quark(), int(Gtk.DialogError.DISMISSED)), True),
    (error(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED), False),
    (error(Gtk.dialog_error_quark(), Gtk.DialogError.CANCELLED), False),
])
def test_only_a_failure_is_logged(dialogs, caplog, multiple, failure, logged):
    opened = dialogs(failure)
    assert choose(multiple=multiple) == [] and len(opened) == 1
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == \
        ([(logging.WARNING, "The folder chooser failed: what went wrong")]
         if logged else [])
