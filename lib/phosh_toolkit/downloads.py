"""Download files to the phone in the background: a saved queue, a few at
a time, continued after a break, retried with growing pauses, stopped
when the network condition or the room ends (phosh-toolkit
docs/downloads.md). The app says what to download and opens the
requests; this module never sees an address or credentials. No GTK."""
import logging
import threading
from dataclasses import replace
from pathlib import Path

from gi.repository import Gio

from phosh_toolkit import download_attempt as attempt
from phosh_toolkit import download_fetch as fetching
from phosh_toolkit import download_storage as storage
# FILE and TARGET are imported from here by users of the engine.
from phosh_toolkit.download_attempt import (  # noqa: F401
    ERROR,
    FILE,
    FOLDER,
    TARGET,
)
from phosh_toolkit.download_budget import Budget
from phosh_toolkit.download_fetch import CANCELLED, SIZE, DownloadError
from phosh_toolkit.download_queue import DONE, PAUSED, Job, Queue
from phosh_toolkit.http import (
    AUTH,
    CERTIFICATE_REQUIRED,
    PROXY_LOGIN,
    TLS,
    HttpError,
)

log = logging.getLogger("phosh_toolkit.downloads")

__all__ = ["Downloader", "Job"]

# Failures no retry helps with until the user did something (signed in,
# chose a certificate): they stop the whole queue, see Downloader.blocked.
BLOCKING = (AUTH, CERTIFICATE_REQUIRED, PROXY_LOGIN, TLS)


class Downloader:
    """`root` is the downloads directory; job targets are paths below it.

    `open_request(job, headers, cancellable=None)` makes the request for
    a job with these extra headers through the app's connection, already
    authenticated, and returns (status, headers, input stream) like
    http.Client.open(). It runs in a worker thread and may raise
    http.HttpError. Passing `cancellable` on to `open()` lets a stop,
    pause or cancel end a request that still waits for its headers; a
    function without that argument is called without it.

    `notify(job)` is called **from a worker or the calling thread**
    with a copy of a job that changed (state DONE when it is complete;
    it has then left the queue), or with None when `allowed` or
    `blocked` changed; apps pass it on with GLib.idle_add at
    priority=GLib.PRIORITY_DEFAULT (an idle source never runs while slow
    frames keep the window redrawing, see tasks.py).

    `state_dir` holds queue.json (default `root`): with a folder the
    user chose, `root` holds only media files. `external=True` marks
    such a root: a missing `root` (card removed) is never created but
    blocks the queue with kind FOLDER, as does one that cannot be
    written to; `resume()` tries again. `used()` (bytes the app's
    downloads take, default: everything below `root`) lets the app
    count only its own files in a folder that holds other things too.

    Nothing runs before start() and while `allowed` is false: the app
    sets it from download_network.allowed() and again on every network
    change. `limit` is the user's space limit in bytes (None: none)."""

    def __init__(self, root, open_request, notify=None, workers=1,
                 limit=None, reserve=storage.RESERVE, queue=None,
                 state_dir=None, external=False, used=None):
        self.root = Path(root)
        self.open_request = open_request
        self.notify = notify
        self.workers = workers
        self.limit = limit
        self.reserve = reserve
        self.external = external
        self._used = used
        self.queue = Queue(Path(state_dir or self.root) / "queue.json") \
            if queue is None else queue
        self._wake = threading.Condition(threading.RLock())
        self._allowed = False
        self._blocked = None
        self._stopped = True
        self._run = 0            # counts start(): which workers are current
        self._running = {}       # job id -> Gio.Cancellable
        self._cancelled = set()  # running jobs whose data is to go
        self._outdated = set()   # running jobs from before a resume()
        self._furthest = {}      # job id -> most bytes its part had
        self._threads = []
        # The space limit, shared by the running jobs (#129).
        self._budget = Budget(self.used)

    # -- state --------------------------------------------------------

    @property
    def allowed(self):
        return self._allowed

    @property
    def blocked(self):
        """The http.HttpError that stopped the queue (signed out,
        certificate, proxy login) or the DownloadError of kind FOLDER
        (download folder gone or read-only), or None. resume() clears
        it."""
        return self._blocked

    def jobs(self):
        with self._wake:
            return [replace(job) for job in self.queue.jobs()]

    def get(self, job_id):
        with self._wake:
            job = self.queue.get(job_id)
            return replace(job) if job is not None else None

    def used(self):
        """Bytes the downloads take on disk."""
        return self._used() if self._used else storage.used(self.root)

    # -- control ------------------------------------------------------

    def start(self):
        with self._wake:
            if not self._stopped:
                return
            self._stopped = False
            self._run += 1
            self._threads = [
                threading.Thread(target=self._work, args=(self._run,),
                                 daemon=True, name=f"download-{n}")
                for n in range(self.workers)]
        for thread in self._threads:
            thread.start()

    def stop(self, timeout=5):
        """Stop the workers; running downloads keep their part files
        and go on after the next start()."""
        with self._wake:
            self._stopped = True
            self._cancel_running()
            self._wake.notify_all()
            threads, self._threads = self._threads, []
        for thread in threads:
            thread.join(timeout)

    def set_allowed(self, allowed):
        with self._wake:
            if allowed == self._allowed:
                return
            self._allowed = allowed
            if not allowed:
                self._cancel_running()
            self._wake.notify_all()
        self._tell(None)

    def add(self, job):
        """Queue a Job; False if one with its id is queued already."""
        return self.add_many([job])[0]

    def add_many(self, jobs):
        """Queue several Jobs with one write of the queue file: use it
        for an album or a library, add() writes the file every time.
        Returns the answer of add() for each, in a list. A target add()
        refuses raises ValueError here too, and then none is queued."""
        jobs = list(jobs)
        for job in jobs:
            storage.resolve(self.root, job.target)
        with self._wake:
            added = self.queue.add_many(jobs)
            for job, new in zip(jobs, added):
                if new:
                    self._furthest.pop(job.id, None)
            self._wake.notify_all()
        self._tell_current(job.id for job, new in zip(jobs, added) if new)
        return added

    def cancel(self, job_id):
        """Take a job out of the queue and delete what it downloaded so
        far. A finished file is the app's to delete."""
        return self.cancel_many([job_id])[0]

    def cancel_many(self, job_ids):
        """Cancel several jobs with one write of the queue file: use it
        for an album or a playlist, cancel() writes the file every time.
        Returns the answer of cancel() for each, in a list."""
        with self._wake:
            removed = self.queue.remove_many(job_ids)
            self._drop(job for job in removed if job is not None)
        return [job is not None for job in removed]

    def cancel_all(self):
        with self._wake:
            self._drop(self.queue.clear())
        self._tell(None)

    def pause(self, job_id):
        """Hold a job until resume(); its part file stays."""
        return self.pause_many([job_id])[0]

    def pause_many(self, job_ids):
        """Pause several jobs with one write of the queue file: use it
        for an album or a playlist, pause() writes the file every time.
        Returns the answer of pause() for each, in a list."""
        job_ids = list(job_ids)
        with self._wake:
            paused = self.queue.pause_many(job_ids)
            changed = [job_id for job_id, held in zip(job_ids, paused)
                       if held]
            for job_id in changed:
                if job_id in self._running:
                    self._running[job_id].cancel()
        self._tell_current(changed)
        return paused

    def resume(self, job_id=None):
        """Run a paused or failed job again (all without an id) and
        clear `blocked`: the user signed in again, or asks to retry."""
        self._resume(lambda: self.queue.retry(job_id))

    def resume_many(self, job_ids):
        """Resume several jobs with one write of the queue file: use it
        for an album or a playlist, resume(id) writes the file every
        time. An empty list does nothing; it also leaves `blocked`."""
        job_ids = list(job_ids)
        if job_ids:
            self._resume(lambda: self.queue.retry_many(job_ids))

    def _resume(self, retry):
        with self._wake:
            unblocked = self._blocked is not None
            self._blocked = None
            # What these attempts ran into may be solved: they must not
            # block the queue again.
            self._outdated.update(self._running)
            changed = [job.id for job in retry()]
            self._wake.notify_all()
        self._tell_current(changed)
        if unblocked:
            self._tell(None)

    # -- workers ------------------------------------------------------

    def _cancel_running(self):
        for cancellable in self._running.values():
            cancellable.cancel()

    def _drop(self, jobs):
        """Stop jobs that left the queue and delete their parts; the
        worker does that for a running one."""
        for job in jobs:
            if job.id in self._running:
                self._cancelled.add(job.id)
                self._running[job.id].cancel()
            else:
                self._discard(job)

    def _discard(self, job):
        job.published = False   # the part is gone: nothing of ours left
        try:
            fetching.discard(storage.resolve(self.root, job.target))
        except (ValueError, OSError):
            pass

    def _tell(self, job):
        if self.notify is None:
            return
        try:
            self.notify(job)
        except Exception:   # a listener's bug must not end a worker
            log.exception("download listener failed")

    def _tell_current(self, job_ids):
        """Tell the listener how these jobs are now. A worker may have
        finished one by now and said so itself: that one is left out."""
        for job_id in job_ids:
            current = self.get(job_id)
            if current is not None:
                self._tell(current)

    def _take(self):
        """The next job to run, marked as running; None to wait."""
        if self._stopped or not self._allowed or self._blocked is not None:
            return None
        job = self.queue.next(skip=self._running)
        if job is None:
            return None
        self.queue.start(job.id)
        self._running[job.id] = Gio.Cancellable()
        return replace(job)

    def _pause_length(self):
        if not self._allowed or self._blocked is not None:
            return None
        wait = self.queue.wait()
        # Another worker may hold the only due job.
        return None if wait is None else max(wait, 0.05)

    def _work(self, run):
        while True:
            with self._wake:
                while True:
                    # A worker that outlived stop() (stuck in a request)
                    # ends here, also after the next start().
                    if self._stopped or run != self._run:
                        return
                    job = self._take()
                    if job is not None:
                        break
                    self._wake.wait(self._pause_length())
                cancellable = self._running[job.id]
            self._tell(job)
            # Progress is a part that got further than it ever was: a
            # server that ignores Range starts it again every time.
            with self._wake:
                before = max(attempt.part_size(self.root, job),
                             self._furthest.get(job.id, 0))
            try:
                result = attempt.run(self, job, cancellable, self._wake,
                                     self._budget, self._tell)
            except Exception as error:
                result = error
            after = attempt.part_size(self.root, job)
            grew = job.resumable and after > before
            if grew:
                with self._wake:
                    self._furthest[job.id] = after
            for changed in self._finished(job, result, grew):
                self._tell(changed)

    def _finished(self, job, result, grew=False):
        """Record how a download ended; the jobs (or None) to notify.
        `grew`: the attempt took a part it can continue further than
        any attempt before."""
        with self._wake:
            kept = isinstance(result, int) and job.id not in self._cancelled
            try:
                return self._record(job, result, grew)
            finally:
                # After _record: a cancelled job's part and file are
                # gone. Also when _record raised: a claim never leaks.
                self._budget.release(job.id, result if kept else 0)

    def _record(self, job, result, grew):
        with self._wake:
            self._running.pop(job.id, None)
            outdated = job.id in self._outdated
            self._outdated.discard(job.id)
            self._wake.notify_all()
            if isinstance(result, int) or job.id in self._cancelled:
                self._furthest.pop(job.id, None)
            if job.id in self._cancelled:
                # cancel() while it ran: nothing of it stays, also not a
                # file that got complete in the meantime.
                self._cancelled.discard(job.id)
                self._discard(job)
                if isinstance(result, int):
                    self._remove_target(job)
                return []
            if isinstance(result, int):
                self.queue.remove(job.id)
                return [replace(job, state=DONE, done=result, total=result,
                                error="", message="", missing=0)]
            current = self.queue.get(job.id)
            if current is None:
                return []
            if current.state == PAUSED:
                # Paused while it ran: however the request ended, it
                # stays so.
                return [replace(current)]
            if isinstance(result, DownloadError) and result.kind == CANCELLED:
                self.queue.requeue(job.id)   # network condition, stop
                return [replace(current)]
            problem = isinstance(result, OSError) and \
                attempt.root_problem(self)
            if problem:
                # The card went away while a file was written.
                result = DownloadError(FOLDER, problem)
            if isinstance(result, (HttpError, DownloadError)) and \
                    result.kind in BLOCKING + (FOLDER,):
                current.published = False
                self.queue.requeue(job.id)
                if outdated:
                    # Seen before resume(): the next attempt tells
                    # whether it is still so.
                    return [replace(current)]
                self._blocked = result
                self._cancel_running()
                return [replace(current), None]
            kind, retry, missing = attempt.classify(result)
            # Any failure: a foreign file at the target is not ours; saved
            # by fail().
            current.published = False
            if kind == SIZE:
                self._discard(job)
            if kind == ERROR:
                log.error("download %s failed: %r", job.id, result)
            # A part that grew counts as progress, unless its body was
            # refused (`size`): that file will not get better.
            failed = self.queue.fail(job.id, kind, str(result), retry,
                                     missing, grew and kind != SIZE)
            return [replace(failed)]

    def _remove_target(self, job):
        try:
            storage.resolve(self.root, job.target).unlink(missing_ok=True)
        except (ValueError, OSError):
            pass
