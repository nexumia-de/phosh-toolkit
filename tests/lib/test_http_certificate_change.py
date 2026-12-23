"""A certificate that is chosen, removed or replaced counts from the next
request on (issue #210): neither a TLS 1.3 session ticket nor a connection
kept open brings the old one back. Against a local server that asks for a
client certificate, takes requests without one and resumes sessions, no
GTK."""
import json
import ssl

import pytest
from conftest import FakeServer

from phosh_toolkit import http, testing, tls

# The names in two certificates of the test CA; None is no certificate.
FIRST, SECOND = "Robin's phone", "127.0.0.1"


@pytest.fixture
def certificates(pki):
    # The server's own certificate serves as a second client certificate:
    # it is not limited to one use.
    server = (pki / "server.pem").read_bytes() + \
        (pki / "server.key").read_bytes()
    return {None: None,
            FIRST: tls.load((pki / "client-combined.pem").read_bytes()),
            SECOND: tls.load(server)}


@pytest.fixture
def optional_server(pki):
    context = testing.server_context(pki)
    context.verify_mode = ssl.CERT_OPTIONAL
    server = FakeServer(context=context).start()
    yield server
    server.stop()


@pytest.fixture
def new_client(trust):
    def make():
        client = http.Client("test/1.0")
        client.tls_database = trust
        return client
    return make


def seen(client, server):
    """The certificate the server knows the client by."""
    answer = client.request("GET", server.url + "/certificate")
    return json.loads(answer.body)["client"]


CHANGES = [(FIRST, None), (None, FIRST), (FIRST, SECOND)]


@pytest.mark.parametrize("before, after", CHANGES)
def test_a_new_client_does_not_resume_the_old_ones_session(
        new_client, certificates, optional_server, before, after):
    for name in (before, after):
        client = new_client()
        client.certificate = certificates[name]
        assert seen(client, optional_server) == name


@pytest.mark.parametrize("before, after", CHANGES)
def test_a_client_does_not_keep_the_old_connection(
        new_client, certificates, optional_server, before, after):
    client = new_client()
    for name in (before, after):
        client.certificate = certificates[name]
        assert seen(client, optional_server) == name


def test_the_same_certificate_loaded_again_keeps_the_connection(
        new_client, pki, optional_server):
    client = new_client()
    sessions = []
    for _ in range(2):
        client.certificate = tls.load(
            (pki / "client-combined.pem").read_bytes())
        seen(client, optional_server)
        sessions.append(client._session())
    assert sessions[0] is sessions[1]


def test_the_same_certificate_with_its_chain_is_another_one(new_client, pki):
    client = new_client()
    client.certificate = tls.load((pki / "client-combined.pem").read_bytes())
    session = client._session()
    client.certificate = tls.load(b"".join(
        (pki / name).read_bytes()
        for name in ("client.pem", "ca.pem", "client.key")))
    assert client._session() is not session


@pytest.mark.parametrize("before, meanwhile", CHANGES)
def test_a_change_during_a_request_does_not_stay_in_the_session(
        new_client, certificates, optional_server, monkeypatch,
        before, meanwhile):
    """The main thread changes the certificate after the worker took its
    session and changes it back, as an app does that loads it again."""
    client = new_client()
    client.certificate = certificates[before]
    take_session = client._session

    def change_after():
        session = take_session()
        client.certificate = certificates[meanwhile]
        return session

    with monkeypatch.context() as patch:
        patch.setattr(client, "_session", change_after)
        assert seen(client, optional_server) == before
    client.certificate = certificates[before]
    assert seen(client, optional_server) == before


def test_a_stream_survives_a_change_of_the_certificate(
        new_client, certificates, optional_server):
    client = new_client()
    client.certificate = certificates[FIRST]
    _status, _headers, stream = client.open(
        "GET", optional_server.url + "/media")
    client.certificate = None
    assert seen(client, optional_server) is None
    size = 0
    while data := stream.read_bytes(65536).get_data():
        size += len(data)
    stream.close(None)
    assert size == 256 * 4096
