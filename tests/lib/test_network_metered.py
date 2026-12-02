"""network.nm_metered and download_network.metered against a fake
NetworkManager (phone states seen on the Fairphone 6)."""
from phosh_toolkit import download_network, network

NM = network.NM
ACTIVE = NM + ".Connection.Active"
DEVICE = NM + ".Device"


def fake(overall, connections):
    """connections: list of (type, [device metered values])."""
    props = {("/", NM, "Metered"): overall,
             ("/", NM, "ActiveConnections"): []}
    for i, (kind, devices) in enumerate(connections):
        path = f"/c{i}"
        props[("/", NM, "ActiveConnections")].append(path)
        props[(path, ACTIVE, "Type")] = kind
        props[(path, ACTIVE, "Devices")] = []
        for j, value in enumerate(devices):
            dev = f"/d{i}{j}"
            props[(path, ACTIVE, "Devices")].append(dev)
            props[(dev, DEVICE, "Metered")] = value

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


def test_unknown_when_nothing_tells():
    assert network.nm_metered(get=fake(0, [])) is None
    assert network.nm_metered(get=fake(0, [("802-11-wireless", [0])])) is None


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
