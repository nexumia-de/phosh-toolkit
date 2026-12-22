"""copy_new(): the copy step of Move Downloads. A folder without hard
links (FAT) is a fake `os.link`; that the copy survives a power cut is
only checked as the order of the fsync calls, not on a real card."""
import errno
import os
import stat

import pytest
from phosh_toolkit import download_publish
from phosh_toolkit.download_publish import CHUNK, copy_new, part_path

DATA = os.urandom(2 * CHUNK + 17)


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "old" / "song.flac"
    path.parent.mkdir()
    path.write_bytes(DATA)
    return path


@pytest.fixture
def target(tmp_path):
    return tmp_path / "card" / "Artist" / "01 Song.flac"


@pytest.fixture(params=["hard links", "no hard links"])
def links(request, monkeypatch):
    if request.param == "no hard links":
        def link(_src, _dst):
            raise PermissionError(errno.EPERM, "Operation not permitted")
        monkeypatch.setattr(os, "link", link)


def test_copies_into_new_folders_and_leaves_no_part(source, target, links):
    copy_new(source, target)
    assert target.read_bytes() == DATA
    assert source.read_bytes() == DATA
    assert os.listdir(target.parent) == [target.name]
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_an_empty_file_is_copied(source, target):
    source.write_bytes(b"")
    copy_new(str(source), str(target), lambda: False)
    assert target.read_bytes() == b""


def test_cancel_is_asked_per_chunk_and_removes_the_part(source, target):
    seen = []

    def cancelled():
        seen.append(part_path(target).exists())
        return len(seen) == 3

    with pytest.raises(InterruptedError):
        copy_new(source, target, cancelled)
    assert seen == [True] * 3       # the third chunk was not read
    assert not target.parent.parent.exists()    # its folders went too
    assert source.read_bytes() == DATA


def test_an_existing_target_is_refused_before_anything_is_read(
        source, target):
    target.parent.mkdir(parents=True)
    target.write_bytes(b"the user's")
    with pytest.raises(FileExistsError):
        copy_new(source, target, lambda: pytest.fail("started to copy"))
    assert target.read_bytes() == b"the user's"
    assert os.listdir(target.parent) == [target.name]


def test_a_target_that_appears_during_the_copy_is_not_replaced(
        source, target, links):
    def cancelled():
        target.write_bytes(b"the user's")
        return False

    with pytest.raises(FileExistsError):
        copy_new(source, target, cancelled)
    assert target.read_bytes() == b"the user's"
    assert os.listdir(target.parent) == [target.name]


def test_a_failed_write_removes_the_part(source, target, monkeypatch):
    def full(_fd):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(download_publish.os, "fsync", full)
    with pytest.raises(OSError) as error:
        copy_new(source, target)
    assert error.value.errno == errno.ENOSPC
    assert not target.parent.parent.exists()
    assert source.read_bytes() == DATA


def test_a_missing_source_leaves_nothing(tmp_path, target):
    with pytest.raises(FileNotFoundError):
        copy_new(tmp_path / "gone", target)
    assert not target.parent.parent.exists()


def test_a_leftover_part_is_never_written_through(source, target, tmp_path):
    """After a crash between link and unlink the part is a second name
    of a finished file; it could also be a symbolic link."""
    finished = tmp_path / "finished.flac"
    finished.write_bytes(b"finished")
    target.parent.mkdir(parents=True)
    os.link(finished, part_path(target))
    copy_new(source, target)
    assert finished.read_bytes() == b"finished"

    other = target.with_name("02 Song.flac")
    part_path(other).symlink_to(finished)
    copy_new(source, other)
    assert finished.read_bytes() == b"finished"
    assert not other.is_symlink() and other.read_bytes() == DATA


def test_the_copy_is_on_the_disk_before_it_gets_its_name(
        source, target, monkeypatch):
    calls = []
    real_sync, real_publish = os.fsync, download_publish.publish_new

    def fsync(fd):
        calls.append(os.readlink(f"/proc/self/fd/{fd}"))
        real_sync(fd)

    def publish(part, to):
        calls.append("publish")
        real_publish(part, to)

    monkeypatch.setattr(download_publish.os, "fsync", fsync)
    monkeypatch.setattr(download_publish, "publish_new", publish)
    copy_new(source, target)
    card = target.parent.parent
    # Then the name, and the folders that were made for it.
    assert calls == [str(part_path(target)), "publish", str(target.parent),
                     str(card), str(card.parent)]


def test_a_folder_that_was_there_is_kept_on_failure(source, target):
    target.parent.mkdir(parents=True)
    (target.parent / "other.flac").write_bytes(b"other")
    with pytest.raises(InterruptedError):
        copy_new(source, target, lambda: True)
    assert os.listdir(target.parent) == ["other.flac"]


def test_a_missing_root_is_never_made_again(source, tmp_path):
    """A card taken out after the app's root_problem() check."""
    root = tmp_path / "card"
    with pytest.raises(FileNotFoundError):
        copy_new(source, root / "Artist" / "01 Song.flac", root=root)
    with pytest.raises(FileNotFoundError):
        copy_new(source, root / "Artist" / "01 Song.flac", root=str(root))
    assert not root.exists()


def test_folders_below_root_are_made(source, target):
    root = target.parent.parent
    root.mkdir()
    copy_new(source, target, root=str(root))
    assert target.read_bytes() == DATA


def test_a_target_outside_root_is_refused(source, target, tmp_path):
    with pytest.raises(ValueError):
        copy_new(source, target, root=tmp_path / "elsewhere")
    assert not target.parent.parent.exists()


def test_a_file_in_place_of_a_folder_is_not_a_taken_name(source, target):
    """FileExistsError tells the app to pick another name; another name
    would not help here."""
    target.parent.parent.mkdir()
    target.parent.write_bytes(b"a file named like the folder")
    with pytest.raises(NotADirectoryError):
        copy_new(source, target)
    assert target.parent.read_bytes() == b"a file named like the folder"


def test_a_failed_folder_sync_takes_the_copy_back(
        source, target, monkeypatch, links):
    """The caller would delete the source on success; a name that may
    not survive a power cut is not one."""
    real_sync = os.fsync

    def fsync(fd):
        if os.path.isdir(f"/proc/self/fd/{fd}"):
            raise OSError(errno.EIO, "Input/output error")
        real_sync(fd)

    monkeypatch.setattr(download_publish.os, "fsync", fsync)
    with pytest.raises(OSError) as error:
        copy_new(source, target)
    assert error.value.errno == errno.EIO
    assert not target.parent.parent.exists()
    assert source.read_bytes() == DATA


def test_a_folder_that_cannot_be_synced_at_all_is_fine(
        source, target, monkeypatch):
    real_sync = os.fsync

    def fsync(fd):
        if os.path.isdir(f"/proc/self/fd/{fd}"):
            raise OSError(errno.EINVAL, "Invalid argument")
        real_sync(fd)

    monkeypatch.setattr(download_publish.os, "fsync", fsync)
    copy_new(source, target)
    assert target.read_bytes() == DATA


def test_a_failure_after_the_link_takes_the_copy_back(
        source, target, monkeypatch):
    """The link worked, removing the part's name failed (card error)."""
    real_unlink = os.unlink
    part = str(part_path(target))
    calls = []

    def unlink(path, *args, **kwargs):
        if str(path) == part and os.path.lexists(target) and not calls:
            calls.append(path)
            raise OSError(errno.EIO, "Input/output error")
        real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)
    with pytest.raises(OSError):
        copy_new(source, target)
    assert calls                    # it failed after the link
    assert not target.parent.parent.exists()


def test_a_dangling_link_that_appears_is_not_replaced(
        source, target, links):
    def cancelled():
        if not os.path.lexists(target):
            target.symlink_to(target.with_name("nowhere"))
        return False

    with pytest.raises(FileExistsError):
        copy_new(source, target, cancelled)
    assert target.is_symlink()
