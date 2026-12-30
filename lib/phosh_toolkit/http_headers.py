"""The headers of an HTTP answer. No GTK, no libsoup."""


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
