"""Give a finished part file its final name without ever replacing a
file that is there now, and copy a finished download to another folder
that way (phosh-toolkit docs/downloads.md, "A folder outside the app").
No GTK."""
import errno
import os
from pathlib import Path

CHUNK = 1024 * 1024
_NO_FOLDER_SYNC = {errno.EINVAL, errno.ENOTSUP, errno.ENOSYS}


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
    ...) `lexists()` is checked right before `os.replace()`; a file that
    appears in that few microseconds is still replaced."""
    try:
        os.link(part, target)
    except FileExistsError:
        raise
    except OSError:
        if os.path.lexists(target):
            raise _exists(target) from None
        os.replace(part, target)
        return
    part.unlink(missing_ok=True)


def copy_new(source, target, cancelled=None, root=None):
    """Copy `source` to `target` through its hidden part file, never
    replacing a file that is there now. When it returns, the copy and
    its name are on the disk, so the caller may delete `source`.

    `cancelled()` is asked before every chunk; true ends the copy with
    InterruptedError (an OSError: catch it first). FileExistsError only
    if `target` itself exists, at once or when the copy is complete;
    any other OSError if it failed. On every failure the part, the copy
    if it already got its name, and the folders made for it are removed
    again; `source` is never touched.

    Missing folders are created, with `root` only below `root`: a
    missing `root` (a card taken out) is FileNotFoundError and never
    made again on the phone's own storage."""
    source, target = Path(source), Path(target)
    root = None if root is None else Path(root)
    if root is not None and root not in target.parents:
        raise ValueError(f"{target} is not below {root}")
    if os.path.lexists(target):
        raise _exists(target)
    part = part_path(target)
    created, ours = [], None
    with open(source, "rb") as src:
        try:
            _make_folders(target.parent, root, created)
            # A leftover part is removed, not truncated: after a crash
            # inside publish_new() it is a second name of a finished
            # file.
            part.unlink(missing_ok=True)
            # 0600 as the engine's parts. O_EXCL also refuses a symbolic
            # link in place of the part.
            try:
                fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                             | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                raise OSError(errno.EBUSY, "Copied by someone else",
                              str(part)) from None
            with os.fdopen(fd, "wb") as dst:
                info = os.fstat(dst.fileno())
                ours = (info.st_dev, info.st_ino)
                _copy(src, dst, cancelled)
            publish_new(part, target)
            for directory in (target.parent, *(p.parent for p in created)):
                sync_directory(directory, strict=True)
        except BaseException:
            _undo(ours, (part, target), created)
            raise


def _make_folders(folder, root, created):
    """Make the missing folders up to `folder`, adding each to `created`
    (deepest first). Never makes `root` or anything above it."""
    missing = []
    while not folder.is_dir():
        if folder == root or folder == folder.parent:
            raise FileNotFoundError(errno.ENOENT, "The folder is not there",
                                    str(folder))
        missing.append(folder)
        folder = folder.parent
    for folder in reversed(missing):
        try:
            folder.mkdir()
        except FileExistsError:
            if folder.is_dir():
                continue        # made by someone else meanwhile
            # A file in the way; not the "name taken" of the target.
            raise NotADirectoryError(errno.ENOTDIR, "Not a folder",
                                     str(folder)) from None
        created.insert(0, folder)


def _undo(ours, paths, created):
    """Remove what copy_new() made; never a file of someone else."""
    for path in paths:
        try:
            info = os.lstat(path)
            if ours == (info.st_dev, info.st_ino):
                os.unlink(path)
        except OSError:
            pass                # the card is gone: keep the first error
    for folder in created:
        try:
            folder.rmdir()
        except OSError:
            break               # not empty: someone else uses it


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


def sync_directory(directory, strict=False):
    """Make a rename in `directory` last through a power cut. Errors are
    ignored unless `strict`; then only a file system that cannot sync a
    folder is not one."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        if strict:
            raise
        return
    try:
        os.fsync(fd)
    except OSError as error:
        if strict and error.errno not in _NO_FOLDER_SYNC:
            raise
    finally:
        os.close(fd)
