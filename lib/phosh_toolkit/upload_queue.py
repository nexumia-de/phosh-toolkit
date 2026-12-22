"""The entry of the saved upload queue (phosh-toolkit docs/uploads.md).
The queue itself is download_queue.Queue with this job type. No GTK."""
from dataclasses import dataclass

from phosh_toolkit.download_queue import QUEUED


@dataclass
class UploadJob:
    """`id` is the app's name for the upload, `source` the local file,
    `target` its path below the upload folder on the server, with `/`
    between the parts (download_storage.safe_name() for each part).
    `size` is the file's length when it was queued, for the app's list;
    the upload sends the length the file has when it starts.
    `skipped` (only in the copy passed to the listener, state DONE): the
    same file was on the server already, nothing was sent."""
    id: str
    source: str
    target: str
    size: int | None = None
    state: str = QUEUED
    attempts: int = 0
    retry_at: float = 0
    error: str = ""      # kind of the last failure
    message: str = ""    # its text, for the user
    missing: int = 0     # not used by uploads; download_queue resets it
    done: int = 0        # bytes sent in this attempt; not saved
    total: int | None = None
    skipped: bool = False

    SAVED = ("id", "source", "target", "size", "state", "attempts",
             "retry_at", "error", "message")

    def __post_init__(self):
        if not all(isinstance(value, str) for value in
                   (self.id, self.source, self.target)):
            raise TypeError("upload job without id, source or target")
