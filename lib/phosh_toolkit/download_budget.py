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
    together never pass `limit`.

    `used()` is the app's and may take the engine's lock
    (Downloader.jobs()), which the engine holds while it calls
    release(): it is never called with `_lock` held."""

    def __init__(self, used):
        self._used = used           # () -> bytes below the root
        self._counting = threading.Lock()   # one claim() at a time
        self._lock = threading.Lock()       # the fields below
        self._base = 0              # used() at the last claim()
        self._claims = {}           # key -> _Claim

    def claim(self, key, part, total, need, free, limit, reserve):
        """Start a job: `part` its part file, `total` the bytes its file
        will have (None: unknown), `need` the bytes it still has to
        fetch (None: unknown). Returns the bytes missing (0: claimed;
        then release() must follow)."""
        with self._counting:
            while True:
                # Parts first: what they grow during the count is counted
                # twice, never missed.
                with self._lock:
                    seen = {}
                    for k, claim in self._claims.items():
                        seen[k] = claim.low = _size(claim.part)
                        claim.gone = seen[k] < claim.last
                        claim.last = max(claim.last, seen[k])
                base = self._used()
                with self._lock:
                    if self._claims.keys() != seen.keys():
                        # A job ended meanwhile: its file may be missed or
                        # counted twice. No job starts during a count, so
                        # this repeats at most once per running job.
                        continue
                    if any(min(c.low, _size(c.part)) < seen[k]
                           for k, c in self._claims.items()):
                        # A restart removed a part meanwhile (or the job
                        # published it): the count may miss bytes that
                        # `seen` still holds. A job restarts before its
                        # first byte only, so this ends as well.
                        continue
                    for k, claim in self._claims.items():
                        claim.seen = seen[k]
                    self._base = base
                    short = storage.missing(need, base + self._pending(key),
                                            free, limit, reserve)
                    if not short:
                        self._claims[key] = _Claim(part, total, _size(part))
                    return short

    def room(self, key, free, limit, reserve):
        """Bytes job `key` may still write (see download_storage.room).
        fetch() asks after a restart removed the part and before the
        first new byte, so a count sees the restart even if the part
        has outgrown its old size by the end of the count."""
        with self._lock:
            claim = self._claims.get(key)
            if claim is not None:
                claim.last = _size(claim.part)
                claim.low = min(claim.low, claim.last)
                claim.gone = False      # a restart, not published
            return storage.room(self._estimate() + self._pending(key),
                                free, limit, reserve)

    def release(self, key, published=0):
        """The job ended; `published`: bytes of the file it finished
        (its part is gone then), 0 if it failed or was removed."""
        with self._lock:
            claim = self._claims.pop(key, None)
            if claim is not None:
                if claim.gone:
                    published = 0       # the last count saw the file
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
    __slots__ = ("part", "total", "seen", "low", "last", "gone")

    def __init__(self, part, total, seen):
        self.part = part
        self.total = total
        self.seen = seen        # part size when _base was counted
        self.low = seen         # smallest size since the last count began
        self.last = seen        # size when the job last asked for room
        self.gone = False       # the part had vanished before that count


def _size(path):
    try:
        return os.lstat(path).st_size
    except OSError:
        return 0
