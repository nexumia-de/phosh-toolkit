"""tls.load: the message for a PKCS #12 file glib-networking refuses
(phosh-toolkit issue #69)."""
import pytest
from gi.repository import Gio, GLib

from phosh_toolkit import testing, tls

EXPORT_AGAIN = ("The certificate file could not be read. "
                "Export it again and try once more.")


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return testing.make_pki(tmp_path_factory.mktemp("pki"))


def refuse(monkeypatch, message):
    def new_from_pkcs12(data, password):
        raise GLib.Error(message, "g-tls-error-quark", Gio.TlsError.BAD_CERTIFICATE)

    monkeypatch.setattr(Gio.TlsCertificate, "new_from_pkcs12", new_from_pkcs12)


@pytest.mark.parametrize("message", [
    "Failed to import PKCS #12: ASN1 parser: Error in TAG.",
    # German: GnuTLS's and glib-networking's messages are translated
    "PKCS #12 konnte nicht importiert werden: ASN1-Parser: Fehler in TAG.",
])
def test_valid_file_refused_by_glib_says_to_export_it_again(monkeypatch, pki, message):
    refuse(monkeypatch, message)
    with pytest.raises(tls.CertificateError) as error:
        tls.load((pki / "client.p12").read_bytes(), testing.P12_PASSWORD)
    assert str(error.value) == EXPORT_AGAIN
    assert not isinstance(error.value, tls.PasswordNeeded)


@pytest.mark.parametrize("data", [
    b"",
    b"\xff\xd8\xff\xe0" + bytes(range(256)) * 4,   # a photo, say
    b"\x30\x82\x01\x00garbage",
], ids=["empty", "random", "sequence"])
def test_other_files_are_no_certificate_file(data):
    with pytest.raises(tls.CertificateError, match="^Not a certificate file$"):
        tls.load(data, "secret")


@pytest.mark.parametrize("name", ["client.pem", "client.key"])
def test_der_certificate_or_key_is_no_certificate_file(pki, name):
    pem = (pki / name).read_text()
    der = GLib.base64_decode("".join(pem.strip().splitlines()[1:-1]))
    with pytest.raises(tls.CertificateError, match="^Not a certificate file$"):
        tls.load(der, "secret")


def test_pkcs12_start_also_with_ber_indefinite_lengths():
    oid = b"\x06\x09\x2a\x86\x48\x86\xf7\x0d\x01\x07\x01"
    assert tls._looks_like_pkcs12(b"\x30\x80\x02\x01\x03\x30\x80" + oid)
    assert not tls._looks_like_pkcs12(b"\x30\x80\x02\x01\x00\x30\x80" + oid)


def test_valid_file_loads(pki):
    cert = tls.load((pki / "client.p12").read_bytes(), testing.P12_PASSWORD)
    assert tls.describe(cert)[0] == "Robin's phone"


def test_wrong_password_is_still_asked_for(pki):
    with pytest.raises(tls.PasswordNeeded, match="Wrong password"):
        tls.load((pki / "client.p12").read_bytes(), "not the password")
