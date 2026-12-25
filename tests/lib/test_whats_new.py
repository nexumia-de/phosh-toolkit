"""The toast after an update and the What's New dialog."""
import json

import gi
import pytest

gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from phosh_toolkit import i18n, whats_new  # noqa: E402
from phosh_toolkit.release_notes import Release  # noqa: E402
from phosh_toolkit.testing import run_until  # noqa: E402
from phosh_toolkit.whats_new_dialog import date_text  # noqa: E402


def metainfo(directory, *releases):
    """(version, *entries) each; "~" in the version: development release."""
    lines = []
    for version, *entries in releases:
        kind = ' type="development"' if "~" in version else ""
        items = "".join(f"<li>{e}</li>" for e in entries)
        lines.append(f'<release version="{version}" date="2026-12-01"{kind}>'
                     f"<description><ul>{items}</ul></description></release>")
    path = directory / "m.xml"
    path.write_text("<component><releases>" + "".join(lines)
                    + "</releases></component>")
    return path


@pytest.fixture
def start(tmp_path):
    """Starts the app with these releases: (WhatsNew, toasts)."""
    Adw.init()

    def run(*releases):
        new = whats_new.WhatsNew(metainfo(tmp_path, *releases),
                                 tmp_path / "state" / "whats-new.json")
        toasts = []
        assert new.announce(toasts.append) == bool(toasts)
        # A second window of the same run.
        assert not new.announce(toasts.append)
        return new, toasts
    return run


def versions(new):
    return [r.version for r in new.shown()]


def test_no_toast_on_a_fresh_install(start):
    new, toasts = start(("1.4.0", "A"), ("1.3.0", "B"))
    assert toasts == []
    assert versions(new) == ["1.4.0", "1.3.0"]


def test_one_toast_after_an_update_with_every_missed_release(start):
    old = ("1.2.0", "A")
    start(old)
    releases = ("1.4.0", "D"), ("1.3.1", "C"), ("1.3.0", "B"), old
    new, (toast,) = start(*releases)
    assert toast.get_title() == "Updated to 1.4"
    assert toast.get_button_label() == "What's New"
    assert toast.get_action_name() == "app.whats-new"
    assert versions(new) == ["1.4.0", "1.3.1", "1.3.0"]
    # The next start: no toast, the recent releases in the dialog.
    new, toasts = start(*releases)
    assert toasts == []
    assert versions(new) == ["1.4.0", "1.3.1", "1.3.0", "1.2.0"]


def test_fixes_only_no_toast_but_in_the_dialog(start):
    start(("1.4.0", "A"))
    new, toasts = start(("1.4.1", "Fix"), ("1.4.0", "A"))
    assert toasts == []
    assert versions(new) == ["1.4.1"]


def test_at_most_five_recent_releases_but_every_missed_one(start):
    releases = [(f"1.{n}.0", "A") for n in range(8, 0, -1)]
    assert len(start(*releases)[0].shown()) == 5
    start(releases[-1])     # back to the oldest version
    assert len(start(*releases)[0].shown()) == 7


def test_nightly(start):
    stable = ("1.4.0", "Old")
    start(("1.5.0~dev.20261201.fff", "F1"), stable)
    # The next build with the same text, then one with a new feature.
    assert start(("1.5.0~dev.20261202.aaa", "F1"), stable)[1] == []
    new, (toast,) = start(("1.5.0~dev.20261202.bbb", "F1", "F2"), stable)
    assert toast.get_title() == "Nightly 1.5"
    assert versions(new) == ["1.5.0~dev.20261202.bbb"]
    # The release of the same entries; no fragments since, then a fix.
    released = ("1.5.0", "F1", "F2")
    assert start(("1.5.0~dev.20261203.ccc",), released, stable)[1] == []
    new, toasts = start(("1.5.1~dev.20261204.ddd", "Fix"), released, stable)
    assert toasts == []
    assert versions(new) == ["1.5.1~dev.20261204.ddd"]


@pytest.fixture
def font():
    """Sets Inter, which GNOME's Adwaita Sans is made from, at this text
    scale. Not the host's font: the DejaVu Sans of a bare CI runner is a
    fifth wider and cuts the title off at the normal size too."""
    Adw.init()
    settings = Gtk.Settings.get_default()

    def scale(factor):
        settings.props.gtk_font_name = "Inter 11"
        settings.props.gtk_xft_dpi = round(96 * 1024 * factor)
    yield scale
    settings.reset_property("gtk-font-name")
    settings.reset_property("gtk-xft-dpi")


@pytest.mark.parametrize("scale, lines", [(1, 1), (1.25, 2), (1.5, 2)])
@pytest.mark.parametrize("locale, new, text, button", [
    ("", "0.10.0", "Updated to 0.10", "What's New"),
    ("", "0.10.12", "Updated to 0.10.12", "What's New"),
    ("", "0.10.0~dev.20261223120000.fffffff", "Nightly 0.10", "What's New"),
    ("de", "0.10.12", "Update auf 0.10.12", "Neuigkeiten"),
    ("de", "0.10.0~dev.20261223120000.fffffff", "Nightly 0.10",
     "Neuigkeiten")])
def test_the_toast_shows_the_whole_version_at_360_px(
        start, font, language, locale, new, text, button, scale, lines):
    """At the normal size, with Large Text (1.25) and larger."""
    font(scale)
    i18n.use(locale)
    start(("0.9.1", "A"))
    releases = [(new, "B"), ("0.10.0", "B"), ("0.9.1", "A")]
    _, (toast,) = start(*(releases if new == "0.10.12" else
                          [releases[0], releases[2]]))
    overlay = Adw.ToastOverlay(child=Gtk.Box())
    window = Adw.Window(content=overlay, default_width=360,
                        default_height=720)
    window.present()
    overlay.add_toast(toast)

    def label(text):
        return next((w for w in walk(overlay) if isinstance(w, Gtk.Label)
                     and " ".join(w.get_text().split()) == text
                     and w.get_width() > 0), None)
    try:
        run_until(lambda: label(text))
        title = label(text)
        assert "Inter" in [family.get_name() for family in
                           title.get_pango_context().list_families()], \
            "install fonts-inter (scripts/check.sh lib does)"
        assert window.get_width() <= 360
        layout = title.get_layout()
        assert layout.get_line_count() == lines
        version = title.create_pango_layout(text.split()[-1])
        assert version.get_pixel_size()[0] <= title.get_width()
        # The toast is as high as its text.
        assert layout.get_pixel_size()[1] <= title.get_height()
        # Beyond Large Text "Updated to" and the button lose their end.
        if scale <= 1.25:
            assert not layout.is_ellipsized()
            assert not label(button).get_layout().is_ellipsized()
    finally:
        window.destroy()


def test_no_metainfo(tmp_path):
    new = whats_new.WhatsNew(None, tmp_path / "s.json")
    assert not new.announce(pytest.fail)
    assert not (tmp_path / "s.json").exists()


@pytest.mark.parametrize("text", [
    "broken", '{"account": {"version": 3}}',
    '{"account": {"version": "1.0.0", "entries": null}}',
    '{"account": {"version": "1.0.0", "entries": [[]]}}'])
def test_a_broken_state_file_counts_as_a_fresh_install(tmp_path, text):
    state = tmp_path / "s.json"
    state.write_text(text)
    new = whats_new.WhatsNew(metainfo(tmp_path, ("1.4.0", "A")), state)
    assert not new.announce(pytest.fail)
    assert json.loads(state.read_text())["account"]["version"] == "1.4.0"


def test_a_state_that_cannot_be_written_does_not_stop_the_app(tmp_path):
    (tmp_path / "file").write_text("")
    new = whats_new.WhatsNew(metainfo(tmp_path, ("1.4.0", "A")),
                             tmp_path / "file" / "s.json")
    assert not new.announce(pytest.fail)


def test_one_toast_although_the_version_cannot_be_kept(tmp_path, monkeypatch):
    state = tmp_path / "s.json"
    state.write_text('{"account": {"version": "1.3.0"}}')
    new = whats_new.WhatsNew(metainfo(tmp_path, ("1.4.0", "A")), state)

    def full(_seen):
        raise OSError("No space left on device")
    monkeypatch.setattr(new.store, "save", full)
    toasts = []
    assert new.announce(toasts.append)
    assert not new.announce(toasts.append)
    assert len(toasts) == 1


def walk(widget):
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from walk(child)
        child = child.get_next_sibling()


def test_dialog_shows_highlights_and_the_rest_behind_one_row():
    Adw.init()
    dialog = whats_new.WhatsNewDialog([
        Release("1.4.0", "2026-12-23", ("A & <b>", "B", "C", "D", "E")),
        Release("1.3.1", "", ("F",))])
    widgets = list(walk(dialog.get_child()))
    groups = [w for w in widgets if isinstance(w, Adw.PreferencesGroup)]
    assert [g.get_title() for g in groups] == ["Version 1.4", "Version 1.3.1"]
    assert groups[0].get_description().endswith(" 2026")
    more, = [w for w in widgets if isinstance(w, Adw.ExpanderRow)]
    assert more.get_title() == "More Improvements and Fixes"
    behind = {w for w in walk(more) if type(w) is Adw.ActionRow}
    titles = [w.get_title() for w in widgets
              if type(w) is Adw.ActionRow and w not in behind]
    assert titles == ["A & <b>", "B", "C", "F"]
    assert {"D", "E"} <= {w.get_title() for w in behind}
    assert "2" in [w.get_label() for w in walk(more)
                   if isinstance(w, Gtk.Label)]


@pytest.mark.parametrize("date", ["", "soon", "2026-13-40", "1766448000 "])
def test_no_date(date):
    assert date_text(date) == ""


def test_install(tmp_path, monkeypatch):
    monkeypatch.setattr(GLib, "get_system_data_dirs", lambda: [])
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    app = Adw.Application(application_id="de.nexumia.App",
                          flags=Gio.ApplicationFlags.NON_UNIQUE)
    new = whats_new.install(app, source=metainfo(tmp_path, ("1.4.0", "A")))
    assert app.lookup_action("whats-new").get_enabled()
    new.announce(pytest.fail)
    assert (tmp_path / "data/de.nexumia.App/whats-new.json").is_file()
    # Without notes there is nothing to open.
    whats_new.install(app)
    assert not app.lookup_action("whats-new").get_enabled()
