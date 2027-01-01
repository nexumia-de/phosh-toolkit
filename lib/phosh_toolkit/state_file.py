"""One JSON file an app keeps its state in: read and written so that
neither a failed read nor a power cut loses what is in it (phosh-toolkit
docs/shared-connection.md#state-files-state_file). What the JSON means is
the caller's (settings.JsonStore, download_queue.Queue). No GTK."""
import json
import logging
import os
from pathlib import Path

log = logging.getLogger("phosh_toolkit.state_file")

# Files of this process that are there but could not be read. Not per
# StateFile, and a later load() that works does not take a file out: what
# the app goes on with, and saves, may still be the defaults it got first.
_unread = set()


class StateFile:
    """Not thread-safe. Files are readable by the user only (mode 600)."""

    def __init__(self, path):
        self.path = Path(path)
        self._key = os.path.abspath(path)   # in _unread

    def load(self, parse):
        """parse(data) of the file's JSON; None when there is none to
        use. `parse` raises ValueError for JSON of the wrong shape.

        A broken file is renamed to .bad, for a bug report. One that
        could not be read (a bad block, no permission) may be fine: it
        stays, and the next save() in this process, of any StateFile with
        this path, sets it aside as .unread."""
        try:
            return parse(json.loads(self.path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except OSError as e:
            _unread.add(self._key)
            log.warning("%s not read: %s", self.path.name, e.strerror)
        except ValueError:
            log.warning("%s is broken", self.path.name)
            try:
                self.path.replace(self.path.with_suffix(".bad"))
            except OSError as e:
                log.warning("%s not renamed: %s", self.path.name, e.strerror)
        return None

    def save(self, data):
        """Write `data` as JSON; raises OSError, and then the file is as
        it was. The new file is on the disk before it takes the name:
        after a power cut there is the old one or the new one, never an
        empty one."""
        text = json.dumps(data, indent=1)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            # A .tmp left behind by an older version keeps its mode.
            os.fchmod(fd, 0o600)
            f.write(text)
            f.flush()
            os.fsync(fd)
        if self._key in _unread:
            self._set_aside()
        tmp.replace(self.path)

    def _set_aside(self):
        kept = self.path.with_suffix(".unread")
        try:
            self.path.replace(kept)
            log.warning("%s kept as %s", self.path.name, kept.name)
        except FileNotFoundError:
            pass
        _unread.discard(self._key)
