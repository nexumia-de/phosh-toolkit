"""An app's files: XDG directories and a JSON file holding one dataclass
(the account). No GTK."""
import os
from dataclasses import asdict
from pathlib import Path

from phosh_toolkit.state_file import StateFile

_XDG = {"config": ("XDG_CONFIG_HOME", ".config"),
        "data": ("XDG_DATA_HOME", ".local/share"),
        "cache": ("XDG_CACHE_HOME", ".cache")}


def app_dir(kind, app):
    """$XDG_<KIND>_HOME/<app> for kind "config", "data" or "cache"; in the
    Flatpak these point into the app's own directory."""
    env, default = _XDG[kind]
    base = os.environ.get(env) or str(Path.home() / default)
    return Path(base) / app


class JsonStore:
    """Loads and saves a dataclass `cls` as {"version": …, "account": …}.
    Unknown keys are dropped; a broken file (not JSON, or JSON whose top
    level or "account" is not an object) is kept as .bad and a fresh
    object returned. So it is for a file that could not be read, which
    stays where it is until save() sets it aside as .unread. The file is
    readable by the user only (mode 600): it holds no secrets, but
    addresses and user names."""

    def __init__(self, path, cls, version=1):
        self._file = StateFile(path)
        self.path = self._file.path
        self.cls = cls
        self.version = version

    def load(self):
        try:
            # Files of versions that wrote with the default umask.
            os.chmod(self.path, 0o600)
        except OSError:
            pass
        known = self.cls.__dataclass_fields__
        account = self._file.load(_account) or {}
        return self.cls(**{k: v for k, v in account.items() if k in known})

    def save(self, obj):
        """Raises OSError when the file cannot be written."""
        self._file.save({"version": self.version, "account": asdict(obj)})


def _account(data):
    account = data.get("account", {}) if isinstance(data, dict) else None
    if not isinstance(account, dict):
        # Valid JSON, but not a file JsonStore wrote ([], null, 1, …).
        raise ValueError("not an account file")
    return account
