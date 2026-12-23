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


def run(fn, done=None, *args):
    """Call fn(*args) in a worker; then done(result, error) on the main
    loop, with exactly one of them not None (result may be None too when
    fn returns nothing)."""
    def work():
        try:
            result = fn(*args)
        except Exception as e:  # delivered to the caller, also bugs
            if not hasattr(e, "kind"):
                log.exception("task failed")
            GLib.idle_add(_deliver, done, None, e,
                          priority=_PRIORITY)
        else:
            GLib.idle_add(_deliver, done, result, None,
                          priority=_PRIORITY)
    return _pool.submit(work)


def _deliver(done, result, error):
    if done is not None:
        done(result, error)
    return GLib.SOURCE_REMOVE
