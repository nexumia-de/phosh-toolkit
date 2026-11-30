"""Where downloads go and how much room they take (phosh-toolkit
docs/downloads.md). Pure functions over a directory. No GTK."""
import hashlib
import os
import re
import shutil
from pathlib import Path

# Never fill the disk to the last bytes: a full phone no longer works.
RESERVE = 500 * 1000 * 1000

_SUFFIX = re.compile(r"[A-Za-z0-9]{1,8}")


def file_name(key, suffix=""):
    """A file name for `key` (an id from the server): its SHA-256, so
    server data never chooses a path, plus `suffix` if it is a plain
    file extension."""
    name = hashlib.sha256(str(key).encode("utf-8")).hexdigest()
    suffix = (suffix or "").lstrip(".")
    return f"{name}.{suffix.lower()}" if _SUFFIX.fullmatch(suffix) else name


def resolve(root, target):
    """The path of `target` below `root`. ValueError if it would leave
    `root` (absolute, "..", a symbolic link on the way)."""
    root = Path(root).resolve()
    path = (root / target).resolve()
    if path == root or root not in path.parents:
        raise ValueError("The download target is outside the downloads "
                         "directory")
    return path


def used(root):
    """Bytes the files below `root` take, unfinished parts included.
    Symbolic links are not followed."""
    total = 0
    for directory, _dirs, files in os.walk(root):
        for name in files:
            try:
                total += os.lstat(os.path.join(directory, name)).st_size
            except OSError:
                pass     # removed meanwhile
    return total


def free(root):
    """Bytes free on the file system of `root` (or of its nearest
    existing parent)."""
    path = Path(root).resolve()
    while not path.exists() and path != path.parent:
        path = path.parent
    return shutil.disk_usage(path).free


def room(used_bytes, free_bytes, limit=None, reserve=RESERVE):
    """Bytes that may still be downloaded: up to the app's space
    `limit` (None: no limit) and never into the last `reserve` bytes of
    the disk. Can be negative."""
    left = free_bytes - reserve
    if limit is not None:
        left = min(left, limit - used_bytes)
    return left


def missing(size, used_bytes, free_bytes, limit=None, reserve=RESERVE):
    """Bytes of room missing for a download of `size` bytes (None:
    unknown, needs any room at all); 0 if it fits."""
    left = room(used_bytes, free_bytes, limit, reserve)
    if size is None:
        return 0 if left > 0 else 1 - left
    return max(0, size - left)


def remove_all(root):
    """Delete every download below `root`; returns the bytes freed."""
    freed = used(root)
    shutil.rmtree(root, ignore_errors=True)
    return freed
