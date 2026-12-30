"""The headline of a page that shows a state (phosh-toolkit
docs/design.md, "Page composition", P1): an icon, a `title-1` heading and
one dimmed line. Style classes only, no CSS. The states with their looks
and texts stay in the app."""
from gi.repository import Gtk, Pango


class Headline(Gtk.Box):
    """Empty until set_state(). A vertical box: a button below the line is
    appended by the app."""

    def __init__(self, icon_size=64):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        # Decorative: the heading says the state.
        self._icon = Gtk.Image(pixel_size=icon_size, margin_bottom=6,
                               accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self._title = _label("title-1",
                             accessible_role=Gtk.AccessibleRole.HEADING)
        # Not `dimmed`, which has no effect before libadwaita 1.7.
        self._line = _label("dim-label", visible=False)
        for widget in (self._icon, self._title, self._line):
            self.append(widget)

    def set_state(self, icon, css_class, title, line=""):
        """Show a state: `icon` is an icon name, `css_class` the icon's
        style class (`accent`, `success`, `warning`, `error`, `dim-label`)
        or None. Without a `line` its label takes no room."""
        self._icon.set_from_icon_name(icon)
        self._icon.set_css_classes([css_class] if css_class else [])
        self._title.set_label(title)
        self._line.set_label(line)
        self._line.set_visible(bool(line))

    @property
    def title(self):
        return self._title.get_label()

    @property
    def line(self):
        return self._line.get_label()


def _label(css_class, **properties):
    # WORD_CHAR: a long word or path never makes the page wider than 360 px.
    return Gtk.Label(wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                     justify=Gtk.Justification.CENTER,
                     css_classes=[css_class], **properties)
