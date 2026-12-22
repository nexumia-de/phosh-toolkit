"""Secrets in the keyring (libsecret; in the Flatpak through the Secret
portal). Without libsecret or a keyring daemon they are kept in memory
for the session. No GTK."""
import logging
import os

log = logging.getLogger("phosh_toolkit.keyring")

# The password of a PKCS #12 client certificate (certificate.py).
CERTIFICATE_PASSWORD = "certificate-password"


class KeyringUnavailable(Exception):
    """The keyring could not be asked: no libsecret, no keyring daemon or
    Secret portal, or its unlock prompt was dismissed. Whether it has
    the secret is unknown."""


class Keyring:
    """Secrets of one app, one per `kind`.

    `schema` is the app id, `labels` maps every kind to the label the
    keyring shows (e.g. {"token": "MyApp access token"}). When the
    environment variable `memory_env` is "memory" (tests, screenshots),
    nothing touches the real keyring."""

    def __init__(self, schema, labels, memory_env=None):
        self.schema_name = schema
        self.labels = dict(labels)
        self.memory_env = memory_env
        self._memory = {}
        self._schema = None

    def _test_mode(self):
        return bool(self.memory_env) and os.environ.get(self.memory_env) == "memory"

    def _secret(self):
        if self._test_mode():
            return None
        try:
            import gi
            gi.require_version("Secret", "1")
            from gi.repository import Secret
        except (ImportError, ValueError):
            log.warning("libsecret not available, secrets are kept in memory")
            return None
        if self._schema is None:
            self._schema = Secret.Schema.new(
                self.schema_name, Secret.SchemaFlags.NONE,
                {"kind": Secret.SchemaAttributeType.STRING})
        return Secret

    def store(self, kind, value):
        Secret = self._secret()
        if Secret is None:
            self._memory[kind] = value
            return
        try:
            Secret.password_store_sync(self._schema, {"kind": kind},
                                       Secret.COLLECTION_DEFAULT,
                                       self.labels.get(kind, kind), value, None)
            # A copy from an earlier failed store would shadow this and
            # every later value.
            self._memory.pop(kind, None)
        except Exception as e:  # GLib.Error: no keyring daemon, locked, …
            log.warning("keyring: %s; keeping %s in memory", e, kind)
            self._memory[kind] = value

    def read(self, kind):
        """The secret, or None when the keyring has none. Raises
        KeyringUnavailable when the keyring could not be asked, for apps
        that must not take that for "never signed in".

        With a locked keyring this opens the keyring's password prompt
        and blocks until it is answered (worker thread). Do not repeat a
        failed read on a timer: every one prompts again."""
        if kind in self._memory:
            return self._memory[kind]
        Secret = self._secret()
        if Secret is None:
            if self._test_mode():
                return None
            raise KeyringUnavailable("libsecret not available")
        wanted = {"kind": kind}
        try:
            value = Secret.password_lookup_sync(self._schema, wanted, None)
            # The Secret portal fails after a dismissed prompt; the Secret
            # Service (outside a Flatpak) answers "nothing" for an entry
            # that stayed locked. This search finds it and does not
            # prompt. Its state now does not matter: another app may have
            # unlocked it since.
            unread = value is None and bool(Secret.password_search_sync(
                self._schema, wanted, Secret.SearchFlags.NONE, None))
        except Exception as e:  # GLib.Error, as in store()
            raise KeyringUnavailable(str(e)) from e
        if unread:
            raise KeyringUnavailable("the entry is locked")
        return value

    def lookup(self, kind):
        """read(), with None also when the keyring could not be asked."""
        try:
            return self.read(kind)
        except KeyringUnavailable as e:
            log.warning("keyring: %s", e)
            return None

    def clear(self, kind):
        self._memory.pop(kind, None)
        Secret = self._secret()
        if Secret is None:
            return
        try:
            Secret.password_clear_sync(self._schema, {"kind": kind}, None)
        except Exception as e:
            log.warning("keyring: %s", e)

    def session_only(self, kind):
        """True when the secret of `kind` is only kept in memory because
        libsecret or the keyring did not take it: it is gone when the app
        quits, and the app should say so. After a restart, lookup() gives
        what the keyring had before (an older value or None). False in the
        test mode of `memory_env`, which stands for a working keyring."""
        return kind in self._memory and not self._test_mode()

    def forget_memory(self):
        """Drop the secrets kept in memory (between tests)."""
        self._memory.clear()
