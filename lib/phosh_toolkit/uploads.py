"""Send local files to the user's server in the background: a saved
queue, one file at a time, retried with growing pauses, stopped when the
network condition ends (phosh-toolkit docs/uploads.md). The app says what
to send and makes the requests; this module never sees an address or
credentials. No GTK."""
import logging
import threading
import time
from dataclasses import replace
from functools import partial
from pathlib import Path

from gi.repository import Gio

from phosh_toolkit import webdav
from phosh_toolkit.download_queue import DONE, PAUSED, Queue
from phosh_toolkit.http import (AUTH, CERTIFICATE_REQUIRED, NETWORK,
                                PROXY_LOGIN, TLS, HttpError)
from phosh_toolkit.transfer_queue import Control
from phosh_toolkit.upload_queue import UploadJob
# Job.error kinds apps compare with, besides the http ones.
from phosh_toolkit.webdav import (CANCELLED, EXISTS, SIZE,  # noqa: F401
                                  SOURCE, TARGET, UploadError)

log = logging.getLogger("phosh_toolkit.uploads")

__all__ = ["Uploader", "UploadJob", "UploadError", "CANCELLED", "EXISTS",
           "SIZE", "SOURCE", "TARGET", "ERROR"]

# Failures no retry helps with until the user did something: they stop
# the whole queue, see Uploader.blocked.
BLOCKING = (AUTH, CERTIFICATE_REQUIRED, PROXY_LOGIN, TLS)
ERROR = "error"
PROGRESS_INTERVAL = 0.25


class Uploader(Control):
    """`send` is the app's request function (upload_channel.Folder, see
    there): it runs in the worker thread and raises http.HttpError.

    `notify(job)` is called **from the worker or the calling thread**
    with a copy of a job that changed (state DONE when the file is on
    the server; it has then left the queue), or with None when `allowed`
    or `blocked` changed; pass it on with GLib.idle_add at
    priority=GLib.PRIORITY_DEFAULT.

    `state_dir` holds `uploads.json`. Nothing is sent before start() and
    while `allowed` is false: the app sets it from
    download_network.allowed() and again on every network change.

    add(), cancel(), pause(), resume() and their `_many` forms are
    transfer_queue.Control's. add() takes an UploadJob and raises
    UploadError for a target it refuses; a cancelled or paused upload
    stops and its part on the server is removed."""

    log = log

    def __init__(self, state_dir, send, notify=None, queue=None):
        super().__init__()
        self.send = send
        self.notify = notify
        self.queue = Queue(Path(state_dir) / "uploads.json",
                           job_type=UploadJob) if queue is None else queue
        self._running = None      # (job id, Gio.Cancellable)
        self._thread = None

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

    # -- worker -------------------------------------------------------

    def _check_target(self, job):
        webdav.check_target(job.target)

    def _cancel_job(self, job_id):
        # The worker removes the part of a cancelled or paused upload.
        if self._running is None or self._running[0] != job_id:
            return False
        self._running[1].cancel()
        return True

    def _cancel_running(self):
        if self._running is not None:
            self._running[1].cancel()

    def _take(self):
        if not self._ready():
            return None
        job = self.queue.next()
        if job is None:
            return None
        self.queue.start(job.id)
        self._running = (job.id, Gio.Cancellable())
        return replace(job)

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
            for changed in self._ended(
                    job, partial(self._record, job, result)):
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
                                            retry,
                                            after=self._asked_pause(result)))]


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

