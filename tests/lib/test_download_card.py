"""A card pulled out of the phone while a file is written to it: stat()
on the download folder then fails with EIO (kernel driver) or ENOTCONN
(FUSE) instead of ENOENT. Found by pulling an exFAT image mounted with
exfat-fuse, see docs/folders.md#on-fat-and-exfat."""
import errno
import os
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
    stat = os.stat

    # os.stat, not Path.stat: from Python 3.14 on Path.is_dir() goes
    # through os.path.isdir(), which calls os.stat directly.
    def failing(path, *args, **kwargs):
        if not isinstance(path, int):
            here = Path(os.fsdecode(path))
            if any(here == p or p in here.parents for p in card.gone):
                raise OSError(card.errno, "card gone", str(here))
        return stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", failing)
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
