"""Give a finished part file its final name without ever replacing a
file that is there now (phosh-toolkit docs/downloads.md, "A folder
outside the app"). Same approach as Ephyra's `relocate._publish`.
No GTK."""
import errno
import os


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
            raise FileExistsError(errno.EEXIST, "File exists",
                                  str(target)) from None
        os.replace(part, target)
        return
    part.unlink(missing_ok=True)
