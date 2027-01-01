"""The test PKI the apps' tests use (phosh_toolkit.testing.make_pki)."""
import pytest
from gi.repository import Gio, GLib

from phosh_toolkit import testing, tls


def refuse(times, monkeypatch):
    """Gio refuses the next `times` PKCS #12 files the way glib-networking
    does for about one openssl export in 256; returns the list of calls.
    One that Gio refuses by itself on top of them is not in the list."""
    calls = []
    load = Gio.TlsCertificate.new_from_pkcs12

    def new_from_pkcs12(data, password):
        calls.append(data)
        if len(calls) <= times:
            raise GLib.Error("Failed to import PKCS #12: ASN1 parser: Error in TAG.",
                             "g-tls-error-quark", Gio.TlsError.BAD_CERTIFICATE)
        try:
            return load(data, password)
        except GLib.Error:
            calls.pop()
            raise

    monkeypatch.setattr(Gio.TlsCertificate, "new_from_pkcs12", new_from_pkcs12)
    return calls


def test_p12_is_exported_again_until_glib_reads_it(tmp_path, monkeypatch):
    calls = refuse(2, monkeypatch)
    pki = testing.make_pki(tmp_path)
    assert len(calls) == 3 and len(set(calls)) == 3      # three different exports
    monkeypatch.undo()
    cert = tls.load((pki / "client.p12").read_bytes(), testing.P12_PASSWORD)
    assert tls.describe(cert)[0] == "Robin's phone"


def test_p12_that_glib_never_reads_is_reported(tmp_path, monkeypatch):
    calls = refuse(1000, monkeypatch)
    with pytest.raises(RuntimeError, match="Error in TAG"):
        testing.make_pki(tmp_path)
    assert len(calls) == 20
