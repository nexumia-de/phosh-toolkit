import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import release  # noqa: E402
import release_screenshots  # noqa: E402

METAINFO = """\
<?xml version="1.0" encoding="UTF-8"?>
<component type="desktop-application">
  <id>de.nexumia.Test</id>
  <name>Test</name>
  <releases>
    <release version="0.1.0" date="2026-10-24">
      <description>
        <p>First release.</p>
      </description>
    </release>
  </releases>
</component>
"""


@pytest.fixture
def app(tmp_path):
    (tmp_path / "release.toml").write_text(
        'metainfo = "app.metainfo.xml"\n'
        'version-files = ["meson.build", "app.py"]\n')
    (tmp_path / "app.metainfo.xml").write_text(METAINFO)
    (tmp_path / "meson.build").write_text(
        "project('t', version: '0.1.0', meson_version: '>= 1.0')\n")
    (tmp_path / "app.py").write_text('VERSION = "0.1.0"\n')
    (tmp_path / "changelog.d").mkdir()
    (tmp_path / "changelog.d" / "README.md").write_text("Fragments.\n")
    return tmp_path


def fragment(app, name, text):
    (app / "changelog.d" / name).write_text(text)


def run(app, *args):
    return release.main(["--root", str(app), *args])


def files(app):
    return {p: p.read_bytes() for p in app.rglob("*") if p.is_file()}


def test_fix_bumps_patch_and_feature_bumps_minor(app, capsys):
    fragment(app, "crash.fix.md", "Fixed a crash.\n")
    assert run(app, "next-version") == 0
    assert capsys.readouterr().out == "0.1.1\n"
    fragment(app, "map.feature.md", "A map.\n")
    assert run(app, "next-version") == 0
    assert capsys.readouterr().out == "0.2.0\n"


def test_prepare_bumps_files_adds_release_and_deletes_fragments(app, capsys):
    fragment(app, "zoom.fix.md", "Zooming no longer\njumps & flickers.\n")
    fragment(app, "radar.feature.md", "Animated radar.\n\nA time bar.\n")
    assert run(app, "prepare", "--date", "2026-11-01") == 0
    assert capsys.readouterr().out == "0.2.0\n"
    assert "version: '0.2.0'" in (app / "meson.build").read_text()
    assert 'VERSION = "0.2.0"' in (app / "app.py").read_text()
    text = (app / "app.metainfo.xml").read_text()
    root = ET.fromstring(text)
    first = root.find("releases/release")
    assert first.get("version") == "0.2.0" and first.get("date") == "2026-11-01"
    # Features first; lines of a paragraph joined; XML escaped.
    assert [li.text for li in first.iterfind("description/ul/li")] == [
        "Animated radar.", "A time bar.", "Zooming no longer jumps & flickers."]
    assert '    <release version="0.2.0" date="2026-11-01">\n' \
           '      <description>\n        <ul>\n' in text
    assert sorted(p.name for p in (app / "changelog.d").iterdir()) == ["README.md"]
    # Notes for the GitHub release.
    assert run(app, "notes", "0.2.0") == 0
    assert capsys.readouterr().out == (
        "- Animated radar.\n- A time bar.\n"
        "- Zooming no longer jumps & flickers.\n")


def test_prepare_without_fragments_does_nothing(app):
    assert run(app, "prepare") == 3
    assert (app / "app.metainfo.xml").read_text() == METAINFO


def test_prepare_rejects_older_version(app, capsys):
    fragment(app, "x.fix.md", "X.\n")
    assert run(app, "prepare", "--version", "0.1.0") == 1
    assert "version 0.1.0 is not newer than 0.1.0" in capsys.readouterr().err


def test_prepare_with_a_mismatching_version_file_changes_nothing(app, capsys):
    fragment(app, "x.fix.md", "X.\n")
    # The second of the two version files: the first one is fine.
    (app / "app.py").write_text('VERSION = "0.0.9"\n')
    before = files(app)
    assert run(app, "prepare") == 1
    assert "app.py: expected exactly one quoted '0.1.0'" in capsys.readouterr().err
    assert files(app) == before
    # With the file put right, the same command goes through.
    (app / "app.py").write_text('VERSION = "0.1.0"\n')
    assert run(app, "prepare") == 0
    assert capsys.readouterr().out == "0.1.1\n"


def test_prepare_with_screenshots_but_no_repo_changes_nothing(app, capsys):
    with (app / "release.toml").open("a") as f:
        f.write('[[screenshots.shot]]\nname = "main"\ncaption = "Main"\n')
    fragment(app, "x.fix.md", "X.\n")
    before = files(app)
    assert run(app, "prepare") == 1
    assert "--repo is needed for the screenshot URLs" in capsys.readouterr().err
    assert files(app) == before


def test_prepare_with_text_xml_cannot_hold_changes_nothing(app, capsys):
    fragment(app, "x.fix.md", "A control character: \x01.\n")
    before = files(app)
    assert run(app, "prepare") == 1
    assert "the metainfo would not be valid XML: " in capsys.readouterr().err
    assert files(app) == before


def test_invalid_fragment_names_fail(app, capsys):
    fragment(app, "x.bugfix.md", "X.\n")
    assert run(app, "check") == 1
    assert "x.bugfix.md: name it <slug>." in capsys.readouterr().err


def test_check_requires_fragment_for_code_changes(app, tmp_path):
    changed = tmp_path / "changed.txt"
    changed.write_text("docs/log.md\ntests/test_x.py\nREADME.md\n")
    assert run(app, "check", "--changed", str(changed)) == 0
    changed.write_text("docs/log.md\napp.py\n")
    assert run(app, "check", "--changed", str(changed)) == 1
    fragment(app, "x.fix.md", "X.\n")
    changed.write_text("app.py\nchangelog.d/x.fix.md\n")
    assert run(app, "check", "--changed", str(changed)) == 0


def test_check_limits_the_length_of_the_pull_requests_own_entries(app, tmp_path, capsys):
    changed = tmp_path / "changed.txt"
    fragment(app, "old.fix.md", "x" * 121 + "\n")
    fragment(app, "new.fix.md", "y" * 120 + "\n")
    changed.write_text("app.py\nchangelog.d/new.fix.md\n")
    # One merged before the limit does not fail another pull request.
    assert run(app, "check", "--changed", str(changed)) == 0
    assert run(app, "check") == 0
    err = capsys.readouterr().err
    assert "changelog.d/old.fix.md: 121 characters" in err
    assert "new.fix.md" not in err
    # Every entry of a fragment counts on its own.
    fragment(app, "new.fix.md", "Short.\n\n" + "y" * 121 + "\n")
    assert run(app, "check", "--changed", str(changed)) == 1
    err = capsys.readouterr().err
    assert "changelog.d/new.fix.md: 121 characters" in err
    assert "old.fix.md" not in err


def test_check_ignores_paths_outside_the_app(app, tmp_path):
    # A release.toml in a part of a repository with several apps: a change
    # to another part needs no fragment of this app.
    changed = tmp_path / "changed.txt"
    changed.write_text("../other/app.py\n../../package.json\n")
    assert run(app, "check", "--changed", str(changed)) == 0
    changed.write_text("../other/app.py\napp.py\n")
    assert run(app, "check", "--changed", str(changed)) == 1


def test_tag_prefix(app, capsys):
    assert run(app, "tag", "0.2.0") == 0
    assert capsys.readouterr().out == "v0.2.0\n"
    with (app / "release.toml").open("a") as f:
        f.write('tag-prefix = "emptio-v"\n[[screenshots.shot]]\nname = "main"\ncaption = "Main"\n')
    assert run(app, "tag", "0.2.0") == 0
    assert capsys.readouterr().out == "emptio-v0.2.0\n"
    fragment(app, "x.fix.md", "X.\n")
    assert run(app, "prepare", "--repo", "owner/app") == 0
    root = ET.parse(app / "app.metainfo.xml").getroot()
    assert "/releases/download/emptio-v0.1.1/" in root.find("screenshots/screenshot/image").text


def test_devel_release_for_nightly(app, capsys):
    fragment(app, "x.feature.md", "X.\n")
    assert run(app, "devel", "--suffix", "20261101.abc1234",
               "--date", "2026-11-01") == 0
    assert capsys.readouterr().out == "0.2.0~dev.20261101.abc1234\n"
    root = ET.parse(app / "app.metainfo.xml").getroot()
    first = root.find("releases/release")
    assert first.get("type") == "development"
    # The stable version is still the one releases compare against.
    assert run(app, "latest") == 0
    assert capsys.readouterr().out == "0.1.0\n"


@pytest.fixture
def unreleased(app):
    """An app before its first release: empty <releases/>, version 0.0.0."""
    start = METAINFO.index("  <releases>")
    end = METAINFO.index("</component>")
    (app / "app.metainfo.xml").write_text(
        METAINFO[:start] + "  <releases/>\n" + METAINFO[end:])
    (app / "meson.build").write_text(
        "project('t', version: '0.0.0', meson_version: '>= 1.0')\n")
    (app / "app.py").write_text('VERSION = "0.0.0"\n')
    return app


def test_unreleased_app_has_no_latest_release(unreleased, capsys):
    assert run(unreleased, "latest") == 0
    assert capsys.readouterr().out == "\n"


def test_nightly_of_an_unreleased_app(unreleased, capsys):
    assert run(unreleased, "devel", "--suffix", "20261101.abc1234",
               "--date", "2026-11-01") == 0
    assert capsys.readouterr().out == "0.0.0~dev.20261101.abc1234\n"
    root = ET.parse(unreleased / "app.metainfo.xml").getroot()
    assert root.find("releases/release").get("type") == "development"
    # Still no stable release to tag.
    assert run(unreleased, "latest") == 0
    assert capsys.readouterr().out == "\n"


def test_nightly_of_an_unreleased_app_with_fragments(unreleased, capsys):
    fragment(unreleased, "x.fix.md", "X.\n")
    assert run(unreleased, "devel", "--suffix", "s", "--date", "2026-11-01") == 0
    assert capsys.readouterr().out == "0.1.0~dev.s\n"


def test_first_release_is_0_1_0_even_for_a_fix(unreleased, capsys):
    fragment(unreleased, "x.fix.md", "X.\n")
    assert run(unreleased, "next-version") == 0
    assert capsys.readouterr().out == "0.1.0\n"
    assert run(unreleased, "prepare", "--date", "2026-11-01") == 0
    assert capsys.readouterr().out == "0.1.0\n"
    root = ET.parse(unreleased / "app.metainfo.xml").getroot()
    releases = root.findall("releases/release")
    assert [r.get("version") for r in releases] == ["0.1.0"]
    assert releases[0].findtext("description/ul/li") == "X."
    assert "'0.1.0'" in (unreleased / "meson.build").read_text()
    assert '"0.1.0"' in (unreleased / "app.py").read_text()
    assert run(unreleased, "latest") == 0
    assert capsys.readouterr().out == "0.1.0\n"


def test_screenshots_listed_with_release_urls(app):
    with (app / "release.toml").open("a") as f:
        f.write('[[screenshots.shot]]\nname = "main"\ncaption = "Main window"\n'
                '[[screenshots.shot]]\nname = "about"\ncaption = "About"\n'
                'actions = ["app.about"]\n')
    fragment(app, "x.fix.md", "X.\n")
    assert run(app, "prepare", "--repo", "owner/app") == 0
    root = ET.parse(app / "app.metainfo.xml").getroot()
    shots = root.findall("screenshots/screenshot")
    base = "https://github.com/owner/app/releases/download/v0.1.1/"
    assert [s.findtext("image") for s in shots] == [
        base + "main-phone-light.png", base + "main-desktop-light.png",
        base + "about-phone-light.png", base + "about-desktop-light.png"]
    assert [s.get("type") for s in shots] == ["default", None, None, None]
    # A second release replaces the list instead of adding another.
    fragment(app, "y.fix.md", "Y.\n")
    assert run(app, "prepare", "--repo", "owner/app") == 0
    root = ET.parse(app / "app.metainfo.xml").getroot()
    assert len(root.findall("screenshots")) == 1
    assert "v0.1.2/" in root.find("screenshots/screenshot/image").text
    # The tag build checks that every listed file was taken.
    out = app / "out"
    out.mkdir()
    text = (app / "app.metainfo.xml").read_text()
    with pytest.raises(release.ReleaseError):
        release.check_listed(text, out)
    for name in ("main", "about"):
        for size in ("phone", "desktop"):
            (out / f"{name}-{size}-light.png").write_bytes(b"")
    release.check_listed(text, out)


def test_metainfo_still_validates(app):
    fragment(app, "x.feature.md", "X & Y.\n")
    assert run(app, "prepare") == 0
    result = subprocess.run(
        ["appstreamcli", "validate", "--no-net", "--format=text",
         str(app / "app.metainfo.xml")], capture_output=True, text=True)
    # The fixture lacks required fields; only check the release parts.
    assert "release" not in result.stdout.lower(), result.stdout


def test_flathub_manifest_builds_the_app_from_the_tag(tmp_path, capsys):
    import json
    manifest = {
        "id": "de.nexumia.Test",
        "modules": [
            {"name": "lib", "sources": [{"type": "archive", "url": "u"}]},
            {"name": "app", "buildsystem": "meson",
             "sources": [{"type": "dir", "path": ".", "skip": ["tests"]},
                         {"type": "file", "path": "extra.txt"}]},
        ],
    }
    path = tmp_path / "m.json"
    path.write_text(json.dumps(manifest))
    sha = "0123456789abcdef0123456789abcdef01234567"
    assert release.main(["flathub-manifest", str(path), "--url",
                         "https://github.com/o/app.git", "--tag", "v1.2.0",
                         "--commit", sha]) == 0
    result = json.loads(capsys.readouterr().out)
    # Third-party modules stay as they are.
    assert result["modules"][0] == manifest["modules"][0]
    git, extra = result["modules"][1]["sources"]
    assert git == {"type": "git", "url": "https://github.com/o/app.git",
                   "tag": "v1.2.0", "commit": sha,
                   "x-checker-data": {"type": "git",
                                      "tag-pattern": r"^v([\d.]+)$"}}
    assert extra == {"type": "file", "path": "extra.txt"}


def test_flathub_manifest_needs_a_full_commit(tmp_path):
    import json
    path = tmp_path / "m.json"
    path.write_text(json.dumps({"modules": [
        {"name": "app", "sources": [{"type": "dir", "path": "."}]}]}))
    assert release.main(["flathub-manifest", str(path), "--url", "u",
                         "--tag", "v1", "--commit", "abc1234"]) == 1


def test_flathub_manifest_not_applicable_without_dir_source(tmp_path):
    import json
    path = tmp_path / "m.json"
    path.write_text(json.dumps({"modules": [
        {"name": "app", "sources": [{"type": "file", "path": "app.py"}]}]}))
    assert release.main(["flathub-manifest", str(path), "--url", "u", "--tag",
                         "v1", "--commit", "0" * 40]) == 3


def test_a_failed_screenshot_is_taken_again(capsys):
    calls = []

    def run(args, check):
        calls.append(args)
        if len(calls) < 3:
            raise subprocess.CalledProcessError(1, args)

    assert release_screenshots.run_shot(["shot"], run=run) == 3
    assert "attempt 2 of 3" in capsys.readouterr().out


def test_a_screenshot_that_keeps_failing_fails_the_build():
    def run(args, check):
        raise subprocess.CalledProcessError(1, args)

    with pytest.raises(subprocess.CalledProcessError):
        release_screenshots.run_shot(["shot"], run=run)


def test_quick_takes_each_shot_once(tmp_path, monkeypatch):
    (tmp_path / "release.toml").write_text(
        'metainfo = "m.xml"\n[[screenshots.shot]]\nname = "main"\ncaption = "Main"\n'
        '[[screenshots.shot]]\nname = "other"\ncaption = "Other"\n')
    config = release.Config(tmp_path)
    monkeypatch.setattr(release_screenshots, "run_shot", lambda args: 1)
    out = tmp_path / "shots"
    names = [p.name for p in release.take_screenshots(config, out, ["app"])]
    assert len(names) == 8 and "other-desktop-dark.png" in names
    quick = [p.name for p in release.take_screenshots(config, out, ["app"], quick=True)]
    assert quick == ["main-phone-light.png", "other-phone-light.png"]


def test_quick_cannot_check_the_metainfo(tmp_path):
    (tmp_path / "release.toml").write_text(
        'metainfo = "m.xml"\n[[screenshots.shot]]\nname = "main"\ncaption = "Main"\n')
    assert release.main(["--root", str(tmp_path), "screenshots", "--out", str(tmp_path / "o"),
                         "--quick", "--check-metainfo", "m.xml", "--", "app"]) == 1
