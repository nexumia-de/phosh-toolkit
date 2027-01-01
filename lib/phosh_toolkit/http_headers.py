"""The headers of an HTTP answer. No GTK, no libsoup."""
from datetime import timezone
from email.utils import parsedate_to_datetime


class Headers(dict):
    """The headers of an answer as (name, value) `pairs`, in their order.

    As a dict it has the names as the server wrote them, each with its
    last value. The methods ignore case (HTTP/2 sends every name in lower
    case) and know repeated headers, e.g. several Set-Cookie. Not meant
    to be changed: the methods answer from `pairs`."""

    def __init__(self, pairs=()):
        self._pairs = tuple(pairs)
        super().__init__(self._pairs)

    def get_all(self, name):
        """Every value of `name`, in the order they came; [] without."""
        name = name.lower()
        return [value for key, value in self._pairs if key.lower() == name]

    def get_one(self, name, default=""):
        """The last value of `name`, or `default`."""
        values = self.get_all(name)
        return values[-1] if values else default


def retry_after(headers, now):
    """Seconds the answer's Retry-After asks to wait, counted from `now`
    (seconds since the epoch); 0 without one, for a date that has passed
    and for one that cannot be read."""
    value = headers.get_one("Retry-After").strip()
    if value.isascii() and value.isdigit():
        # No number of digits is too long for float(), unlike for int().
        return float(value)
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:     # "-0000", or no zone at all
            date = date.replace(tzinfo=timezone.utc)
        return max(date.timestamp() - now, 0.0)
    except (TypeError, ValueError, IndexError, OverflowError):
        return 0.0
