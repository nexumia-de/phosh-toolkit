"""The user's space limit shared by the running downloads (phosh-toolkit
docs/downloads.md). Thread-safe. No GTK."""
import os
import threading

from phosh_toolkit import download_storage as storage


class Budget:
    """Counts the bytes below the download root for every worker of a
    Downloader: what `used()` counted at the last start, plus what each
    running part grew since, plus what each running job still expects
    (its `size` or `estimate` minus its part). A job only starts if its
    own remaining bytes fit beside the others' (claim()), and every chunk
    is checked against the same count (room()), so concurrent workers
    together never pass `limit`."""

    def __init__(self, used):
        self._used = used           # () -> bytes below the root
        self._lock = threading.Lock()
        self._base = 0              # used() at the last claim()
        self._claims = {}           # key -> _Claim

    def claim(self, key, part, total, need, free, limit, reserve):
        """Start a job: `part` its part file, `total` the bytes its file
        will have (None: unknown), `need` the bytes it still has to
        fetch (None: unknown). Returns the bytes missing (0: claimed;
        then release() must follow)."""
        with self._lock:
            # Parts first: what they grow during the count is counted
            # twice, never missed.
            for claim in self._claims.values():
                claim.seen = _size(claim.part)
            self._base = self._used()
            short = storage.missing(need, self._base + self._pending(key),
                                    free, limit, reserve)
            if not short:
                self._claims[key] = _Claim(part, total, _size(part))
            return short

    def room(self, key, free, limit, reserve):
        """Bytes job `key` may still write (see download_storage.room)."""
        with self._lock:
            return storage.room(self._estimate() + self._pending(key),
                                free, limit, reserve)

    def release(self, key, published=0):
        """The job ended; `published`: bytes of the file it finished
        (its part is gone then), 0 if it failed or was removed."""
        with self._lock:
            claim = self._claims.pop(key, None)
            if claim is not None:
                self._base += _size(claim.part) - claim.seen + published

    def _estimate(self):
        return self._base + sum(_size(c.part) - c.seen
                                for c in self._claims.values())

    def _pending(self, key):
        """Bytes the other running jobs still expect to write."""
        return sum(max(c.total - _size(c.part), 0)
                   for k, c in self._claims.items()
                   if k != key and c.total is not None)


class _Claim:
    __slots__ = ("part", "total", "seen")

    def __init__(self, part, total, seen):
        self.part = part
        self.total = total
        self.seen = seen        # part size when _base was counted


def _size(path):
    try:
        return os.lstat(path).st_size
    except OSError:
        return 0
