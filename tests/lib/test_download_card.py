"""A card pulled out of the phone while a file is written to it: stat()
on the download folder then fails with EIO (kernel driver) or ENOTCONN
(FUSE) instead of ENOENT. Found by pulling an exFAT image mounted with
exfat-fuse, see docs/folders.md#on-fat-and-exfat."""
import errno
from pathlib import Path

import pytest
from phosh_toolkit import download_storage as storage
from phosh_toolkit.downloads import FOLDER, Job
from test_download_folder import files, folder_downloader  # noqa: F401


class Card:
    """Paths below `gone` raise `errno` on stat, like a card that is
    gone."""

    def __init__(self):
        self.gone = set()
        self.errno = errno.ENOTCONN


@pytest.fixture
def card(monkeypatch):
    card = Card()
    stat = Path.stat

    def failing(self, *args, **kwargs):
        if any(self == p or p in self.parents for p in card.gone):
            raise OSError(card.errno, "card gone", str(self))
        return stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", failing)
    return card


@pytest.mark.parametrize("code", [errno.EIO, errno.ENOTCONN])
def test_root_problem_on_a_folder_that_fails_to_stat(tmp_path, card, code):
    card.errno = code
    card.gone.add(tmp_path)
    assert "not there" in storage.root_problem(tmp_path)


def test_a_write_error_while_the_folder_fails_to_stat_blocks(
        files, tmp_path, card):                           # noqa: F811
    d = folder_downloader(files, tmp_path)
    job = Job("a", "x.flac")
    d.queue.add(job)
    d.queue.start("a")
    card.gone.add(d.root)
    changed = d._finished(job, OSError(errno.ENOTCONN, "card gone"))
    assert d.blocked.kind == FOLDER
    assert d.jobs()[0].state == "queued"
    assert changed[-1] is None
