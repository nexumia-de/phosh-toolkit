"""http.Client.open() with a Gio.Cancellable against a server that does
not answer."""
import threading
import time

import pytest
from gi.repository import Gio

from download_server import DownloadServer
from phosh_toolkit.http import CANCELLED, Client, HttpError

# Far below the session's 30 s timeout, which ended such a request before.
PROMPT = 5


@pytest.fixture
def silent():
    server = DownloadServer({"/song": b"data"})
    server.hold = threading.Event()
    server.start()
    yield server
    server.hold.set()
    server.stop()


def cancel_later(cancellable, server):
    """Cancel once the server has the request, so that the cancel does
    not come before the send."""
    def wait_and_cancel():
        while not server.requests:
            time.sleep(0.01)
        cancellable.cancel()
    threading.Thread(target=wait_and_cancel, daemon=True).start()


def test_cancel_ends_the_wait_for_the_headers(silent):
    cancellable = Gio.Cancellable()
    cancel_later(cancellable, silent)
    started = time.monotonic()
    with pytest.raises(HttpError) as e:
        Client("Test/1.0").open("GET", silent.url + "/song",
                                cancellable=cancellable)
    assert e.value.kind == CANCELLED
    assert time.monotonic() - started < PROMPT


def test_a_cancellable_that_is_not_cancelled_changes_nothing(silent):
    silent.hold.set()
    status, headers, stream = Client("Test/1.0").open(
        "GET", silent.url + "/song", cancellable=Gio.Cancellable())
    assert int(status) == 200
    assert stream.read_bytes(10, None).get_data() == b"data"
    stream.close(None)


def test_a_cancellable_that_is_already_cancelled_sends_nothing(silent):
    cancellable = Gio.Cancellable()
    cancellable.cancel()
    with pytest.raises(HttpError) as e:
        Client("Test/1.0").open("GET", silent.url + "/song",
                                cancellable=cancellable)
    assert e.value.kind == CANCELLED
    assert silent.requests == []
