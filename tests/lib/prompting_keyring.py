"""A keyring that waits like one behind its unlock prompt and refuses the
main thread, for tests that no code asks it there (#279, #286). The
fixture `prompting_keyring` (conftest.py) gives one."""
import threading

from gi.repository import GLib

from phosh_toolkit.keyring import Keyring


class PromptingKeyring(Keyring):
    """Refuses the main thread; elsewhere every call waits for `answered`,
    like one behind the unlock prompt."""

    def __init__(self):
        super().__init__("de.nexumia.Test", {},
                         memory_env="PHOSH_TOOLKIT_TEST_KEYRING")
        self.answered = threading.Event()
        self.answered.set()
        self.strict = False
        self.calls = []

    def _wait(self, name, kind):
        if not self.strict:
            return
        assert threading.current_thread() is not threading.main_thread(), \
            f"{name}({kind}) on the main thread"
        self.calls.append((name, kind))
        assert self.answered.wait(10)

    def read(self, kind):
        self._wait("read", kind)
        return super().read(kind)

    def store(self, kind, value):
        self._wait("store", kind)
        super().store(kind, value)

    def clear(self, kind):
        self._wait("clear", kind)
        return super().clear(kind)


def settle():
    """Let answers that are on their way arrive."""
    for _ in range(20):
        GLib.usleep(5000)
        while GLib.MainContext.default().iteration(False):
            pass


def saved(keyring, kind):
    return keyring._memory.get(kind)
