"""The answer to a server that asks for the client certificate comes from
the request itself, never from the application's main context
(nexumia-de/vestigia#94). Against a local server behind mutual TLS, no
GTK."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from gi.repository import GLib

from phosh_toolkit import http, tls
from phosh_toolkit.testing import P12_PASSWORD


@pytest.fixture
def client(trust):
    client = http.Client("test/1.0")
    client.tls_database = trust
    return client


@pytest.fixture
def certificate(pki):
    return tls.load((pki / "client.p12").read_bytes(), P12_PASSWORD)


@pytest.fixture
def pool():
    with ThreadPoolExecutor(max_workers=1) as pool:
        yield pool


def kind_of(call):
    try:
        call()
    except http.HttpError as e:
        return e.kind
    return None


def test_a_request_does_not_wait_for_the_main_loop(
        client, certificate, mtls_server, pool):
    client.certificate = certificate
    context = GLib.MainContext.default()
    # What a running main loop holds; here it is busy and never gets to
    # what others leave for it.
    assert context.acquire()
    try:
        request = pool.submit(client.request, "GET", mtls_server.url + "/info")
        assert request.result(5).status == 200
    finally:
        context.release()
        while context.pending():        # lets a stuck request end
            context.iteration(False)


@pytest.mark.parametrize("with_certificate", [True, False])
def test_the_main_loops_sources_never_run_in_a_request(
        client, certificate, mtls_server, pool, with_certificate):
    if with_certificate:
        client.certificate = certificate
    # A redraw or a timer of the app, due while no main loop runs (at the
    # end of the app, between two steps of a test).
    threads = []
    source = GLib.idle_add(
        lambda: threads.append(threading.current_thread()) or True,
        priority=GLib.PRIORITY_DEFAULT)
    try:
        kind = pool.submit(kind_of, lambda: client.request(
            "GET", mtls_server.url + "/info")).result(5)
    finally:
        GLib.source_remove(source)
    assert threads == []
    assert kind == (None if with_certificate else http.CERTIFICATE_REQUIRED)


def test_a_stream_gets_the_certificate_too(
        client, certificate, mtls_server, pool):
    client.certificate = certificate

    def read():
        status, _headers, stream = client.open("GET", mtls_server.url + "/info")
        data = stream.read_bytes(1000).get_data()
        stream.close(None)
        return status, data
    status, data = pool.submit(read).result(5)
    assert status == 200 and b"server-a" in data
