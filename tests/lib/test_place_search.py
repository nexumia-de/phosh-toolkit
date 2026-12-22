"""The place search dialog with a stand-in for the geocoder."""
import threading
import urllib.error

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402

from phosh_toolkit.geocode import Result  # noqa: E402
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
