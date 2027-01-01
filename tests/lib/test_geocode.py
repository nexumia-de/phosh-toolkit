"""Nominatim answers recorded on 2026-10-26 (data/nominatim); requests
go to a stand-in for urlopen."""
import http.client
import io
import json
import logging
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from phosh_toolkit import geocode
from phosh_toolkit.geocode import Geocoder

DATA = Path(__file__).parent / "data" / "nominatim"
BASE = "https://geocoder.example.org/"
AGENT = "MyApp/1.0 (+https://example.org)"


def load(name):
    return json.loads((DATA / f"{name}.json").read_text())


@pytest.fixture
def asked(monkeypatch):
    """The requested URLs; every answer is search-freiburg.json."""
    urls = []

    def urlopen(request, timeout):
        assert request.get_header("User-agent") == AGENT
        urls.append(request.full_url)
        return io.BytesIO((DATA / "search-freiburg.json").read_bytes())
    monkeypatch.setattr(geocode.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(geocode, "MIN_INTERVAL", 0)
    return urls


def geocoder():
    return Geocoder(AGENT, lambda: BASE)


@pytest.mark.parametrize("name, expected", [
    ("reverse-berlin-mitte", "Berlin"),    # city before suburb
    ("reverse-munich", "Munich"),
    ("reverse-village", "St. Peter"),      # village before municipality
    ("reverse-sea", None)])
def test_place_name(name, expected):
    assert geocode.place_name(load(name)) == expected


def test_place_name_falls_back_to_the_own_name():
    assert geocode.place_name({"name": "Feldberg", "address": {}}) \
        == "Feldberg"


def test_search_results():
    found = geocode.results(load("search-freiburg"))
    assert found[0].name == "Freiburg im Breisgau"
    assert found[0].detail == "Baden-Württemberg, Germany"
    assert found[0].latitude == pytest.approx(47.996, abs=0.01)
    assert found[0].longitude == pytest.approx(7.849, abs=0.01)
    assert len(found) == len(load("search-freiburg"))


def test_a_house_is_named_by_its_street():
    display = "7, Hauptstraße, Freiburg im Breisgau, Germany"
    house = {"name": "", "display_name": display, "lat": "48", "lon": "7.8",
             "address": {"house_number": "7", "road": "Hauptstraße",
                         "city": "Freiburg im Breisgau"}}
    found = geocode.results([house])[0]
    assert (found.name, found.detail) == ("Hauptstraße 7", display)


@pytest.mark.parametrize("data", [
    [], {"error": "x"}, None, ["x"], [{"name": "No position"}],
    [{"lat": "1", "lon": "2"}], [{"name": "x", "lat": "a", "lon": "2"}]])
def test_unusable_answers_give_no_results(data):
    assert geocode.results(data) == []


def test_empty_query_sends_nothing(asked):
    assert geocoder().search("   ") == []
    assert asked == []


def test_search_asks_once_per_query(asked):
    places = geocoder()
    first = places.search("Freiburg")
    assert places.search("  freiburg ") == first
    assert len(asked) == 1
    assert asked[0].startswith(BASE + "search?")
    query = parse_qs(urlsplit(asked[0]).query)
    assert query["q"] == ["Freiburg"] and query["format"] == ["jsonv2"]


def test_a_failed_search_is_not_cached(asked, monkeypatch):
    places = geocoder()
    urlopen = geocode.urllib.request.urlopen

    def offline(*_args, **_kwargs):
        raise OSError("offline")
    monkeypatch.setattr(geocode.urllib.request, "urlopen", offline)
    with pytest.raises(OSError):
        places.search("Freiburg")
    monkeypatch.setattr(geocode.urllib.request, "urlopen", urlopen)
    assert places.search("Freiburg")


def test_a_cut_off_answer_is_a_bad_answer(asked, monkeypatch):
    class CutOff(io.BytesIO):
        def read(self, *_args):
            raise http.client.IncompleteRead(b"[")
    monkeypatch.setattr(geocode.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: CutOff())
    with pytest.raises(ValueError):
        geocoder().search("Freiburg")


def test_a_too_deeply_nested_answer_is_a_bad_answer(asked, monkeypatch):
    nested = b"[" * 100000 + b"]" * 100000
    monkeypatch.setattr(geocode.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: io.BytesIO(nested))
    with pytest.raises(ValueError):
        geocoder().search("Freiburg")


def test_an_unknown_locale_asks_in_english(monkeypatch):
    def unknown(_category):
        raise ValueError("unknown locale: xx")
    monkeypatch.setattr(geocode.locale, "getlocale", unknown)
    assert geocode.language() == "en"


def test_no_request_without_an_address(asked):
    def off():
        raise OSError("switched off")
    with pytest.raises(OSError):
        Geocoder(AGENT, off).reverse(47.99, 7.85)
    assert asked == []


def test_requests_are_one_second_apart(asked, monkeypatch):
    """Across all geocoders of the app."""
    monkeypatch.setattr(geocode, "MIN_INTERVAL", 1.0)
    monkeypatch.setattr(geocode, "_last", 0.0)
    slept = []
    monkeypatch.setattr(geocode.time, "sleep", slept.append)
    monkeypatch.setattr(geocode.time, "monotonic", lambda: 100.0)
    geocoder().search("a")
    geocoder().search("b")
    assert slept == [1.0]


def test_the_log_never_names_the_query(asked, caplog):
    caplog.set_level(logging.DEBUG)
    geocoder().search("Geheimort")
    assert caplog.records and "Geheimort" not in caplog.text


def test_a_server_that_hangs_holds_up_no_other_request(asked, monkeypatch):
    answer = geocode.urllib.request.urlopen
    hanging, go_on = threading.Event(), threading.Event()

    def urlopen(request, timeout):
        if "q=slow" in request.full_url:
            hanging.set()
            assert go_on.wait(10)
        return answer(request, timeout)
    monkeypatch.setattr(geocode.urllib.request, "urlopen", urlopen)
    slow = threading.Thread(target=geocoder().search, args=("slow",))
    other = threading.Thread(target=geocoder().search, args=("b",),
                             daemon=True)
    slow.start()
    try:
        assert hanging.wait(5)
        other.start()
        other.join(5)
        assert not other.is_alive()
    finally:
        go_on.set()
        slow.join(5)


def test_threads_that_wait_together_get_a_second_each(asked, monkeypatch):
    monkeypatch.setattr(geocode, "MIN_INTERVAL", 1.0)
    monkeypatch.setattr(geocode, "_last", 100.0)
    monkeypatch.setattr(geocode.time, "monotonic", lambda: 100.25)
    slept = []      # no time passes: as if all three asked at once
    monkeypatch.setattr(geocode.time, "sleep", slept.append)
    for query in "abc":
        geocoder().search(query)
    assert slept == [0.75, 1.75, 2.75]


def test_a_too_large_answer_is_a_bad_answer(asked, monkeypatch):
    monkeypatch.setattr(geocode, "MAX_BYTES", 100)
    with pytest.raises(ValueError, match="too large"):
        geocoder().search("Freiburg")
