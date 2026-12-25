"""One attempt at a queued download: is the folder there, is the file
there already, is there room, then fetch it; and what kind of failure an
error is (phosh-toolkit docs/downloads.md). Called by the workers of
downloads.Downloader, which owns the queue and records the outcome.
No GTK."""
import errno
import os
import time
from dataclasses import replace

from phosh_toolkit import download_fetch as fetching
from phosh_toolkit import download_storage as storage
from phosh_toolkit.download_fetch import EXISTS, SPACE, DownloadError
from phosh_toolkit.http import NETWORK, HttpError

# DownloadError/Job.error kinds besides those of download_fetch and http.
TARGET = "target"
FOLDER = "folder"   # the download folder is gone or read-only: blocked
FILE = "file"
ERROR = "error"
# Seconds between two progress notifications of a job.
PROGRESS_INTERVAL = 0.25


def run(engine, job, cancellable, lock, budget, tell):
    """Download `job`; the size of the finished file. Raises what went
    wrong (see classify()).

    `engine` is the Downloader: its `root`, `external`, `limit`,
    `reserve`, `open_request` and `queue` are read when they are needed,
    the app may change the limit during a download. `lock` guards the
    queue, `budget` is the download_budget.Budget the running jobs share
    (the caller releases the job's claim), `tell(job)` passes on a copy
    of the job with its progress; it is called without the lock."""
    problem = root_problem(engine)
    if problem:
        raise DownloadError(FOLDER, problem)
    target = storage.resolve(engine.root, job.target)
    if engine.external:
        # A user folder: a file here is the engine's own only if the
        # job recorded that it published it (and the part is gone).
        if os.path.lexists(target):
            if _is_published(engine, job, target, lock):
                return target.stat().st_size
            raise DownloadError(EXISTS, f"{target.name} exists already")
    elif target.is_file() and job.size in (None, target.stat().st_size):
        fetching.discard(target)        # an older attempt's leftovers
        return target.stat().st_size    # there from an earlier run
    part = fetching.part_path(target)
    have = part.stat().st_size if part.is_file() else 0
    total = job.size if job.size is not None else job.estimate
    # The other running jobs' remaining bytes count as used, so two
    # workers never start into the same room.
    short = budget.claim(
        job.id, part, total,
        None if total is None else max(total - have, 0),
        storage.free(engine.root), engine.limit, engine.reserve)
    if short:
        raise DownloadError(SPACE, "Not enough space for this download",
                            short)
    last = [0.0]

    def room(needed):
        # The parts as they are now (not `have` or the job's `done`:
        # fetch() may have removed it, a restart), this job's and the
        # others', plus what the others still expect.
        return budget.room(job.id, storage.free(engine.root),
                           engine.limit, engine.reserve, needed)

    def progress(done, total):
        with lock:
            current = engine.queue.get(job.id)
            if current is None:
                return
            current.done, current.total = done, total
            now = time.monotonic()
            if now - last[0] < PROGRESS_INTERVAL:
                return
            last[0] = now
            copy = replace(current)
        tell(copy)

    def open_request(headers, cancellable=None):
        return fetching.call(engine.open_request, cancellable, job, headers)

    def publishing():
        if engine.external:
            # Saved before the part is published: a file at the target
            # after a crash here is the engine's own.
            with lock:
                current = engine.queue.get(job.id)
                if current is not None and not current.published:
                    current.published = True
                    engine.queue.save()
        budget.publishing(job.id, target)

    return fetching.fetch(open_request, target, cancellable, progress,
                          job.size, job.resumable, room,
                          overwrite=not engine.external,
                          publishing=publishing)


def _is_published(engine, job, target, lock):
    with lock:
        current = engine.queue.get(job.id)
    return (current is not None and current.published
            and target.is_file() and not target.is_symlink()
            and not fetching.part_path(target).exists()
            and job.size in (None, target.stat().st_size))


def part_size(root, job):
    """Bytes the job's unfinished part holds now."""
    try:
        return fetching.part_path(
            storage.resolve(root, job.target)).lstat().st_size
    except (ValueError, OSError):
        return 0


def root_problem(engine):
    """Why nothing can be saved in the engine's root now, or None."""
    if engine.external or engine.root.exists():
        return storage.root_problem(engine.root)
    return None     # the app's own directory is made on first use


def classify(error):
    """(kind, retry, missing bytes) for a failure that does not stop
    the queue."""
    if isinstance(error, DownloadError):
        return error.kind, error.kind not in (SPACE, EXISTS), error.missing
    if isinstance(error, HttpError):
        # The server may recover from 5xx, 408 and 429; another 4xx
        # (not found, not allowed) stays what it is.
        again = error.kind == NETWORK or error.status >= 500 or \
            error.status in (408, 429)
        return error.kind, again, 0
    if isinstance(error, ValueError):
        return TARGET, False, 0
    if isinstance(error, OSError):
        full = error.errno in (errno.ENOSPC, errno.EDQUOT)
        return (SPACE if full else FILE), False, 0
    return ERROR, False, 0
