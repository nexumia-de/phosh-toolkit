"""The home Wi-Fi rows of the connection form's "Home Network" group: one
row per saved network with a remove button, "Add Current Wi-Fi" and
"Add Wi-Fi by Name" (phosh-toolkit docs/shared-connection.md). Owned by
connection_form.ConnectionForm."""
from gi.repository import Adw, GLib, Gtk

from phosh_toolkit.widgets import weakly


class HomeNetworks:
    """The Wi-Fi list in `group` (an Adw.PreferencesGroup), after the rows
    already in it.

    - `networks`: the saved network names; the list is copied and edited
      in place, read it back from `self.networks`.
    - `current_ssids`: the names of the Wi-Fi networks the device is
      connected to (network.current_ssids()), or None if unknown."""

    def __init__(self, group, networks, current_ssids):
        self.group = group
        self.networks = list(networks)
        self.current_ssids = current_ssids
        self.rows = []
        self.add_current = Adw.ActionRow(title="Add Current Wi-Fi",
                                         activatable=True)
        self.add_current.add_prefix(Gtk.Image(icon_name="list-add-symbolic"))
        self.add_current.connect("activated", weakly(self.on_add_current))
        group.add(self.add_current)
        self.add_named = Adw.EntryRow(title="Add Wi-Fi by Name",
                                      show_apply_button=True)
        self.add_named.connect("apply", weakly(self._on_add_named))
        group.add(self.add_named)
        self._refresh_networks()
        self._refresh_current()

    def _refresh_networks(self):
        for row in self.rows:
            self.group.remove(row)
        self.rows = []
        for ssid in self.networks:
            row = Adw.ActionRow(title=GLib.markup_escape_text(ssid))
            row.add_prefix(Gtk.Image(icon_name="network-wireless-symbolic"))
            remove = Gtk.Button(icon_name="list-remove-symbolic",
                                valign=Gtk.Align.CENTER,
                                tooltip_text="Remove Network")
            remove.add_css_class("flat")
            remove.update_property([Gtk.AccessibleProperty.LABEL],
                                   [f"Remove {ssid}"])
            remove.connect("clicked", weakly(self._on_remove_network), ssid)
            row.add_suffix(remove)
            self.group.add(row)
            self.rows.append(row)
        # Keep the add rows last.
        for row in (self.add_current, self.add_named):
            self.group.remove(row)
            self.group.add(row)

    def _refresh_current(self):
        ssids = sorted((self.current_ssids or set()) - set(self.networks))
        self.add_current.set_sensitive(bool(ssids))
        self.add_current.set_subtitle(
            GLib.markup_escape_text(", ".join(ssids)) if ssids else
            "Not connected to a Wi-Fi network" if self.current_ssids is not None
            else "Wi-Fi name not available")

    def add(self, ssid):
        ssid = ssid.strip()
        if ssid and ssid not in self.networks:
            self.networks.append(ssid)
            self._refresh_networks()
            self._refresh_current()

    def on_add_current(self, *_):
        for ssid in sorted((self.current_ssids or set()) - set(self.networks)):
            self.add(ssid)

    def _on_add_named(self, row):
        self.add(row.get_text())
        row.set_text("")

    def _on_remove_network(self, button, ssid):
        self.networks.remove(ssid)
        self._refresh_networks()
        self._refresh_current()
