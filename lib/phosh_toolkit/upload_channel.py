"""How the app reaches its upload folder: the WebDAV address, the user
name and password in the keyring, and the request function the upload
engine calls (phosh-toolkit docs/uploads.md). No GTK."""
import json
from urllib.parse import quote

from phosh_toolkit import route, webdav
from phosh_toolkit.http import basic_auth

# Keyring kind of the upload folder's user name and password.
KIND = "upload-login"
LABEL = "upload folder login"


class Credentials:
    """User name and password of the upload folder, as one keyring
    secret of kind KIND (add KIND to the app's keyring labels)."""

    def __init__(self, keyring):
        self.keyring = keyring

    def get(self):
        """(user, password); ("", "") when none are saved."""
        return self._parse(self.keyring.lookup(KIND))

    def read(self):
        """get(), but raises keyring.KeyringUnavailable when the keyring
        could not be asked: whether it has a login is unknown."""
        return self._parse(self.keyring.read(KIND))

    @staticmethod
    def _parse(text):
        try:
            data = json.loads(text or "{}")
            return str(data.get("user", "")), str(data.get("password", ""))
        except (ValueError, AttributeError):
            return "", ""

    def set(self, user, password):
        if user or password:
            self.keyring.store(KIND, json.dumps({"user": user,
                                                 "password": password}))
        else:
            self.keyring.clear(KIND)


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
