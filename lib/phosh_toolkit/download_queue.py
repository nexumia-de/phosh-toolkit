"""The list of files still to download, kept in a JSON file so it
survives a restart (phosh-toolkit docs/downloads.md). Pure bookkeeping:
no network, no threads, the clock is passed in. No GTK."""
import logging
import math
import random
import time
from dataclasses import MISSING, asdict, dataclass, fields, replace

from phosh_toolkit.state_file import StateFile

log = logging.getLogger("phosh_toolkit.downloads")

QUEUED = "queued"
RUNNING = "running"
PAUSED = "paused"    # by the user, until resume()
FAILED = "failed"    # until retry()
DONE = "done"        # only in the copy passed to the listener

VERSION = 1
# Attempts before a download waits for the user's Retry.
MAX_ATTEMPTS = 5
# Seconds a queued job waits at most, also when a server asks for more.
LONGEST_PAUSE = 3600


def backoff(attempts):
    """Seconds to wait after the `attempts`-th failure in a row."""
    return min(30 * 2 ** (max(attempts, 1) - 1), LONGEST_PAUSE)


def spread(seconds):
    """`seconds` and up to a tenth more: devices that failed together (the
    server restarted) do not all come back in the same second. Never
    less, a server may have asked for the pause."""
    return seconds * random.uniform(1, 1.1)


@dataclass
class Job:
    """`id` is the app's name for the file. `target` is its path below
    the downloads directory. `size` is the exact length if known (the
    download is checked against it), `estimate` a guess used only to
    see whether there is room. `resumable` False: a live conversion,
    which starts again after a break."""
    id: str
    target: str
    size: int | None = None
    estimate: int | None = None
    resumable: bool = True
    state: str = QUEUED
    attempts: int = 0
    retry_at: float = 0
    error: str = ""      # kind of the last failure
    message: str = ""    # its text, for the user
    missing: int = 0     # bytes of room missing (error "space")
    published: bool = False  # external root: the engine publishes the file
    done: int = 0        # bytes on disk; not saved, the part file knows
    total: int | None = None


_SAVED = ("id", "target", "size", "estimate", "resumable", "state",
          "attempts", "retry_at", "error", "message", "missing", "published")


def _entries(data):
    """The saved entries; ValueError for JSON that is no queue file."""
    if not isinstance(data, dict):
        raise ValueError("not a queue file")
    if data.get("version") != VERSION:
        return []
    if "jobs" not in data:
        raise ValueError("a queue file without jobs")
    return data["jobs"] if isinstance(data["jobs"], list) else []


def _repair(job):
    """Give a field of a loaded entry that cannot be what save() wrote
    its default: a worker that compares or counts with it would end."""
    for field in fields(job):
        if field.default is not MISSING and \
                not _fits(getattr(job, field.name), field.type):
            log.warning("queue entry: bad %s dropped", field.name)
            setattr(job, field.name, field.default)
    if job.state not in (QUEUED, PAUSED, FAILED):
        job.state = QUEUED      # it ran when the app was closed


def _fits(value, kind):
    """Whether save() can have written `value` for a field annotated
    with `kind`."""
    if isinstance(value, bool):     # for isinstance() an int too
        return kind is bool
    if isinstance(value, (int, float)):
        # Sizes, counts and times: finite and never negative. JSON also
        # has integers too large for a float, and so for any clock.
        try:
            if not math.isfinite(float(value)) or value < 0:
                return False
        except OverflowError:
            return False
        return kind is float or isinstance(value, kind)
    return isinstance(value, kind)


class Queue:
    """Not thread-safe: the caller (downloads.Downloader) holds a lock.

    `job_type` is the dataclass of the entries: Job, or another one with
    the same bookkeeping fields (state, attempts, retry_at, error,
    message, missing), an `id` and a `target`, and a tuple `SAVED` of
    the fields written to the file (upload_queue.UploadJob). It may
    raise TypeError in `__post_init__` for an entry that does not fit.
    Its fields with a default are annotated with plain types (`int`,
    `int | None`): a saved value of another type is not taken over."""

    def __init__(self, path, clock=time.time, backoff=backoff, job_type=None,
                 spread=spread):
        self._file = StateFile(path)
        self.path = self._file.path
        self.clock = clock
        self.backoff = backoff
        self.spread = spread
        self.job_type = job_type or Job
        self._saved = getattr(self.job_type, "SAVED", _SAVED)
        self._jobs = {}      # id -> Job, in the order they were added
        self._load()

    def _load(self):
        # A broken or unreadable file is kept (state_file) and the queue
        # starts empty; the app queues again what its own index misses.
        for entry in self._file.load(_entries) or []:
            try:
                job = self.job_type(**{k: entry[k] for k in self._saved
                                       if k in entry})
                if not isinstance(job.id, str) or \
                        not isinstance(job.target, str):
                    continue
            except (TypeError, KeyError):
                continue
            _repair(job)
            self._jobs[job.id] = job

    def save(self):
        """Write the file; False if that failed (a full disk). The
        queue then goes on in memory and is saved with its next change:
        a failed save must not end a worker."""
        jobs = [{k: v for k, v in asdict(job).items() if k in self._saved}
                for job in self._jobs.values()]
        try:
            self._file.save({"version": VERSION, "jobs": jobs})
        except OSError as e:
            log.warning("queue %s not saved: %s", self.path.name, e.strerror)
            return False
        return True

    def __len__(self):
        return len(self._jobs)

    def __contains__(self, job_id):
        return job_id in self._jobs

    def get(self, job_id):
        return self._jobs.get(job_id)

    def jobs(self):
        return list(self._jobs.values())

    def add(self, job):
        """Queue `job`; a job with that id that is already there stays
        as it is (False)."""
        return self.add_many([job])[0]

    def add_many(self, jobs):
        """Queue `jobs` in their order with one write of the file, which
        holds the whole queue; the answer of add() for each, in a list.
        Of two with the same id the first counts."""
        added = []
        for job in jobs:
            new = job.id not in self._jobs
            if new:
                self._jobs[job.id] = replace(job, state=QUEUED, attempts=0,
                                             retry_at=0, error="",
                                             message="", missing=0)
            added.append(new)
        if any(added):
            self.save()
        return added

    def remove(self, job_id):
        """Take a job out; the job, or None if there is none."""
        return self.remove_many([job_id])[0]

    def remove_many(self, job_ids):
        """Take out several jobs with one write of the file; the answer
        of remove() for each, in a list. The ids are read first: if that
        fails, every job stays."""
        job_ids = list(job_ids)
        removed = [self._jobs.pop(job_id, None) for job_id in job_ids]
        if any(job is not None for job in removed):
            self.save()
        return removed

    def clear(self):
        jobs = self.jobs()
        self._jobs.clear()
        self.save()
        return jobs

    def next(self, skip=()):
        """The first queued job whose waiting time is over, or None.
        Ids in `skip` are passed over."""
        now = self.clock()
        for job in self._jobs.values():
            if job.state == QUEUED and job.retry_at <= now \
                    and job.id not in skip:
                return job
        return None

    def wait(self):
        """Seconds until next() may have a job; None if nothing waits."""
        times = [job.retry_at for job in self._jobs.values()
                 if job.state == QUEUED]
        return max(0.0, min(times) - self.clock()) if times else None

    def start(self, job_id):
        job = self._jobs[job_id]
        job.state = RUNNING
        self.save()
        return job

    def requeue(self, job_id):
        """Back in line without counting a failure: the download was
        stopped from outside (network condition, shutdown)."""
        job = self._jobs.get(job_id)
        if job is not None and job.state == RUNNING:
            job.state = QUEUED
            self.save()

    def fail(self, job_id, kind, message, retry=True, missing=0,
             progressed=False, after=0):
        """Record a failure. With `retry` the job waits backoff(), or
        `after` seconds if the server asked for more (up to
        LONGEST_PAUSE), and a little longer (spread()); then it runs
        again, up to MAX_ATTEMPTS. Otherwise, and after that, it
        is FAILED until retry(). An attempt that `progressed` (it added
        bytes to the part) starts the count again: it is the first
        failure in a row."""
        job = self._jobs.get(job_id)
        if job is None:
            return None
        if progressed:
            job.attempts = 0
        job.attempts += 1
        job.error, job.message, job.missing = kind, message, missing
        if retry and job.attempts < MAX_ATTEMPTS:
            job.state = QUEUED
            pause = max(self.backoff(job.attempts),
                        min(after, LONGEST_PAUSE))
            job.retry_at = self.clock() + self.spread(pause)
        else:
            job.state = FAILED
        self.save()
        return job

    def pause(self, job_id):
        """Hold a queued or running job until retry(); False for any
        other."""
        return self.pause_many([job_id])[0]

    def pause_many(self, job_ids):
        """Pause several jobs with one write of the file; the answer of
        pause() for each, in a list. The ids are read first: if that
        fails, every job stays as it is."""
        paused = []
        for job in [self._jobs.get(job_id) for job_id in job_ids]:
            held = job is not None and job.state in (QUEUED, RUNNING)
            if held:
                job.state = PAUSED
            paused.append(held)
        if any(paused):
            self.save()
        return paused

    def retry(self, job_id=None):
        """Queue a paused or failed job again, at once (all of them
        without an id). Also ends the waiting time of a queued one.
        Returns the jobs that changed."""
        return self.retry_many(self._jobs if job_id is None else [job_id])

    def retry_many(self, job_ids):
        """retry() for several jobs with one write of the file. The ids
        are read first, as in pause_many()."""
        changed = []
        for job in [self._jobs.get(job_id) for job_id in job_ids]:
            if job is None or job.state == RUNNING:
                continue
            if job.state == QUEUED and not job.retry_at:
                continue
            job.state, job.attempts, job.retry_at = QUEUED, 0, 0
            job.error = job.message = ""
            job.missing = 0
            changed.append(job)
        if changed:
            self.save()
        return changed
