"""The place search dialog with a stand-in for the geocoder."""
import errno
import http.client
import json
import logging
import threading
import urllib.error

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402

from phosh_toolkit import geocode  # noqa: E402
from phosh_toolkit.geocode import Geocoder, Result  # noqa: E402
from phosh_toolkit.place_search import SearchDialog  # noqa: E402
from phosh_toolkit.services import ServiceOff  # noqa: E402
from phosh_toolkit.testing import run_until  # noqa: E402

FREIBURG = Result("Freiburg", "Baden & Württemberg <Germany>", 47.99, 7.85)


class Places:
    """answers: {query: results or exception}; `gates` hold an answer
    back until the test sets them."""

    def __init__(self, answers):
        self.answers, self.gates, self.asked = answers, {}, []

    def search(self, query):
        self.asked.append(query)
        if query in self.gates:
            assert self.gates[query].wait(10)
        answer = self.answers[query]
        if isinstance(answer, Exception):
            raise answer
        return answer


def search(dialog, query):
    dialog.entry.set_text(query)
    dialog.entry.emit("activate")


def wait(dialog):
    run_until(lambda: dialog.stack.get_visible_child_name() != "loading")
    return dialog.stack.get_visible_child_name()


@pytest.fixture(autouse=True)
def adw():
    Adw.init()


def test_typing_alone_asks_nothing():
    places = Places({})
    dialog = SearchDialog(places)
    dialog.entry.set_text("Freiburg")
    search(dialog, "   ")
    assert places.asked == []
    assert dialog.stack.get_visible_child_name() == "status"


def test_a_result_is_chosen():
    dialog = SearchDialog(Places({"frei": [FREIBURG]}))
    chosen = []
    dialog.connect("chosen", lambda _d, *place: chosen.append(place))
    search(dialog, "frei")
    assert dialog.stack.get_visible_child_name() == "loading"
    assert wait(dialog) == "results"
    row = dialog.results.get_row_at_index(0)
    assert row.get_title() == "Freiburg"
    assert row.get_subtitle() == "Baden & Württemberg <Germany>"
    assert not row.get_use_markup()
    dialog.results.emit("row-activated", row)
    assert chosen == [("Freiburg", 47.99, 7.85)]


@pytest.mark.parametrize("answer, title, text", [
    ([], "No Results Found", "different"),
    (OSError("offline"), "Search Unavailable", "internet connection"),
    (ServiceOff("off"), "Search Unavailable", "paused"),
    (urllib.error.HTTPError("https://x", 429, "Too Many", {}, None),
     "Search Unavailable", "search service"),
    (ValueError("bad answer"), "Search Unavailable", "search service"),
    (RuntimeError("bug"), "Search Unavailable", "search service")])
def test_no_results_and_errors(answer, title, text):
    dialog = SearchDialog(Places({"x": answer}))
    search(dialog, "x")
    assert wait(dialog) == "status"
    assert dialog.status.get_title() == title
    assert text in dialog.status.get_description()


def not_json():
    try:
        json.loads("<html>Geheimort</html>")
    except ValueError as error:
        return error


@pytest.mark.parametrize("error, cause", [
    (urllib.error.HTTPError("https://x/search?q=Geheimort", 503,
                            "Geheimort", {}, None), "HTTPError 503"),
    (urllib.error.URLError(OSError(errno.ENETUNREACH, "Geheimort")),
     f"URLError from OSError {errno.ENETUNREACH}"),
    (urllib.error.URLError("Geheimort"), "URLError"),
    (TimeoutError("Geheimort"), "TimeoutError"),
    (ServiceOff("Geheimort"), "ServiceOff"),
    (not_json(), "JSONDecodeError at 0 of 22 characters"),
    # urllib names the whole URL when the address has no scheme.
    (ValueError("unknown url type: 'x/search?q=Geheimort'"), "ValueError")])
def test_the_log_names_the_cause_but_not_the_query(error, cause, caplog):
    dialog = SearchDialog(Places({"Geheimort": error}))
    search(dialog, "Geheimort")
    assert wait(dialog) == "status"
    assert [(r.levelno, r.getMessage()) for r in caplog.records] \
        == [(logging.WARNING, f"search failed: {cause}")]


def test_the_log_tells_a_dropped_connection_from_a_bad_answer(
        monkeypatch, caplog):
    """Both are a ValueError of the geocoder."""
    def dropped(*_args, **_kwargs):
        raise http.client.RemoteDisconnected("closed without response")
    monkeypatch.setattr(geocode.urllib.request, "urlopen", dropped)
    monkeypatch.setattr(geocode, "MIN_INTERVAL", 0)
    dialog = SearchDialog(Geocoder("Test/1", lambda: "https://x.example/"))
    search(dialog, "Geheimort")
    assert wait(dialog) == "status"
    assert caplog.messages \
        == ["search failed: ValueError from RemoteDisconnected"]


def test_a_late_answer_of_an_earlier_search_is_dropped():
    places = Places({"old": [Result("Old", "", 1, 1)], "new": [FREIBURG]})
    places.gates["old"] = threading.Event()
    dialog = SearchDialog(places)
    done = []
    finish = dialog._on_done
    dialog._on_done = lambda *args: (finish(*args), done.append(1))
    search(dialog, "old")
    search(dialog, "new")
    run_until(lambda: len(done) == 1)
    places.gates["old"].set()
    run_until(lambda: len(done) == 2)
    assert dialog.stack.get_visible_child_name() == "results"
    assert dialog.results.get_row_at_index(0).get_title() == "Freiburg"
    assert dialog.results.get_row_at_index(1) is None


def test_a_late_bug_of_an_earlier_search_is_dropped():
    places = Places({"old": RuntimeError("bug"), "new": [FREIBURG]})
    places.gates["old"] = threading.Event()
    dialog = SearchDialog(places)
    done = []
    finish = dialog._on_done
    dialog._on_done = lambda *args: (finish(*args), done.append(1))
    search(dialog, "old")
    search(dialog, "new")
    run_until(lambda: len(done) == 1)
    places.gates["old"].set()
    run_until(lambda: len(done) == 2)
    assert dialog.stack.get_visible_child_name() == "results"
    assert dialog.results.get_row_at_index(0).get_title() == "Freiburg"
