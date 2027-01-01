"""Download files to the phone in the background: a saved queue, a few at
a time, continued after a break, retried with growing pauses, stopped
when the network condition or the room ends (phosh-toolkit
docs/downloads.md). The app says what to download and opens the
requests; this module never sees an address or credentials. No GTK."""
import logging
import threading
from dataclasses import replace
from functools import partial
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
from phosh_toolkit.transfer_queue import Control
from phosh_toolkit.http import (
    AUTH,
    CERTIFICATE_REQUIRED,
    PROXY_LOGIN,
    TLS,
    HttpError,
)

log = logging.getLogger("phosh_toolkit.downloads")

# With the kinds of Job.error that apps compare with, besides http's.
__all__ = ["Downloader", "Job", "ERROR", "FILE", "FOLDER", "TARGET"]

# Failures no retry helps with until the user did something (signed in,
# chose a certificate): they stop the whole queue, see Downloader.blocked.
BLOCKING = (AUTH, CERTIFICATE_REQUIRED, PROXY_LOGIN, TLS)


class Downloader(Control):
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
    change. `limit` is the user's space limit in bytes (None: none).

    add(), cancel(), pause(), resume() and their `_many` forms are
    transfer_queue.Control's. add() takes a Job and raises ValueError
    for a target outside `root`; cancel() deletes what the job downloaded
    so far, a finished file is the app's to delete; a paused job keeps
    its part file."""

    log = log

    def __init__(self, root, open_request, notify=None, workers=1,
                 limit=None, reserve=storage.RESERVE, queue=None,
                 state_dir=None, external=False, used=None):
        super().__init__()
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
        self._running = {}       # job id -> Gio.Cancellable
        self._outdated = set()   # running jobs from before a resume()
        self._furthest = {}      # job id -> most bytes its part had
        self._threads = []
        # The space limit, shared by the running jobs (#129).
        self._budget = Budget(self.used)

    # -- state --------------------------------------------------------

    @property
    def blocked(self):
        """The http.HttpError that stopped the queue (signed out,
        certificate, proxy login) or the DownloadError of kind FOLDER
        (download folder gone or read-only), or None. resume() clears
        it."""
        return self._blocked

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

    # -- workers ------------------------------------------------------

    def _check_target(self, job):
        storage.resolve(self.root, job.target)

    def _added(self, job):
        self._furthest.pop(job.id, None)

    def _resuming(self):
        # What these attempts ran into may be solved: they must not
        # block the queue again.
        self._outdated.update(self._running)

    def _cancel_job(self, job_id):
        if job_id not in self._running:
            return False
        self._running[job_id].cancel()
        return True

    def _cancel_running(self):
        for cancellable in self._running.values():
            cancellable.cancel()

    def _left(self, job):
        # Nothing runs for it: its part goes now.
        self._discard(job)

    def _discard(self, job):
        job.published = False   # the part is gone: nothing of ours left
        try:
            fetching.discard(storage.resolve(self.root, job.target))
        except (ValueError, OSError):
            pass

    def _take(self):
        """The next job to run, marked as running; None to wait."""
        if not self._ready():
            return None
        job = self.queue.next(skip=self._running)
        if job is None:
            return None
        self.queue.start(job.id)
        self._running[job.id] = Gio.Cancellable()
        return replace(job)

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
            for changed in self._ended(
                    job, partial(self._finished, job, result, grew)):
                self._tell(changed)

    def _finished(self, job, result, grew=False):
        """Record how a download ended; the jobs (or None) to notify.
        `grew`: the attempt took a part it can continue further than
        any attempt before."""
        with self._wake:
            try:
                return self._record(job, result, grew)
            finally:
                # After _record: a cancelled job's part and file are
                # gone. Also when _record raised: a claim never leaks.
                self._budget.release(job.id)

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
                                     missing, grew and kind != SIZE,
                                     after=self._asked_pause(result))
            return [replace(failed)]

    def _remove_target(self, job):
        try:
            storage.resolve(self.root, job.target).unlink(missing_ok=True)
        except (ValueError, OSError):
            pass
