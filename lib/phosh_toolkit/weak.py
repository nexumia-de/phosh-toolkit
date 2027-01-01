"""Signal handlers that do not keep the object whose method they call
(phosh-toolkit docs/closed-pages.md). Also `widgets.weakly`, the name
apps use. No GTK."""
import weakref

from gi.repository import GObject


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
