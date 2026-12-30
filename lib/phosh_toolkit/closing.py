"""Frees an app's closed pages and dialogs (docs/closed-pages.md, #200).

A button's handler that refers to its page keeps the page alive for good:
the button's parent widget holds the button too, and Python's cycle
collector follows a widget's handlers only while nobody but Python holds
it. So a page or dialog lets go of its content once it is closed; GTK then
frees the content and the handlers with it.

    closer = closing.Closer("nauta")        # the app's package
    closer.follow(window, window.nav)       # once per window
    closer.free_window(window)              # if the app outlives it

Afterwards the widgets of a closed page are gone. A late answer (a worker's
result, an idle callback) asks closed(page) before it touches them. Moved
here from Nauta."""
from gi.repository import Adw, Gio, GLib, Gtk

from phosh_toolkit import collector

# Milliseconds between two looks at a page that waits for an answer.
AGAIN = 500


def closed(widget):
    """Whether `widget`, a page, dialog or window, let go of its content:
    a late answer has nothing to fill any more."""
    return getattr(widget, "_closed", False)


def keep(widget):
    """Never empty `widget`, a page or dialog that the app holds and shows
    again after it was closed. Returns it."""
    widget._kept = True
    return widget


class Closer:
    """Empties the closed pages and dialogs of one app: the classes from
    `package` and plain Adw.Dialog and Adw.AlertDialog. Others (the
    toolkit's) are left alone, their late answers may not ask closed()."""

    def __init__(self, package):
        self.package = package
        # An emptied page that refers to itself is left to the cycle
        # collector, which must not run on a worker (#253).
        collector.install()

    def follow(self, window, nav=None):
        """From now on free the closed dialogs of `window` and the pages
        popped off `nav`, if the window has a navigation view."""
        if nav is not None:
            nav.connect("popped", self._popped)
        dialogs = window.get_dialogs()

        def changed(dialogs, position, removed, added):
            for dialog in list(dialogs)[position:position + added]:
                dialog.connect("closed", self.when_out)
        dialogs.connect("items-changed", changed)
        window._followed_dialogs = dialogs  # the signal ends with the list

    def free_window(self, window):
        """Free `window`, an Adw.Window or Adw.ApplicationWindow, with its
        pages, dialogs and actions once it is closed for good. For an app
        that runs on without a window; the window's own late answers ask
        closed(window). Hiding it changes nothing. Besides follow()."""
        # Not "destroy": GTK 4 emits it only when nothing holds the window.
        window.connect("unrealize", self._window_out)

    def _window_out(self, window):
        # After the other handlers of the signal, which may use its parts.
        GLib.idle_add(self._free_window, window, priority=GLib.PRIORITY_DEFAULT)

    def _free_window(self, window):
        # A window that is not closed is unrealized to change its display.
        if closed(window) or window in list(Gtk.Window.get_toplevels()):
            return GLib.SOURCE_REMOVE
        window.set_focus(None)
        for dialog in list(window.get_dialogs()):
            dialog.force_close()
            self.when_out(dialog)
        window._closed = True
        inner = _inside(window)
        for widget in inner:
            if isinstance(widget, Adw.NavigationView):
                self.replace(widget, [])
        for widget in inner:        # in a split view
            if isinstance(widget, Adw.NavigationPage) and self._is_own(widget) \
                    and widget.get_parent() is not None \
                    and not getattr(widget, "_kept", False):
                self._free(widget, parted=False)
        for controller in list(window.observe_controllers()):
            window.remove_controller(controller)
        if isinstance(window, Gio.ActionMap):
            for name in window.list_actions():
                window.remove_action(name)
        window.set_content(None)
        _forget(window, inner)
        # Not left to the collector's timer as a page is: a window is
        # large, and the timer may take 5 minutes. After the split views:
        # their handlers may refer to the window.
        _hold_split_views(inner, lambda: collector.free(window))
        return GLib.SOURCE_REMOVE

    def replace(self, nav, pages):
        """nav.replace(), which pops nothing, then free the pages that
        were on it and are not in `pages`."""
        old = [page for page in nav.get_navigation_stack() if page not in pages]
        taken = _take_focus(nav, old)
        nav.replace(pages)
        if taken and _give_focus(nav):
            nav.add_tick_callback(_give_focus)
        for page in old:
            self.when_out(page)

    def _popped(self, nav, page):
        # libadwaita has moved the focus already, unless nothing on the
        # page below takes it.
        if _take_focus(nav, [page]) and _give_focus(nav):
            nav.add_tick_callback(_give_focus)
        self.when_out(page)

    def when_out(self, widget, *_):
        """Free `widget`, which is closing, once it has no parent: it is
        still drawn while it slides out. Not within the signal, and at
        default priority: an idle source never runs while something keeps
        drawing."""
        def look(*_):
            if widget.get_parent() is None and handlers:
                widget.disconnect(handlers.pop())
                GLib.idle_add(self._free, widget, priority=GLib.PRIORITY_DEFAULT)
        if getattr(widget, "_kept", False) or not (
                type(widget) in (Adw.Dialog, Adw.AlertDialog)
                or self._is_own(widget)):
            return
        handlers = [widget.connect("notify::parent", look)]
        look()

    def _is_own(self, widget):
        module = type(widget).__module__
        return module == self.package or module.startswith(self.package + ".")

    def _free(self, widget, parted=True):
        """`parted`: only without a parent; a page in a closed window's
        split view still has one."""
        if parted and widget.get_parent() is not None:
            return GLib.SOURCE_REMOVE       # shown again
        # Only True: an app may call a widget so (Ephyra's player page).
        if getattr(widget, "waiting", False) is True:
            # The answer still reads its fields (the address to save).
            if isinstance(widget, Adw.PreferencesDialog):
                # But nobody can sign in on the proxy's login page any
                # more; taken away, it answers.
                widget.pop_subpage()
            GLib.timeout_add(AGAIN, self._free, widget, parted)
            return GLib.SOURCE_REMOVE
        self._let_go(widget)
        return GLib.SOURCE_REMOVE

    def _let_go(self, widget):
        """Take the content out of a page or dialog that nobody sees."""
        if closed(widget):
            return
        widget._closed = True
        inner = _inside(widget)
        for controller in list(widget.observe_controllers()):
            widget.remove_controller(controller)
        if isinstance(widget, Adw.PreferencesDialog):
            for page in inner:
                # Not libadwaita's own page for its search results.
                if isinstance(page, Adw.PreferencesPage) \
                        and page.get_ancestor(Adw.ViewStack) is not None:
                    widget.remove(page)
                elif isinstance(page, Adw.NavigationPage) and self._is_own(page):
                    widget.pop_subpage()
                    self._let_go(page)
        elif isinstance(widget, Adw.AlertDialog):
            widget.set_extra_child(None)
        else:
            widget.set_child(None)
        _forget(widget, inner)
        _hold_split_views(inner)


def _hold_split_views(inner, then=lambda: None):
    """Keep the split views in `inner`, which was just emptied, until
    libadwaita is done with them, then call `then`. Turning the page of a
    collapsed AdwNavigationSplitView adds an idle callback that writes into
    the view without a reference to it (1.5.0 and 1.9.1): freed before, the
    app crashes later, anywhere (#256). An idle source of the same priority
    that is added later runs later."""
    views = [widget for widget in inner
             if isinstance(widget, Adw.NavigationSplitView)]

    def release():
        views.clear()
        then()
        return GLib.SOURCE_REMOVE

    if views:
        GLib.idle_add(release, priority=GLib.PRIORITY_DEFAULT_IDLE)
    else:
        then()


def _forget(widget, inner):
    """Delete the attributes of `widget` that are or hold one of `inner`."""
    for name, value in list(vars(widget).items()):
        parts = value.values() if isinstance(value, dict) else \
            value if isinstance(value, (list, tuple)) else (value,)
        if any(isinstance(part, Gtk.Widget) and part in inner for part in parts):
            delattr(widget, name)


def _take_focus(nav, pages):
    """Whether the keyboard focus was in one of `pages`, which leave
    `nav`; then nothing has it any more. GTK 4.14 with libadwaita 1.5 keeps
    a page for good that leaves with the focus in its back button (#232)."""
    root = nav.get_root()
    focus = root.get_focus() if root is not None else None
    if focus is None or not any(focus is page or focus.is_ancestor(page)
                                for page in pages):
        return False
    root.set_focus(None)
    return True


def _give_focus(nav, *_):
    """The focus to the visible page of `nav`, where GTK would have moved
    it, unless the app has set it meanwhile. Not through `nav`: it would
    try the page that slides out too. Not before the page has its size:
    GTK goes by the position of the widgets, and without one a text field
    comes before the back button and opens the on-screen keyboard."""
    page, root = nav.get_visible_page(), nav.get_root()
    if page is None or root is None or root.get_focus() is not None:
        return GLib.SOURCE_REMOVE
    if page.get_width() == 0:
        return GLib.SOURCE_CONTINUE
    page.child_focus(Gtk.DirectionType.TAB_FORWARD)
    return GLib.SOURCE_REMOVE


def _inside(widget):
    """All widgets in `widget`."""
    found = [widget]
    for parent in found:        # grows
        child = parent.get_first_child()
        while child is not None:
            found.append(child)
            child = child.get_next_sibling()
    return found[1:]
