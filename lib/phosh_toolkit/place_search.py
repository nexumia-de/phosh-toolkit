"""Place search dialog on geocode.Geocoder: a bottom sheet on the phone,
a floating dialog on the desktop. Searches only when the user presses
Enter: the usage policy forbids search as you type
(docs/place-search.md)."""
import json
import logging
import urllib.error

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, GLib, GObject, Gtk  # noqa: E402

from phosh_toolkit import geocode, services, tasks, widgets  # noqa: E402
from phosh_toolkit.widgets import weakly  # noqa: E402

SEARCH_ICON = "system-search-symbolic"
COPYRIGHT_URL = "https://www.openstreetmap.org/copyright"

log = logging.getLogger("phosh_toolkit.place_search")


def _problem(error):
    """(icon, description) of the page for a failed search."""
    if isinstance(error, services.ServiceOff):
        return SEARCH_ICON, "Place search is paused for now, try again later"
    if isinstance(error, (urllib.error.HTTPError, ValueError)):
        return SEARCH_ICON, "The search service has a problem, try again later"
    return ("network-offline-symbolic",
            "Check the internet connection and try again")


def _cause(error):
    """What the log says about a failed search: types and numbers only,
    as the text of an error may contain the URL and with it the query."""
    if isinstance(error, urllib.error.HTTPError):
        return f"HTTPError {error.code}"
    if isinstance(error, json.JSONDecodeError):
        return (f"JSONDecodeError at {error.pos} of {len(error.doc)} "
                "characters")
    text = type(error).__name__
    if isinstance(error, OSError) and error.errno is not None:
        text += f" {error.errno}"
    # URLError has the real error as its reason, the geocoder's "bad
    # answer" (also a dropped connection) as its cause.
    inner = getattr(error, "reason", None)
    if not isinstance(inner, Exception):
        inner = error.__cause__
    return f"{text} from {_cause(inner)}" if inner else text


class SearchDialog(Adw.Dialog):
    """`chosen(name, latitude, longitude)` when the user picks a result;
    the dialog closes itself. `hint` is shown before the first search."""

    __gsignals__ = {
        "chosen": (GObject.SignalFlags.RUN_FIRST, None, (str, float, float)),
    }

    def __init__(self, geocoder, title="Search Places",
                 placeholder="Place or address",
                 hint="Enter a place or an address and press Enter"):
        super().__init__(title=title, content_width=420, content_height=560)
        self._geocoder = geocoder
        self._generation = 0

        self.entry = Gtk.SearchEntry(hexpand=True,
                                     placeholder_text=placeholder)
        self.entry.update_property([Gtk.AccessibleProperty.LABEL],
                                   ["Search places"])
        self.entry.connect("activate", weakly(self._on_activate))
        self.entry.connect("stop-search", weakly(self._on_stop_search))

        self.results = Gtk.ListBox(css_classes=["boxed-list"],
                                   selection_mode=Gtk.SelectionMode.NONE,
                                   valign=Gtk.Align.START)
        self.results.connect("row-activated", weakly(self._on_row_activated))
        found = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                        margin_start=12, margin_end=12, margin_top=6,
                        margin_bottom=12)
        found.append(self.results)
        text = GLib.markup_escape_text(geocode.ATTRIBUTION)
        found.append(Gtk.Label(
            label=f'<a href="{COPYRIGHT_URL}">{text}</a>', use_markup=True,
            wrap=True, css_classes=["caption", "dimmed"]))

        self.status = Adw.StatusPage(icon_name=SEARCH_ICON, title=title,
                                     description=hint,
                                     css_classes=["compact"])
        spinner = widgets.spinner()
        spinner.set_halign(Gtk.Align.CENTER)
        spinner.set_valign(Gtk.Align.CENTER)
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(self.status, "status")
        self.stack.add_named(spinner, "loading")
        self.stack.add_named(Gtk.ScrolledWindow(
            child=Adw.Clamp(child=found, maximum_size=560),
            hscrollbar_policy=Gtk.PolicyType.NEVER), "results")

        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(Adw.HeaderBar())
        view.add_top_bar(Adw.Clamp(child=self.entry, maximum_size=560,
                                   margin_start=12, margin_end=12,
                                   margin_bottom=6))
        self.set_child(view)
        # The dialog has no other purpose than typing.
        self.set_focus(self.entry)

    def _on_stop_search(self, _entry):
        self.close()

    def _on_activate(self, entry):
        query = entry.get_text()
        if not query.strip():
            return
        # A slower answer to an earlier search is dropped.
        self._generation += 1
        generation = self._generation
        self.stack.set_visible_child_name("loading")
        # The generation goes with the search, so that a bug in an
        # earlier one is dropped like its answer.
        tasks.run(self._search,
                  lambda answer, bug: self._on_done(generation, answer, bug),
                  query)

    def _search(self, query):
        """In a worker: (results, error). Being offline is no bug that
        tasks.run should log with a traceback."""
        try:
            return self._geocoder.search(query), None
        except (OSError, ValueError) as error:
            log.warning("search failed: %s", _cause(error))
            return [], error

    def _on_done(self, generation, answer, bug):
        if generation != self._generation:
            return
        found, error = answer or ([], ValueError(str(bug)))
        self._show(found, error)

    def _show(self, found, error):
        self.results.remove_all()
        if error is not None:
            icon, description = _problem(error)
            self._show_status(icon, "Search Unavailable", description)
        elif not found:
            self._show_status(SEARCH_ICON, "No Results Found",
                              "Try a different search")
        else:
            for result in found:
                # Plain text first, or a "&" in the title is a warning.
                row = Adw.ActionRow(use_markup=False, title=result.name,
                                    subtitle=result.detail, activatable=True)
                row.result = result
                self.results.append(row)
            self.stack.set_visible_child_name("results")

    def _show_status(self, icon, title, description):
        self.status.set_icon_name(icon)
        self.status.set_title(title)
        self.status.set_description(description)
        self.stack.set_visible_child_name("status")

    def _on_row_activated(self, _list, row):
        result = row.result
        self.close()
        self.emit("chosen", result.name, result.latitude, result.longitude)
