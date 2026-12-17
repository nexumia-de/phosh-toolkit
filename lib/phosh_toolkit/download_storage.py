"""Where downloads go and how much room they take (phosh-toolkit
docs/downloads.md). Pure functions over a directory. No GTK."""
import hashlib
import os
import re
import shutil
import unicodedata
from pathlib import Path

# Never fill the disk to the last bytes: a full phone no longer works.
RESERVE = 500 * 1000 * 1000

_SUFFIX = re.compile(r"[A-Za-z0-9]{1,8}")
# FAT and exFAT (a microSD card) refuse these in a name; "/" cannot be in
# one anywhere.
_REFUSED = re.compile(r'[<>:"\\|?*/]')
# The longest name on FAT, ext4 and most file systems, in bytes.
MAX_NAME = 255
# What the engine adds around a name: the hidden part file
# ".<name>.part.json.tmp". safe_name() leaves this room.
PART_OVERHEAD = len(".") + len(".part.json.tmp")
NAME_LIMIT = MAX_NAME - PART_OVERHEAD
UNKNOWN = "Unknown"


def file_name(key, suffix=""):
    """A file name for `key` (an id from the server): its SHA-256, so
    server data never chooses a path, plus `suffix` if it is a plain
    file extension."""
    name = hashlib.sha256(str(key).encode("utf-8")).hexdigest()
    suffix = (suffix or "").lstrip(".")
    return f"{name}.{suffix.lower()}" if _SUFFIX.fullmatch(suffix) else name


def _cut(text, limit):
    """`text` cut to at most `limit` UTF-8 bytes, on a character."""
    return text.encode("utf-8")[:limit].decode("utf-8", "ignore")


def safe_name(text, suffix="", limit=NAME_LIMIT):
    """A readable path part from server data (a title, an artist): no
    "/", NUL or control character, none of `<>:"\\|?*` that FAT and
    exFAT refuse (each becomes "_"), no leading dots (hidden files, "."
    and ".."), no trailing dots or spaces, at most `limit` UTF-8 bytes
    including `suffix`; "Unknown" when nothing is left. `suffix` is a
    plain file extension, added after the cut, so it always survives."""
    text = unicodedata.normalize("NFC", str(text or ""))
    text = "".join(" " if unicodedata.category(c) == "Cc" else c
                   for c in text)
    text = _REFUSED.sub("_", text)
    text = re.sub(r" {2,}", " ", text).lstrip(". ")
    suffix = (suffix or "").lstrip(".")
    extra = f".{suffix}" if _SUFFIX.fullmatch(suffix) else ""
    text = _cut(text, limit - len(extra)).rstrip(". ")
    return (text or UNKNOWN) + extra


def unique_name(name, taken):
    """`name`, or "<stem> (2).<ext>", "(3)", … when it is `taken`: a
    callable `taken(name) -> bool` or a collection of names. Names
    differing only in case collide (FAT)."""
    if callable(taken):
        exists = taken
    else:
        folded = {str(n).casefold() for n in taken}
        exists = lambda n: n.casefold() in folded
    stem, ext = os.path.splitext(name)
    if not _SUFFIX.fullmatch(ext[1:]):
        stem, ext = name, ""
    candidate, number = name, 1
    while exists(candidate):
        number += 1
        tail = f" ({number}){ext}"
        candidate = _cut(stem, NAME_LIMIT - len(tail)).rstrip(". ") + tail
    return candidate


def root_problem(root):
    """Why downloads cannot go below `root` now (a card that was taken
    out, a folder that is gone or read-only), or None. Never creates
    `root`: on a removed card that would fill the phone's own storage."""
    root = Path(root)
    try:
        there = root.is_dir()
    except OSError:
        # A card pulled out during a write: EIO from the kernel driver,
        # ENOTCONN through FUSE; is_dir() raises those.
        there = False
    if not there:
        return "The download folder is not there"
    if not os.access(root, os.W_OK | os.X_OK):
        return "The download folder cannot be written to"
    return None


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
    """Delete every download below `root` and `root` itself; returns the
    bytes freed. Only for a directory of the app's own (the default
    root), never for a folder the user chose."""
    freed = used(root)
    shutil.rmtree(root, ignore_errors=True)
    return freed


def remove_parts(root):
    """Delete the hidden unfinished files (".<name>.part" and its
    ".part.json") below `root`, nothing else: for a folder the user
    owns, where remove_all() must not be used."""
    for directory, _dirs, files in os.walk(root):
        for name in files:
            if name.startswith(".") and name.endswith((".part", ".part.json")):
                try:
                    os.unlink(os.path.join(directory, name))
                except OSError:
                    pass
