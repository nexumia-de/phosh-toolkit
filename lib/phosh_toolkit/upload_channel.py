"""How the app reaches its upload folder: the WebDAV address, the user
name and password in the keyring, and the request function the upload
engine calls (phosh-toolkit docs/uploads.md). No GTK."""
import json
import logging
from urllib.parse import quote

from phosh_toolkit import route, webdav
from phosh_toolkit.http import basic_auth
from phosh_toolkit.keyring import KeyringUnavailable

log = logging.getLogger("phosh_toolkit.upload_channel")

# Keyring kind of the upload folder's user name and password.
KIND = "upload-login"
LABEL = "upload folder login"

# Where an app's account notes that its upload address has changed since
# logins are stored with theirs: Ephyra's and Nauta's name for it. Both
# are in the users' account files.
ADDRESSED = ("upload_login_addressed", "upload_login_named")


class OtherAddress(KeyringUnavailable):
    """The keyring has a login, but not for the address asked for. Not the
    same as none: a form that took it for that would remove it, and it may
    be one that is just being saved."""


class Credentials:
    """User name and password of the upload folder at `address`, as one
    keyring secret of kind KIND (add KIND to the app's keyring labels).

    The address is stored with them, and a login of another one is not
    given: when the keyring or the account file refuses a save, the two
    would otherwise not belong together and the login would go to the
    wrong server. An entry without an address, stored before logins had
    one, is read only if `unaddressed`. of() makes both from an account.

    Without `address` nothing is checked and none is stored: to remove the
    login, not to send it."""

    def __init__(self, keyring, address=None, unaddressed=False):
        self.keyring = keyring
        self.address = address
        self.unaddressed = unaddressed

    @classmethod
    def of(cls, keyring, account):
        """For the folder `account` has now. Its login may be one without
        an address if `account` has a field of ADDRESSED that is not set."""
        noted = [getattr(account, name) for name in ADDRESSED
                 if hasattr(account, name)]
        return cls(keyring, getattr(account, "upload_url", ""),
                   unaddressed=bool(noted) and not any(noted))

    def at(self, address):
        """For the folder at `address`, in the same keyring."""
        return Credentials(self.keyring, address)

    def get(self):
        """(user, password); ("", "") when none are saved for the address
        or the keyring could not be asked."""
        try:
            return self.read()
        except KeyringUnavailable as e:
            log.warning("keyring: %s", e)
            return "", ""

    def read(self):
        """get(), but raises keyring.KeyringUnavailable when the keyring
        could not be asked: whether it has a login is unknown. Its
        subclass OtherAddress says that the login is for another one."""
        text = self.keyring.read(KIND)
        try:
            data = json.loads(text or "{}")
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        if text and self.address is not None and not self._ours(data):
            raise OtherAddress("the login is for another upload address")
        return str(data.get("user", "")), str(data.get("password", ""))

    def _ours(self, data):
        if not self.address:
            return False
        address = data.get("address")
        if address is None:
            return self.unaddressed and "user" in data
        return address == self.address

    def set(self, user, password):
        if not (user or password):
            self.keyring.clear(KIND)
            return
        login = {"user": user, "password": password}
        if self.address is not None:
            login["address"] = self.address
        self.keyring.store(KIND, json.dumps(login))


class Folder:
    """The request function of uploads.Uploader for the WebDAV folder at
    `url` (e.g. "https://media.example.org/dav/music"), through the
    app's http.Client `client` (its client certificate, proxy cookies
    and proxy login). With a `user`, every request carries HTTP Basic
    auth; the engine never sees it.

    Called as folder(method, path, headers, body=None, length=None,
    progress=None, cancellable=None) with `path` relative to the folder,
    unquoted; a `Destination` header is such a path as well and becomes
    the full address here."""

    def __init__(self, client, url, user="", password=""):
        self.client = client
        self.url = url.rstrip("/") + "/"
        self._auth = basic_auth(user, password) if user else ""

    def address(self, path):
        return self.url + quote(path, safe="/")

    def __call__(self, method, path, headers, body=None, length=None,
                 progress=None, cancellable=None):
        headers = dict(headers)
        if "Destination" in headers:
            # RFC 4918 10.3: an absolute URI; nginx wants the same scheme
            # and host as the request.
            headers["Destination"] = self.address(headers["Destination"])
        if self._auth:
            headers["Authorization"] = self._auth
        content_type = headers.pop("Content-Type", "application/octet-stream")
        return self.client.request(method, self.address(path), headers,
                                   body, content_type, length=length,
                                   progress=progress, cancellable=cancellable)

    def check(self, cancellable=None):
        """Ask the folder (PROPFIND); raises HttpError or UploadError,
        or a ValueError with the reason for the user."""
        found = webdav.stat(self, "", cancellable)
        if found is None:
            raise ValueError("There is no folder at this address")
        if not found.folder:
            raise ValueError("This address is a file, not a folder")


def normalize(text):
    """The typed address as the folder's base URL (route.normalize: the
    path is kept, query and fragment are dropped, user info is refused);
    "" for an empty field, which turns uploads off. Raises
    route.AddressError."""
    text = (text or "").strip()
    return route.normalize(text) if text else ""


def set_address(account, url):
    """Make `url` the upload address of `account`. Another one than before
    is noted in its field of ADDRESSED: a login without an address is not
    for it."""
    if url != getattr(account, "upload_url", ""):
        for name in ADDRESSED:
            if hasattr(account, name):
                setattr(account, name, True)
    account.upload_url = url
