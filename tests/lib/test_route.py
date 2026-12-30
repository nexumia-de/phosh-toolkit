import pytest

from phosh_toolkit import route
from phosh_toolkit.route import LOCAL, REMOTE, AddressError, candidates, normalize


@pytest.mark.parametrize("text, url", [
    # Without a scheme: https, also for local addresses.
    ("192.168.1.5:8096", "https://192.168.1.5:8096"),
    ("  media.example.org/ ", "https://media.example.org"),
    ("nas.local:8096", "https://nas.local:8096"),
    ("[fd00::5]:8096", "https://[fd00::5]:8096"),
    # A typed scheme is kept.
    ("http://192.168.1.5:8096", "http://192.168.1.5:8096"),
    ("https://media.example.org/jellyfin/", "https://media.example.org/jellyfin"),
    ("HTTP://10.0.0.2:8096", "http://10.0.0.2:8096"),
])
def test_normalize(text, url):
    assert normalize(text) == url


@pytest.mark.parametrize("text", ["", "ftp://x.org", "http://", "https://a.org:port"])
def test_normalize_rejects(text):
    with pytest.raises(AddressError):
        normalize(text)


@pytest.mark.parametrize("text", [
    "http://[",
    "https://[::1",
    "https://[media]",
    # NFKC turns this character into "a/c", which would end the host.
    "https://\u2100.com",
    "[::1",
])
def test_normalize_rejects_what_urlsplit_refuses(text):
    """urlsplit raises a plain ValueError for these (#267)."""
    with pytest.raises(AddressError):
        normalize(text)


@pytest.mark.parametrize("text", ["https://robin:pw@media.example.org",
                                  "robin@media.example.org",
                                  "http://:pw@192.168.1.5:8096",
                                  # The ValueError of urlsplit names these.
                                  "https://robin:pw@\u2100.com"])
def test_normalize_rejects_user_info(text):
    """A user name or password in the address would be saved in the
    account file and sent with every request."""
    with pytest.raises(AddressError) as e:
        normalize(text)
    assert "pw" not in str(e.value) and "robin" not in str(e.value)


LOCAL_URL = "http://192.168.1.5:8096"
REMOTE_URL = "https://media.example.org"


def test_home_network_prefers_local():
    assert candidates(REMOTE_URL, LOCAL_URL, ["Home"], {"Home"}) == [
        (LOCAL, LOCAL_URL), (REMOTE, REMOTE_URL)]


def test_other_network_never_tries_local():
    assert candidates(REMOTE_URL, LOCAL_URL, ["Home"], {"Café"}) == [
        (REMOTE, REMOTE_URL)]
    # Mobile data: connected to no Wi-Fi.
    assert candidates(REMOTE_URL, LOCAL_URL, ["Home"], set()) == [
        (REMOTE, REMOTE_URL)]


def test_without_list_or_networkmanager_local_first():
    assert candidates(REMOTE_URL, LOCAL_URL, [], {"Café"})[0] == (LOCAL, LOCAL_URL)
    assert candidates(REMOTE_URL, LOCAL_URL, ["Home"], None)[0] == (LOCAL, LOCAL_URL)


def test_single_address():
    assert candidates(REMOTE_URL, "", ["Home"], {"Home"}) == [(REMOTE, REMOTE_URL)]
    assert candidates("", LOCAL_URL, [], None) == [(LOCAL, LOCAL_URL)]


def test_local_timeout_is_short():
    assert route.TIMEOUT[LOCAL] < route.TIMEOUT[REMOTE]


def test_strict_uses_local_only_on_a_reported_home_network():
    assert candidates(REMOTE_URL, LOCAL_URL, ["Home"], {"Home"}, strict=True) == [
        (LOCAL, LOCAL_URL), (REMOTE, REMOTE_URL)]
    assert candidates(REMOTE_URL, LOCAL_URL, [], {"Home"}, strict=True) == [
        (REMOTE, REMOTE_URL)]
    assert candidates(REMOTE_URL, LOCAL_URL, ["Home"], None, strict=True) == [
        (REMOTE, REMOTE_URL)]
    assert candidates("", LOCAL_URL, ["Home"], {"Café"}, strict=True) == []
