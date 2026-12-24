"""The headline of a state page (docs/design.md, P1)."""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from phosh_toolkit.headline import Headline  # noqa: E402

WARNING = "dialog-warning-symbolic"


def _parts(headline):
    """The icon, the heading and the line, in the order shown."""
    return list(headline)


def test_a_state_is_an_icon_a_heading_and_a_dimmed_line():
    Adw.init()
    headline = Headline()
    headline.set_state(WARNING, "warning", "Not Set Up", "Follow the steps")
    icon, title, line = _parts(headline)
    assert icon.get_icon_name() == WARNING
    assert icon.get_pixel_size() == 64
    assert icon.has_css_class("warning")
    assert icon.get_accessible_role() == Gtk.AccessibleRole.PRESENTATION
    assert title.has_css_class("title-1")
    assert title.get_accessible_role() == Gtk.AccessibleRole.HEADING
    assert line.has_css_class("dim-label") and line.get_visible()
    assert (headline.title, headline.line) == ("Not Set Up",
                                               "Follow the steps")


def test_the_next_state_leaves_nothing_of_the_last_one():
    Adw.init()
    headline = Headline(icon_size=48)
    headline.set_state(WARNING, "warning", "Stopped", "The log says why")
    headline.set_state("object-select-symbolic", "success", "Ready")
    icon, title, line = _parts(headline)
    assert icon.get_pixel_size() == 48
    assert icon.get_icon_name() == "object-select-symbolic"
    assert icon.get_css_classes() == ["success"]
    assert title.get_label() == "Ready"
    assert headline.line == "" and not line.get_visible()
    headline.set_state(WARNING, None, "Starting…")
    assert icon.get_css_classes() == []


def test_texts_are_plain_and_never_wider_than_the_phone():
    Adw.init()
    headline = Headline()
    path = "/run/user/10000/" + "a-long-folder-name" * 5
    headline.set_state(WARNING, "warning", "Waiting for <Home> & "
                       + "Donaudampfschifffahrtsgesellschaft", path)
    assert headline.title.startswith("Waiting for <Home> &")
    assert _parts(headline)[1].get_text() == headline.title
    minimum = headline.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
    assert minimum <= 336   # 360 px less the margins of a page


def test_a_button_goes_below_the_line():
    Adw.init()
    headline = Headline()
    button = Gtk.Button(label="Check Again")
    headline.append(button)
    headline.set_state(WARNING, "warning", "Not Set Up", "Follow the steps")
    assert _parts(headline)[-1] is button
