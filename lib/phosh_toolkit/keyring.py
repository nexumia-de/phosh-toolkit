"""Secrets in the keyring (libsecret; in the Flatpak through the Secret
portal). Without libsecret or a keyring daemon they are kept in memory
for the session. No GTK."""
import hashlib
import logging
import os

log = logging.getLogger("phosh_toolkit.keyring")

# The password of a PKCS #12 client certificate (certificate.py).
CERTIFICATE_PASSWORD = "certificate-password"

SCHEMA = "xdg:schema"  # the attribute libsecret adds for the schema's name
# gnome-keyring has not unlocked the keyring since it started: until then
# it knows only MD5 sums of the attributes, under this prefix.
HASHED_SCHEMA = "gkr:compat:hashed:" + SCHEMA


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
        self._any_schema = None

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
            self._any_schema = Secret.Schema.new(
                self.schema_name, Secret.SchemaFlags.DONT_MATCH_NAME,
                {"kind": Secret.SchemaAttributeType.STRING})
        return Secret

    def _entries(self, Secret, kind):
        """This app's entries of `kind`, locked ones too: (all, those of a
        keyring that was never unlocked). Does not prompt.

        A search with the schema's name misses the latter (#172), so this
        one leaves it out and drops the entries of other apps itself."""
        name = self.schema_name
        hashed = hashlib.md5(name.encode(), usedforsecurity=False).hexdigest()
        entries, never_unlocked = [], []
        for entry in Secret.password_search_sync(
                self._any_schema, {"kind": kind}, Secret.SearchFlags.ALL, None):
            attributes = entry.get_attributes()
            if attributes.get(HASHED_SCHEMA) == hashed:
                never_unlocked.append(entry)
            elif attributes.get(SCHEMA) != name:
                continue
            entries.append(entry)
        return entries, never_unlocked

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

        With a locked keyring that has the secret this opens the
        keyring's password prompt and blocks until it is answered (worker
        thread). Do not repeat a failed read on a timer: every one prompts
        again."""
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
            if value is not None:
                return value
            # The Secret portal fails after a dismissed prompt; the Secret
            # Service (outside a Flatpak) answers "nothing" for an entry
            # that stayed locked. Its state now does not matter: another
            # app may have unlocked it since.
            entries, never_unlocked = self._entries(Secret, kind)
            if never_unlocked:
                # The lookup did not find these, so it has not prompted.
                never_unlocked[0].get_service().unlock_sync(never_unlocked, None)
                value = Secret.password_lookup_sync(self._schema, wanted, None)
        except Exception as e:  # GLib.Error, as in store()
            raise KeyringUnavailable(str(e)) from e
        if value is None and entries:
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
        """Remove the secret. True when the keyring no longer has it or
        never had it; False when the keyring could not be asked or left
        the entry in place because it is locked. An app that promised to
        remove the secret then says so or tries again later.

        Without libsecret this is False: an earlier run may have stored
        the secret. The test mode of `memory_env` stands for a working
        keyring. The copy in memory goes in every case.

        Outside a Flatpak this does not prompt for a locked keyring; to
        have it unlocked first, read() the secret. In a Flatpak the
        Secret portal may open the password prompt, which blocks as in
        read() (worker thread)."""
        self._memory.pop(kind, None)
        Secret = self._secret()
        if Secret is None:
            return self._test_mode()
        try:
            Secret.password_clear_sync(self._schema, {"kind": kind}, None)
            # Its result is False both for no entry and for one the Secret
            # Service left locked.
            entries, _ = self._entries(Secret, kind)
        except Exception as e:  # GLib.Error, as in store()
            log.warning("keyring: %s; %s may still be there", e, kind)
            return False
        if entries:
            log.warning("keyring: the entry is locked; %s is still there", kind)
        return not entries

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
