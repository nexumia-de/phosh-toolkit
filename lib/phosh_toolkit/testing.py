"""Helpers for the apps' tests: a test PKI made with openssl for mutual TLS,
and running the GLib main loop until a condition holds."""
import faulthandler
import shutil
import ssl
import subprocess
import sys
from pathlib import Path

from gi.repository import Gio, GLib

P12_PASSWORD = "secret"


def run_until(predicate, timeout=10):
    """Iterate the default main context until predicate() is true. After
    `timeout` seconds: the stacks of all threads on stderr, then
    TimeoutError."""
    context = GLib.MainContext.default()
    deadline = GLib.get_monotonic_time() + timeout * 1_000_000
    while not predicate():
        if GLib.get_monotonic_time() > deadline:
            # Where every thread is, in the test log: a hang in CI that
            # does not happen locally can then be read from the run
            # (workers waiting for a stopped server, a blocked main loop).
            print(f"run_until: not reached after {timeout} s; threads:",
                  file=sys.stderr, flush=True)
            faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
            raise TimeoutError("main loop condition not reached")
        context.iteration(False)
        GLib.usleep(2000)


def webkit_sandbox_works():
    """WebKitGTK outside Flatpak runs its web processes in a bubblewrap
    sandbox with a user namespace and aborts the whole process when that
    fails (Ubuntu 24.04 restricts unprivileged user namespaces through
    AppArmor; a CI job can allow them with sysctl). Tests that start a web
    view skip unless this works."""
    bwrap = shutil.which("bwrap")
    if bwrap is None:
        return False
    result = subprocess.run([bwrap, "--ro-bind", "/", "/", "--unshare-user",
                             "true"], capture_output=True)
    return result.returncode == 0


def _openssl(*args, cwd):
    subprocess.run(["openssl", *args], cwd=cwd, check=True,
                   capture_output=True)


def make_pki(directory, client_name="Robin's phone"):
    """In `directory`: CA (ca.pem), server certificate for 127.0.0.1
    (server.pem, server.key), client certificate as PEM without key
    (client.pem), PEM with key (client-combined.pem) and as PKCS #12 with
    the password P12_PASSWORD (client.p12). Returns the directory."""
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    _openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
             "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days", "2",
             "-subj", "/CN=Test CA", cwd=d)
    (d / "san.ext").write_text("subjectAltName=IP:127.0.0.1\n")
    (d / "client.ext").write_text("extendedKeyUsage=clientAuth\n")
    for name, subject, ext in (("server", "/CN=127.0.0.1", "san.ext"),
                               ("client", f"/CN={client_name}", "client.ext")):
        _openssl("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                 "-nodes", "-keyout", f"{name}.key", "-out", f"{name}.csr",
                 "-subj", subject, cwd=d)
        _openssl("x509", "-req", "-in", f"{name}.csr", "-CA", "ca.pem",
                 "-CAkey", "ca.key", "-CAcreateserial", "-days", "2",
                 "-extfile", ext, "-out", f"{name}.pem", cwd=d)
    (d / "client-combined.pem").write_bytes(
        (d / "client.pem").read_bytes() + (d / "client.key").read_bytes())
    _export_p12(d)
    return d


def _export_p12(d, attempts=20):
    """client.p12, exported again until GLib reads it. glib-networking
    first parses a PKCS #12 file with an empty password; for about one
    export in 256 (random salt and IV) that wrong key decrypts to valid
    padding, GnuTLS answers "ASN1 parser: Error in TAG" instead of
    "Decryption has failed", and GLib refuses the file for good, although
    the password is right (docs/shared-connection.md, "Mutual TLS")."""
    for _ in range(attempts):
        _openssl("pkcs12", "-export", "-inkey", "client.key", "-in", "client.pem",
                 "-out", "client.p12", "-passout", f"pass:{P12_PASSWORD}", cwd=d)
        try:
            Gio.TlsCertificate.new_from_pkcs12((d / "client.p12").read_bytes(),
                                               P12_PASSWORD)
            return
        except GLib.Error as e:
            error = e.message
    raise RuntimeError(f"GLib reads none of {attempts} exports of client.p12: {error}")


def server_context(pki):
    """ssl.SSLContext for a test server that requires a client certificate
    signed by the test CA."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pki / "server.pem", pki / "server.key")
    context.load_verify_locations(pki / "ca.pem")
    context.verify_mode = ssl.CERT_REQUIRED
    return context
