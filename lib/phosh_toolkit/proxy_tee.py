"""Hands a completely streamed media answer to the app, for a play cache
(phosh-toolkit docs/shared-connection.md). No GTK, no credentials."""
import logging
import re

log = logging.getLogger("phosh_toolkit.proxy")


def _length(headers):
    value = headers.get("Content-Length")
    return int(value) if value and value.isdigit() else None


def is_complete(status, headers):
    """True for the answer to a whole file: a 200 with a Content-Length,
    or a 206 that starts at 0 and runs to the end."""
    length = _length(headers)
    if length is None:
        return False
    if status == 200:
        return True
    if status == 206:
        m = re.fullmatch(r"bytes 0-(\d+)/(\d+)", headers.get("Content-Range", ""))
        return bool(m) and int(m[1]) + 1 == int(m[2]) == length
    return False


class Tee:
    """Wraps the sink of one answer: every call is guarded, because a
    failing sink must never break playback. finish() only counts when
    exactly the announced number of bytes went through."""

    def __init__(self, sink, length):
        self.sink, self.length, self.size = sink, length, 0

    @classmethod
    def open(cls, hook, path, status, headers):
        """The Tee for this answer, or None: no hook, an incomplete
        answer, or the app does not want it."""
        if hook is None or not is_complete(status, headers):
            return None
        try:
            sink = hook(path, status, dict(headers))
        except Exception:
            log.exception("proxy: tee hook failed")
            return None
        return cls(sink, _length(headers)) if sink is not None else None

    def write(self, data):
        if self.sink is None:
            return
        try:
            self.sink.write(data)
            self.size += len(data)
        except Exception:
            log.exception("proxy: tee write failed")
            self.abort()

    def end(self, ok):
        """Whole body forwarded to the player: finish(), else abort()."""
        if self.sink is None:
            return
        if ok and self.size == self.length:
            sink, self.sink = self.sink, None
            try:
                sink.finish()
            except Exception:
                log.exception("proxy: tee finish failed")
        else:
            self.abort()

    def abort(self):
        sink, self.sink = self.sink, None
        if sink is not None:
            try:
                sink.abort()
            except Exception:
                log.exception("proxy: tee abort failed")
