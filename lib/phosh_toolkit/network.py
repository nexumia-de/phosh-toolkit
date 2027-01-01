"""The Wi-Fi networks the phone is connected to and whether its network is
metered, from NetworkManager on the system bus (phosh-toolkit
docs/shared-connection.md). The Flatpak needs
--system-talk-name=org.freedesktop.NetworkManager for it; without access
current_ssids() returns None and the app tries the local address first,
guarded by the server id check."""
import logging

from gi.repository import Gio, GLib, GObject

log = logging.getLogger("phosh_toolkit.network")

NM = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
PROPS = "org.freedesktop.DBus.Properties"
WIFI = "802-11-wireless"


def _get(bus, path, interface, name):
    result = bus.call_sync(NM, path, PROPS, "Get",
                           GLib.Variant("(ss)", (interface, name)),
                           GLib.VariantType("(v)"),
                           Gio.DBusCallFlags.NONE, 2000, None)
    return result.unpack()[0]


def current_ssids(bus=None):
    """Set of SSIDs of the active Wi-Fi connections, or None."""
    try:
        bus = bus or Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        active = _get(bus, NM_PATH, NM, "ActiveConnections")
        ssids = set()
        for path in active:
            iface = NM + ".Connection.Active"
            if _get(bus, path, iface, "Type") != WIFI:
                continue
            ssid = None
            ap = _get(bus, path, iface, "SpecificObject")
            if ap and ap != "/":
                raw = _get(bus, ap, NM + ".AccessPoint", "Ssid")
                ssid = bytes(raw).decode("utf-8", "replace") if raw else None
            # The connection name is the SSID unless the user renamed it.
            ssids.add(ssid or _get(bus, path, iface, "Id"))
        return ssids
    except GLib.Error as e:
        log.info("NetworkManager not reachable: %s", e.message)
        return None


# NMMetered: 1 yes, 2 no, 3 guessed yes, 4 guessed no, 0 unknown.
_METERED = {1: True, 3: True, 2: False, 4: False}
# Connection types that are mobile data when NetworkManager does not say.
_MOBILE_TYPES = ("gsm", "cdma")
# NMMetered "no": set by the user, not guessed by NetworkManager.
_SET_FREE = 2
# NM80211Mode of a Wi-Fi the phone is a client of (not its own hotspot).
_WIFI_CLIENT = 2


def nm_metered(bus=None, get=None):
    """Whether NetworkManager calls the current network metered, or None
    when it cannot tell (no access, nothing active).

    GLib's monitor (and the network portal in the Flatpak) only reads
    NetworkManager's global Metered, which stays "unknown" while NM has
    no primary connection; on the Fairphone 6 mobile data then counts as
    not metered. So the devices of the active connections are asked too:
    metered when one of them is (or is mobile data), unless a Wi-Fi the
    phone is a client of is known to be free. NM guesses "not metered"
    for every other device, so VPNs, tunnels, bridges and the phone's
    own hotspot, which ride on another link, do not count as free; a
    connection the user set to "not metered" does. A connection that
    goes away while it is read is skipped."""
    try:
        if get is None:
            bus = bus or Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            get = lambda path, iface, name: _get(bus, path, iface, name)  # noqa: E731
        overall = _METERED.get(get(NM_PATH, NM, "Metered"))
        if overall is not None:
            return overall
        active = get(NM_PATH, NM, "ActiveConnections")
    except GLib.Error as e:
        log.info("NetworkManager not reachable: %s", e.message)
        return None
    metered = False
    for path in active:
        iface = NM + ".Connection.Active"
        try:
            kind = get(path, iface, "Type")
            values = [_device_metered(get, kind, device)
                      for device in get(path, iface, "Devices")]
        except GLib.Error as e:
            log.info("Active connection %s gone: %s", path, e.message)
            continue
        if False in values:
            return False
        metered = metered or True in values
    return True if metered else None


def _device_metered(get, kind, device):
    """True when the device of an active connection of this kind is
    metered, False when it is a free network the phone uses, None when
    it tells nothing."""
    raw = get(device, NM + ".Device", "Metered")
    value = _METERED.get(raw)
    if value or (value is None and kind in _MOBILE_TYPES):
        return True
    if raw == _SET_FREE or (value is False and kind == WIFI and get(
            device, NM + ".Device.Wireless", "Mode") == _WIFI_CLIENT):
        return False
    return None


class Watcher(GObject.Object):
    """Emits "changed" (debounced) when the network may have changed.

    Two sources: GLib's network monitor, and NetworkManager's own
    PropertiesChanged on the system bus (active connections, primary
    connection, state). In the Flatpak the monitor goes through the
    network portal, which may not report a switch from Wi-Fi to mobile
    data while the network stays "available"; NetworkManager does."""
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, ())}

    # NetworkManager properties that mean "the route may be different".
    NM_PROPERTIES = ("ActiveConnections", "PrimaryConnection", "State",
                     "Connectivity", "Metered")

    def __init__(self, bus=None):
        super().__init__()
        self._timeout = 0
        self._monitor = Gio.NetworkMonitor.get_default()
        self._monitor_handler = self._monitor.connect(
            "network-changed", self._on_changed)
        self._bus = None
        self._subscription = 0
        try:
            self._bus = bus or Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self._subscription = self._bus.signal_subscribe(
                NM, PROPS, "PropertiesChanged", NM_PATH, None,
                Gio.DBusSignalFlags.NONE, self._on_nm, None)
        except GLib.Error as e:
            log.info("NetworkManager signals not available: %s", e.message)

    def close(self):
        """Stop watching; "changed" is not emitted any more."""
        if self._monitor_handler:
            self._monitor.disconnect(self._monitor_handler)
            self._monitor_handler = 0
        if self._timeout:
            GLib.source_remove(self._timeout)
            self._timeout = 0
        if self._subscription and self._bus is not None:
            self._bus.signal_unsubscribe(self._subscription)
            self._subscription = 0

    def _on_nm(self, bus, sender, path, interface, signal, parameters, *_):
        iface, changed, _invalidated = parameters.unpack()
        if iface == NM and any(name in changed for name in self.NM_PROPERTIES):
            self._on_changed()

    @property
    def available(self):
        return self._monitor.props.network_available

    def _on_changed(self, *_):
        if self._timeout:
            GLib.source_remove(self._timeout)
        self._timeout = GLib.timeout_add(1500, self._emit)

    def _emit(self):
        self._timeout = 0
        self.emit("changed")
        return GLib.SOURCE_REMOVE
