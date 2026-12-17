"""The client certificate rows on their own, as an app without a
connection form uses them (needs a display)."""
from types import SimpleNamespace

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402

from phosh_toolkit import tls  # noqa: E402
from phosh_toolkit.certificate import CertificateFile  # noqa: E402
from phosh_toolkit.certificate_rows import NONE_SUBTITLE, CertificateRows  # noqa: E402
from phosh_toolkit.keyring import Keyring  # noqa: E402
from phosh_toolkit.testing import P12_PASSWORD  # noqa: E402


@pytest.fixture
def parts(tmp_path):
    Adw.init()
    keyring = Keyring("de.nexumia.Test", {}, memory_env="PHOSH_TOOLKIT_TEST_KEYRING")
    files = CertificateFile(tmp_path / "cert", keyring)
    yield files, SimpleNamespace(certificate=False)
    keyring.forget_memory()


def rows_for(files, has=False, **hooks):
    return CertificateRows(None, files, has, **hooks)


def test_starts_empty(parts):
    rows = rows_for(parts[0])
    assert rows.row.get_subtitle() == NONE_SUBTITLE
    assert not rows.remove_button.get_visible() and not rows.password.get_visible()
    assert rows.certificate() is None
    group = Adw.PreferencesGroup()
    rows.add_to(group)
    assert rows.row.get_parent() is not None


def test_pem_needs_no_password_p12_does(parts, pki):
    files, account = parts
    events = []
    rows = rows_for(files, on_edit=lambda: events.append("edit"),
                    on_refresh=events.append)
    rows.choose_data((pki / "client.pem").read_bytes(), "client.pem")
    assert not rows.password.get_visible() and rows.row.get_subtitle() == "client.pem"
    assert rows.remove_button.get_visible() and events[-2:] == ["edit", True]
    rows.choose_data((pki / "client.p12").read_bytes(), "client.p12")
    assert rows.password.get_visible()
    with pytest.raises(tls.CertificateError):
        rows.certificate()
    rows.password.set_text(P12_PASSWORD)
    assert rows.certificate() is not None


def test_apply_saves_and_remove_deletes(parts, pki):
    files, account = parts
    rows = rows_for(files)
    rows.choose_data((pki / "client.p12").read_bytes(), "client.p12")
    rows.password.set_text(P12_PASSWORD)
    rows.apply(account)
    assert account.certificate and files.path.exists()
    saved = rows_for(files, has=True)
    assert saved.row.get_subtitle() and saved.certificate() is not None
    saved.remove()
    assert saved.certificate() is None and not saved.password.get_text()
    saved.apply(account)
    assert not account.certificate and not files.path.exists()


def test_unread_file_is_reported(parts):
    seen = []
    rows = rows_for(parts[0], on_error=lambda text, row: seen.append((text, row)))

    class Dialog:
        def open_finish(self, result):
            class File:
                def load_bytes(self, cancellable):
                    raise gi.repository.GLib.Error("unreadable")
            return File()
    rows._on_chosen(Dialog(), None)
    assert seen == [("unreadable", rows.row)]
