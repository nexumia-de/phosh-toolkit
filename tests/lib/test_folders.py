"""FolderList (pure) and the folder widgets (need a display). The file
chooser portal is replaced by a path of the shape the portal returns."""
import json
import os

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw
from phosh_toolkit import (
    folder_group,
    folders,
)
from phosh_toolkit.folder_group import FolderGroup
from phosh_toolkit.folder_row import FolderRow
from phosh_toolkit.folders import FolderList


@pytest.fixture
def xdg(tmp_path, monkeypatch):
    music = tmp_path / "Music"
    music.mkdir()
    monkeypatch.setattr(folders.GLib, "get_user_special_dir",
                        lambda kind: str(music))
    return music


def portal(tmp_path, name="Card"):
    """A folder as the document portal exposes it."""
    path = tmp_path / "run" / "user" / "1000" / "doc" / "a1b2c3d4" / name
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def test_the_default_is_listed_first_and_can_be_switched_off(xdg, tmp_path):
    listed = FolderList([portal(tmp_path)], default="MUSIC")
    assert [f.path for f in listed.folders()] == [str(xdg),
                                                  portal(tmp_path)]
    assert [f.default for f in listed.folders()] == [True, False]
    listed.set_default_on(False)
    assert listed.active() == [portal(tmp_path)]
    assert listed.remove(str(xdg)) is None         # not removable
    assert listed.folders()[0].path == str(xdg)


def test_no_xdg_folder_means_no_default_row(monkeypatch):
    monkeypatch.setattr(folders.GLib, "get_user_special_dir",
                        lambda kind: None)
    assert FolderList(default="VIDEOS").folders() == []


def test_add_ignores_duplicates_and_keeps_portal_paths_as_given(xdg,
                                                                 tmp_path):
    listed = FolderList(default="MUSIC")
    card = portal(tmp_path)
    assert listed.add(card) and not listed.add(card)
    assert not listed.add(str(xdg)) and not listed.add("")
    assert not listed.add(card + "/")        # the same folder
    assert listed.paths == [card]            # not resolved to another one


def test_saved_as_plain_paths_and_back(xdg, tmp_path):
    listed = FolderList([portal(tmp_path)], default="MUSIC",
                        default_on=False)
    saved = json.loads(json.dumps({"paths": listed.paths,
                                   "on": listed.default_on}))
    again = FolderList(saved["paths"], "MUSIC", saved["on"])
    assert again.paths == listed.paths and not again.default_on


def test_a_missing_folder_stays_listed_but_is_not_scanned(xdg, tmp_path):
    card = portal(tmp_path, "SD")
    listed = FolderList([card], default="MUSIC")
    os.rmdir(card)               # card removed, grant revoked
    states = {f.path: f.missing for f in listed.folders()}
    assert states == {str(xdg): False, card: True}
    assert listed.active() == [str(xdg)]
    os.mkdir(card)               # and back
    assert listed.active() == [str(xdg), card]


def test_remove_and_undo_restore_the_place(tmp_path):
    a, b, c = (portal(tmp_path, n) for n in "abc")
    listed = FolderList([a, b, c])
    index = listed.remove(b)
    assert listed.paths == [a, c]
    listed.restore(b, index)
    assert listed.paths == [a, b, c]
    listed.restore(b, 0)                        # twice: no duplicate
    assert listed.paths == [a, b, c]


def test_the_name_is_the_last_part(tmp_path):
    assert folders.label("/run/user/1000/doc/ab12/Music/") == "Music"
    assert folders.label("/") == "/"


def test_group_adds_removes_and_undoes(xdg, tmp_path, monkeypatch):
    card = portal(tmp_path)
    group = FolderGroup(FolderList(default="MUSIC"))
    seen = []
    group.connect("changed", lambda *_: seen.append(1))
    assert len(group._rows) == 1 and group._rows[0].folder.default
    assert group.add_paths([card, card]) and len(seen) == 1
    assert [r.folder.path for r in group._rows] == [str(xdg), card]
    assert not group.add_paths([card])
    toasts = []
    window = Adw.PreferencesDialog()
    page = Adw.PreferencesPage()
    page.add(group)
    window.add(page)
    # The dialog's own overlay is found through the parents ...
    assert hasattr(folder_group.toast_target(group), "add_toast")
    # ... and records the toast here.
    monkeypatch.setattr(folder_group, "toast_target",
                        lambda widget: type("T", (), {
                            "add_toast": staticmethod(toasts.append)}))
    group.remove_folder(card)
    assert len(group._rows) == 1 and len(seen) == 2
    assert toasts[0].get_button_label() == "Undo"
    toasts[0].emit("button-clicked")
    assert [r.folder.path for r in group._rows] == [str(xdg), card]
    assert len(seen) == 3


def test_group_marks_a_missing_folder_and_switches_the_default(xdg,
                                                                tmp_path):
    card = portal(tmp_path, "SD")
    group = FolderGroup(FolderList([card], default="MUSIC"))
    os.rmdir(card)
    group.rebuild()
    row = group.row_for(card)
    assert row.has_css_class("warning")
    assert row.get_subtitle().startswith("Not available")
    seen = []
    group.connect("changed", lambda *_: seen.append(1))
    group.row_for(str(xdg)).switch.set_active(False)
    assert not group.folders.default_on and seen


def test_folder_row_shows_the_placeholder_and_the_chosen_path(tmp_path):
    row = FolderRow("Download Folder")
    assert row.get_subtitle() == "In the App"
    seen = []
    row.connect("changed", lambda *_: seen.append(row.path))
    card = portal(tmp_path)
    row.choose(card)
    row.choose(card)                       # no second signal
    assert row.get_subtitle() == card and seen == [card]
    assert row._icon.get_parent() is None  # no gap before the title
    os.rmdir(card)
    row.set_path(card)
    assert row.get_subtitle() == f"Not available: {card}"
    assert row._icon.get_parent() is not None
    assert row.has_css_class("warning")
    added = []
    add_prefix = row.add_prefix
    row.add_prefix = lambda w: (added.append(w), add_prefix(w))
    row.set_path(card)                     # shown once, not added twice
    assert added == [] and row._icon.get_parent() is not None
    os.mkdir(card)                         # the card is back
    row.set_path(card)
    assert row.get_subtitle() == card
    assert row._icon.get_parent() is None
    assert not row.has_css_class("warning")
    os.rmdir(card)
    row.set_path(card)
    assert added == [row._icon]
    row.choose(None)
    assert row.get_subtitle() == "In the App" and seen == [card, None]
    assert row._icon.get_parent() is None
    assert not row.has_css_class("warning")


def test_names_and_paths_with_markup_characters_are_shown_as_text(
        xdg, tmp_path):
    card = portal(tmp_path, "Rock & Pop")
    odd = portal(tmp_path, "<x>")
    row = FolderRow("Download Folder", path=card)
    assert not row.get_use_markup()
    assert row.get_subtitle() == card
    group = FolderGroup(FolderList(default="MUSIC"))
    group.add_paths([card, odd])
    rows = {r.folder.path: r for r in group._rows}
    for path, name in ((card, "Rock & Pop"), (odd, "<x>")):
        assert not rows[path].get_use_markup()
        assert rows[path].get_title() == name


def test_folder_row_resets_to_the_placeholder_with_undo(tmp_path,
                                                        monkeypatch):
    toasts = []
    monkeypatch.setattr(folder_group, "toast_target",
                        lambda widget: type("T", (), {
                            "add_toast": staticmethod(toasts.append)}))
    card = portal(tmp_path)
    row = FolderRow("Download Folder", path=card)
    seen = []
    row.connect("changed", lambda *_: seen.append(row.path))
    assert row.reset_button.get_visible()
    os.rmdir(card)                          # the card is gone for good
    row.set_path(card)
    assert row.has_css_class("warning")
    row.reset_button.emit("clicked")
    assert row.path is None and row.get_subtitle() == "In the App"
    assert not row.reset_button.get_visible()
    assert not row.has_css_class("warning")
    assert toasts[0].get_button_label() == "Undo"
    toasts[0].emit("button-clicked")
    assert row.path == card and seen == [None, card]
    row.reset()
    row.reset()                             # nothing to reset: no toast
    assert len(toasts) == 2
