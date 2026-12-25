"""Widgets and forms are freed once their page is closed (#199): each is
made, shown in a window and taken out, and then nothing may hold it.
Needs a display. What this does not show: an app's page that is held by
its own handlers, and the memory of a phone."""
import gc
import threading
import weakref
from types import SimpleNamespace

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from phosh_toolkit import connection_form, upload_channel, widgets  # noqa: E402
from phosh_toolkit.certificate import CertificateFile  # noqa: E402
from phosh_toolkit.certificate_rows import CertificateRows  # noqa: E402
from phosh_toolkit.feedback_dialog import TOKEN_PAGE, ReportDialog  # noqa: E402
from phosh_toolkit.folder_group import FolderGroup  # noqa: E402
from phosh_toolkit.folder_row import FolderRow  # noqa: E402
from phosh_toolkit.folders import FolderList  # noqa: E402
from phosh_toolkit.geocode import Result  # noqa: E402
from phosh_toolkit.home_networks import HomeNetworks  # noqa: E402
from phosh_toolkit.http import Client  # noqa: E402
from phosh_toolkit.keyring import Keyring  # noqa: E402
from phosh_toolkit.place_search import SearchDialog  # noqa: E402
from phosh_toolkit.testing import run_until  # noqa: E402
from phosh_toolkit.upload_form import UploadForm  # noqa: E402


@pytest.fixture
def window():
    Adw.init()
    win = Adw.Window(default_width=360, default_height=720)
    win.present()
    yield win
    win.destroy()


@pytest.fixture
def keyring():
    keyring = Keyring("de.nexumia.Test", {upload_channel.KIND: "x"},
                      memory_env="PHOSH_TOOLKIT_TEST_KEYRING")
    yield keyring
    keyring.forget_memory()


def show(window, *groups):
    """The groups on a page in `window`, drawn once."""
    page = Adw.PreferencesPage()
    for group in groups:
        page.add(group)
    window.set_content(page)
    run_until(lambda: groups[0].get_height() > 0)


def assert_freed(*refs):
    def gone():
        gc.collect()
        return not any(ref() for ref in refs)
    try:
        run_until(gone, 3)
    except TimeoutError:
        pytest.fail(f"still there: {[ref() for ref in refs if ref()]}")


def descendants(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        yield from descendants(child)
        child = child.get_next_sibling()


def ask_nobody(http):
    return lambda url, timeout: ("server", {})


def connection(window, keyring, tmp_path, probe=ask_nobody):
    account = SimpleNamespace(
        remote_url="https://media.example.org", local_url="",
        home_networks=["Home"], certificate=False)
    return connection_form.ConnectionForm(
        window, account, CertificateFile(tmp_path / "cert", keyring), probe,
        "Test/1", server_description="Where", home_description="Home",
        proxy_basic=True)


def test_folder_group(window, tmp_path, monkeypatch):
    monkeypatch.setattr("phosh_toolkit.folders.GLib.get_user_special_dir",
                        lambda kind: str(tmp_path))
    group = FolderGroup(FolderList([str(tmp_path / "gone")], default="MUSIC"))
    show(window, group)
    refs = [weakref.ref(group), *map(weakref.ref, group._rows)]
    assert len(refs) == 3   # the switch's row and the remove button's
    window.set_content(None)
    del group
    assert_freed(*refs)


def test_folder_row(window, tmp_path):
    row = FolderRow(path=str(tmp_path))
    group = Adw.PreferencesGroup()
    group.add(row)
    show(window, group)
    ref = weakref.ref(row)
    window.set_content(None)
    del row, group
    assert_freed(ref)


def test_certificate_rows(window, keyring, tmp_path):
    rows = CertificateRows(None, CertificateFile(tmp_path / "cert", keyring),
                           False)
    group = Adw.PreferencesGroup()
    rows.add_to(group)
    show(window, group)
    refs = [weakref.ref(rows), weakref.ref(rows.row)]
    window.set_content(None)
    del rows, group
    assert_freed(*refs)


def test_home_networks(window):
    group = Adw.PreferencesGroup()
    networks = HomeNetworks(group, ["Home"], {"Cafe"})
    show(window, group)
    refs = [weakref.ref(networks), weakref.ref(networks.rows[0])]
    window.set_content(None)
    del networks, group
    assert_freed(*refs)


def test_connection_form(window, keyring, tmp_path):
    form = connection(window, keyring, tmp_path)
    show(window, *form.groups)
    refs = [weakref.ref(form), weakref.ref(form.server), weakref.ref(form.remote)]
    window.set_content(None)
    del form
    assert_freed(*refs)


def test_connection_form_keeps_its_fields_until_the_answer(
        window, keyring, tmp_path):
    """The answer saves what is in the fields, also when the page was
    closed meanwhile."""
    answer, results = threading.Event(), []

    def probe(http):
        def ask(url, timeout):
            assert answer.wait(10)
            return "server", {}
        return ask

    form = connection(window, keyring, tmp_path, probe)
    show(window, *form.groups)
    # The app's done() is a method of its page, which has the form.
    page = SimpleNamespace(form=form)
    assert form.check(lambda answers, http, page=page:
                      results.append(page.form.addresses()))
    ref = weakref.ref(form)
    window.set_content(None)
    del form, page
    gc.collect()
    assert ref() is not None
    answer.set()
    run_until(lambda: results)
    assert results == [("https://media.example.org", "")]
    assert_freed(ref)


def test_upload_form(window, keyring):
    form = UploadForm(SimpleNamespace(upload_url=""), keyring,
                      lambda: Client("test/1"), description="Where")
    show(window, *form.groups)
    refs = [weakref.ref(form), weakref.ref(form.group), weakref.ref(form.test)]
    window.set_content(None)
    del form
    assert_freed(*refs)


def closed(window, dialog):
    """A weak reference to `dialog` after it was shown and closed."""
    window.set_content(Gtk.Box())
    dialog.present(window)
    run_until(lambda: dialog.get_child().get_height() > 0)
    # libadwaita 1.5 forgets a close() that comes while the dialog opens.
    run_until(lambda: (dialog.close(), dialog.get_parent() is None)[1])
    return weakref.ref(dialog)


def test_report_dialog(window, keyring):
    dialog = ReportDialog(repo="o/r", app_name="Demo", version="1",
                          keyring=keyring, client=Client("test/1"),
                          opener=lambda window, url: None)
    ref = closed(window, dialog)
    dialog._show_sent("https://github.com/o/r/issues/1")
    del dialog
    assert_freed(ref)


def test_search_dialog(window):
    dialog = SearchDialog(None)
    dialog._show([Result("Freiburg", "Germany", 47.99, 7.85)], None)
    ref = closed(window, dialog)
    del dialog
    assert_freed(ref)


def test_the_buttons_still_act(window, keyring, tmp_path, monkeypatch):
    """Each handler that is connected weakly gets what it needs."""
    path = str(tmp_path)
    group = FolderGroup(FolderList([path]))
    group.row_for(path).remove_button.emit("clicked")
    assert group.row_for(path) is None

    form = connection(window, keyring, tmp_path)
    button = next(w for w in descendants(form.network_rows[0])
                  if isinstance(w, Gtk.Button))
    button.emit("clicked")
    assert form.networks == []
    form.add_named.set_text("Cafe")
    form.add_named.emit("apply")
    assert form.networks == ["Cafe"] and form.add_named.get_text() == ""
    form.choose_data(b"no certificate", "client.p12")
    form.cert_remove.emit("clicked")
    assert form.certificate_data is None
    form.server_message.show("Wrong", form.remote)
    form.remote.set_text("https://other.example.org")
    assert form.server_message.text == ""

    upload = UploadForm(SimpleNamespace(upload_url=""), keyring,
                        lambda: Client("test/1"), description="Where")
    upload.test.emit("activated")
    assert upload.message.text == "Enter the upload address"

    opened = []
    dialog = ReportDialog(repo="o/r", app_name="Demo", version="1",
                          keyring=keyring, client=Client("test/1"),
                          opener=lambda window, url: opened.append(url))
    dialog.help_row.emit("activated")
    dialog._show_sent("https://github.com/o/r/issues/1")
    dialog.toolbar.get_content().get_child().emit("clicked")
    dialog.form_button.emit("clicked")
    assert opened[:2] == [TOKEN_PAGE, "https://github.com/o/r/issues/1"]
    assert opened[2].startswith("https://github.com/o/r/issues/new")

    search, stopped = SearchDialog(None), []
    monkeypatch.setattr(search, "close", lambda: stopped.append(1))
    search.entry.emit("stop-search")
    assert stopped == [1]


def test_weakly_calls_the_method_while_its_object_lives():
    class Page:
        def on_clicked(self, button, name):
            return button, name

    page = Page()
    handler = widgets.weakly(page.on_clicked)
    assert handler("button", "name") == ("button", "name")
    del page
    assert handler("button", "name") is None


def test_weakly_calls_a_widget_that_no_python_code_refers_to():
    """The widget is shown, but its Python object is gone: here because it
    holds no data, with PyGObject 3.56 for every widget. The handler must
    not take the widget for closed (Report a Problem's buttons did
    nothing), and must not keep it either."""
    hits = []

    class Row(Gtk.Box):
        def on_clicked(self, button, name):
            hits.append((self.get_name(), button.get_label(), name))

    Adw.init()
    parent, button = Gtk.Box(), Gtk.Button(label="Go")
    row = Row(name="row")
    row.append(button)
    button.connect("clicked", widgets.weakly(row.on_clicked), "name")
    parent.append(row)
    python_object, widget = weakref.ref(row), row.weak_ref()
    del row
    gc.collect()
    assert python_object() is None and widget() is not None
    button.emit("clicked")
    assert hits == [("row", "Go", "name")]
    parent.remove(parent.get_first_child())
    gc.collect()
    assert widget() is None
    button.emit("clicked")
    assert len(hits) == 1


def test_the_buttons_of_a_shown_report_dialog_act(window, keyring):
    """As in an app: only the window holds the dialog."""
    opened = []
    ReportDialog(repo="o/r", app_name="Demo", version="1", keyring=keyring,
                 client=Client("test/1"),
                 opener=lambda window, url: opened.append(url)).present(window)
    gc.collect()
    dialog = window.get_visible_dialog()
    help_row = dialog.help_row
    del dialog
    gc.collect()
    help_row.emit("activated")
    assert opened == [TOKEN_PAGE]
