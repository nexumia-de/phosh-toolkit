"""pytest plugin of scripts/test-in-runtime.sh: no icon is freed while the
tests run. GTK 4.24.2 can crash when the thread that loads an icon drops the
last reference to it while the main thread looks the same icon up
(docs/runtime-tests.md, "GTK's icon cache")."""
import ctypes

import pytest

# Pointers before "constructed" in GObjectClass (gobject.h, stable ABI).
_CONSTRUCTED = 9 * ctypes.sizeof(ctypes.c_void_p)

_kept = False


def _constructed(type_):
    """The slot for "constructed" in the class of a GType."""
    class_ref = ctypes.CDLL("libgobject-2.0.so.0").g_type_class_ref
    class_ref.restype = ctypes.c_void_p
    class_ref.argtypes = [ctypes.c_size_t]
    return ctypes.c_void_p.from_address(class_ref(type_) + _CONSTRUCTED)


def _keep_icons():
    """Let every new icon take a reference to itself. In C alone: GTK makes
    its icons itself, out of Python's sight."""
    get_type = ctypes.CDLL("libgtk-4.so.1").gtk_icon_paintable_get_type
    get_type.restype = ctypes.c_size_t
    slot = _constructed(get_type())
    g_type_object = 20 << 2
    if slot.value != _constructed(g_type_object).value:
        # This GTK has something of its own to do there.
        return False
    ref = ctypes.CDLL("libgobject-2.0.so.0").g_object_ref
    slot.value = ctypes.cast(ref, ctypes.c_void_p).value
    return True


# Not when the plugin is loaded: loading GLib reads the environment, which
# an app's conftest.py may still change.
@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop():
    global _kept
    _kept = _keep_icons()


def pytest_terminal_summary(terminalreporter):
    if not _kept:
        terminalreporter.write_line(
            "keep_icons: no effect, GTK's icon cache may crash the run")
