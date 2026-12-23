"""The "What's New" dialog: per release its highlights, and the other
entries behind one row."""
import datetime

from gi.repository import Adw, GLib, Gtk

from phosh_toolkit.i18n import _


def date_text(date):
    """"2026-12-23" as "23 December 2026" with the month in the user's
    language; "" for anything else."""
    try:
        day = datetime.date.fromisoformat(date)
    except ValueError:
        return ""
    return GLib.DateTime.new_utc(day.year, day.month, day.day, 0, 0, 0) \
        .format(_("%-d %B %Y"))


class WhatsNewDialog(Adw.Dialog):
    """`releases` are release_notes.Release objects, newest first."""

    def __init__(self, releases):
        super().__init__(title=_("What's New"), content_width=480,
                         content_height=640)
        page = Adw.PreferencesPage()
        for release in releases:
            page.add(self._group(release))
        toolbar = Adw.ToolbarView(content=page)
        toolbar.add_top_bar(Adw.HeaderBar())
        self.set_child(toolbar)

    def _group(self, release):
        # The name is digits and dots, so it needs no markup escaping.
        group = Adw.PreferencesGroup(
            title=release.name if release.development
            else _("Version {version}").format(version=release.name),
            description=date_text(release.date))
        for entry in release.highlights:
            group.add(self._row(entry))
        if release.rest:
            more = Adw.ExpanderRow(title=_("More Improvements and Fixes"))
            count = Gtk.Label(label=str(len(release.rest)))
            count.add_css_class("dim-label")
            count.add_css_class("numeric")
            more.add_suffix(count)
            for entry in release.rest:
                more.add_row(self._row(entry))
            group.add(more)
        return group

    @staticmethod
    def _row(entry):
        # use_markup first: an entry may contain "&" or "<".
        return Adw.ActionRow(use_markup=False, title=entry)
