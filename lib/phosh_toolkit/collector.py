"""Python's cycle collector, on the main loop only.

Python runs the collector on whichever thread happens to allocate. On a
worker (a request, the media proxy, a download) it then frees the closed
pages it finds there, while the main thread draws, and GTK objects may
only be freed on the main thread: the process crashes with a segmentation
fault in GTK (nexumia-de/nauta#153). So the automatic runs are turned off
and a timer on the main loop collects instead.

tasks.py installs this; an app whose threads do not come from tasks.py
calls install() itself. No GTK."""
import gc

from gi.repository import GLib

# Seconds between two looks at how much was allocated.
EVERY = 5
# Allocations not freed since the last run, from which on the young
# objects are looked at, and the sum of them from which on all are: about
# where Python's defaults (700 and 10 * 10 * 700) are.
YOUNG = 700
FULL = 70_000

_installed = False
_since_full = 0


def install():
    """Turn the automatic runs off as soon as the main loop runs. A
    process without a main loop keeps them: nothing else would collect
    there."""
    global _installed
    if not _installed:
        _installed = True
        GLib.idle_add(_start, priority=GLib.PRIORITY_DEFAULT)


def _start():
    gc.disable()
    GLib.timeout_add_seconds(EVERY, _tick)
    return GLib.SOURCE_REMOVE


def _tick():
    global _since_full
    allocated = gc.get_count()[0]
    if allocated > YOUNG:
        _since_full += allocated
        if _since_full > FULL:
            _since_full = 0
            gc.collect()
        else:
            gc.collect(1)
    return GLib.SOURCE_CONTINUE
