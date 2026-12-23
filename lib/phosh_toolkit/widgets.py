"""Small widgets every app needs: spinner, loading and error pages, a box
of fixed aspect ratio for artwork, and the cleanup of custom widgets and
of closed pages."""
import weakref

from gi.repository import Adw, GObject, Gtk


def weakly(method):
    """A signal handler that calls the bound `method` while its object
    lives. For a widget inside the object whose method it calls: a strong
    handler would keep the object for good, because the button's parent
    holds the button as well, and Python's cycle collector follows a
    widget's handlers only while nobody but Python holds the widget
    (#199).

    The widget itself is watched, not its Python object: that one goes as
    soon as no Python code refers to it, while the widget is still shown
    (always with PyGObject 3.56), and PyGObject makes a new one when it is
    needed."""
    owner, function = method.__self__, method.__func__
    ref = owner.weak_ref() if isinstance(owner, GObject.Object) \
        else weakref.ref(owner)
    del owner, method       # `call` must not keep them

    def call(*args):
        alive = ref()
        return function(alive, *args) if alive is not None else None
    return call


def spinner():
    if hasattr(Adw, "Spinner"):    # libadwaita 1.6
        return Adw.Spinner(width_request=32, height_request=32)
    widget = Gtk.Spinner(width_request=32, height_request=32)
    widget.start()
    return widget


def button_row(title):
    """A row that acts as a button: it emits "activated" when tapped."""
    if hasattr(Adw, "ButtonRow"):  # libadwaita 1.6
        return Adw.ButtonRow(title=title)
    return Adw.ActionRow(title=title, activatable=True)


def loading_page():
    page = Adw.StatusPage(vexpand=True)
    page.set_child(spinner())
    return page


def error_page(title, description, retry=None,
               icon_name="network-error-symbolic"):
    page = Adw.StatusPage(icon_name=icon_name, title=title,
                          description=description, vexpand=True)
    if retry:
        button = Gtk.Button(label="Try Again", halign=Gtk.Align.CENTER)
        button.add_css_class("pill")
        button.connect("clicked", lambda *_: retry())
        page.set_child(button)
    return page


class Ratio(Gtk.Widget):
    """Gives its child the height that matches its width at a fixed aspect
    ratio (width / height), also before an image is loaded."""

    def __init__(self, ratio, child, natural_width=0, max_height=0):
        super().__init__()
        self.ratio = ratio
        # Wide windows: crop instead of growing past this (0: no limit).
        self.max_height = max_height
        self.natural_width = natural_width
        self.child = child
        child.set_parent(self)
        unparent_children_on_destroy(self)

    def set_ratio(self, ratio):
        if ratio != self.ratio:
            self.ratio = ratio
            self.queue_resize()

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            minimum = self.child.measure(orientation, -1)[0]
            return minimum, max(minimum, self.natural_width), -1, -1
        width = for_size if for_size > 0 else self.natural_width
        height = int(round(width / self.ratio))
        if self.max_height:
            height = min(height, self.max_height)
        return height, height, -1, -1

    def do_size_allocate(self, width, height, baseline):
        self.child.allocate(width, height, baseline, None)


def unparent_children_on_destroy(widget):
    """For a custom Gtk.Widget that calls set_parent() on its children.
    PyGObject never calls a do_dispose override; "destroy" is emitted from
    GTK's own dispose, also after the Python object is collected. A child
    left behind crashes GTK at the next style change (nexumia-de/nauta#63)."""
    widget.connect("destroy", _unparent_children)


def _unparent_children(widget):
    while (child := widget.get_first_child()) is not None:
        child.unparent()
