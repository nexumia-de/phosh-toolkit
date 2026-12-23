"""The user's space limit shared by the running downloads (phosh-toolkit
docs/downloads.md). Thread-safe. No GTK."""
import os
import threading

from phosh_toolkit import download_storage as storage

# Counts made before a job is refused for bytes that may be counted
# twice. The other jobs wait meanwhile, so the second is exact unless a
# chunk was still being written.
RECOUNTS = 3


class Budget:
    """Counts the bytes below the download root for every worker of a
    Downloader: what `used()` counted at the last start, plus what each
    running part grew since, plus what each running job still expects
    (its `size` or `estimate` minus its part). A job only starts if its
    own remaining bytes fit beside the others' (claim()), and every chunk
    is checked against the same count (room()), so concurrent workers
    together never pass `limit`.

    What a part grows during a count is counted twice (in `used()` and
    as growth), never missed. Where that alone would refuse a job, it is
    counted again while the other jobs wait in room() (_settle()).

    `used()` is the app's and may take the engine's lock
    (Downloader.jobs()), which the engine holds while it calls
    release(): it is never called with `_lock` held."""

    def __init__(self, used):
        self._used = used           # () -> bytes below the root
        self._counting = threading.Lock()   # one count at a time
        self._writing = threading.Event()   # cleared: room() waits
        self._writing.set()
        self._lock = threading.Lock()       # the fields below
        self._base = 0              # used() at the last count
        self._twice = 0             # at most so much of it counts twice
        self._claims = {}           # key -> _Claim

    def claim(self, key, part, total, need, free, limit, reserve):
        """Start a job: `part` its part file, `total` the bytes its file
        will have (None: unknown), `need` the bytes it still has to
        fetch (None: unknown). Returns the bytes missing (0: claimed;
        then release() must follow)."""
        def missing(used):
            return storage.missing(need, used, free, limit, reserve)

        with self._counting:
            self._count()
            self._settle(key, missing)
            with self._lock:
                short = missing(self._taken(key))
                if not short:
                    self._claims[key] = _Claim(part, total, _size(part))
                return short

    def room(self, key, free, limit, reserve, needed=None):
        """Bytes job `key` may still write (see download_storage.room);
        `needed`: what it is about to write (None: unknown). fetch()
        asks after a restart removed the part and before the first new
        byte, so a count sees the restart even if the part has outgrown
        its old size by the end of the count. Waits while another job's
        bytes are counted again; never call it with the engine's lock."""
        def refused(used):
            left = storage.room(used, free, limit, reserve)
            return left <= 0 or (needed is not None and needed > left)

        self._writing.wait()
        with self._lock:
            claim = self._claims.get(key)
            if claim is not None:
                claim.last = _size(claim.part)
                claim.low = min(claim.low, claim.last)
                claim.gone = False      # a restart, not published
        if self._doubtful(key, refused):
            with self._counting:
                self._settle(key, refused)
        with self._lock:
            return storage.room(self._taken(key),
                                free, limit, reserve)

    def _count(self):
        """Set `_base` from used(). Call with `_counting` held."""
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
                now = {k: _size(c.part) for k, c in self._claims.items()}
                if any(min(c.low, now[k]) < seen[k]
                       for k, c in self._claims.items()):
                    # A restart removed a part meanwhile (or the job
                    # published it): the count may miss bytes that
                    # `seen` still holds. A job restarts before its
                    # first byte only, so this ends as well.
                    continue
                for k, claim in self._claims.items():
                    claim.seen = seen[k]
                self._base = base
                self._twice = sum(now[k] - seen[k] for k in seen)
                return

    def _settle(self, key, refused):
        """Count again while only bytes that may be counted twice refuse
        job `key`; the others write nothing meanwhile. Call with
        `_counting` held."""
        self._writing.clear()
        try:
            for _ in range(RECOUNTS):
                if not self._doubtful(key, refused):
                    return
                self._count()
        finally:
            self._writing.set()

    def _doubtful(self, key, refused):
        """`refused(used)`: is the job refused with so many bytes used?
        True if it is, but not without what may be counted twice."""
        with self._lock:
            used = self._taken(key)
            return bool(self._twice and refused(used)
                        and not refused(used - self._twice))

    def release(self, key, published=0):
        """The job ended; `published`: bytes of the file it finished
        (its part is gone then), 0 if it failed or was removed."""
        with self._lock:
            claim = self._claims.pop(key, None)
            if claim is not None:
                if claim.gone:
                    published = 0       # the last count saw the file
                self._base += _size(claim.part) - claim.seen + published

    def _taken(self, key):
        """Bytes used, plus what the running jobs other than `key` still
        expect to write. Each part is read once: a chunk written between
        two readings would be in neither sum."""
        taken = self._base
        for k, claim in self._claims.items():
            size = _size(claim.part)
            taken += size - claim.seen
            if k != key and claim.total is not None:
                taken += max(claim.total - size, 0)
        return taken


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
