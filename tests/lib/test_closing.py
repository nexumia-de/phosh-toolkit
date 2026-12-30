"""closing.Closer empties closed pages and dialogs, so that nothing holds
them any more (#200). The pages here hold themselves the usual way: a
button in them calls one of their methods. Needs a display. What this does
not show: the late answers of a real app, and the memory of a phone."""
import gc
import subprocess
import sys
import threading
import time
import weakref

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from phosh_toolkit import collector  # noqa: E402
from phosh_toolkit.closing import Closer, _inside, closed, keep  # noqa: E402
from phosh_toolkit.testing import run_until  # noqa: E402


def held(widget):
    """Content for `widget` with a button that keeps `widget` alive."""
    widget.button = Gtk.Button(label="Save")
    widget.button.connect("clicked", widget.on_clicked)
    widget.rows = {"save": widget.button}
    box = Gtk.Box()
    box.append(widget.button)
    return box


class Page(Adw.NavigationPage):
    def __init__(self):
        super().__init__(title="Page")
        self.set_child(held(self))

    def on_clicked(self, *_):
        pass


class HeaderPage(Page):
    """With a header bar, whose back button GTK focuses like any other."""

    def __init__(self):
        super().__init__()
        content = self.get_child()
        self.set_child(None)
        view = Adw.ToolbarView(content=content)
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)


class Dialog(Adw.Dialog):
    def __init__(self):
        super().__init__(title="Dialog")
        self.set_child(held(self))

    def on_clicked(self, *_):
        pass


class Preferences(Adw.PreferencesDialog):
    waiting = False

    def __init__(self):
        super().__init__()
        group = Adw.PreferencesGroup()
        group.add(held(self))
        page = Adw.PreferencesPage()
        page.add(group)
        self.add(page)

    def on_clicked(self, *_):
        pass


class Alert(Adw.AlertDialog):
    def __init__(self):
        super().__init__(heading="Alert")
        self.add_response("cancel", "Cancel")
        self.set_extra_child(held(self))

    def on_clicked(self, *_):
        pass


@pytest.fixture
def window():
    Adw.init()
    win = Adw.ApplicationWindow(default_width=360, default_height=720)
    win.nav = Adw.NavigationView()
    win.root = Adw.NavigationPage(title="Root", child=Gtk.Label())
    win.nav.add(win.root)
    win.set_content(win.nav)
    win.closer = Closer(__name__)
    win.closer.follow(win, win.nav)
    win.present()
    run_until(lambda: win.nav.get_height() > 0)
    yield win
    win.destroy()


def wait(seconds):
    end = time.monotonic() + seconds
    run_until(lambda: time.monotonic() > end)


def is_freed(ref, seconds=3):
    def gone():
        gc.collect()
        return ref() is None
    try:
        run_until(gone, seconds)
    except TimeoutError:
        return False
    return True


def pop(window, page):
    window.nav.pop()
    run_until(lambda: page.get_parent() is None)


def push_focused(window):
    """A page that slid in, with the focus in its back button. Returns a
    weak reference to GTK's object: the page that GTK keeps has no Python
    object any more."""
    page = HeaderPage()
    window.nav.push(page)
    run_until(page.get_mapped)
    wait(0.4)
    back = next(widget for widget in _inside(page)
                if type(widget).__name__ == "AdwBackButton")
    assert back.get_first_child().grab_focus()
    assert window.get_focus().is_ancestor(page)
    return page.weak_ref()


def show(window, dialog):
    dialog.present(window)
    run_until(lambda: dialog.get_height() > 0)


def close(dialog):
    # libadwaita 1.5 forgets a close() that comes while the dialog opens.
    run_until(lambda: (dialog.force_close(), dialog.get_parent() is None)[1])


def test_a_page_nobody_empties_stays(window):
    """Without a closer the page stays: if this fails, the tests below
    show nothing."""
    nav = Adw.NavigationView()
    nav.add(Adw.NavigationPage(title="Root", child=Gtk.Label()))
    window.set_content(nav)
    page = Page()
    nav.push(page)
    ref = weakref.ref(page)
    nav.pop()
    run_until(lambda: page.get_parent() is None)
    del page
    assert not is_freed(ref, 0.5)


def test_a_popped_page_is_freed(window):
    page = Page()
    window.nav.push(page)
    ref = weakref.ref(page)
    window.nav.pop()
    # It slides out with its content.
    assert page.get_parent() is not None and page.get_child() is not None
    assert not closed(page)
    run_until(lambda: closed(page))
    assert page.get_parent() is None and page.get_child() is None
    # Its attributes held the button too.
    assert not hasattr(page, "button") and not hasattr(page, "rows")
    del page
    assert is_freed(ref)


def test_all_pages_popped_at_once_are_freed(window):
    refs = []
    for _ in range(3):
        page = Page()
        window.nav.push(page)
        refs.append(weakref.ref(page))
    del page
    window.nav.pop_to_page(window.root)
    assert all(is_freed(ref) for ref in refs)


def test_replaced_pages_are_freed_but_not_those_that_remain(window):
    stays, goes = Page(), Page()
    window.nav.push(stays)
    window.nav.push(goes)
    ref = weakref.ref(goes)
    del goes
    window.closer.replace(window.nav, [window.root, stays])
    assert is_freed(ref)
    assert not closed(stays) and stays.get_child() is not None


def test_a_page_replaced_with_the_focus_in_it_is_freed(window):
    """Its successor gets the focus, as GTK would do it (#232)."""
    refs = []
    for _ in range(3):
        refs.append(push_focused(window))
        page = Page()
        window.closer.replace(window.nav, [window.root, page])
        run_until(lambda: window.get_focus() is page.button)
    assert all(is_freed(ref) for ref in refs)


def test_a_new_page_opens_with_the_focus_in_its_back_button(window):
    """As with nav.replace() alone, not in its text field, which would
    open the on-screen keyboard."""
    push_focused(window)
    page = HeaderPage()
    page.get_child().set_content(Gtk.Entry())
    window.closer.replace(window.nav, [window.root, page])
    run_until(lambda: window.get_focus() is not None)
    assert type(window.get_focus().get_parent()).__name__ == "AdwBackButton"
    assert window.get_focus().is_ancestor(page)


@pytest.mark.parametrize("how", ["replaced", "popped"])
def test_a_page_with_the_focus_is_freed_if_no_other_takes_it(window, how):
    """The first page is only a label."""
    ref = push_focused(window)
    if how == "replaced":
        window.closer.replace(window.nav, [window.root])
    else:
        window.nav.pop()
    assert is_freed(ref)
    assert window.get_focus() is None


def test_replacing_leaves_the_focus_in_a_page_that_remains(window):
    goes, stays = Page(), HeaderPage()
    window.nav.push(goes)
    window.nav.push(stays)
    run_until(stays.get_mapped)
    stays.button.grab_focus()
    window.closer.replace(window.nav, [window.root, stays])
    assert window.get_focus() is stays.button


def test_replacing_leaves_the_focus_in_a_dialog(window):
    window.nav.push(Page())
    dialog = Dialog()
    show(window, dialog)
    dialog.button.grab_focus()
    window.closer.replace(window.nav, [Page()])
    wait(0.4)
    assert window.get_focus() is dialog.button


@pytest.mark.parametrize("make", [Dialog, Preferences, Alert])
def test_a_closed_dialog_is_freed(window, make):
    dialog = make()
    show(window, dialog)
    ref = weakref.ref(dialog)
    close(dialog)
    del dialog
    assert is_freed(ref)


def test_a_plain_dialog_is_freed(window):
    dialog = Adw.Dialog(title="Plain")
    button = Gtk.Button(label="Close")
    button.connect("clicked", lambda *_: dialog.close())
    dialog.set_child(button)
    show(window, dialog)
    ref = weakref.ref(dialog)
    close(dialog)
    assert dialog.get_child() is not None   # not within the signal
    del dialog, button
    assert is_freed(ref)


def test_a_window_without_a_navigation_view_can_be_followed():
    Adw.init()
    window = Adw.ApplicationWindow(content=Gtk.Label())
    Closer(__name__).follow(window)
    window.present()
    dialog = Dialog()
    show(window, dialog)
    ref = weakref.ref(dialog)
    close(dialog)
    del dialog
    assert is_freed(ref)
    window.destroy()


def test_a_subpage_of_preferences_is_freed(window):
    dialog, page = Preferences(), Page()
    show(window, dialog)
    dialog.push_subpage(page)
    refs = [weakref.ref(dialog), weakref.ref(page)]
    close(dialog)
    del dialog, page
    assert all(is_freed(ref) for ref in refs)


def test_a_page_shown_again_at_once_keeps_its_content(window):
    page = Page()
    window.nav.push(page)
    pop(window, page)
    window.nav.push(page)
    wait(0.3)
    assert not closed(page) and page.get_child() is not None


def test_a_kept_page_can_be_shown_again_later(window):
    page = keep(Page())
    for _ in range(2):
        window.nav.push(page)
        pop(window, page)
        wait(0.2)
        assert not closed(page) and page.get_child() is not None


def test_a_page_of_another_package_is_left_alone(window):
    window.closer.package = "test_clos"     # a prefix, not a package of it
    page = Page()
    window.nav.push(page)
    pop(window, page)
    wait(0.2)
    assert not closed(page) and page.get_child() is not None


def test_a_waiting_dialog_keeps_its_fields_until_the_answer(window):
    dialog = Preferences()
    show(window, dialog)
    dialog.waiting = True
    ref = weakref.ref(dialog)
    close(dialog)
    wait(0.7)       # longer than closing.AGAIN
    assert not closed(dialog) and dialog.button.get_label() == "Save"
    dialog.waiting = False
    del dialog
    assert is_freed(ref)


def test_a_widget_called_waiting_is_no_pending_answer(window):
    """Ephyra's player page calls its spinner so."""
    page = Page()
    page.waiting = Gtk.Box()
    page.get_child().append(page.waiting)
    window.nav.push(page)
    ref = weakref.ref(page)
    pop(window, page)
    del page
    assert is_freed(ref)


# Closed windows

class Window(Adw.ApplicationWindow):
    """Holds itself in the usual ways: by an action, by a handler on its
    navigation view and by its pages."""

    def __init__(self, free=True):
        super().__init__(default_width=360, default_height=720)
        action = Gio.SimpleAction.new("act", None)
        action.connect("activate", lambda *_: self.act())
        self.add_action(action)
        self.nav = Adw.NavigationView()
        self.nav.connect("popped", lambda *_: self.act())
        self.toasts = Adw.ToastOverlay(child=self.nav)
        self.set_content(self.toasts)
        self.list = Page()
        self.split = Adw.NavigationSplitView(sidebar=self.list,
                                             content=Page())
        self.nav.replace([Adw.NavigationPage(title="Main", child=self.split)])
        self.nav.push(Page())
        closer = Closer(__name__)
        closer.follow(self, self.nav)
        if free:
            closer.free_window(self)
        self.present()
        run_until(lambda: self.nav.get_height() > 0)

    def act(self):
        pass


def window_refs(window):
    """To GTK's objects: a shown widget can be without its Python object."""
    pages = [part.weak_ref() for part in _inside(window)
             if type(part) is Page]
    assert len(pages) == 3
    return [window.weak_ref(), *pages]


def test_a_closed_window_nobody_frees_stays():
    """The reason for free_window(): fails once GTK or PyGObject frees it."""
    Adw.init()
    window = Window(free=False)
    refs = window_refs(window)
    window.close()
    del window
    wait(0.3)
    gc.collect()
    assert all(ref() for ref in refs)


@pytest.mark.parametrize("how", ["close", "destroy"])
def test_a_closed_window_is_freed_with_its_pages(how):
    Adw.init()
    refs = []
    for _ in range(3):
        window = Window()
        refs += window_refs(window)
        getattr(window, how)()
        del window
    assert all(is_freed(ref) for ref in refs)


@pytest.mark.parametrize("make", [Dialog, Preferences, Alert])
def test_a_window_destroyed_with_an_open_dialog_is_freed(make):
    """With the focus in the dialog, as after a tap."""
    Adw.init()
    window = Window()
    dialog = make()
    show(window, dialog)
    dialog.button.grab_focus()
    refs = [*window_refs(window), dialog.weak_ref()]
    window.destroy()
    del window, dialog
    assert all(is_freed(ref) for ref in refs)


def test_a_hidden_window_keeps_its_content():
    """Nauta hides its window while music plays."""
    Adw.init()
    window = Window()
    window.set_visible(False)
    wait(0.2)
    assert not closed(window) and window.toasts.get_child() is window.nav
    window.present()
    run_until(window.get_mapped)
    assert window.lookup_action("act") is not None
    window.destroy()


def test_a_late_answer_can_ask_whether_its_window_is_closed():
    Adw.init()
    window = Window()
    assert not closed(window)
    window.close()
    run_until(lambda: closed(window))
    assert not hasattr(window, "nav") and window.get_content() is None
    assert window.list_actions() == []


@pytest.mark.parametrize("collapsed", [False, True])
def test_a_window_with_a_split_view_is_freed(collapsed):
    """Collapsed, libadwaita puts its pages on a navigation view."""
    Adw.init()
    window = Window()
    window.split.set_collapsed(collapsed)
    wait(0.1)
    refs = window_refs(window)
    window.close()
    del window
    assert all(is_freed(ref) for ref in refs)


@pytest.mark.parametrize("where", ["pushed", "in a split view"])
def test_a_waiting_page_keeps_its_fields_when_its_window_is_closed(where):
    Adw.init()
    window = Window()
    page = window.nav.get_visible_page() if where == "pushed" else window.list
    page.waiting = True
    window.close()
    run_until(lambda: closed(window))
    wait(0.7)       # longer than closing.AGAIN
    assert not closed(page) and page.button.get_label() == "Save"
    page.waiting = False
    ref = page.weak_ref()
    del page, window
    assert is_freed(ref)


def test_a_kept_page_outlives_its_window():
    Adw.init()
    window = Window()
    page = keep(Page())
    window.nav.push(page)
    window.close()
    run_until(lambda: closed(window))
    wait(0.2)
    assert not closed(page) and page.get_child() is not None


@pytest.fixture
def no_automatic_runs():
    """Only what the toolkit collects itself."""
    enabled = gc.isenabled()
    gc.collect()
    gc.disable()
    yield
    if enabled:
        gc.enable()


def looping_window():
    """A window that a Python object of its own refers to, as an app's
    helper does: only the cycle collector frees it. Returns it with the
    list of the threads it is destroyed on."""
    Adw.init()
    window = Window()
    window.helper = {"window": window}
    threads = []
    window.weak_ref(lambda: threads.append(threading.current_thread()))
    return window, threads


def test_a_closed_window_is_collected_on_the_main_thread(no_automatic_runs):
    """At once, not when Python's collector happens to run (#253)."""
    window, threads = looping_window()
    window.close()
    del window
    run_until(lambda: threads, collector.AGAIN / 2)
    assert threads == [threading.main_thread()]


def test_a_window_a_worker_still_holds_is_collected_later(
        no_automatic_runs, monkeypatch):
    monkeypatch.setattr(collector, "AGAIN", 1)
    window, threads = looping_window()
    done = threading.Event()
    worker = threading.Thread(target=lambda window: done.wait(), args=(window,))
    worker.start()
    window.close()
    del window
    wait(0.5)
    assert threads == []
    done.set()
    worker.join()
    run_until(lambda: threads)
    assert threads == [threading.main_thread()]


def test_a_window_held_for_good_is_not_looked_at_for_ever(monkeypatch):
    monkeypatch.setattr(collector, "AGAIN", 0)
    runs = []
    monkeypatch.setattr(gc, "collect", lambda generation=2: runs.append(generation))
    window, threads = looping_window()
    window.close()
    run_until(lambda: len(runs) >= collector.TRIES)
    wait(0.3)
    # The collector's own timer may come in between once.
    assert len(runs) <= collector.TRIES + 1 and threads == []


def test_a_closer_keeps_the_collector_off_the_workers():
    """Closed pages are not collected at once, so an app without `tasks`
    needs the collector on the main loop too."""
    code = """if True:
        import gc
        from gi.repository import GLib
        from phosh_toolkit.closing import Closer
        Closer("app")
        loop = GLib.MainLoop()
        GLib.timeout_add(50, loop.quit)
        loop.run()
        print(gc.isenabled())"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True,
                            text=True, env={"PYTHONPATH": ":".join(sys.path)})
    assert result.stdout.strip() == "False", result.stderr


# Split views and libadwaita's idle callback (#256)

def turn(split):
    """Turn the page of the collapsed `split`, for which libadwaita adds an
    idle callback that writes into the view without a reference to it.
    Returns the list of what happens next: "callback" (an idle source added
    right after libadwaita's runs right after it) and "freed". The write
    itself shows only in valgrind or as a crash later on."""
    events = []
    split.weak_ref(lambda: events.append("freed"))
    split.set_show_content(not split.get_show_content())
    GLib.idle_add(lambda: events.append("callback"),
                  priority=GLib.PRIORITY_DEFAULT_IDLE)
    return events


def test_a_split_view_outlives_its_callback_when_its_window_closes():
    Adw.init()
    window = Window()
    window.split.set_collapsed(True)
    window.nav.pop()
    wait(0.4)
    events = turn(window.split)
    window.close()
    del window
    run_until(lambda: len(events) == 2)
    assert events == ["callback", "freed"]


@pytest.mark.parametrize("make", [Page, Dialog])
def test_a_split_view_outlives_its_callback_when_its_page_closes(window, make):
    """Without animations a page leaves at once."""
    settings = Gtk.Settings.get_default()
    animated = settings.props.gtk_enable_animations
    settings.props.gtk_enable_animations = False
    try:
        page = make()
        split = Adw.NavigationSplitView(
            collapsed=True, sidebar=Adw.NavigationPage(title="Sidebar"),
            content=Adw.NavigationPage(title="Content"))
        page.get_child().append(split)
        if make is Page:
            window.nav.push(page)
            run_until(page.get_mapped)
        else:
            show(window, page)
        wait(0.2)
        events = turn(split)
        if make is Page:
            window.nav.pop()
        else:
            page.force_close()
        del page, split
        run_until(lambda: len(events) == 2)
    finally:
        settings.props.gtk_enable_animations = animated
    assert events == ["callback", "freed"]


def test_a_window_its_split_view_refers_to_is_collected_at_once(
        no_automatic_runs):
    """The view is held for its callback; the collection comes after that,
    not collector.AGAIN later."""
    window, threads = looping_window()
    window.split.connect("notify::collapsed", lambda *_, w=window: w.act())
    window.close()
    del window
    run_until(lambda: threads, collector.AGAIN / 2)
    assert threads == [threading.main_thread()]
