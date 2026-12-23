"""Send local files to the user's server in the background: a saved
queue, one file at a time, retried with growing pauses, stopped when the
network condition ends (phosh-toolkit docs/uploads.md). The app says what
to send and makes the requests; this module never sees an address or
credentials. No GTK."""
import logging
import threading
import time
from dataclasses import replace
from pathlib import Path

from gi.repository import Gio

from phosh_toolkit import webdav
from phosh_toolkit.download_queue import DONE, PAUSED, Queue
from phosh_toolkit.http import (AUTH, CERTIFICATE_REQUIRED, NETWORK,
                                PROXY_LOGIN, TLS, HttpError)
from phosh_toolkit.upload_queue import UploadJob
# Job.error kinds apps compare with, besides the http ones.
from phosh_toolkit.webdav import (CANCELLED, EXISTS, SIZE,  # noqa: F401
                                  SOURCE, TARGET, UploadError)

log = logging.getLogger("phosh_toolkit.uploads")

__all__ = ["Uploader", "UploadJob"]

# Failures no retry helps with until the user did something: they stop
# the whole queue, see Uploader.blocked.
BLOCKING = (AUTH, CERTIFICATE_REQUIRED, PROXY_LOGIN, TLS)
ERROR = "error"
PROGRESS_INTERVAL = 0.25


class Uploader:
    """`send` is the app's request function (upload_channel.Folder, see
    there): it runs in the worker thread and raises http.HttpError.

    `notify(job)` is called **from the worker or the calling thread**
    with a copy of a job that changed (state DONE when the file is on
    the server; it has then left the queue), or with None when `allowed`
    or `blocked` changed; pass it on with GLib.idle_add at
    priority=GLib.PRIORITY_DEFAULT.

    `state_dir` holds `uploads.json`. Nothing is sent before start() and
    while `allowed` is false: the app sets it from
    download_network.allowed() and again on every network change."""

    def __init__(self, state_dir, send, notify=None, queue=None):
        self.send = send
        self.notify = notify
        self.queue = Queue(Path(state_dir) / "uploads.json",
                           job_type=UploadJob) if queue is None else queue
        self._wake = threading.Condition(threading.RLock())
        self._allowed = False
        self._blocked = None
        self._stopped = True
        self._run = 0
        self._running = None      # (job id, Gio.Cancellable)
        self._cancelled = set()
        self._thread = None

    # -- state --------------------------------------------------------

    @property
    def allowed(self):
        return self._allowed

    @property
    def blocked(self):
        """The http.HttpError that stopped the queue (signed out,
        certificate, proxy login), or None. resume() clears it."""
        return self._blocked

    def jobs(self):
        with self._wake:
            return [replace(job) for job in self.queue.jobs()]

    def get(self, job_id):
        with self._wake:
            job = self.queue.get(job_id)
            return replace(job) if job is not None else None

    # -- control ------------------------------------------------------

    def start(self):
        with self._wake:
            if not self._stopped:
                return
            self._stopped = False
            self._run += 1
            self._thread = threading.Thread(target=self._work,
                                            args=(self._run,), daemon=True,
                                            name="upload")
            self._thread.start()

    def stop(self, timeout=5):
        """Stop the worker; a running upload starts again after the
        next start()."""
        with self._wake:
            self._stopped = True
            self._cancel_running()
            self._wake.notify_all()
            thread, self._thread = self._thread, None
        if thread is not None:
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
        """Queue an UploadJob; False if one with its id is queued."""
        return self.add_many([job])[0]

    def add_many(self, jobs):
        """Queue several UploadJobs with one write of the queue file: use it
        for an album or a library, add() writes the file every time.
        Returns the answer of add() for each, in a list. A target add()
        refuses raises UploadError here too, and then none is queued."""
        jobs = list(jobs)
        for job in jobs:
            webdav.check_target(job.target)
        with self._wake:
            added = self.queue.add_many(jobs)
            self._wake.notify_all()
        self._tell_current(job.id for job, new in zip(jobs, added) if new)
        return added

    def cancel(self, job_id):
        """Take a job out of the queue; a running upload stops and its
        part on the server is removed."""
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
        """Hold a job until resume()."""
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
                if self._is_running(job_id):
                    self._running[1].cancel()
        self._tell_current(changed)
        return paused

    def resume(self, job_id=None):
        """Run a paused or failed job again (all without an id) and
        clear `blocked`."""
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
            changed = [job.id for job in retry()]
            self._wake.notify_all()
        self._tell_current(changed)
        if unblocked:
            self._tell(None)

    # -- worker -------------------------------------------------------

    def _is_running(self, job_id):
        return self._running is not None and self._running[0] == job_id

    def _cancel_running(self):
        if self._running is not None:
            self._running[1].cancel()

    def _drop(self, jobs):
        """Stop the running upload if it is among `jobs`, which left the
        queue; the worker removes its part."""
        for job in jobs:
            if self._is_running(job.id):
                self._cancelled.add(job.id)
                self._running[1].cancel()

    def _tell(self, job):
        if self.notify is None:
            return
        try:
            self.notify(job)
        except Exception:   # a listener's bug must not end the worker
            log.exception("upload listener failed")

    def _tell_current(self, job_ids):
        """Tell the listener how these jobs are now. A worker may have
        finished one by now and said so itself: that one is left out."""
        for job_id in job_ids:
            current = self.get(job_id)
            if current is not None:
                self._tell(current)

    def _take(self):
        if self._stopped or not self._allowed or self._blocked is not None:
            return None
        job = self.queue.next()
        if job is None:
            return None
        self.queue.start(job.id)
        self._running = (job.id, Gio.Cancellable())
        return replace(job)

    def _pause_length(self):
        if not self._allowed or self._blocked is not None:
            return None
        wait = self.queue.wait()
        return None if wait is None else max(wait, 0.05)

    def _work(self, run):
        while True:
            with self._wake:
                while True:
                    if self._stopped or run != self._run:
                        return
                    job = self._take()
                    if job is not None:
                        break
                    self._wake.wait(self._pause_length())
                cancellable = self._running[1]
            self._tell(job)
            try:
                result = self._upload(job, cancellable)
            except Exception as error:
                result = error
            for changed in self._record(job, result):
                self._tell(changed)

    def _upload(self, job, cancellable):
        last = [0.0]

        def progress(sent, total):
            with self._wake:
                current = self.queue.get(job.id)
                if current is None:
                    return
                current.done, current.total = sent, total
                now = time.monotonic()
                if now - last[0] < PROGRESS_INTERVAL:
                    return
                last[0] = now
                copy = replace(current)
            self._tell(copy)

        return webdav.upload(self.send, job.target, job.source, cancellable,
                             progress)

    def _remove_part(self, job):
        # Nothing resumes a part: a cancelled or paused upload starts
        # again from the first byte, so its part is of no use.
        if not webdav.delete(self.send, webdav.part_path(job.target)):
            log.info("upload %s: part not removed", job.id)

    def _record(self, job, result):
        """Note how an upload ended; the jobs (or None) to notify."""
        with self._wake:
            self._running = None
            self._wake.notify_all()
            cancelled = job.id in self._cancelled
            self._cancelled.discard(job.id)
            current = self.queue.get(job.id)
            paused = current is not None and current.state == PAUSED
        if isinstance(result, tuple):
            length, skipped = result
            if cancelled:
                return []       # it got there before the cancel: the app's
            with self._wake:
                self.queue.remove(job.id)
            return [replace(job, state=DONE, done=length, total=length,
                            skipped=skipped, error="", message="")]
        if cancelled or paused:
            self._remove_part(job)
            return [] if cancelled else [replace(current)]
        with self._wake:
            current = self.queue.get(job.id)
            if current is None:
                return []
            if isinstance(result, UploadError) and result.kind == CANCELLED:
                self.queue.requeue(job.id)   # network condition, stop
                return [replace(current)]
            if isinstance(result, HttpError) and result.kind in BLOCKING:
                self._blocked = result
                self.queue.requeue(job.id)
                return [replace(current), None]
            kind, retry = _classify(result)
            if kind == ERROR:
                log.error("upload %s failed: %r", job.id, result)
            return [replace(self.queue.fail(job.id, kind, str(result),
                                            retry))]


def _classify(error):
    """(kind, retry) of a failure that does not stop the queue."""
    if isinstance(error, UploadError):
        return error.kind, error.kind == SIZE
    if isinstance(error, HttpError):
        # 507 (the server's disk is full) may pass, as 5xx, 408 and 429
        # do; another 4xx (not allowed, read-only) stays what it is.
        again = error.kind == NETWORK or error.status >= 500 or \
            error.status in (408, 429)
        return error.kind, again
    return ERROR, False

