"""What the user and the app do to a saved queue of transfers, the same
for downloads and uploads: allowed or not, blocked or not, add, cancel,
pause, resume, and telling the listener (phosh-toolkit docs/downloads.md,
docs/uploads.md). downloads.Downloader and uploads.Uploader add their
workers and what the outcome of an attempt does. No GTK."""
import threading
from dataclasses import replace

from phosh_toolkit.http import HttpError
from phosh_toolkit.http_headers import retry_after

# Seconds a worker sleeps at most before it looks at the queue again.
LONGEST_WAIT = 3600
ERROR = "error"     # Job.error kind, as in downloads and uploads


class Control:
    """Base of Downloader and Uploader. A subclass sets `queue` (a
    download_queue.Queue), `notify` and `log`, keeps its running jobs and
    says with the methods at the end how to reach them. Every change of
    the queue happens under `_wake`, which also wakes the workers."""

    def __init__(self):
        self._wake = threading.Condition(threading.RLock())
        self._allowed = False
        self._blocked = None
        self._stopped = True
        self._run = 0            # counts start(): which workers are current
        self._cancelled = set()  # running jobs whose data is to go

    # -- state --------------------------------------------------------

    @property
    def allowed(self):
        return self._allowed

    @property
    def blocked(self):
        """The error that stopped the whole queue, or None. resume()
        clears it."""
        return self._blocked

    def jobs(self):
        with self._wake:
            return [replace(job) for job in self.queue.jobs()]

    def get(self, job_id):
        with self._wake:
            job = self.queue.get(job_id)
            return replace(job) if job is not None else None

    # -- control ------------------------------------------------------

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
        """Queue a job; False if one with its id is queued already."""
        return self.add_many([job])[0]

    def add_many(self, jobs):
        """Queue several jobs with one write of the queue file: use it
        for an album or a library, add() writes the file every time.
        Returns the answer of add() for each, in a list. A target add()
        refuses raises here too, and then none is queued."""
        jobs = list(jobs)
        for job in jobs:
            self._check_target(job)
        with self._wake:
            added = self.queue.add_many(jobs)
            for job, new in zip(jobs, added):
                if new:
                    self._added(job)
            self._wake.notify_all()
        self._tell_current(job.id for job, new in zip(jobs, added) if new)
        return added

    def cancel(self, job_id):
        """Take a job out of the queue; what a running one transferred
        so far is removed."""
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
                self._cancel_job(job_id)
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
            self._resuming()
            changed = [job.id for job in retry()]
            self._wake.notify_all()
        self._tell_current(changed)
        if unblocked:
            self._tell(None)

    def _drop(self, jobs):
        """Stop jobs that left the queue; the worker removes what a
        running one transferred, _left() what another one left."""
        for job in jobs:
            if self._cancel_job(job.id):
                self._cancelled.add(job.id)
            else:
                self._left(job)

    # -- listener and workers -----------------------------------------

    def _tell(self, job):
        if self.notify is None:
            return
        try:
            self.notify(job)
        except Exception:   # a listener's bug must not end a worker
            self.log.exception("listener failed")

    def _tell_current(self, job_ids):
        """Tell the listener how these jobs are now. A worker may have
        finished one by now and said so itself: that one is left out."""
        for job_id in job_ids:
            current = self.get(job_id)
            if current is not None:
                self._tell(current)

    def _ready(self):
        """Whether a worker may take a job now."""
        return not self._stopped and self._allowed and self._blocked is None

    def _pause_length(self):
        """Seconds a worker waits for the next due job; None: until it
        is woken."""
        if not self._allowed or self._blocked is not None:
            return None
        wait = self.queue.wait()
        # Another worker may hold the only due job. At most LONGEST_WAIT:
        # the lock refuses a time as long as a damaged queue file can ask
        # for, which would end the worker.
        return None if wait is None else min(max(wait, 0.05), LONGEST_WAIT)

    def _asked_pause(self, error):
        """Seconds the server asked to wait before the next attempt
        (Retry-After, e.g. of a 429 or 503); 0 if it did not."""
        if not isinstance(error, HttpError):
            return 0
        return retry_after(error.headers, self.queue.clock())

    def _ended(self, job, record):
        """record(), the jobs (or None) to notify after an attempt. If
        that fails, the job does, not the worker."""
        try:
            return record()
        except Exception as error:
            self.log.exception("%s: end of the attempt not recorded", job.id)
            with self._wake:
                failed = self.queue.fail(job.id, ERROR, str(error),
                                         retry=False)
                return [] if failed is None else [replace(failed)]

    # -- for the subclass ---------------------------------------------

    def _check_target(self, job):
        """Raise for a job whose target is refused."""

    def _added(self, job):
        """A new job joined the queue (under `_wake`)."""

    def _resuming(self):
        """resume() is about to retry jobs (under `_wake`)."""

    def _left(self, job):
        """A job that was not running left the queue (under `_wake`)."""

    def _cancel_job(self, job_id):
        """Cancel the running request of this job; False if it is not
        running."""
        raise NotImplementedError

    def _cancel_running(self):
        """Cancel every running request."""
        raise NotImplementedError
