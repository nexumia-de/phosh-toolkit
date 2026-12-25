"""Release notes from the installed AppStream metainfo: the same text
GNOME Software shows. The release workflow writes the <release> elements
(docs/releases.md); this only reads them, for "What's New" in the About
dialog (add_to()) and for whats_new, which shows what an update brought.
No GTK, except that add_to() takes an AdwAboutDialog."""
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from gi.repository import GLib

# Entries of a release that are shown at once; release.py lists features
# first, then improvements, then fixes.
HIGHLIGHTS = 3
# What release.py writes for a release without changelog fragments.
NO_CHANGES = "No user-facing changes."


def find(app_id, source=None):
    """Path of the installed metainfo of `app_id` (the nightly app passes
    its own id, <app id>.Devel); else `source`, the file in the source
    tree for a run without installation; else None."""
    for directory in GLib.get_system_data_dirs():
        path = Path(directory) / "metainfo" / f"{app_id}.metainfo.xml"
        if path.is_file():
            return path
    if source is not None and Path(source).is_file():
        return Path(source)
    return None


def newest(path):
    """(version, description markup) of the newest release in the
    metainfo at `path`, or None. The markup is AppStream's (<p>, <ul>,
    <li>, …), which AdwAboutDialog takes as it is."""
    if path is None:
        return None
    try:
        release = ET.parse(path).getroot().find("releases/release")
    except (OSError, ET.ParseError):
        return None
    if release is None:
        return None
    description = release.find("description")
    if description is None:
        return None
    markup = "".join(ET.tostring(e, encoding="unicode") for e in description)
    markup = " ".join(markup.split())
    if not markup:
        return None
    return release.get("version") or "", markup


def add_to(dialog, app_id, source=None):
    """Fill "What's New" of an AdwAboutDialog from the metainfo of
    `app_id`. Returns whether there were notes."""
    notes = newest(find(app_id, source))
    if notes is None:
        return False
    version, markup = notes
    if version:
        dialog.set_release_notes_version(version)
    dialog.set_release_notes(markup)
    return True


@dataclass(frozen=True)
class Release:
    """One <release> with notes. `entries` are plain text."""
    version: str
    date: str
    entries: tuple
    development: bool = False

    @property
    def highlights(self):
        return self.entries[:HIGHLIGHTS]

    @property
    def rest(self):
        return self.entries[HIGHLIGHTS:]

    @property
    def brings_features(self):
        """A feature raises the minor version, which makes the patch
        number 0; anything else raises the patch number (release.py)."""
        return version_key(self.version)[2] == 0

    @property
    def name(self):
        """The version for people: "1.4", "1.4.2", "Nightly 1.5"."""
        number = ".".join(map(str, version_key(self.version)[:3]))
        number = number.removesuffix(".0")
        return f"Nightly {number}" if self.development else number


def version_key(version):
    """Sort key (major, minor, patch, final): 1.4.0~dev.… comes before
    1.4.0. Text that is no version sorts first."""
    match = re.match(r"\d+(?:\.\d+)*", version)
    numbers = [int(n) for n in match[0].split(".")] if match else []
    return (*(numbers + [0, 0, 0])[:3], "~" not in version)


def releases(path):
    """The releases in the metainfo at `path` that have notes, newest
    first as in the file; [] when it cannot be read."""
    if path is None:
        return []
    try:
        elements = ET.parse(path).getroot().findall("releases/release")
    except (OSError, ET.ParseError):
        return []
    found = []
    for element in elements:
        texts = (" ".join("".join(e.itertext()).split())
                 for e in element.iterfind("description//*")
                 if e.tag in ("p", "li"))
        entries = tuple(t for t in texts if t and t != NO_CHANGES)
        if entries:
            found.append(Release(element.get("version") or "",
                                 element.get("date") or "", entries,
                                 element.get("type") == "development"))
    return found


def new_since(found, version, entries=()):
    """Those of the releases `found` the user has not had yet, who last
    ran `version`. A development release (nightly app) has another version
    in every build, so it is new when it has an entry that is not in
    `entries`, those of the development release seen last."""
    last = version_key(version)
    return [r for r in found
            if (not set(r.entries) <= set(entries) if r.development
                else version_key(r.version) > last)]


def worth_a_toast(new, entries=()):
    """Whether one of the `new` releases brings a feature and shows a
    highlight that is not in `entries` (as for new_since())."""
    return any(r.brings_features and not set(r.highlights) <= set(entries)
               for r in new)
