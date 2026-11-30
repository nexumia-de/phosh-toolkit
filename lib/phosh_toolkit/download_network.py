"""On which networks downloads may run (phosh-toolkit docs/downloads.md):
the user's choice against what the phone is connected to. No GTK."""
from gi.repository import Gio

from phosh_toolkit.route import LOCAL

# The user's choice, most careful first.
HOME = "home"    # only through the local address (at home)
WIFI = "wifi"    # any network that is not metered; the default
ANY = "any"      # mobile data too

DEFAULT = WIFI


def allowed(policy, available, metered, route):
    """Whether downloads may run. `route` is the kind of the current
    route (route.LOCAL or route.REMOTE), None without one. An unknown
    policy counts as the default."""
    if not available or route is None:
        return False
    if policy == ANY:
        return True
    if policy == HOME:
        return route == LOCAL
    return not metered


def metered(monitor=None):
    """Whether the system calls the current network metered (mobile
    data, a hotspot marked as such). In a Flatpak this comes through
    the network portal."""
    monitor = monitor or Gio.NetworkMonitor.get_default()
    return bool(monitor.get_network_metered())
