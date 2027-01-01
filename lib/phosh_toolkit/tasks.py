"""Run blocking API calls in worker threads and deliver the result on the
GLib main loop."""
import logging
from concurrent.futures import ThreadPoolExecutor

from gi.repository import GLib

from phosh_toolkit import collector

log = logging.getLogger("phosh_toolkit.tasks")
_pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="worker")
# Objects of closed pages are never freed on the workers.
collector.install()

# Results go to the main loop at default priority, not as idle sources:
# GTK's redraw (priority 120) runs before idle sources (200), and while
# something keeps redrawing (a spinner, a playing video) with frames that
# take longer than the refresh interval (a busy phone, software rendering
# in CI) an idle source never runs and the result never arrives
# (nexumia-de/ephyra#21, #99).
_PRIORITY = GLib.PRIORITY_DEFAULT


class _Call:
    """What one call refers to. The worker reaches fn, args, done and the
    outcome only through this object and _deliver empties it, so the main
    loop always drops the last reference: one of them may be all that
    keeps a closed page alive, and GTK objects must be freed on the main
    thread (#165)."""

    def __init__(self, fn, done, args):
        self.fn, self.done, self.args = fn, done, args
        self.result = self.error = None


def run(fn, done=None, *args):
    """Call fn(*args) in a worker; then done(result, error) on the main
    loop, with exactly one of them not None (result may be None too when
    fn returns nothing)."""
    return _pool.submit(_work, _Call(fn, done, args))


class Answer:
    """run(fn, done, *args) whose end others can wait for: then(callback)
    calls back after done, at once when that was already. `arrived` says
    whether it was.

    With `after`, another Answer or None, fn starts once that one has
    arrived: calls that may each open the keyring's prompt follow one
    another instead of asking side by side.

    The running call holds this object and its callbacks. Whoever keeps
    an Answer and wants to go before it arrives passes a weak `done`
    (weak.weakly)."""

    def __init__(self, fn, done, *args, after=None):
        self.arrived = False
        self._waiting = []

        def deliver(result, error):
            self.arrived = True
            done(result, error)
            waiting, self._waiting = self._waiting, []
            for callback in waiting:
                callback()

        def start():
            run(fn, deliver, *args)

        if after is None:
            start()
        else:
            after.then(start)

    def then(self, callback):
        if self.arrived:
            callback()
        else:
            self._waiting.append(callback)


def _work(call):
    # No local variable for anything `call` holds: it would live on here
    # after the main loop has emptied `call`.
    try:
        call.result = call.fn(*call.args)
    except Exception as e:  # delivered to the caller, also bugs
        if not hasattr(e, "kind"):
            log.exception("task failed")
        call.error = e
    # After the except block, which refers to the error until it ends.
    GLib.idle_add(_deliver, call, priority=_PRIORITY)


def _deliver(call):
    done, result, error = call.done, call.result, call.error
    call.__dict__.clear()
    if done is not None:
        done(result, error)
    return GLib.SOURCE_REMOVE
