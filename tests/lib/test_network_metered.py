"""network.nm_metered and download_network.metered against a fake
NetworkManager (phone states seen on the Fairphone 6)."""
from gi.repository import GLib

from phosh_toolkit import download_network, network

NM = network.NM
ACTIVE = NM + ".Connection.Active"
DEVICE = NM + ".Device"
WIRELESS = NM + ".Device.Wireless"
WIFI, HOTSPOT = 2, 3  # NM80211Mode: client, access point


def fake(overall, connections):
    """connections: list of (type, [device metered values]); a Wi-Fi
    device is a client unless its value is (metered, mode)."""
    props = {("/", NM, "Metered"): overall,
             ("/", NM, "ActiveConnections"): []}
    for i, (kind, devices) in enumerate(connections):
        path = f"/c{i}"
        props[("/", NM, "ActiveConnections")].append(path)
        props[(path, ACTIVE, "Type")] = kind
        props[(path, ACTIVE, "Devices")] = []
        for j, value in enumerate(devices):
            dev = f"/d{i}{j}"
            value, mode = value if isinstance(value, tuple) else (value, WIFI)
            props[(path, ACTIVE, "Devices")].append(dev)
            props[(dev, DEVICE, "Metered")] = value
            if kind == network.WIFI:
                props[(dev, WIRELESS, "Mode")] = mode

    def get(path, iface, name):
        return props[("/" if path == network.NM_PATH else path, iface, name)]
    return get


def test_overall_value_wins():
    assert network.nm_metered(get=fake(1, [])) is True
    assert network.nm_metered(get=fake(4, [("gsm", [3])])) is False


def test_mobile_data_without_primary_connection_is_metered():
    # Fairphone 6: global Metered unknown, modem device "guessed yes".
    assert network.nm_metered(get=fake(0, [("loopback", [0]), ("gsm", [3])])) is True
    # Device unknown too: the connection type decides.
    assert network.nm_metered(get=fake(0, [("gsm", [0])])) is True


def test_free_wifi_next_to_mobile_data_is_not_metered():
    assert network.nm_metered(get=fake(0, [("gsm", [3]), ("802-11-wireless", [4])])) is False


def test_vpn_bridge_and_own_hotspot_are_not_free_networks():
    # NM guesses "not metered" for every device that is not mobile data.
    assert network.nm_metered(get=fake(0, [("gsm", [3]), ("wireguard", [4])])) is True
    assert network.nm_metered(get=fake(0, [("gsm", [3]), ("tun", [4])])) is True
    assert network.nm_metered(get=fake(0, [("gsm", [3]), ("bridge", [0])])) is True
    assert network.nm_metered(
        get=fake(0, [("gsm", [3]), ("802-11-wireless", [(4, HOTSPOT)])])) is True


def test_a_connection_set_to_not_metered_is_free():
    # NMMetered 2 is the user's choice, not NM's guess.
    assert network.nm_metered(get=fake(0, [("gsm", [3]), ("802-3-ethernet", [2])])) is False
    assert network.nm_metered(get=fake(0, [("gsm", [2])])) is False


def test_a_connection_that_goes_away_is_skipped():
    # The Wi-Fi device is gone before its Mode is read; in either order
    # the mobile data next to it still counts.
    for connections in ([("gsm", [3]), ("802-11-wireless", [4])],
                        [("802-11-wireless", [4]), ("gsm", [3])]):
        get = fake(0, connections)

        def failing(path, iface, name, get=get):
            if name == "Mode":
                raise GLib.Error("device gone")
            return get(path, iface, name)
        assert network.nm_metered(get=failing) is True


def test_unknown_when_networkmanager_is_not_reachable():
    def failing(path, iface, name):
        raise GLib.Error("no access")
    assert network.nm_metered(get=failing) is None


def test_unknown_when_nothing_tells():
    assert network.nm_metered(get=fake(0, [])) is None
    assert network.nm_metered(get=fake(0, [("802-11-wireless", [0])])) is None
    assert network.nm_metered(get=fake(0, [("802-3-ethernet", [4])])) is None


def test_metered_asks_networkmanager_when_the_monitor_says_free():
    class Monitor:
        def __init__(self, value):
            self.value = value

        def get_network_metered(self):
            return self.value
    assert download_network.metered(Monitor(True), nm=lambda: None) is True
    assert download_network.metered(Monitor(False), nm=lambda: True) is True
    assert download_network.metered(Monitor(False), nm=lambda: None) is False
    assert download_network.metered(Monitor(False), nm=lambda: False) is False
