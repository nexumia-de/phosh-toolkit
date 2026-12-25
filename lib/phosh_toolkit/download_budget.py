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

    A part that is gone means a restart, which needs the job's whole
    room again, unless the job said publishing() before: then its bytes
    are the target's and it expects no more, also until release().

    `used()` is the app's and may take the engine's lock
    (Downloader.jobs()), which the engine holds while it calls
    release(): it is never called with `_lock` held. It must count a
    published file from the moment it has its name, not from DONE."""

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
                claim.low = min(claim.low, _size(claim.part))
        if self._doubtful(key, refused):
            with self._counting:
                self._settle(key, refused)
        with self._lock:
            return storage.room(self._taken(key),
                                free, limit, reserve)

    def publishing(self, key, target):
        """Job `key` is complete and its part becomes `target` next.
        Call it before the rename."""
        with self._lock:
            claim = self._claims.get(key)
            if claim is not None:
                claim.target = target

    def _count(self):
        """Set `_base` from used(). Call with `_counting` held."""
        while True:
            # Parts first: what they grow during the count is counted
            # twice, never missed.
            with self._lock:
                parts, seen = {}, {}
                for k, claim in self._claims.items():
                    parts[k] = claim.low = _size(claim.part)
                    seen[k] = claim.size()
            base = self._used()
            with self._lock:
                if self._claims.keys() != seen.keys():
                    # A job ended meanwhile: its file may be missed or
                    # counted twice. No job starts during a count, so
                    # this repeats at most once per running job.
                    continue
                now = {k: c.size() for k, c in self._claims.items()}
                if any(min(c.low, _size(c.part)) < parts[k]
                       for k, c in self._claims.items()):
                    # A restart removed a part meanwhile (or the job
                    # published it): the count may miss bytes that
                    # `seen` still holds. A job restarts before its
                    # first byte only and publishes once, so this ends
                    # as well.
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

    def release(self, key):
        """The job ended. What it leaves on the disk now, its part or
        its published file, stays counted: call it after a cancelled
        job's files were removed."""
        with self._lock:
            claim = self._claims.pop(key, None)
            if claim is not None:
                self._base += claim.size() - claim.seen

    def _taken(self, key):
        """Bytes used, plus what the running jobs other than `key` still
        expect to write. Each part is read once: a chunk written between
        two readings would be in neither sum."""
        taken = self._base
        for k, claim in self._claims.items():
            size = claim.size()
            taken += size - claim.seen
            if k != key and claim.total is not None and claim.target is None:
                taken += max(claim.total - size, 0)
        return taken


class _Claim:
    __slots__ = ("part", "target", "total", "seen", "low")

    def __init__(self, part, total, seen):
        self.part = part
        self.target = None      # set before the part is published there
        self.total = total
        self.seen = seen        # size() when _base was counted
        self.low = seen         # smallest part since the last count began

    def size(self):
        """Bytes the job has on the disk. The part is read first: once it
        is gone, the target is there."""
        size = _size(self.part)
        if not size and self.target is not None:
            size = _size(self.target)
        return size


def _size(path):
    try:
        return os.lstat(path).st_size
    except OSError:
        return 0
