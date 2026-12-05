"""Client certificates for servers behind mutual TLS
(phosh-toolkit docs/shared-connection.md). No GTK."""
from gi.repository import Gio, GLib


class CertificateError(Exception):
    pass


class PasswordNeeded(CertificateError):
    """The PKCS #12 file is encrypted and the password is missing or
    wrong."""


def is_pem(data):
    return data.lstrip().startswith(b"-----BEGIN")


def load(data, password=None):
    """A Gio.TlsCertificate with private key from PKCS #12 (.p12, .pfx) or
    PEM data (certificate, chain and unencrypted key in one file)."""
    try:
        if is_pem(data):
            cert = Gio.TlsCertificate.new_from_pem(data.decode("ascii"), -1)
        else:
            cert = Gio.TlsCertificate.new_from_pkcs12(data, password or None)
    except GLib.Error as e:
        if e.matches(Gio.tls_error_quark(),
                     Gio.TlsError.BAD_CERTIFICATE_PASSWORD):
            raise PasswordNeeded("Wrong password" if password
                                 else "The certificate needs its password") from None
        raise CertificateError(_reason(e, data)) from None
    except UnicodeDecodeError:
        raise CertificateError("Not a certificate file") from None
    if not cert.props.private_key and not cert.props.private_key_pkcs11_uri:
        raise CertificateError("The file has no private key")
    return cert


def _reason(error, data):
    text = error.message or ""
    if "no private key" in text.lower() or "private key" in text.lower():
        return "The file has no private key"
    if _looks_like_pkcs12(data):
        # glib-networking parses with an empty password first and keeps
        # GnuTLS's ASN.1 error for about one valid file in 256
        # (shared-connection.md, issue #69); exporting it again helps.
        # Decided by the file's start, as GnuTLS's message is translated
        # and other files give the same error.
        return "The certificate file could not be read. Export it again and try once more."
    return "Not a certificate file"


# PFX ::= SEQUENCE { version INTEGER (3), authSafe ContentInfo, ... },
# ContentInfo ::= SEQUENCE { contentType OBJECT IDENTIFIER (pkcs-7 1.2.840.113549.1.7.x), ... }
_PFX_VERSION = b"\x02\x01\x03"
_PKCS7_OID = b"\x06\x09\x2a\x86\x48\x86\xf7\x0d\x01\x07"


def _looks_like_pkcs12(data):
    """Whether data starts like a PKCS #12 file (DER or BER), so a refusal
    is not "Not a certificate file". Only the first bytes, no parsing."""
    i = _content_start(data, 0)
    if i is None or data[i:i + 3] != _PFX_VERSION:
        return False
    i = _content_start(data, i + 3)
    return i is not None and data[i:i + 10] == _PKCS7_OID


def _content_start(data, i):
    """Index after the header of the SEQUENCE at i, or None."""
    if len(data) < i + 2 or data[i] != 0x30:
        return None
    length = data[i + 1]
    if length <= 0x80:      # short form, or BER's indefinite length
        return i + 2
    return i + 2 + (length & 0x7f)


def describe(cert):
    """(subject, expiry as GLib.DateTime or None) for the preferences."""
    subject = cert.props.subject_name or "Client certificate"
    for part in subject.split(","):
        part = part.strip()
        if part.upper().startswith("CN="):
            subject = part[3:]
            break
    return subject, cert.props.not_valid_after
