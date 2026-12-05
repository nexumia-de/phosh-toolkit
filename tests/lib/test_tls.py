"""tls.load: the message for a PKCS #12 file glib-networking refuses
(phosh-toolkit issue #69)."""
import pytest
from gi.repository import Gio, GLib

from phosh_toolkit import testing, tls


def refuse(monkeypatch, message):
    def new_from_pkcs12(data, password):
        raise GLib.Error(message, "g-tls-error-quark", Gio.TlsError.BAD_CERTIFICATE)

    monkeypatch.setattr(Gio.TlsCertificate, "new_from_pkcs12", new_from_pkcs12)


def test_valid_file_refused_by_glib_says_to_export_it_again(monkeypatch):
    refuse(monkeypatch, "Failed to import PKCS #12: ASN1 parser: Error in TAG.")
    with pytest.raises(tls.CertificateError) as error:
        tls.load(b"\x30\x82", "secret")
    assert str(error.value) == ("The certificate file could not be read. "
                                "Export it again and try once more.")
    assert not isinstance(error.value, tls.PasswordNeeded)


def test_other_pkcs12_errors_keep_their_message(monkeypatch):
    refuse(monkeypatch, "Failed to import PKCS #12: ASN1 parser: Error in DER parsing.")
    with pytest.raises(tls.CertificateError, match="^Not a certificate file$"):
        tls.load(b"\x30\x82", "secret")


def test_wrong_password_is_still_asked_for(tmp_path):
    pki = testing.make_pki(tmp_path)
    with pytest.raises(tls.PasswordNeeded, match="Wrong password"):
        tls.load((pki / "client.p12").read_bytes(), "not the password")
