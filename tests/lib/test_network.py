"""network.current_ssids and network.Watcher.close. NetworkManager is a fake
bus that answers with the D-Bus types of its API; a real NetworkManager
and the Flatpak's bus permission are not part of this."""
import pytest
from gi.repository import Gio, GLib

from phosh_toolkit import network

ACTIVE = network.NM + ".Connection.Active"
AP = network.NM + ".AccessPoint"


class Bus:
    """Answers Properties.Get from {(path, interface, name): GLib.Variant};
    anything else is an error, as on the real bus."""

    def __init__(self, props=()):
        self.props = dict(props)

    def call_sync(self, name, path, interface, method, args, reply_type,
                  flags, timeout, cancellable):
        assert (name, interface, method) == (network.NM, network.PROPS, "Get")
        value = self.props.get((path, *args.unpack()))
        if value is None:
            raise GLib.Error.new_literal(
                Gio.dbus_error_quark(), "No such object",
                Gio.DBusError.UNKNOWN_OBJECT)
        reply = GLib.Variant("(v)", (value,))
        assert reply.is_of_type(reply_type)
        return reply

    def signal_subscribe(self, *args):
        return 7

    def signal_unsubscribe(self, subscription):
        pass


def connected(*connections):
    """A bus with these active connections: (type, name, SSID as bytes, or
    None for a connection without an access point)."""
    props, paths = {}, []
    for i, (kind, name, ssid) in enumerate(connections):
        path, ap = f"/active/{i}", "/"
        paths.append(path)
        if ssid is not None:
            ap = f"/ap/{i}"
            props[(ap, AP, "Ssid")] = GLib.Variant("ay", ssid)
        props[(path, ACTIVE, "Type")] = GLib.Variant("s", kind)
        props[(path, ACTIVE, "Id")] = GLib.Variant("s", name)
        props[(path, ACTIVE, "SpecificObject")] = GLib.Variant("o", ap)
    props[(network.NM_PATH, network.NM, "ActiveConnections")] = \
        GLib.Variant("ao", paths)
    return Bus(props)


@pytest.mark.parametrize("connections, ssids", [
    ([], set()),
    ([("802-3-ethernet", "Wired", None), ("gsm", "Mobile", None),
      ("wireguard", "Home", None)], set()),
    ([(network.WIFI, "Home", b"Home")], {"Home"}),
    # The user renamed the connection: the access point knows better.
    ([(network.WIFI, "My flat", "Caf\u00e9".encode())], {"Caf\u00e9"}),
    ([(network.WIFI, "Latin", b"Caf\xe9")], {"Caf\ufffd"}),
    # No access point yet, or one that hides its name.
    ([(network.WIFI, "Home", None)], {"Home"}),
    ([(network.WIFI, "Hidden", b"")], {"Hidden"}),
    ([("wireguard", "VPN", None), (network.WIFI, "a", b"A"),
      (network.WIFI, "b", b"B")], {"A", "B"}),
])
def test_the_names_of_the_connected_wifi_networks(connections, ssids):
    assert network.current_ssids(connected(*connections)) == ssids


def test_without_networkmanager_the_names_are_unknown():
    """None, not "no Wi-Fi": the app then tries the local address."""
    assert network.current_ssids(Bus()) is None


def test_a_connection_that_goes_away_meanwhile_leaves_the_names_unknown():
    bus = connected((network.WIFI, "Home", b"Home"))
    del bus.props[("/ap/0", AP, "Ssid")]
    assert network.current_ssids(bus) is None


def test_a_closed_watcher_says_nothing_any_more():
    watcher = network.Watcher(bus=Bus())
    monitor = Gio.NetworkMonitor.get_default()
    context = GLib.MainContext.default()
    monitor.emit("network-changed", True)
    pending = watcher._timeout
    assert context.find_source_by_id(pending) is not None
    watcher.close()
    assert context.find_source_by_id(pending) is None
    monitor.emit("network-changed", True)
    assert watcher._timeout == 0
    watcher.close()     # twice is fine
