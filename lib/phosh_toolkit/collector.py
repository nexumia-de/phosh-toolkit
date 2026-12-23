"""Python's cycle collector, on the main loop only.

Python runs the collector on whichever thread happens to allocate. On a
worker (a request, the media proxy, a download) it then frees the closed
pages it finds there, while the main thread draws, and GTK objects may
only be freed on the main thread: the process crashes with a segmentation
fault in GTK (nexumia-de/nauta#153). So the automatic runs are turned off
and a timer on the main loop collects instead.

tasks.py and closing.Closer install this; an app with other threads and
neither of them calls install() itself. free() does not wait for the timer.
No GTK."""
import gc

from gi.repository import GLib

# Seconds between two looks at how much was allocated.
EVERY = 5
# Allocations not freed since the last run, from which on the young
# objects are looked at, and the sum of them from which on all are: about
# where Python's defaults (700 and 10 * 10 * 700) are.
YOUNG = 700
FULL = 70_000
# Looks (5 minutes) after which all objects are looked at in any case,
# unless the app was idle. The number of allocations is a net one: what
# came and went between two looks does not show, and a page that was open
# for a while before it was closed is freed only by a look at all.
LOOKS = 60
# free(): seconds between two runs, and how many: a worker may hold the
# object until its request ends.
AGAIN = 5
TRIES = 12

_installed = False
_since_full = 0     # allocations
_looks = 0          # since the last look at all objects
_last = 0           # allocations at the look before
_active = False     # did they change since the last look at all objects?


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
    global _since_full, _looks, _last, _active
    allocated = gc.get_count()[0]
    _looks += 1
    # Not compared at first: a full run empties Python's free lists, and
    # refilling them takes two looks and would pass for work in an idle app.
    if _looks > 2 and allocated != _last:
        _active = True
    _last = allocated
    if allocated > YOUNG:
        _since_full += allocated
    if _since_full > FULL or (_active and _looks >= LOOKS):
        _since_full, _looks, _active = 0, 0, False
        gc.collect()
    elif allocated > YOUNG:
        gc.collect(1)
    return GLib.SOURCE_CONTINUE


def free(target):
    """Collect `target`, a GObject that is done with (a closed window), now
    on the main loop, and again while something still holds it; after TRIES
    runs it is left to the timer. For something large and rare: each run
    looks at all objects."""
    alive = target.weak_ref()
    left = TRIES

    def again():
        nonlocal left
        gc.collect()
        left -= 1
        return left > 0 and alive() is not None

    def first():
        if again():
            GLib.timeout_add_seconds(AGAIN, again)
        return GLib.SOURCE_REMOVE

    # Not at once: the caller still refers to it.
    GLib.idle_add(first, priority=GLib.PRIORITY_DEFAULT)
