"""Images from the server: cached on disk and as textures in memory."""
import hashlib
import logging
import os
import re
import shutil
import tempfile
import time
from collections import OrderedDict
from pathlib import Path

from gi.repository import Gdk, GLib

log = logging.getLogger("phosh_toolkit.images")

HASHED = re.compile(r"[0-9a-f]{64}")
# The temporary files of write_atomically() for a file_name() hash.
TEMPORARY = re.compile(r"\.[0-9a-f]{64}\..+\.tmp")
# Seconds since the last change after which a temporary file counts as
# left by a crash and no longer as being written.
WRITE_TIME = 600


class ImageCache:
    """`directory` holds the files (e.g. $XDG_CACHE_HOME/<app>/images);
    `call(fn, done)` runs fn in a worker and done(result, error) on the
    main loop (router.Router.call or tasks.run). At most `memory`
    textures stay in memory. On start, a worker removes the files of
    older versions from `directory` (see remove_old_files)."""

    def __init__(self, directory, call, memory=300):
        self.directory = Path(directory)
        self.call = call
        self.memory = memory
        self._cache = OrderedDict()
        self._waiting = {}
        self.call(lambda: remove_old_files(self.directory), _cleaned)

    def load(self, name, fetch, done):
        """done(Gdk.Texture or None) on the main loop. `name` is the file
        cache key and must change when the image does (include the
        server's tag or size); the file is named after its hash, so a
        name from the server never chooses the path. `fetch()` returns the image bytes and
        runs in a worker when the file is not cached."""
        if name in self._cache:
            self._cache.move_to_end(name)
            done(self._cache[name])
            return
        if name in self._waiting:
            self._waiting[name].append(done)
            return
        self._waiting[name] = [done]
        path = self.directory / file_name(name)

        def work():
            try:
                data = path.read_bytes()
            except OSError:
                return _decode(self._fetched(path, fetch))
            try:
                return _decode(data)
            except GLib.Error as e:
                # A cut-short write of an older version, or a damaged
                # file: drop it and fetch once more.
                log.info("image cache: %s unreadable (%s), fetching again",
                         path.name, e)
                _unlink(path)
                return _decode(self._fetched(path, fetch))

        def finished(texture, error):
            if error is not None:
                log.debug("image %s: %s", name, error)
                texture = None
            else:
                self._cache[name] = texture
                while len(self._cache) > self.memory:
                    self._cache.popitem(last=False)
            for callback in self._waiting.pop(name, []):
                callback(texture)

        self.call(work, finished)

    def _fetched(self, path, fetch):
        """fetch() and store the bytes at `path` (in a worker)."""
        data = fetch()
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            write_atomically(path, data)
        except OSError as e:
            log.info("image cache: %s", e)
        return data


def _decode(data):
    return Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))


def _unlink(path):
    try:
        path.unlink()
    except OSError as e:
        log.info("image cache: %s", e)


def write_atomically(path, data):
    """Write `data` to a temporary file next to `path` and rename it, so
    `path` is either missing or complete. A temporary file left by a
    crash goes with remove_old_files() once it is WRITE_TIME old."""
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp",
                               dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def file_name(name):
    """The cache file of `name`: a hash, never a path the server
    controls (no "..", "/" or absolute path)."""
    return hashlib.sha256(name.encode("utf-8")).hexdigest()


def remove_old_files(directory):
    """Delete every entry of `directory` whose name is not a file_name()
    hash: the files of versions that named them after the key, which are
    never read again. A temporary file changed in the last WRITE_TIME
    seconds stays: a fetch may be writing it right now. Subdirectories go
    with their contents; symbolic links are removed, never followed, so
    nothing outside `directory` is touched. Returns the number of entries
    removed."""
    try:
        entries = list(os.scandir(directory))
    except FileNotFoundError:
        return 0
    removed = 0
    for entry in entries:
        if HASHED.fullmatch(entry.name):
            continue
        try:
            if _being_written(entry):
                continue
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path)
            else:
                os.unlink(entry.path)
            removed += 1
        except OSError as e:
            log.info("image cache: %s", e)
    return removed


def _being_written(entry):
    return (TEMPORARY.fullmatch(entry.name) is not None
            and time.time() - entry.stat(follow_symlinks=False).st_mtime
            < WRITE_TIME)


def _cleaned(removed, error):
    if error is not None:
        log.info("image cache: %s", error)
    elif removed:
        log.info("image cache: removed %d old files", removed)
