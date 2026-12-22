"""Give a finished part file its final name without ever replacing a
file that is there now, and copy a finished download to another folder
that way (phosh-toolkit docs/downloads.md, "A folder outside the app").
No GTK."""
import errno
import os
from pathlib import Path

CHUNK = 1024 * 1024


def part_path(target):
    """The unfinished file: hidden (".<name>.part"), so players and
    scanners that read the user's folder skip it."""
    target = Path(target)
    return target.with_name(f".{target.name}.part")


def publish_new(part, target):
    """Rename `part` to `target`; FileExistsError, with `part` and the
    other file untouched, if `target` exists.

    A hard link is atomic: it fails when the name is taken. Where the
    folder has none (FAT/exFAT on a microSD card: EPERM, EOPNOTSUPP,
    ...) `exists()` is checked right before `os.replace()`; a file that
    appears in that few microseconds is still replaced."""
    try:
        os.link(part, target)
    except FileExistsError:
        raise
    except OSError:
        if target.exists():
            raise _exists(target) from None
        os.replace(part, target)
        return
    part.unlink(missing_ok=True)


def copy_new(source, target, cancelled=None):
    """Copy `source` to `target` through its hidden part file, never
    replacing a file that is there now. When it returns, the copy is on
    the disk under its final name, so the caller may delete `source`.

    `cancelled()` is asked before every chunk; true ends the copy with
    InterruptedError (an OSError: catch it first). FileExistsError if
    `target` exists, at once or when the copy is complete; any other
    OSError if it failed. The part is removed in every case and `source`
    is never touched.

    Missing folders are created, so the caller first checks that the
    user's folder is there (`download_storage.root_problem()`)."""
    source, target = Path(source), Path(target)
    if os.path.lexists(target):
        raise _exists(target)
    created = [p for p in target.parents if not p.exists()]
    target.parent.mkdir(parents=True, exist_ok=True)
    part = part_path(target)
    with open(source, "rb") as src:
        # A leftover part is removed, not truncated: after a crash
        # inside publish_new() it is a second name of a finished file.
        part.unlink(missing_ok=True)
        # 0600 as the engine's parts. O_EXCL also refuses a symbolic
        # link in place of the part.
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as dst:
                _copy(src, dst, cancelled)
            publish_new(part, target)
        except BaseException:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass            # the card is gone: keep the first error
            raise
    for directory in (target.parent, *(p.parent for p in created)):
        sync_directory(directory)


def _copy(src, dst, cancelled):
    while True:
        if cancelled is not None and cancelled():
            raise InterruptedError(errno.EINTR, "Cancelled")
        data = src.read(CHUNK)
        if not data:
            break
        dst.write(data)
    dst.flush()
    os.fsync(dst.fileno())


def _exists(target):
    return FileExistsError(errno.EEXIST, "File exists", str(target))


def sync_directory(directory):
    """Make a rename in `directory` last through a power cut."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)
