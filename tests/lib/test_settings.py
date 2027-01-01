import errno
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from phosh_toolkit.settings import JsonStore, app_dir


@dataclass
class Account:
    name: str = ""
    networks: list = field(default_factory=list)


def test_app_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert app_dir("cache", "myapp") == tmp_path / "myapp"


def test_round_trip_and_unknown_keys(tmp_path):
    store = JsonStore(tmp_path / "a" / "account.json", Account, 2)
    assert store.load() == Account()
    store.save(Account("robin", ["Home"]))
    text = store.path.read_text()
    assert '"version": 2' in text
    store.path.write_text(text.replace('"name"', '"old": 1, "name"'))
    assert store.load() == Account("robin", ["Home"])


def test_broken_file_is_kept(tmp_path):
    store = JsonStore(tmp_path / "account.json", Account)
    store.path.write_text("{broken")
    assert store.load() == Account()
    assert (tmp_path / "account.bad").read_text() == "{broken"


@pytest.mark.parametrize("text", ["[]", "null", "1", '"x"',
                                  '{"account": []}', '{"account": null}'])
def test_json_that_is_not_an_object_is_kept(tmp_path, text):
    """Valid JSON of the wrong shape (hand-edited, truncated and rewritten)
    is a broken file too: it must not stop the app from starting."""
    store = JsonStore(tmp_path / "account.json", Account)
    store.path.write_text(text)
    assert store.load() == Account()
    assert (tmp_path / "account.bad").read_text() == text
    assert not store.path.exists()


def test_account_file_is_private(tmp_path):
    """The file names addresses and user names: readable by the user
    only, whatever the umask; a file of an older version is tightened
    when it is read."""
    path = tmp_path / "app" / "account.json"
    store = JsonStore(path, Account)
    old = os.umask(0o022)
    try:
        store.save(Account())
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        path.chmod(0o644)
        store.load()
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        store.save(Account())
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    finally:
        os.umask(old)


def unreadable(monkeypatch, path, code=errno.EIO):
    """Reading `path` fails like a bad block does; returns the function
    that ends it. (A file without permissions is no stand-in: root reads
    it all the same.)"""
    read_text = Path.read_text

    def fail(self, *args, **kwargs):
        if self == path:
            raise OSError(code, os.strerror(code), str(self))
        return read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", fail)
    return lambda: monkeypatch.setattr(Path, "read_text", read_text)


@pytest.mark.parametrize("code", [errno.EIO, errno.EACCES])
def test_a_read_error_keeps_the_account(tmp_path, monkeypatch, code):
    """The file is fine, only this read failed: the next start has the
    account again."""
    path = tmp_path / "account.json"
    JsonStore(path, Account).save(Account("robin", ["Home"]))
    readable = unreadable(monkeypatch, path, code)
    assert JsonStore(path, Account).load() == Account()
    readable()
    assert [p.name for p in tmp_path.iterdir()] == ["account.json"]
    assert JsonStore(path, Account).load() == Account("robin", ["Home"])


def test_a_save_after_a_read_error_keeps_the_unread_file(tmp_path,
                                                         monkeypatch):
    """The app goes on with defaults and saves them: what it could not
    read is set aside, once, not written over."""
    path = tmp_path / "account.json"
    JsonStore(path, Account).save(Account("robin"))
    good = path.read_text()
    store = JsonStore(path, Account)
    readable = unreadable(monkeypatch, path)
    store.load()
    readable()
    store.save(Account("alex"))
    assert store.load() == Account("alex")
    store.save(Account("kim"))
    assert store.load() == Account("kim")
    assert (tmp_path / "account.unread").read_text() == good


@pytest.mark.parametrize("other", [False, True])
def test_a_later_load_does_not_forget_the_unread_file(tmp_path, monkeypatch,
                                                      other):
    """One part of the app holds the defaults of the failed read; another
    one loads the file, with the same store or its own, and can. Saving
    the defaults must still not write over the good file."""
    path = tmp_path / "account.json"
    store = JsonStore(path, Account)
    store.save(Account("robin"))
    good = path.read_text()
    readable = unreadable(monkeypatch, path)
    defaults = store.load()
    readable()
    second = JsonStore(path, Account) if other else store
    assert second.load() == Account("robin")
    second.save(defaults)
    assert (tmp_path / "account.unread").read_text() == good
    # Once: the next save, of either, keeps what was set aside.
    store.save(Account("alex"))
    assert (tmp_path / "account.unread").read_text() == good
    assert store.load() == Account("alex")


def test_a_save_that_fails_leaves_the_unread_file(tmp_path, monkeypatch):
    store = JsonStore(tmp_path / "account.json", Account)
    store.save(Account("robin"))
    readable = unreadable(monkeypatch, store.path)
    store.load()
    readable()

    def full(fd):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OSError):
        store.save(Account())
    assert JsonStore(store.path, Account).load() == Account("robin")


def test_a_broken_file_that_cannot_be_renamed_does_not_stop_the_start(
        tmp_path, monkeypatch):
    store = JsonStore(tmp_path / "account.json", Account)
    store.path.write_text("{broken")

    def fail(self, target):
        raise OSError(errno.EROFS, "Read-only file system")

    monkeypatch.setattr(Path, "replace", fail)
    assert store.load() == Account()
    assert store.path.read_text() == "{broken"


def test_a_save_is_on_disk_before_it_replaces_the_file(tmp_path, monkeypatch):
    """Renamed first, a power cut can leave an empty file. Not proved
    here: that the disk keeps what fsync() promised."""
    store = JsonStore(tmp_path / "account.json", Account)
    steps = []
    fsync, replace = os.fsync, Path.replace

    def synced(fd):
        steps.append(("fsync", os.fstat(fd).st_size))
        fsync(fd)

    def replaced(self, target):
        steps.append(("replace", self.stat().st_size))
        return replace(self, target)

    monkeypatch.setattr(os, "fsync", synced)
    monkeypatch.setattr(Path, "replace", replaced)
    store.save(Account("robin"))
    size = store.path.stat().st_size
    assert size and steps == [("fsync", size), ("replace", size)]
