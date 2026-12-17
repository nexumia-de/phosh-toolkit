"""The model of a list of media folders the user chose (phosh-toolkit
docs/folders.md): a default XDG folder that can be switched off, folders
added through the file chooser portal, saved as plain paths. No GTK."""
import os
from dataclasses import dataclass

from gi.repository import GLib

# Names an app passes for its default folder.
DEFAULTS = {"MUSIC": GLib.UserDirectory.DIRECTORY_MUSIC,
            "VIDEOS": GLib.UserDirectory.DIRECTORY_VIDEOS,
            "PICTURES": GLib.UserDirectory.DIRECTORY_PICTURES,
            "DOWNLOAD": GLib.UserDirectory.DIRECTORY_DOWNLOAD,
            "DOCUMENTS": GLib.UserDirectory.DIRECTORY_DOCUMENTS}


def default_path(name):
    """The user's XDG folder `name` ("MUSIC", "VIDEOS", …), or None when
    the system has none."""
    path = GLib.get_user_special_dir(DEFAULTS[name])
    return os.path.normpath(path) if path else None


def is_missing(path):
    """True when `path` is not a folder now: a card that was taken out,
    a portal grant that was revoked. The folder stays in the list."""
    return not os.path.isdir(path)


def label(path):
    """What to call a folder: its name; a document portal path
    (/run/user/<uid>/doc/<id>/<name>) ends in the real name too."""
    return os.path.basename(os.path.normpath(path)) or path


@dataclass
class Folder:
    path: str
    default: bool = False
    enabled: bool = True

    @property
    def name(self):
        return label(self.path)

    @property
    def missing(self):
        return is_missing(self.path)


class FolderList:
    """`default` is an XDG name (DEFAULTS) or None. The default folder
    is listed first, can be switched off but not removed. `paths` are the
    added folders, `default_on` the switch: both saved by the app in its
    settings (`paths` and `default_on` are all there is to keep). Paths
    are kept as given: a portal path (/run/user/…/doc/…) stays valid
    after a restart, so it is never resolved to another one."""

    def __init__(self, paths=(), default=None, default_on=True):
        self.default_path = default_path(default) if default else None
        self.default_on = bool(default_on)
        self.paths = []
        for path in paths:
            self.add(path)

    def folders(self):
        """Every folder in the order shown, the default first."""
        listed = []
        if self.default_path:
            listed.append(Folder(self.default_path, True, self.default_on))
        listed += [Folder(path) for path in self.paths]
        return listed

    def active(self):
        """The paths to scan: switched on and there now."""
        return [f.path for f in self.folders()
                if f.enabled and not f.missing]

    def add(self, path):
        """Add a folder; False if it is listed already (also as the
        default) or `path` is empty."""
        path = os.path.normpath(path) if path else ""
        if not path or path == self.default_path or path in self.paths:
            return False
        self.paths.append(path)
        return True

    def remove(self, path):
        """Remove an added folder; its index for restore(), or None (not
        an added folder: the default is only switched off)."""
        if path not in self.paths:
            return None
        index = self.paths.index(path)
        del self.paths[index]
        return index

    def restore(self, path, index):
        """Undo remove()."""
        if path not in self.paths and path != self.default_path:
            self.paths.insert(min(index, len(self.paths)), path)

    def set_default_on(self, on):
        self.default_on = bool(on)
