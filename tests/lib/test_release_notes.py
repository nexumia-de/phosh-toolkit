"""Release notes for "What's New" from a metainfo file."""
from pathlib import Path

import gi
import pytest

gi.require_version("Adw", "1")
from gi.repository import Adw, GLib  # noqa: E402

from phosh_toolkit import release_notes  # noqa: E402

TWO = """<component><releases>
  <release version="0.2.0~dev.1" type="development"><description>
    <ul><li>Radar &amp; more.</li></ul>
  </description></release>
  <release version="0.1.0"><description><p>Old.</p></description></release>
</releases></component>"""


def write(directory, text, name="m.xml"):
    path = Path(directory) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_newest_release(tmp_path):
    assert release_notes.newest(write(tmp_path, TWO)) == (
        "0.2.0~dev.1", "<ul><li>Radar &amp; more.</li></ul>")


@pytest.mark.parametrize("text", [
    None, "<component/>", "not xml",
    "<component><releases><release version='1'/></releases></component>",
    "<component><releases><release version='1'><description>  </description>"
    "</release></releases></component>",
])
def test_no_notes(tmp_path, text):
    path = None if text is None else write(tmp_path, text)
    assert release_notes.newest(path) is None


def test_missing_file_gives_no_notes(tmp_path):
    assert release_notes.newest(tmp_path / "missing.xml") is None


def test_find_prefers_the_installed_file(tmp_path, monkeypatch):
    installed = write(tmp_path / "share" / "metainfo", TWO,
                      "de.nexumia.App.metainfo.xml")
    source = write(tmp_path, TWO, "source.xml")
    monkeypatch.setattr(GLib, "get_system_data_dirs",
                        lambda: [str(tmp_path / "other"), str(tmp_path / "share")])
    assert release_notes.find("de.nexumia.App", source) == installed
    # The nightly app has its own id and file.
    assert release_notes.find("de.nexumia.App.Devel", source) == source
    assert release_notes.find("de.nexumia.App.Devel") is None
    assert release_notes.find("de.nexumia.App.Devel", tmp_path / "gone.xml") is None


def test_add_to_fills_the_about_dialog(tmp_path, monkeypatch):
    if not hasattr(Adw, "AboutDialog"):
        pytest.skip("libadwaita older than 1.5")
    Adw.init()
    monkeypatch.setattr(GLib, "get_system_data_dirs", lambda: [])
    dialog = Adw.AboutDialog()
    assert release_notes.add_to(dialog, "de.nexumia.App", write(tmp_path, TWO))
    assert dialog.get_release_notes_version() == "0.2.0~dev.1"
    assert dialog.get_release_notes() == "<ul><li>Radar &amp; more.</li></ul>"
    empty = Adw.AboutDialog()
    assert not release_notes.add_to(empty, "de.nexumia.App")
    assert empty.get_release_notes() == ""


def rel(version, *entries, development=False):
    return release_notes.Release(version, "2026-12-01", entries, development)


NIGHTLY = "1.5.0~dev.20261201.abc1234"


def test_releases_reads_every_release_with_notes(tmp_path):
    path = write(tmp_path, """<component><releases>
      <release version="0.3.0~dev.20261223.abc" type="development"
               date="2026-12-23"><description>
        <p>No user-facing changes.</p></description></release>
      <release version="0.2.0" date="2026-12-01"><description>
        <p>Big one:</p><ul><li>Radar &amp;
          more.</li><li>  </li></ul></description></release>
      <release version="0.1.1" date="2026-11-01"/>
      <release version="0.1.0"><description><p>Old.</p></description></release>
    </releases></component>""")
    assert release_notes.releases(path) == [
        release_notes.Release("0.2.0", "2026-12-01",
                              ("Big one:", "Radar & more.")),
        release_notes.Release("0.1.0", "", ("Old.",))]


def test_a_nightly_without_fragments_has_no_notes(tmp_path):
    # The text comes from scripts/release_metainfo.py: both have to agree.
    script = Path(__file__).resolve().parents[2] / "scripts" / "release_metainfo.py"
    assert f"<p>{release_notes.NO_CHANGES}</p>" in script.read_text()


@pytest.mark.parametrize("text", [None, "<component/>", "not xml"])
def test_no_releases(tmp_path, text):
    path = None if text is None else write(tmp_path, text)
    assert release_notes.releases(path) == []
    assert release_notes.releases(tmp_path / "missing.xml") == []


def test_version_order():
    key = release_notes.version_key
    assert key("1.4.0") > key("1.4.0~dev.20261201.abc") > key("1.3.9")
    assert key("0.10.0") > key("0.9.1")
    assert key("1.4") == key("1.4.0")
    assert key("") == key("odd") < key("0.0.1")


@pytest.mark.parametrize("release, name", [
    (rel("1.4.0", "A"), "1.4"), (rel("1.4.2", "A"), "1.4.2"),
    (rel("1.10.0", "A"), "1.10"),
    (rel(NIGHTLY, "A", development=True), "Nightly 1.5")])
def test_name_for_people(release, name):
    assert release.name == name


@pytest.mark.parametrize("version, expected", [
    ("1.4.0", []), ("1.3.0", ["1.4.0", "1.3.1"]),
    ("1.2.0", ["1.4.0", "1.3.1", "1.3.0"]),
    ("2.0.0", []),              # an older version installed again
    ("1.4.0~dev.20261201.abc", ["1.4.0"])])
def test_releases_new_since_a_version(version, expected):
    found = [rel(v, v) for v in ("1.4.0", "1.3.1", "1.3.0")]
    assert [r.version for r in release_notes.new_since(found, version)] \
        == expected


def test_a_nightly_is_new_when_its_text_is():
    nightly = rel("1.5.0~dev.20261202.fff", "A", "B", development=True)
    found = [nightly, rel("1.4.0", "Old")]
    new_since = release_notes.new_since
    assert new_since(found, NIGHTLY, ["A"]) == [nightly]
    assert new_since(found, NIGHTLY, ["A", "B", "C"]) == []


def test_toast_only_for_a_missed_feature():
    worth = release_notes.worth_a_toast
    assert not worth([])
    assert not worth([rel("1.4.2", "Fix"), rel("1.4.1", "Fix")])
    assert worth([rel("1.4.1", "Fix"), rel("1.4.0", "Feature")])


def test_nightly_toast_only_for_a_new_highlight():
    worth = release_notes.worth_a_toast
    nightly = rel(NIGHTLY, "F1", "F2", "I1", "Fix", development=True)
    assert worth([nightly], ["F1", "I1"])
    assert not worth([nightly], ["F1", "F2", "I1"])
    # The stable release of what the nightly app already had.
    assert not worth([rel("1.5.0", "F1", "F2", "I1", "Fix")],
                     ["F1", "F2", "I1"])
